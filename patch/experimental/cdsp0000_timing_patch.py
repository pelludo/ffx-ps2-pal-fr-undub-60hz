#!/usr/bin/env python3
"""
patch/experimental/cdsp0000_timing_patch.py
Script autonome créant une ISO expérimentale isolée à partir de la Build 11
en restaurant les timings ATEL japonais de la scène du bateau Al Bhed (cdsp0000, table LBA 1791),
sans modifier la Build 11 ni aucun script du pipeline principal.
"""

import argparse
import hashlib
import os
import shutil
import struct
import subprocess
import sys
from typing import Dict, List, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from ffx_lzss1 import compress_lzss1, decompress_lzss1

SECTOR_SIZE = 2048
LBA_TABLE_START_SECTOR = 280
LBA_TABLE_NUM_SECTORS = 32
TOTAL_TABLE_ENTRIES = 16384
MAX_LBA_SECTOR = 0x3FFFFF
CDSP0000_TABLE_INDEX = 1791

DEFAULT_BASE_ISO = "build/ffx_fr_undub_60hz.iso"
DEFAULT_OUT_ISO = "build/ffx_fr_undub_60hz_exp_cdsp0000.iso"

NOP6 = b"\x00" * 6


def _wait_insn(frames: int) -> bytes:
    """Encode l'instruction ATEL `PUSHII frames; CALL wait(0x0000)` (6 octets)."""
    return struct.pack("<BH", 0xAE, frames) + b"\xd8\x00\x00"


def _build_cdsp0000_patches() -> List[Tuple[int, bytes, bytes, str]]:
    """Construit les 53 patchs ATEL de 6 octets (longueur et sauts inchangés)."""
    patches: List[Tuple[int, bytes, bytes, str]] = []

    # 1. W02 setMotionSpeed2(307) -> NOP*6 (3 sites)
    speed_307 = b"\xae\x33\x01\xd8\x21\x50"
    for off in (0x21EB, 0x2201, 0x223B):
        patches.append((off, speed_307, NOP6, f"W02 NOP setMotionSpeed2(307) @0x{off:04x}"))

    # 2. W20 SFX worker inserted wait -> NOP*6 (4 sites)
    for off, frames, label in (
        (0xA677, 15, "W20[45]"),
        (0xA6CA, 30, "W20[50] #1"),
        (0xA6D0, 30, "W20[50] #2"),
        (0xA6E3, 30, "W20[51]"),
    ):
        patches.append(
            (off, _wait_insn(frames), NOP6, f"{label} NOP inserted wait({frames}) @0x{off:04x}")
        )

    # 3. W29 Cutscene director inserted wait -> NOP*6 (24 sites)
    w29_inserts = (
        (0xD803, 15),
        (0xD82B, 30),
        (0xD83C, 30),
        (0xD84D, 20),
        (0xD949, 15),
        (0xD95A, 15),
        (0xD976, 15),
        (0xDA61, 15),
        (0xDA9C, 60),
        (0xDAEE, 30),
        (0xDB7B, 45),
        (0xDC35, 15),
        (0xDC46, 15),
        (0xDC57, 15),
        (0xDC68, 15),
        (0xDEA8, 30),
        (0xDF18, 15),
        (0xDF41, 15),
        (0xDF54, 15),
        (0xDF65, 15),
        (0xDF87, 15),
        (0xDFB1, 15),
        (0xDFEF, 15),
        (0xE195, 15),
    )
    for off, frames in w29_inserts:
        patches.append(
            (off, _wait_insn(frames), NOP6, f"W29 NOP inserted wait({frames}) @0x{off:04x}")
        )

    # 3b. W29 Cutscene director modified wait US->JP (3 sites)
    for off, fr_frames, jp_frames in (
        (0xDC19, 70, 30),
        (0xDCDA, 85, 40),
        (0xE000, 85, 100),
    ):
        patches.append(
            (
                off,
                _wait_insn(fr_frames),
                _wait_insn(jp_frames),
                f"W29 restore wait({fr_frames}->{jp_frames}) @0x{off:04x}",
            )
        )

    # 4. W14 Dialogue worker modified wait US->JP (19 sites)
    w14_mods = (
        (0x7BAB, 85, 100),
        (0x7BED, 55, 70),
        (0x7C3B, 215, 260),
        (0x7C7D, 25, 60),
        (0x7D8A, 10, 40),
        (0x7EB3, 55, 90),
        (0x7FE9, 85, 120),
        (0x802B, 55, 60),
        (0x87F7, 60, 70),
        (0x8851, 60, 130),
        (0x8957, 60, 90),
        (0x8A38, 70, 100),
        (0x8A89, 60, 90),
        (0x8EDB, 65, 80),
        (0x8F2C, 45, 90),
        (0x920D, 65, 80),
        (0x924C, 60, 120),
        (0x92D3, 165, 150),
        (0x931E, 60, 150),
    )
    for off, fr_frames, jp_frames in w14_mods:
        patches.append(
            (
                off,
                _wait_insn(fr_frames),
                _wait_insn(jp_frames),
                f"W14 restore wait({fr_frames}->{jp_frames}) @0x{off:04x}",
            )
        )

    return patches


