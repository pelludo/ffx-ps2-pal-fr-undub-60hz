#!/usr/bin/env python3
"""
patch/tools/mips_patcher.py
Application de la suite des 18 patchs MIPS sur l'exécutable PS2 SCES_504.91 (PAL FR).

Profils supportés :
- Mode principal v1.0 ("undub") : les 18 patchs MIPS complets (60 Hz + adaptation FMV NTSC-J).
  - 13 patchs de base (mode vidéo 60 Hz NTSC, 2 sous-flux FMV, buffer/stride 0x6400,
    VSync NTSC, frame scaling désactivé, GS Y-Offset 14 lignes, horloge SaveBlock 60 Hz).
  - 3 patchs ATEL/IOPSOUND (reliquats 50 Hz 0x02dce4 et 0x1d6bc0 + cadence SE
    IOPSOUND 0x27038 à 120 ticks = 60 Hz).
  - 2 patchs UI/Overdrives (second détecteur PAL basé sur la langue : drapeau 0x68f198 à 0
    pour minuteries UI/Overdrives et switch direct 25 -> 30 fps dans 0x202984).
- Mode bonus ("fr60hz") : uniquement les 8 patchs 60 Hz purs (sans les 10 patchs FMV NTSC-J),
  préservant les 53 FMV PAL FR d'origine (3 flux audio, tampon 0x7800, 25 fps) et les voix anglaises.
- Génération de fichier .pnach PCSX2/NetherSX2 à partir de ces mêmes 8 patchs 60 Hz purs.
- Validation dynamique des correspondances vaddr -> file_offset via les en-têtes PT_LOAD.
"""

import os
import struct
import hashlib
from typing import List, Tuple

EXPECTED_PATCHED_ELF_SHA256 = "a71ba8d83c8c942d4be05a069f4d6ccc6c3eccae3f43f6f9115ea012253678f4"
EXPECTED_PATCHED_ELF_60HZ_ONLY_SHA256 = "711bb8998a548dcdb563cad529cfac11c092272c7ff3ec92e67fe10f7db8cc9e"
EXPECTED_PCSX2_ELF_CRC = "A39517AE"

