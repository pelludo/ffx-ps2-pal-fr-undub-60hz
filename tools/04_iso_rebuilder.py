#!/usr/bin/env python3
"""
tools/04_iso_rebuilder.py
Étape 4 du projet FFX Undub PAL FR 60Hz (v1.0, outil d'audit historique).

Fonctionnalités :
1. Lecture de la cartographie FR (7 353 fichiers) et du manifeste des 148 assets JP
   (106 FMV JP, Table 17 reconstruite, 41 banques VS JP ; Tables 15/16 FR préservées, Table 81 vide).
2. Recalcul séquentiel de la table LBA (secteur 280, 16 384 entrées uint32) avec contrôles :
   - Borne LBA 22 bits (<= 0x3FFFFF)
   - Validation des flags JP (flag == 0)
   - Immuabilité stricte des LBA/tailles des fichiers visibles ISO9660 (Tables 0..12)
3. Reconstruction de build/ffx_fr_undub_60hz.iso avec mise à jour du PVD (secteur 16).
"""

import os
import sys
import json
import time
import struct

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATCH_DIR = os.path.join(ROOT_DIR, "patch")
if PATCH_DIR not in sys.path:
    sys.path.insert(0, PATCH_DIR)

from tools.lba_streamer import (  # noqa: E402
    SECTOR_SIZE,
    LBA_TABLE_START_SECTOR,
    LBA_TABLE_NUM_SECTORS,
    TOTAL_TABLE_ENTRIES,
    MAX_LBA_SECTOR,
    FIRST_FILE_SECTOR,
    read_iso9660_root_entries,
)