CDSP0000_ATEL_PATCHES = _build_cdsp0000_patches()


def read_lba_entry(iso_path: str, table_index: int) -> Dict[str, int]:
    """Lit et décode une entrée de la table LBA au secteur 280."""
    if not (0 <= table_index < TOTAL_TABLE_ENTRIES):
        raise ValueError(f"Index LBA hors bornes : {table_index}")

    with open(iso_path, "rb") as f:
        f.seek(0, os.SEEK_END)
        iso_size = f.tell()
        if iso_size % SECTOR_SIZE != 0:
            raise ValueError(f"Taille ISO invalide (non multiple de 2048) : {iso_size}")
        total_sectors = iso_size // SECTOR_SIZE

        f.seek(LBA_TABLE_START_SECTOR * SECTOR_SIZE)
        raw_table = f.read(LBA_TABLE_NUM_SECTORS * SECTOR_SIZE)
        if len(raw_table) != TOTAL_TABLE_ENTRIES * 4:
            raise ValueError("Table LBA tronquée au secteur 280")
        entries = struct.unpack(f"<{TOTAL_TABLE_ENTRIES}I", raw_table)

    val = entries[table_index]
    start_sec = val & MAX_LBA_SECTOR
    flag = (val >> 22) & 0x3
    pad_bytes = ((val >> 24) & 0xFF) * 8

    if start_sec == 0 or flag == 2:
        raise ValueError(f"Entrée LBA {table_index} vide ou invalide (raw=0x{val:08x})")

    next_sec = total_sectors
    for j in range(table_index + 1, TOTAL_TABLE_ENTRIES):
        s_j = entries[j] & MAX_LBA_SECTOR
        f_j = (entries[j] >> 22) & 0x3
        if s_j != 0 and f_j != 2:
            next_sec = s_j
            break

    allocated_bytes = (next_sec - start_sec) * SECTOR_SIZE
    if allocated_bytes <= 0 or pad_bytes >= allocated_bytes:
        raise ValueError(
            f"Plage LBA incohérente pour table {table_index} : alloc={allocated_bytes}, pad={pad_bytes}"
        )

    return {
        "table_index": table_index,
        "raw_uint32": val,
        "start_sector": start_sec,
        "next_sector": next_sec,
        "flag": flag,
        "pad_bytes": pad_bytes,
        "allocated_bytes": allocated_bytes,
        "actual_size": allocated_bytes - pad_bytes,
    }


def _extract_ev01_code_bounds(ev01: bytes) -> Tuple[int, int]:
    """Valide l'en-tête EV01 / scriptId cdsp0000 et renvoie (code_abs_off, code_len)."""
    if len(ev01) < 0x80 or ev01[:4] != b"EV01":
        raise ValueError("En-tête EV01 invalide")
    c0_off = struct.unpack_from("<I", ev01, 4)[0]
    if c0_off < 0x40 or c0_off + 0x38 > len(ev01):
        raise ValueError(f"Offset chunk 0 EV01 invalide : 0x{c0_off:x}")

    sid_rel = struct.unpack_from("<I", ev01, c0_off + 0x0C)[0]
    sid_abs = c0_off + sid_rel
    if sid_abs >= len(ev01):
        raise ValueError("Offset scriptId hors limites")
    sid = ev01[sid_abs : sid_abs + 32].split(b"\x00", 1)[0]
    if sid != b"cdsp0000":
        raise ValueError(f"scriptId inattendu pour table {CDSP0000_TABLE_INDEX} : {sid!r}")

    code_len = struct.unpack_from("<I", ev01, c0_off)[0]
    code_start = struct.unpack_from("<I", ev01, c0_off + 0x30)[0]
    code_abs = c0_off + code_start
    if code_abs + code_len > len(ev01):
        raise ValueError("Plage bytecode ATEL hors limites")
    return code_abs, code_len