MIPS_PATCHES = [
    {
        "id": "PATCH_STARTUP_VIDEOMODE",
        "offset": 0x1BDF8,
        "vaddr": 0x11ADF8,
        "original": bytes.fromhex("03001024"),  # addiu $s0, $zero, 3
        "patched": bytes.fromhex("02001024"),   # addiu $s0, $zero, 2
        "description": "Force le mode vidéo initial à NTSC (2) au lieu de PAL (3) dans sceGsResetGraph",
    },
    {
        "id": "PATCH_FMV_AUDIO_STREAM_COUNT",
        "offset": 0x60894,
        "vaddr": 0x15F894,
        "original": bytes.fromhex("03000a24"),  # addiu $t2, $zero, 3
        "patched": bytes.fromhex("02000a24"),   # addiu $t2, $zero, 2
        "description": "Fixe le nombre de flux audio entrelacés FMV à 2 (stéréo JP) au lieu de 3 (PAL FR multi-canal)",
    },
    {
        "id": "PATCH_FMV_NO_FRAME_SCALE_1",
        "offset": 0x59908,
        "vaddr": 0x158908,
        "original": bytes.fromhex("04004014"),  # bnez $v0, 0x15891c
        "patched": bytes.fromhex("00000000"),   # nop
        "description": "Désactive la conversion d'échelle de frames PAL 30/25 (routine 1)",
    },
    {
        "id": "PATCH_FMV_NO_FRAME_SCALE_2",
        "offset": 0x59968,
        "vaddr": 0x158968,
        "original": bytes.fromhex("04004014"),  # bnez $v0, 0x15897c
        "patched": bytes.fromhex("00000000"),   # nop
        "description": "Désactive la conversion d'échelle de frames PAL 30/25 (routine 2)",
    },
    {
        "id": "PATCH_FMV_VSYNC_NTSC",
        "offset": 0x5EDEC,
        "vaddr": 0x15DDEC,
        "original": bytes.fromhex("0d004010"),  # beqz $v0, 0x15de24
        "patched": bytes.fromhex("0d000010"),   # b 0x15de24
        "description": "Force le saut VSync direct NTSC 60Hz sans attente 50Hz",
    },
    {
        "id": "PATCH_FMV_BUFFER_SIZE_NTSC",
        "offset": 0x60AFC,
        "vaddr": 0x15FAFC,
        "original": bytes.fromhex("04004014"),  # bnez $v0, 0x15fb10
        "patched": bytes.fromhex("00000000"),   # nop
        "description": "Empêche l'assignation du buffer PAL 0x7800, maintient 0x6400 (25 600 o NTSC)",
    },
    {
        "id": "PATCH_FMV_BUFFER_SIZE_FALLBACK",
        "offset": 0x60B14,
        "vaddr": 0x15FB14,
        "original": bytes.fromhex("00780424"),  # addiu $a0, $zero, 0x7800
        "patched": bytes.fromhex("00640424"),   # addiu $a0, $zero, 0x6400
        "description": "Sécurise le fallback PAL à 0x6400",
    },
    {
        "id": "PATCH_FMV_BUFFER_STRIDE_1",
        "offset": 0x5B934,
        "vaddr": 0x15A934,
        "original": bytes.fromhex("00780324"),  # addiu $v1, $zero, 0x7800
        "patched": bytes.fromhex("00640324"),   # addiu $v1, $zero, 0x6400
        "description": "Fixe le pas de double-buffer audio FMV à 0x6400 (25 600 o)",
    },
    {
        "id": "PATCH_FMV_BUFFER_STRIDE_2",
        "offset": 0x5BAD0,
        "vaddr": 0x15AAD0,
        "original": bytes.fromhex("00781024"),  # addiu $s0, $zero, 0x7800
        "patched": bytes.fromhex("00641024"),   # addiu $s0, $zero, 0x6400
        "description": "Fixe la taille du buffer audio FMV dans $s0 à 0x6400",
    },
    {
        "id": "PATCH_FMV_BUFFER_STRIDE_3",
        "offset": 0x5BAF0,
        "vaddr": 0x15AAF0,
        "original": bytes.fromhex("00781024"),  # addiu $s0, $zero, 0x7800
        "patched": bytes.fromhex("00641024"),   # addiu $s0, $zero, 0x6400
        "description": "Fixe le multiplicateur mult $s3, $s0 à 0x6400",
    },
    {
        "id": "PATCH_FMV_BUFFER_STRIDE_4",
        "offset": 0x5FC34,
        "vaddr": 0x15EC34,
        "original": bytes.fromhex("00780424"),  # addiu $a0, $zero, 0x7800
        "patched": bytes.fromhex("00640424"),   # addiu $a0, $zero, 0x6400
        "description": "Fixe le pas d'offset du second buffer audio FMV dans $a0 à 0x6400",
    },
    {
        "id": "PATCH_GS_DISPLAY_Y_OFFSET",
        "offset": 0x1B62C,
        "vaddr": 0x11A62C,
        "original": bytes.fromhex("0a88c200"),  # movz $s1, $a2, $v0
        "patched": bytes.fromhex("00000000"),   # nop
        "description": "Fige l'offset vertical GS à 14 scanlines NTSC ($s1=0x0e) au lieu de 52 scanlines PAL",
    },
    {
        "id": "PATCH_ENGINE_TIMER_60HZ",
        "offset": 0x39AE0,
        "vaddr": 0x138AE0,
        "original": bytes.fromhex("0b20a200"),  # movn $a0, $a1, $v0
        "patched": bytes.fromhex("00000000"),   # nop
        "description": "Maintient le plafond du sous-compteur de trames à 60 frames NTSC dans le calcul SaveBlock",
    },
    {
        "id": "PATCH_ATEL_VOICE_NTSC_MODE",
        "offset": 0x2DCE4,
        "vaddr": 0x12CCE4,
        "original": bytes.fromhex("02004010"),  # beqz $v0, 0x12ccf0
        "patched": bytes.fromhex("02000010"),   # b 0x12ccf0
        "description": "Désactive la compensation de trames PAL dans l'opcode ATEL 0x12cca0 (alignement sous-titres 60 Hz)",
    },
    {
        "id": "PATCH_VOICE_PAL_FRAME_COMP",
        "offset": 0x1D6BC0,
        "vaddr": 0x2D5BC0,
        "original": bytes.fromhex("26004010"),  # beqz $v0, 0x2d5c5c
        "patched": bytes.fromhex("26000010"),   # b 0x2d5c5c
        "description": "Désactive l'ajout de compensation PAL 4.97 fps sur la durée audio ADPCM (0x2d5ba0)",
    },
    {
        "id": "PATCH_IOPSOUND_NTSC_MODE",
        "offset": 0x27038,
        "vaddr": 0x126038,
        "original": bytes.fromhex("05006010"),  # beqz $v1, 0x126050
        "patched": bytes.fromhex("05000010"),   # b 0x126050
        "description": "Force INIT SOUND à envoyer NTSC (0) au pilote FR_IOPSOUND.IRX (cadence SE 120 ticks = 60 Hz au lieu de 100 = 50 Hz)",
    },
    {
        "id": "PATCH_UI_PAL_TIMER_FLAG",
        "offset": 0x10C830,
        "vaddr": 0x20B830,
        "original": bytes.fromhex("01000224"),  # addiu $v0, $zero, 1
        "patched": bytes.fromhex("00000224"),   # addiu $v0, $zero, 0
        "description": "Force le drapeau de minuterie UI/Overdrive 0x68f198 à 0 (NTSC 30 fps) tout en préservant la langue FR (0x68f190=3) ; corrige 0x2030c0, 0x203300, 0x204008 et 0x21a814",
    },
    {
        "id": "PATCH_MSG_WINDOW_RATE_30FPS",
        "offset": 0x1039BC,
        "vaddr": 0x2029BC,
        "original": bytes.fromhex("19000224"),  # addiu $v0, $zero, 0x19
        "patched": bytes.fromhex("1e000224"),   # addiu $v0, $zero, 0x1e
        "description": "Force la cadence de la fenêtre de dialogue 0x202984 à 30 fps (0x1e) au lieu de 25 fps (0x19) pour les langues PAL",
    },
]

