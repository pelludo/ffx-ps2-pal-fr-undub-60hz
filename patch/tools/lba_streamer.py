#!/usr/bin/env python3
"""
patch/tools/lba_streamer.py
Moteur de reconstruction ISO en streaming direct (sans décompression sur disque).

Fonctionnalités :
1. Décodage et validation stricte de la table LBA du secteur 280 (16 384 entrées uint32).
2. Garde-fous ISO9660 (immuabilité des LBA/tailles des fichiers visibles du répertoire racine).
3. Détection automatique des 53 paires de cinématiques et 41 banques audio.
4. Calcul en mémoire du plan sectoriel avec validation des bornes 22 bits et flags.
5. Écriture séquentielle en streaming et vérification post-build complète.
"""

import os
import struct
import time
import hashlib
from typing import Callable, Optional, Dict, Any, List, Tuple
from .mips_patcher import (
    apply_mips_patches,
    MIPS_PATCHES,
    MIPS_PATCHES_60HZ_ONLY,
    MIPS_PATCHES_FMV_NTSC_JP,
    EXPECTED_PATCHED_ELF_SHA256,
    EXPECTED_PATCHED_ELF_60HZ_ONLY_SHA256,
    compute_pcsx2_elf_crc,
)
from .table17_patcher import patch_table17, EXPECTED_PATCHED_T17_SHA256
from .ev01_retiming_patcher import build_ev01_patched_payloads

SECTOR_SIZE = 2048
LBA_TABLE_START_SECTOR = 280
LBA_TABLE_NUM_SECTORS = 32
TOTAL_TABLE_ENTRIES = 16384  # 32 * 2048 // 4
MAX_LBA_SECTOR = 0x3FFFFF
FIRST_FILE_SECTOR = 345
COMPANION_MAGIC = b"\x08\x10\x13\x16\x1a\x1b\x1d\x22"


def is_valid_ffx_video_header(hdr: bytes) -> bool:
    """Valide l'en-tête conteneur vidéo FFX (16 octets : stream_count 2 ou 3, magic 1a000000)."""
    return len(hdr) >= 16 and hdr[8] == 0 and hdr[9] in (2, 3) and hdr[12:16] == b"\x1a\x00\x00\x00"


def decode_lba_table(f_iso) -> Tuple[List[Dict[str, Any]], Dict[int, Dict[str, Any]], int]:
    """
    Lit et décode la table LBA FFX au secteur 280 (0x8C000).
    """
    f_iso.seek(0, os.SEEK_END)
    total_iso_bytes = f_iso.tell()
    if total_iso_bytes % SECTOR_SIZE != 0:
        raise ValueError(f"Taille ISO non multiple de {SECTOR_SIZE} : {total_iso_bytes}")
    total_iso_sectors = total_iso_bytes // SECTOR_SIZE

    f_iso.seek(LBA_TABLE_START_SECTOR * SECTOR_SIZE)
    raw_table = f_iso.read(LBA_TABLE_NUM_SECTORS * SECTOR_SIZE)
    if len(raw_table) != TOTAL_TABLE_ENTRIES * 4:
        raise ValueError("Table LBA tronquée au secteur 280")
    entries = struct.unpack(f"<{TOTAL_TABLE_ENTRIES}I", raw_table)

    valid_list = []
    for idx, val in enumerate(entries):
        sec = val & MAX_LBA_SECTOR
        flag = (val >> 22) & 0x3
        pad_div8 = (val >> 24) & 0xFF
        pad_bytes = pad_div8 * 8

        if sec != 0 and flag != 2:
            valid_list.append({
                "table_index": idx,
                "start_sector": sec,
                "start_offset": sec * SECTOR_SIZE,
                "flag": flag,
                "pad_bytes": pad_bytes,
                "raw_uint32": val,
            })

    for i in range(len(valid_list)):
        cur = valid_list[i]
        next_sec = valid_list[i + 1]["start_sector"] if i + 1 < len(valid_list) else total_iso_sectors
        if next_sec <= cur["start_sector"]:
            raise ValueError(f"Secteurs non strictement croissants à l'entrée {i} (table {cur['table_index']})")
        alloc_bytes = (next_sec - cur["start_sector"]) * SECTOR_SIZE
        actual_size = alloc_bytes - cur["pad_bytes"]
        if actual_size <= 0:
            raise ValueError(f"Taille réelle invalide ({actual_size}) pour table {cur['table_index']}")
        cur["allocated_bytes"] = alloc_bytes
        cur["size"] = actual_size

    by_table = {item["table_index"]: item for item in valid_list}
    return valid_list, by_table, total_iso_sectors