def apply_cdsp0000_patches(ev01: bytes) -> bytes:
    """Applique les 53 patchs ATEL sur une copie de cdsp0000 décompressé."""
    code_abs, code_len = _extract_ev01_code_bounds(ev01)
    buf = bytearray(ev01)

    for rel_off, expected, replacement, desc in CDSP0000_ATEL_PATCHES:
        if len(expected) != 6 or len(replacement) != 6:
            raise ValueError(f"Longueur de patch invalide pour {desc}")
        if rel_off + 6 > code_len:
            raise ValueError(f"Offset hors bytecode pour {desc} : 0x{rel_off:x} >= 0x{code_len:x}")
        abs_off = code_abs + rel_off
        actual = bytes(buf[abs_off : abs_off + 6])
        if actual != expected:
            raise ValueError(
                f"Signature ATEL inattendue pour {desc} : lu {actual.hex()}, attendu {expected.hex()}"
            )
        buf[abs_off : abs_off + 6] = replacement

    return bytes(buf)


def verify_cdsp0000_patches(ev01: bytes) -> None:
    """Vérifie que les 53 patchs ATEL sont bien présents dans cdsp0000 décompressé."""
    code_abs, code_len = _extract_ev01_code_bounds(ev01)
    for rel_off, _expected, replacement, desc in CDSP0000_ATEL_PATCHES:
        if rel_off + 6 > code_len:
            raise ValueError(f"Offset hors bytecode à la vérification : {desc}")
        abs_off = code_abs + rel_off
        actual = bytes(ev01[abs_off : abs_off + 6])
        if actual != replacement:
            raise ValueError(
                f"Échec vérification pour {desc} : lu {actual.hex()}, attendu {replacement.hex()}"
            )