CORE_60HZ_PATCH_IDS = frozenset({
    "PATCH_STARTUP_VIDEOMODE",
    "PATCH_GS_DISPLAY_Y_OFFSET",
    "PATCH_ENGINE_TIMER_60HZ",
    "PATCH_ATEL_VOICE_NTSC_MODE",
    "PATCH_VOICE_PAL_FRAME_COMP",
    "PATCH_IOPSOUND_NTSC_MODE",
    "PATCH_UI_PAL_TIMER_FLAG",
    "PATCH_MSG_WINDOW_RATE_30FPS",
})

MIPS_PATCHES_60HZ_ONLY = [p for p in MIPS_PATCHES if p["id"] in CORE_60HZ_PATCH_IDS]
MIPS_PATCHES_FMV_NTSC_JP = [p for p in MIPS_PATCHES if p["id"] not in CORE_60HZ_PATCH_IDS]


def parse_elf_pt_load(elf_bytes: bytes) -> List[Tuple[int, int, int]]:
    """Extrait les segments PT_LOAD (p_offset, p_vaddr, p_filesz) d'un binaire ELF32 little-endian."""
    if len(elf_bytes) < 52 or elf_bytes[:4] != b"\x7fELF":
        raise ValueError("Binaire ELF invalide (en-tête magique manquant)")
    if elf_bytes[4] != 1 or elf_bytes[5] != 1:
        raise ValueError("Format ELF inattendu (attendu ELF32 Little Endian)")

    e_phoff = struct.unpack_from("<I", elf_bytes, 28)[0]
    e_phentsize = struct.unpack_from("<H", elf_bytes, 42)[0]
    e_phnum = struct.unpack_from("<H", elf_bytes, 44)[0]

    segments: List[Tuple[int, int, int]] = []
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        if off + 32 > len(elf_bytes):
            raise ValueError("Table des en-têtes de programme ELF tronquée")
        p_type, p_offset, p_vaddr, _paddr, p_filesz, _memsz, _flags, _align = struct.unpack_from("<8I", elf_bytes, off)
        if p_type == 1 and p_filesz > 0:  # PT_LOAD
            segments.append((p_offset, p_vaddr, p_filesz))

    if not segments:
        raise ValueError("Aucun segment PT_LOAD trouvé dans l'ELF")
    return segments


def vaddr_to_offset(segments: List[Tuple[int, int, int]], vaddr: int) -> int:
    """Convertit une adresse virtuelle MIPS en offset fichier via les segments PT_LOAD."""
    for p_offset, p_vaddr, p_filesz in segments:
        if p_vaddr <= vaddr < p_vaddr + p_filesz:
            return p_offset + (vaddr - p_vaddr)
    raise ValueError(f"Adresse virtuelle {hex(vaddr)} absente des segments PT_LOAD")