def read_iso9660_root_entries(f_iso) -> List[Dict[str, Any]]:
    """Lit les fichiers visibles du répertoire racine ISO9660."""
    f_iso.seek(16 * SECTOR_SIZE)
    pvd = f_iso.read(SECTOR_SIZE)
    if len(pvd) != SECTOR_SIZE or pvd[1:6] != b"CD001":
        raise ValueError("Descripteur PVD ISO9660 invalide (signature CD001 absente)")

    root_rec = pvd[156 : 156 + 34]
    root_lba = struct.unpack_from("<I", root_rec, 2)[0]
    root_size = struct.unpack_from("<I", root_rec, 10)[0]

    f_iso.seek(root_lba * SECTOR_SIZE)
    dir_data = f_iso.read(root_size)
    pos = 0
    files: List[Dict[str, Any]] = []
    while pos < len(dir_data):
        rec_len = dir_data[pos]
        if rec_len == 0:
            # Saut à la frontière du secteur suivant (norme ISO9660)
            pos = ((pos // SECTOR_SIZE) + 1) * SECTOR_SIZE
            continue
        entry = dir_data[pos : pos + rec_len]
        is_dir = bool(entry[25] & 0x02)
        sec = struct.unpack_from("<I", entry, 2)[0]
        size = struct.unpack_from("<I", entry, 10)[0]
        name_len = entry[32]
        name = entry[33 : 33 + name_len].decode("latin1", errors="replace").split(";")[0].strip()
        if not is_dir and name and name not in (".", "..", "\x00", "\x01"):
            files.append({"name": name, "sector": sec, "size": size})
        pos += rec_len
    return files


def detect_movie_pairs(f_iso, valid_list: List[Dict[str, Any]]) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
    """Détecte les paires de cinématiques (compagnon + vidéo)."""
    pairs = []
    for i in range(len(valid_list) - 1):
        c_entry = valid_list[i]
        f_iso.seek(c_entry["start_sector"] * SECTOR_SIZE)
        sig = f_iso.read(8)
        if sig == COMPANION_MAGIC:
            pairs.append((c_entry, valid_list[i + 1]))
    return pairs


def detect_voice_tables(f_iso, by_table: Dict[int, Dict[str, Any]]) -> List[int]:
    """Identifie et valide les 41 banques de voix in-game FFX (fichiers VS)."""
    vs_indices = list(range(18, 39)) + list(range(82, 102))
    for t in vs_indices:
        if t not in by_table:
            raise ValueError(f"Table de voix {t} absente de l'ISO !")
        f_iso.seek(by_table[t]["start_sector"] * SECTOR_SIZE)
        head = f_iso.read(4)
        if head != b"VS\x00\x00":
            raise ValueError(f"Signature VS manquante dans table {t} (trouvé: {head.hex()})")
    return vs_indices


def build_rebuild_plan(f_fr, f_jp, enable_ev01_retiming: bool = True) -> Dict[str, Any]:
    """Construit et valide le plan complet d'assemblage LBA sans écrire sur le disque."""
    valid_fr, fr_by_table, _ = decode_lba_table(f_fr)
    valid_jp, jp_by_table, _ = decode_lba_table(f_jp)
    iso9660_files = read_iso9660_root_entries(f_fr)

    if len(valid_fr) != 7353:
        raise ValueError(f"ISO FR inattendue : {len(valid_fr)} fichiers (attendu: 7353)")

    movies_fr = detect_movie_pairs(f_fr, valid_fr)
    movies_jp = detect_movie_pairs(f_jp, valid_jp)
    if len(movies_fr) != 53 or len(movies_jp) != 53:
        raise ValueError(f"Nombre de cinématiques anormal : FR={len(movies_fr)}, JP={len(movies_jp)} (attendu: 53)")

    voice_tables_fr = detect_voice_tables(f_fr, fr_by_table)
    detect_voice_tables(f_jp, jp_by_table)

    # 1. Préparation de l'ELF patché (Table 0)
    elf_entry = fr_by_table[0]
    f_fr.seek(elf_entry["start_sector"] * SECTOR_SIZE)
    raw_elf = f_fr.read(elf_entry["size"])
    patched_elf = apply_mips_patches(bytearray(raw_elf))

    # 2. Préparation de la Table 17 reconstruite (Banques 0..41)
    t17_entry_fr = fr_by_table[17]
    t17_entry_jp = jp_by_table[17]
    f_fr.seek(t17_entry_fr["start_sector"] * SECTOR_SIZE)
    raw_t17_fr = f_fr.read(t17_entry_fr["size"])
    f_jp.seek(t17_entry_jp["start_sector"] * SECTOR_SIZE)
    raw_t17_jp = f_jp.read(t17_entry_jp["size"])
    patched_t17 = patch_table17(raw_t17_fr, raw_t17_jp)

    # 2b. Préparation des salles EV01 retimées (ATEL WAIT + lip-sync JP, v1.1)
    if enable_ev01_retiming:
        ev01_payloads, ev01_stats = build_ev01_patched_payloads(f_fr, f_jp, fr_by_table, jp_by_table)
    else:
        ev01_payloads, ev01_stats = {}, {"rooms_scanned": 0, "rooms_patched": 0, "total_patches": 0, "patch_counts": {}}

    # 3. Dictionnaire de substitution : fr_table_index -> jp_entry
    swap_map: Dict[int, Dict[str, Any]] = {}
    for p in range(53):
        swap_map[movies_fr[p][0]["table_index"]] = {
            "source": "jp",
            "entry": movies_jp[p][0],
            "category": "movie_companion",
        }
        v_entry = movies_jp[p][1]
        f_jp.seek(v_entry["start_sector"] * SECTOR_SIZE)
        if not is_valid_ffx_video_header(f_jp.read(16)):
            raise ValueError(f"En-tête conteneur vidéo JP invalide sur paire {p}")
        swap_map[movies_fr[p][1]["table_index"]] = {
            "source": "jp",
            "entry": v_entry,
            "category": "movie_video",
        }

    for t in voice_tables_fr:
        swap_map[t] = {
            "source": "jp",
            "entry": jp_by_table[t],
            "category": "in_game_voice",
        }

    # Vérification stricte des flags JP (tous les assets greffés doivent être à flag=0)
    for tbl_idx, s_info in swap_map.items():
        if s_info["entry"]["flag"] != 0:
            raise ValueError(f"Flag JP inattendu ({s_info['entry']['flag']}) pour la table {tbl_idx}")

    # 4. Calcul séquentiel des nouvelles adresses LBA (départ au secteur 345)
    current_sector = FIRST_FILE_SECTOR
    new_files_plan = []
    lba_table = [0] * TOTAL_TABLE_ENTRIES
    sorted_tables = sorted(fr_by_table.keys())

    for tbl_idx in sorted_tables:
        if tbl_idx == 0:
            file_size = len(patched_elf)
            flag = fr_by_table[0]["flag"]
            src_type = "mem_elf"
            src_entry = None
        elif tbl_idx == 17:
            file_size = len(patched_t17)
            flag = t17_entry_jp["flag"]
            src_type = "mem_t17"
            src_entry = None
        elif tbl_idx in ev01_payloads:
            file_size = len(ev01_payloads[tbl_idx])
            flag = fr_by_table[tbl_idx]["flag"]
            src_type = "mem_ev01"
            src_entry = None
        elif tbl_idx in swap_map:
            swap_info = swap_map[tbl_idx]
            file_size = swap_info["entry"]["size"]
            flag = swap_info["entry"]["flag"]
            src_type = "jp_iso"
            src_entry = swap_info["entry"]
        else:
            fr_entry = fr_by_table[tbl_idx]
            file_size = fr_entry["size"]
            flag = fr_entry["flag"]
            src_type = "fr_iso"
            src_entry = fr_entry

        if file_size <= 0 or file_size % 8 != 0:
            raise ValueError(f"Taille fichier invalide (non multiple de 8) pour table {tbl_idx}: {file_size}")

        sectors_needed = (file_size + SECTOR_SIZE - 1) // SECTOR_SIZE
        allocated_bytes = sectors_needed * SECTOR_SIZE
        padding_bytes = allocated_bytes - file_size
        padding_div8 = padding_bytes // 8

        if not (0 <= padding_div8 <= 255):
            raise ValueError(f"Padding_Div8 hors limites ({padding_div8}) pour table {tbl_idx}")
        if current_sector > MAX_LBA_SECTOR:
            raise ValueError(f"Secteur LBA dépasse la limite 22 bits ({current_sector} > {MAX_LBA_SECTOR})")

        start_sec = current_sector
        new_uint32 = (padding_div8 << 24) | (flag << 22) | start_sec
        lba_table[tbl_idx] = new_uint32

        new_files_plan.append({
            "table_index": tbl_idx,
            "src_type": src_type,
            "src_entry": src_entry,
            "file_size": file_size,
            "start_sector": start_sec,
            "sectors_needed": sectors_needed,
            "padding_bytes": padding_bytes,
            "flag": flag,
            "new_uint32": new_uint32,
        })

        current_sector += sectors_needed

    final_total_sectors = current_sector
    if final_total_sectors > MAX_LBA_SECTOR:
        raise ValueError(f"Taille totale ISO dépasse la limite LBA 22 bits : {final_total_sectors}")

    # Garde-fou ISO9660 : aucun fichier visible du système de fichiers ne doit changer de LBA ni de taille
    plan_by_sec = {item["start_sector"]: item for item in new_files_plan}
    for iso_f in iso9660_files:
        sec = iso_f["sector"]
        if sec not in plan_by_sec:
            raise ValueError(f"Fichier ISO9660 '{iso_f['name']}' introuvable au secteur {sec} dans le nouveau plan !")
        planned = plan_by_sec[sec]
        if planned["file_size"] < iso_f["size"] or planned["sectors_needed"] != (iso_f["size"] + SECTOR_SIZE - 1) // SECTOR_SIZE:
            raise ValueError(
                f"Désynchronisation ISO9660 pour '{iso_f['name']}' : taille ISO9660={iso_f['size']}, plan={planned['file_size']}"
            )

    # Remplissage des entrées vides (flag == 2)
    for i in range(TOTAL_TABLE_ENTRIES - 1, -1, -1):
        if i not in fr_by_table:
            next_sec = (lba_table[i + 1] & MAX_LBA_SECTOR) if (i + 1 < TOTAL_TABLE_ENTRIES) else final_total_sectors
            lba_table[i] = (2 << 22) | next_sec

    lba_table_bytes = struct.pack(f"<{TOTAL_TABLE_ENTRIES}I", *lba_table)

    return {
        "new_files_plan": new_files_plan,
        "lba_table_bytes": lba_table_bytes,
        "final_total_sectors": final_total_sectors,
        "patched_elf": patched_elf,
        "patched_t17": patched_t17,
        "ev01_payloads": ev01_payloads,
        "ev01_stats": ev01_stats,
        "swapped_count": len(swap_map) + 1,  # 106 FMV + 41 voix + Table 17 = 148
    }


def stream_rebuild_iso(
    iso_fr_path: str,
    iso_jp_path: str,
    output_iso_path: str,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
    enable_ev01_retiming: bool = True,
) -> Dict[str, Any]:
    """Exécute la reconstruction complète en streaming direct ISO-à-ISO."""
    start_time = time.time()

    with open(iso_fr_path, "rb") as f_fr, open(iso_jp_path, "rb") as f_jp:
        if progress_callback:
            progress_callback(5, 100, "Calcul du plan LBA et retiming EV01...")

        plan = build_rebuild_plan(f_fr, f_jp, enable_ev01_retiming=enable_ev01_retiming)
        files_plan = plan["new_files_plan"]
        final_sectors = plan["final_total_sectors"]
        lba_table_bytes = plan["lba_table_bytes"]
        patched_elf = plan["patched_elf"]
        patched_t17 = plan["patched_t17"]
        ev01_payloads = plan["ev01_payloads"]
        ev01_stats = plan["ev01_stats"]

        os.makedirs(os.path.dirname(os.path.abspath(output_iso_path)), exist_ok=True)

        if progress_callback:
            progress_callback(10, 100, "Écriture des structures système et table LBA...")

        CHUNK_SIZE = 1024 * 1024

        with open(output_iso_path, "wb", buffering=CHUNK_SIZE) as f_out:
            f_fr.seek(0)
            sys_sectors = bytearray(f_fr.read(LBA_TABLE_START_SECTOR * SECTOR_SIZE))
            pvd_offset = 16 * SECTOR_SIZE
            struct.pack_into("<I", sys_sectors, pvd_offset + 80, final_sectors)
            struct.pack_into(">I", sys_sectors, pvd_offset + 84, final_sectors)
            f_out.write(sys_sectors)

            f_out.write(lba_table_bytes)

            f_fr.seek((LBA_TABLE_START_SECTOR + LBA_TABLE_NUM_SECTORS) * SECTOR_SIZE)
            gap_sectors = f_fr.read((FIRST_FILE_SECTOR - (LBA_TABLE_START_SECTOR + LBA_TABLE_NUM_SECTORS)) * SECTOR_SIZE)
            f_out.write(gap_sectors)

            total_files = len(files_plan)
            last_pct = 10

            for idx, item in enumerate(files_plan):
                src_type = item["src_type"]
                f_size = item["file_size"]
                pad = item["padding_bytes"]

                if src_type == "mem_elf":
                    f_out.write(patched_elf)
                elif src_type == "mem_t17":
                    f_out.write(patched_t17)
                elif src_type == "mem_ev01":
                    f_out.write(ev01_payloads[item["table_index"]])
                elif src_type in ("jp_iso", "fr_iso"):
                    src_f = f_jp if src_type == "jp_iso" else f_fr
                    entry = item["src_entry"]
                    src_f.seek(entry["start_sector"] * SECTOR_SIZE)
                    remaining = f_size
                    while remaining > 0:
                        chunk = src_f.read(min(remaining, CHUNK_SIZE))
                        if not chunk:
                            raise EOFError(f"Lecture tronquée pour table {item['table_index']}")
                        f_out.write(chunk)
                        remaining -= len(chunk)

                if pad > 0:
                    f_out.write(b"\x00" * pad)

                if progress_callback and (idx % 200 == 0 or idx == total_files - 1):
                    pct = 10 + int((idx / total_files) * 88)
                    if pct != last_pct:
                        last_pct = pct
                        mb = f_out.tell() / (1024 * 1024)
                        progress_callback(pct, 100, f"Écriture : {idx+1}/{total_files} fichiers ({mb:.0f} Mo)...")

            total_bytes = f_out.tell()

    if total_bytes != final_sectors * SECTOR_SIZE:
        raise RuntimeError(f"Taille finale ISO incohérente : {total_bytes} != {final_sectors * SECTOR_SIZE}")

    if progress_callback:
        progress_callback(100, 100, "Reconstruction terminée avec succès !")

    return {
        "output_path": output_iso_path,
        "total_bytes": total_bytes,
        "total_sectors": total_bytes // SECTOR_SIZE,
        "duration_seconds": round(time.time() - start_time, 2),
        "total_files": len(files_plan),
        "final_sectors_match": (total_bytes // SECTOR_SIZE == final_sectors),
        "ev01_stats": ev01_stats,
    }


def _verify_iso_container_structure(f) -> Tuple[int, List[Dict[str, Any]], Dict[int, Dict[str, Any]]]:
    """Vérifie le PVD CD001, la table LBA (7 353 entrées), les slots flag=2 et le bourrage 0x00."""
    f.seek(0, os.SEEK_END)
    iso_bytes = f.tell()
    if iso_bytes % SECTOR_SIZE != 0:
        raise ValueError(f"Taille ISO non multiple de {SECTOR_SIZE}: {iso_bytes}")
    total_sectors = iso_bytes // SECTOR_SIZE

    f.seek(16 * SECTOR_SIZE)
    pvd = f.read(SECTOR_SIZE)
    if pvd[1:6] != b"CD001":
        raise ValueError("PVD CD001 invalide")
    pvd_le = struct.unpack_from("<I", pvd, 80)[0]
    pvd_be = struct.unpack_from(">I", pvd, 84)[0]
    if pvd_le != total_sectors or pvd_be != total_sectors:
        raise ValueError(f"PVD Volume Space Size discordant : LE={pvd_le}, BE={pvd_be}, réel={total_sectors}")

    valid_list, by_table, _ = decode_lba_table(f)
    if len(valid_list) != 7353:
        raise ValueError(f"Nombre de fichiers LBA invalide : {len(valid_list)} (attendu 7353)")
    if valid_list[0]["start_sector"] != FIRST_FILE_SECTOR:
        raise ValueError(f"Le fichier 0 ne démarre pas au secteur {FIRST_FILE_SECTOR}")
    last = valid_list[-1]
    if last["start_sector"] + (last["allocated_bytes"] // SECTOR_SIZE) != total_sectors:
        raise ValueError("Le dernier fichier ne coïncide pas avec la fin de l'ISO")

    f.seek(LBA_TABLE_START_SECTOR * SECTOR_SIZE)
    entries = struct.unpack(f"<{TOTAL_TABLE_ENTRIES}I", f.read(LBA_TABLE_NUM_SECTORS * SECTOR_SIZE))
    for i in range(TOTAL_TABLE_ENTRIES):
        val = entries[i]
        flag = (val >> 22) & 0x3
        sec = val & MAX_LBA_SECTOR
        if flag == 2:
            if i + 1 < TOTAL_TABLE_ENTRIES and entries[i + 1] != 0:
                exp_next = entries[i + 1] & MAX_LBA_SECTOR
                if sec != exp_next:
                    raise ValueError(f"Slot vide LBA {i} (flag=2) pointe vers {sec} au lieu de {exp_next}")
            elif sec == 0 or sec > total_sectors:
                raise ValueError(f"Slot vide LBA {i} (flag=2) hors bornes : {sec} (max {total_sectors})")

    for item in valid_list:
        pad = item["pad_bytes"]
        if pad > 0:
            f.seek(item["start_offset"] + item["size"])
            if f.read(pad) != b"\x00" * pad:
                raise ValueError(f"Bourrage non nul détecté dans table {item['table_index']}")

    return total_sectors, valid_list, by_table


def verify_built_iso(iso_path: str) -> Dict[str, Any]:
    """Vérification stricte post-build de l'ISO générée (PVD, LBA, bourrage intégral, ELF, Table 17, assets)."""
    with open(iso_path, "rb") as f:
        total_sectors, valid_list, by_table = _verify_iso_container_structure(f)

        # 4. ELF patché (SHA-256 + 18 patchs MIPS)
        elf_meta = by_table[0]
        f.seek(elf_meta["start_offset"])
        elf_bytes = f.read(elf_meta["size"])
        elf_sha = hashlib.sha256(elf_bytes).hexdigest()
        if elf_sha != EXPECTED_PATCHED_ELF_SHA256:
            raise ValueError(f"SHA-256 ELF discordant : {elf_sha} != {EXPECTED_PATCHED_ELF_SHA256}")
        for p in MIPS_PATCHES:
            off = p["offset"]
            if elf_bytes[off : off + len(p["patched"])] != p["patched"]:
                raise ValueError(f"Patch MIPS {p['id']} absent à {hex(off)}")

        # 5. Table 17
        t17_meta = by_table[17]
        f.seek(t17_meta["start_offset"])
        t17_sha = hashlib.sha256(f.read(t17_meta["size"])).hexdigest()
        if t17_sha != EXPECTED_PATCHED_T17_SHA256:
            raise ValueError(f"SHA-256 Table 17 discordant : {t17_sha} != {EXPECTED_PATCHED_T17_SHA256}")

        # 6. Banques de voix VS (41) et cinématiques JP (53 paires)
        detect_voice_tables(f, by_table)
        movies = detect_movie_pairs(f, valid_list)
        if len(movies) != 53:
            raise ValueError(f"Nombre de paires FMV invalide dans l'ISO finale : {len(movies)}")
        for idx, (_c_entry, v_entry) in enumerate(movies):
            f.seek(v_entry["start_offset"])
            if not is_valid_ffx_video_header(f.read(16)):
                raise ValueError(f"En-tête vidéo JP invalide sur paire {idx} dans l'ISO finale")

    return {
        "verdict": "PASSED",
        "total_sectors": total_sectors,
        "total_files": len(valid_list),
        "elf_sha256": elf_sha,
        "table17_sha256": t17_sha,
        "mips_patches_verified": [p["id"] for p in MIPS_PATCHES],
    }


def stream_build_fr60hz_iso(
    iso_fr_path: str,
    output_iso_path: str,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
) -> Dict[str, Any]:
    """
    Construit une ISO PAL FR 60 Hz autonome (voix anglaises et FMV PAL FR d'origine)
    en ne patchant que les 8 instructions MIPS 60 Hz pures dans SCES_504.91.
    """
    start_time = time.time()
    CHUNK_SIZE = 1024 * 1024

    with open(iso_fr_path, "rb") as f_fr:
        if progress_callback:
            progress_callback(5, 100, "Validation de l'ISO PAL FR source...")

        valid_fr, fr_by_table, total_sectors = decode_lba_table(f_fr)
        if len(valid_fr) != 7353:
            raise ValueError(f"ISO FR inattendue : {len(valid_fr)} fichiers (attendu: 7353)")
        read_iso9660_root_entries(f_fr)
        movies_fr = detect_movie_pairs(f_fr, valid_fr)
        if len(movies_fr) != 53:
            raise ValueError(f"Nombre de cinématiques FR anormal : {len(movies_fr)} (attendu: 53)")
        detect_voice_tables(f_fr, fr_by_table)

        elf_entry = fr_by_table[0]
        if elf_entry["start_sector"] != FIRST_FILE_SECTOR:
            raise ValueError(f"Table 0 attendue au secteur {FIRST_FILE_SECTOR}, trouvé {elf_entry['start_sector']}")

        elf_offset = elf_entry["start_offset"]
        elf_size = elf_entry["size"]
        f_fr.seek(elf_offset)
        raw_elf = f_fr.read(elf_size)
        elf_crc = compute_pcsx2_elf_crc(raw_elf)
        patched_elf = apply_mips_patches(bytearray(raw_elf), verify_hash=True, mode="fr60hz")
        if len(patched_elf) != elf_size:
            raise RuntimeError(f"Taille ELF modifiée de manière inattendue : {len(patched_elf)} != {elf_size}")

        os.makedirs(os.path.dirname(os.path.abspath(output_iso_path)), exist_ok=True)
        total_iso_bytes = total_sectors * SECTOR_SIZE

        if progress_callback:
            progress_callback(10, 100, "Copie en streaming avec injection SCES_504.91 (60 Hz)...")

        with open(output_iso_path, "wb", buffering=CHUNK_SIZE) as f_out:
            # 1. Copie des secteurs avant SCES_504.91
            f_fr.seek(0)
            remaining = elf_offset
            while remaining > 0:
                chunk = f_fr.read(min(remaining, CHUNK_SIZE))
                if not chunk:
                    raise EOFError("Lecture tronquée avant SCES_504.91")
                f_out.write(chunk)
                remaining -= len(chunk)

            # 2. Écriture de SCES_504.91 patché (8 patchs 60 Hz)
            f_out.write(patched_elf)

            # 3. Copie du reste de l'ISO FR (bourrage ELF, Table 17, voix EN, 53 FMV PAL)
            f_fr.seek(elf_offset + elf_size)
            copied = elf_offset + elf_size
            last_pct = 10
            while copied < total_iso_bytes:
                chunk = f_fr.read(min(total_iso_bytes - copied, CHUNK_SIZE))
                if not chunk:
                    raise EOFError("Lecture tronquée après SCES_504.91")
                f_out.write(chunk)
                copied += len(chunk)
                if progress_callback:
                    pct = 10 + int((copied / total_iso_bytes) * 88)
                    if pct != last_pct:
                        last_pct = pct
                        mb = copied / (1024 * 1024)
                        progress_callback(pct, 100, f"Écriture FR 60Hz : {mb:.0f} Mo...")

            out_size = f_out.tell()

    if out_size != total_iso_bytes:
        raise RuntimeError(f"Taille finale ISO incohérente : {out_size} != {total_iso_bytes}")

    if progress_callback:
        progress_callback(100, 100, "Reconstruction FR 60 Hz terminée avec succès !")

    return {
        "output_path": output_iso_path,
        "total_bytes": out_size,
        "total_sectors": total_sectors,
        "duration_seconds": round(time.time() - start_time, 2),
        "total_files": len(valid_fr),
        "elf_crc": elf_crc,
        "final_sectors_match": (out_size // SECTOR_SIZE == total_sectors),
    }


def verify_built_fr60hz_iso(iso_path: str) -> Dict[str, Any]:
    """Vérification stricte post-build de l'ISO FR 60 Hz (voix EN + FMV PAL préservées)."""
    with open(iso_path, "rb") as f:
        total_sectors, valid_list, by_table = _verify_iso_container_structure(f)

        elf_meta = by_table[0]
        f.seek(elf_meta["start_offset"])
        elf_bytes = f.read(elf_meta["size"])
        elf_sha = hashlib.sha256(elf_bytes).hexdigest()
        if elf_sha != EXPECTED_PATCHED_ELF_60HZ_ONLY_SHA256:
            raise ValueError(
                f"SHA-256 ELF FR 60Hz discordant : {elf_sha} != {EXPECTED_PATCHED_ELF_60HZ_ONLY_SHA256}"
            )

        for p in MIPS_PATCHES_60HZ_ONLY:
            off = p["offset"]
            if elf_bytes[off : off + len(p["patched"])] != p["patched"]:
                raise ValueError(f"Patch MIPS 60Hz {p['id']} absent à {hex(off)}")

        for p in MIPS_PATCHES_FMV_NTSC_JP:
            off = p["offset"]
            if elf_bytes[off : off + len(p["original"])] != p["original"]:
                raise ValueError(f"Patch FMV NTSC-J {p['id']} appliqué par erreur à {hex(off)}")

        detect_voice_tables(f, by_table)
        movies = detect_movie_pairs(f, valid_list)
        if len(movies) != 53:
            raise ValueError(f"Nombre de paires FMV invalide : {len(movies)}")
        for idx, (_c_entry, v_entry) in enumerate(movies):
            f.seek(v_entry["start_offset"])
            hdr = f.read(16)
            if len(hdr) < 16 or hdr[8] != 0 or hdr[9] != 3 or hdr[12:15] != b"\x1a\x00\x00":
                raise ValueError(f"En-tête vidéo PAL FR (3 flux) invalide sur paire {idx} ({hdr.hex()})")

    return {
        "verdict": "PASSED",
        "total_sectors": total_sectors,
        "total_files": len(valid_list),
        "elf_sha256": elf_sha,
        "mips_patches_verified": [p["id"] for p in MIPS_PATCHES_60HZ_ONLY],
    }