def _clone_iso(base_iso: str, out_iso: str) -> str:
    """Clone base_iso vers out_iso (CoW APFS via `cp -c` si disponible, sinon copie standard)."""
    os.makedirs(os.path.dirname(os.path.abspath(out_iso)), exist_ok=True)
    if os.path.exists(out_iso):
        os.remove(out_iso)

    try:
        subprocess.run(
            ["cp", "-c", base_iso, out_iso],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return "APFS CoW (cp -c)"
    except (subprocess.CalledProcessError, FileNotFoundError):
        shutil.copyfile(base_iso, out_iso)
        return "copie standard"


def build_experimental_iso(base_iso: str, out_iso: str) -> None:
    """Construit et vérifie l'ISO expérimentale sans modifier l'ISO de base."""
    if os.path.abspath(base_iso) == os.path.abspath(out_iso):
        raise ValueError("base_iso et out_iso doivent être distincts")
    if not os.path.exists(base_iso):
        raise FileNotFoundError(f"ISO de base introuvable : {base_iso}")

    entry = read_lba_entry(base_iso, CDSP0000_TABLE_INDEX)
    if entry["flag"] != 1:
        raise ValueError(f"Flag inattendu pour table {CDSP0000_TABLE_INDEX} : {entry['flag']}")

    with open(base_iso, "rb") as f:
        f.seek(entry["start_sector"] * SECTOR_SIZE)
        orig_compressed = f.read(entry["actual_size"])
    orig_sha256 = hashlib.sha256(orig_compressed).hexdigest()

    orig_ev01 = decompress_lzss1(orig_compressed)
    patched_ev01 = apply_cdsp0000_patches(orig_ev01)
    recomp = compress_lzss1(patched_ev01)

    allocated_bytes = entry["allocated_bytes"]
    if len(recomp) > allocated_bytes:
        raise ValueError(
            f"cdsp0000 recompressé ({len(recomp)} o) dépasse l'allocation LBA ({allocated_bytes} o)"
        )

    aligned_size = (len(recomp) + 7) & ~7
    if allocated_bytes - aligned_size > 255 * 8:
        aligned_size = allocated_bytes - 255 * 8
    new_pad_bytes = allocated_bytes - aligned_size
    if new_pad_bytes % 8 != 0 or not (0 <= new_pad_bytes // 8 <= 255):
        raise ValueError(f"Padding invalide : {new_pad_bytes}")

    new_raw_u32 = ((new_pad_bytes // 8) << 24) | (entry["flag"] << 22) | entry["start_sector"]
    sector_payload = recomp + b"\x00" * (allocated_bytes - len(recomp))
    if len(sector_payload) != allocated_bytes:
        raise RuntimeError("Longueur payload sectoriel incorrecte")

    clone_mode = _clone_iso(base_iso, out_iso)

    with open(out_iso, "r+b") as f:
        f.seek(entry["start_sector"] * SECTOR_SIZE)
        f.write(sector_payload)
        f.seek(LBA_TABLE_START_SECTOR * SECTOR_SIZE + CDSP0000_TABLE_INDEX * 4)
        f.write(struct.pack("<I", new_raw_u32))

    # Vérification stricte sur out_iso
    out_entry = read_lba_entry(out_iso, CDSP0000_TABLE_INDEX)
    if out_entry["raw_uint32"] != new_raw_u32:
        raise RuntimeError("Entrée LBA écrite incohérente dans out_iso")
    with open(out_iso, "rb") as f:
        f.seek(out_entry["start_sector"] * SECTOR_SIZE)
        disk_alloc = f.read(allocated_bytes)

    if disk_alloc[aligned_size:] != b"\x00" * new_pad_bytes:
        raise RuntimeError("Bourrage 0x00 invalide sur cdsp0000 dans out_iso")

    disk_actual = disk_alloc[:aligned_size]
    disk_ev01 = decompress_lzss1(disk_actual)
    if disk_ev01 != patched_ev01:
        raise RuntimeError("cdsp0000 relu depuis out_iso ne correspond pas au binaire patché")
    verify_cdsp0000_patches(disk_ev01)
    patched_sha256 = hashlib.sha256(disk_actual).hexdigest()

    # Vérification stricte de non-modification de base_iso
    base_entry_after = read_lba_entry(base_iso, CDSP0000_TABLE_INDEX)
    with open(base_iso, "rb") as f:
        f.seek(base_entry_after["start_sector"] * SECTOR_SIZE)
        base_payload_after = f.read(base_entry_after["actual_size"])
    if (
        base_entry_after["raw_uint32"] != entry["raw_uint32"]
        or hashlib.sha256(base_payload_after).hexdigest() != orig_sha256
    ):
        raise RuntimeError("L'ISO de base a été modifiée !")

    print("=== BUILD EXPERIMENTALE cdsp0000 (ISOLÉE) ===")
    print(f"ISO base (intacte) : {base_iso}")
    print(f"ISO expérimentale  : {out_iso} ({clone_mode})")
    print(
        f"Table LBA {CDSP0000_TABLE_INDEX}     : secteur {entry['start_sector']} "
        f"(alloué {allocated_bytes} o, flag={entry['flag']})"
    )
    print(f"Patchs ATEL        : {len(CDSP0000_ATEL_PATCHES)} / {len(CDSP0000_ATEL_PATCHES)} vérifiés")
    print(
        f"Compressé (o)      : {entry['actual_size']} o -> flux {len(recomp)} o "
        f"(aligné {aligned_size} o, pad {new_pad_bytes} o)"
    )
    print(f"SHA-256 base       : {orig_sha256}")
    print(f"SHA-256 patché     : {patched_sha256}")
    print("[SUCCÈS] ISO expérimentale générée et vérifiée.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Génère une ISO expérimentale isolée avec timings JP restaurés sur cdsp0000."
    )
    parser.add_argument("--base", default=DEFAULT_BASE_ISO, help="ISO Build 11 source (lecture seule)")
    parser.add_argument("--output", default=DEFAULT_OUT_ISO, help="ISO expérimentale de sortie")
    args = parser.parse_args()
    build_experimental_iso(args.base, args.output)


if __name__ == "__main__":
    main()