def apply_mips_patches(elf_bytes: bytearray, verify_hash: bool = True, mode: str = "undub") -> bytearray:
    """
    Applique la suite des patchs MIPS sur le buffer ELF de SCES_504.91.
    - mode="undub" (défaut, v1.0) : applique les 18 patchs complets.
    - mode="fr60hz" (bonus) : applique uniquement les 8 patchs 60 Hz purs (FMV PAL intactes).
    Valide dynamiquement la correspondance vaddr -> file_offset via PT_LOAD.
    """
    if mode == "undub":
        patches = MIPS_PATCHES
        expected_hash = EXPECTED_PATCHED_ELF_SHA256
    elif mode == "fr60hz":
        patches = MIPS_PATCHES_60HZ_ONLY
        expected_hash = EXPECTED_PATCHED_ELF_60HZ_ONLY_SHA256
    else:
        raise ValueError(f"Mode de patch MIPS inconnu : {mode!r} (attendu 'undub' ou 'fr60hz')")

    patched_elf = bytearray(elf_bytes)
    elf_size = len(patched_elf)
    segments = parse_elf_pt_load(bytes(patched_elf))

    for p in patches:
        off = vaddr_to_offset(segments, p["vaddr"])
        if off != p["offset"]:
            raise ValueError(
                f"Discordance PT_LOAD pour {p['id']} : vaddr {hex(p['vaddr'])} -> {hex(off)} != {hex(p['offset'])}"
            )

        orig = p["original"]
        patch = p["patched"]
        sz = len(orig)

        if off + sz > elf_size:
            raise ValueError(f"Offset {hex(off)} hors limites pour le binaire ELF ({elf_size} octets)")

        actual = bytes(patched_elf[off : off + sz])
        if actual != orig and actual != patch:
            raise ValueError(
                f"Échec de validation pour {p['id']} à l'offset {hex(off)} : "
                f"attendu {orig.hex()}, trouvé {actual.hex()}"
            )

        patched_elf[off : off + sz] = patch

    if verify_hash:
        actual_hash = hashlib.sha256(patched_elf).hexdigest()
        if actual_hash != expected_hash:
            raise ValueError(
                f"Hash SHA-256 de l'exécutable patché inattendu : {actual_hash} "
                f"(attendu: {expected_hash})"
            )

    return patched_elf


def compute_pcsx2_elf_crc(elf_bytes: bytes) -> str:
    """Calcule le CRC PCSX2 d'un ELF PS2 (XOR de tous les mots uint32 little-endian)."""
    crc = 0
    limit = len(elf_bytes) - (len(elf_bytes) % 4)
    for off in range(0, limit, 4):
        crc ^= struct.unpack_from("<I", elf_bytes, off)[0]
    return f"{crc:08X}"


def render_fr60hz_pnach(elf_crc: str = EXPECTED_PCSX2_ELF_CRC) -> str:
    """Génère le contenu du fichier .pnach PCSX2/NetherSX2 pour le mode FR 60 Hz (voix EN)."""
    lines = [
        "gametitle=Final Fantasy X (France) [SCES-50491]",
        f"comment=Patch Bonus v1.0 - 60 Hz Natif FR (Voix Anglaises d'origine) - CRC {elf_crc}",
        "",
        "[60Hz Natif FR (Voix EN)]",
        "author=FFX PAL FR Undub 60Hz Project (v1.0)",
        "description=Active le 60 Hz NTSC natif, le cadrage GS 14 scanlines, l'horloge 60 Hz, la cadence IOPSOUND 120 ticks et les minuteries UI/Overdrives/ATEL 30 fps tout en conservant les FMV PAL et les voix anglaises.",
    ]
    for p in MIPS_PATCHES_60HZ_ONLY:
        word = struct.unpack("<I", p["patched"])[0]
        lines.append(f"// {p['id']} (0x{p['vaddr']:08X}) : {p['description']}")
        lines.append(f"patch=1,EE,{p['vaddr']:08X},word,{word:08X}")
    lines.append("")
    return "\n".join(lines)


def generate_fr60hz_pnach(output_dir: str = "build/pnach", elf_crc: str = EXPECTED_PCSX2_ELF_CRC) -> str:
    """Écrit le fichier <elf_crc>.pnach dans output_dir et retourne son chemin."""
    os.makedirs(output_dir, exist_ok=True)
    pnach_path = os.path.join(output_dir, f"{elf_crc}.pnach")
    content = render_fr60hz_pnach(elf_crc=elf_crc)
    with open(pnach_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    return pnach_path