PATH_ISO_FR = "inputs/fx_pal_fr.iso"
PATH_MAP_FR = "work/reports/lba_map_fr.json"
PATH_MAP_JP = "work/reports/lba_map_jp.json"
PATH_SWAPPED = "work/reports/swapped_assets.json"
PATH_ELF_PATCHED = "work/elf/SCES_504.91.patched"
DIR_EXTRACTED_FR = "work/extracted_fr"
DIR_EXTRACTED_JP = "work/extracted_jp"
PATH_ISO_OUT = "build/ffx_fr_undub_60hz.iso"
PATH_REPORT = "work/reports/rebuild_manifest.json"


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def main():
    start_time = time.time()
    print("=== DÉMARRAGE DE L'ÉTAPE 4 : RECALCUL LBA ET RECONSTRUCTION DE L'ISO ===")

    for p in [PATH_ISO_FR, PATH_MAP_FR, PATH_MAP_JP, PATH_SWAPPED, PATH_ELF_PATCHED]:
        if not os.path.exists(p):
            raise FileNotFoundError(f"Fichier requis introuvable : {p}")

    map_fr = load_json(PATH_MAP_FR)
    map_jp = load_json(PATH_MAP_JP)
    swapped_list = load_json(PATH_SWAPPED)["swapped_assets"]

    fr_by_table = {item["table_index"]: item for item in map_fr["files"]}
    jp_by_table = {item["table_index"]: item for item in map_jp["files"]}

    if len(fr_by_table) != 7353:
        raise ValueError(f"Attendu 7353 tables FR, obtenu {len(fr_by_table)}")

    swap_by_table = {}
    for item in swapped_list:
        tbl_idx = item["fr_table_index"]
        jp_tbl = item["jp_table_index"]
        jp_flag = jp_by_table[jp_tbl]["flag"]
        if jp_flag != 0:
            raise ValueError(f"Flag JP inattendu ({jp_flag}) pour la table {jp_tbl}")
        src_path = item.get("source_path") or os.path.join(DIR_EXTRACTED_JP, f"FILE_{item['jp_extracted_index']:05d}.bin")
        if not os.path.exists(src_path):
            raise FileNotFoundError(f"Fichier source introuvable : {src_path}")
        swap_by_table[tbl_idx] = {
            "source_path": src_path,
            "category": item["category"],
            "flag": jp_flag,
        }

    new_files_plan = []
    current_sector = FIRST_FILE_SECTOR

    for plan_idx, tbl_idx in enumerate(sorted(fr_by_table.keys())):
        if tbl_idx == 0:
            source_path = PATH_ELF_PATCHED
            is_swapped = False
            is_patched_elf = True
            flag = fr_by_table[0]["flag"]
            category = "elf_executable"
        elif tbl_idx in swap_by_table:
            swap_info = swap_by_table[tbl_idx]
            source_path = swap_info["source_path"]
            is_swapped = True
            is_patched_elf = False
            flag = swap_info["flag"]
            category = swap_info["category"]
        else:
            fr_info = fr_by_table[tbl_idx]
            source_path = os.path.join(DIR_EXTRACTED_FR, f"FILE_{fr_info['extracted_index']:05d}.bin")
            is_swapped = False
            is_patched_elf = False
            flag = fr_info["flag"]
            category = "preserved_french"

        file_size = os.path.getsize(source_path)
        if file_size <= 0 or file_size % 8 != 0:
            raise ValueError(f"Taille du fichier {source_path} invalide (non multiple de 8 : {file_size})")

        sectors_needed = (file_size + SECTOR_SIZE - 1) // SECTOR_SIZE
        allocated_bytes = sectors_needed * SECTOR_SIZE
        padding_bytes = allocated_bytes - file_size
        padding_div8 = padding_bytes // 8

        if not (0 <= padding_div8 <= 255):
            raise ValueError(f"Padding_Div8 hors limites ({padding_div8})")
        if current_sector > MAX_LBA_SECTOR:
            raise ValueError(f"Secteur LBA dépasse la limite 22 bits ({current_sector})")

        start_sector = current_sector
        new_entry_uint32 = (padding_div8 << 24) | (flag << 22) | start_sector

        new_files_plan.append({
            "plan_index": plan_idx,
            "table_index": tbl_idx,
            "source_path": source_path,
            "category": category,
            "is_swapped": is_swapped,
            "is_patched_elf": is_patched_elf,
            "start_sector": start_sector,
            "sectors_needed": sectors_needed,
            "file_size": file_size,
            "allocated_bytes": allocated_bytes,
            "padding_bytes": padding_bytes,
            "padding_div8": padding_div8,
            "flag": flag,
            "new_uint32": new_entry_uint32,
        })
        current_sector += sectors_needed

    final_total_sectors = current_sector
    if final_total_sectors > MAX_LBA_SECTOR:
        raise ValueError(f"Total secteurs dépasse la limite 22 bits : {final_total_sectors}")

    # Garde-fou ISO9660
    with open(PATH_ISO_FR, "rb") as f_in_check:
        iso9660_files = read_iso9660_root_entries(f_in_check)
    plan_by_sec = {item["start_sector"]: item for item in new_files_plan}
    for iso_f in iso9660_files:
        sec = iso_f["sector"]
        if sec not in plan_by_sec:
            raise ValueError(f"Fichier ISO9660 '{iso_f['name']}' absent du plan au secteur {sec}")
        planned = plan_by_sec[sec]
        if planned["file_size"] < iso_f["size"] or planned["sectors_needed"] != (iso_f["size"] + SECTOR_SIZE - 1) // SECTOR_SIZE:
            raise ValueError(f"Désynchronisation ISO9660 pour '{iso_f['name']}'")

    lba_table = [0] * TOTAL_TABLE_ENTRIES
    valid_table_indices = set()
    for item in new_files_plan:
        t_idx = item["table_index"]
        lba_table[t_idx] = item["new_uint32"]
        valid_table_indices.add(t_idx)

    for i in range(TOTAL_TABLE_ENTRIES - 1, -1, -1):
        if i not in valid_table_indices:
            next_sec = (lba_table[i + 1] & MAX_LBA_SECTOR) if (i + 1 < TOTAL_TABLE_ENTRIES) else final_total_sectors
            lba_table[i] = (2 << 22) | next_sec

    lba_table_bytes = struct.pack(f"<{TOTAL_TABLE_ENTRIES}I", *lba_table)

    os.makedirs(os.path.dirname(PATH_ISO_OUT), exist_ok=True)
    with open(PATH_ISO_FR, "rb") as f_in, open(PATH_ISO_OUT, "wb", buffering=1024 * 1024) as f_out:
        f_in.seek(0)
        sys_sectors = bytearray(f_in.read(LBA_TABLE_START_SECTOR * SECTOR_SIZE))
        pvd_offset = 16 * SECTOR_SIZE
        struct.pack_into("<I", sys_sectors, pvd_offset + 80, final_total_sectors)
        struct.pack_into(">I", sys_sectors, pvd_offset + 84, final_total_sectors)
        f_out.write(sys_sectors)
        f_out.write(lba_table_bytes)

        f_in.seek((LBA_TABLE_START_SECTOR + LBA_TABLE_NUM_SECTORS) * SECTOR_SIZE)
        f_out.write(f_in.read((FIRST_FILE_SECTOR - (LBA_TABLE_START_SECTOR + LBA_TABLE_NUM_SECTORS)) * SECTOR_SIZE))

        chunk_size = 1024 * 1024
        for idx, item in enumerate(new_files_plan):
            if f_out.tell() != item["start_sector"] * SECTOR_SIZE:
                raise RuntimeError(f"Désalignement au fichier {idx}")
            with open(item["source_path"], "rb") as f_src:
                while True:
                    chunk = f_src.read(chunk_size)
                    if not chunk:
                        break
                    f_out.write(chunk)
            if item["padding_bytes"] > 0:
                f_out.write(b"\x00" * item["padding_bytes"])
            if (idx + 1) % 1000 == 0 or idx == len(new_files_plan) - 1:
                print(f"    Progression : {idx + 1:5d} / {len(new_files_plan)} fichiers écrits")

        if f_out.tell() != final_total_sectors * SECTOR_SIZE:
            raise RuntimeError("Erreur sur la taille finale de l'ISO")

    iso_size = os.path.getsize(PATH_ISO_OUT)
    plan_by_table = {item["table_index"]: item for item in new_files_plan}
    report = {
        "output_iso": PATH_ISO_OUT,
        "total_sectors": final_total_sectors,
        "total_bytes": iso_size,
        "total_files": len(new_files_plan),
        "swapped_files_count": len(swapped_list),
        "preserved_french_files_count": len(new_files_plan) - len(swapped_list) - 1,
        "patched_elf_file": PATH_ELF_PATCHED,
        "build_duration_seconds": round(time.time() - start_time, 2),
        "lba_table_sector": LBA_TABLE_START_SECTOR,
        "lba_table_sectors_count": LBA_TABLE_NUM_SECTORS,
        "first_file_sector": FIRST_FILE_SECTOR,
        "first_file_table_index": 0,
        "first_file_name": "SCES_504.91",
        "opening_movie_companion": {
            "fr_table_index": 16114,
            "rebuilt_start_sector": plan_by_table[16114]["start_sector"],
            "rebuilt_size": plan_by_table[16114]["file_size"],
        },
        "opening_movie_video": {
            "fr_table_index": 16115,
            "rebuilt_start_sector": plan_by_table[16115]["start_sector"],
            "rebuilt_size": plan_by_table[16115]["file_size"],
        },
    }

    os.makedirs(os.path.dirname(PATH_REPORT), exist_ok=True)
    with open(PATH_REPORT, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    print(f"\n=== ÉTAPE 4 TERMINÉE AVEC SUCCÈS ({time.time() - start_time:.2f}s) ===")


if __name__ == "__main__":
    main()
