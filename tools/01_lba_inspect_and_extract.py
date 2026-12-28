#!/usr/bin/env python3
"""
tools/01_lba_inspect_and_extract.py
Étape 1 du projet FFX Undub PAL FR 60Hz (extraction optionnelle pour inspection).

Fonctionnalités :
1. Extraction des fichiers du système ISO9660 visible (dont SCES_504.91 et SLPS_250.50) vers work/elf/
2. Décodage de la table LBA du secteur 280 (formule 22 bits validée)
3. Recherche d'éventuelle table miroir dans les exécutables ELF
4. Génération des rapports d'audit work/reports/lba_map_fr.json et work/reports/lba_map_jp.json
5. Extraction de l'ensemble des fichiers bruts vers work/extracted_fr/ et work/extracted_jp/
"""

import os
import sys
import struct
import json
import time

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
    COMPANION_MAGIC,
    is_valid_ffx_video_header,
)

PATH_PAL_FR = "inputs/fx_pal_fr.iso"
PATH_NTSC_JP = "inputs/fx_ntsc_jp.iso"

DIR_ELF = "work/elf"
DIR_EXTRACTED_FR = "work/extracted_fr"
DIR_EXTRACTED_JP = "work/extracted_jp"
DIR_REPORTS = "work/reports"


def ensure_dirs():
    for d in [DIR_ELF, DIR_EXTRACTED_FR, DIR_EXTRACTED_JP, DIR_REPORTS, "build"]:
        os.makedirs(d, exist_ok=True)


def extract_iso9660_files(iso_path, prefix=""):
    """Extrait les fichiers visibles du système de fichiers ISO9660 racine vers work/elf/."""
    extracted_records = []
    with open(iso_path, "rb") as f:
        f.seek(16 * SECTOR_SIZE)
        pvd = f.read(SECTOR_SIZE)
        if pvd[1:6] != b"CD001":
            raise ValueError(f"Descripteur de volume ISO9660 invalide dans {iso_path}")

        root_record = pvd[156 : 156 + 34]
        root_lba = struct.unpack("<I", root_record[2:6])[0]
        root_size = struct.unpack("<I", root_record[10:14])[0]

        f.seek(root_lba * SECTOR_SIZE)
        dir_data = f.read(root_size)

        pos = 0
        while pos < len(dir_data):
            rec_len = dir_data[pos]
            if rec_len == 0:
                pos = ((pos // SECTOR_SIZE) + 1) * SECTOR_SIZE
                continue
            entry = dir_data[pos : pos + rec_len]
            is_dir = bool(entry[25] & 0x02)
            sec = struct.unpack("<I", entry[2:6])[0]
            size = struct.unpack("<I", entry[10:14])[0]
            name_len = entry[32]
            name = entry[33 : 33 + name_len].decode("latin1", errors="replace")

            clean_name = name.split(";")[0].strip()
            if not is_dir and clean_name and clean_name not in [".", "..", "\x00", "\x01"]:
                out_name = f"{prefix}_{clean_name}" if prefix else clean_name
                out_path = os.path.join(DIR_ELF, out_name)

                f.seek(sec * SECTOR_SIZE)
                data = f.read(size)
                with open(out_path, "wb") as out_f:
                    out_f.write(data)

                extracted_records.append({
                    "name": clean_name,
                    "target_path": out_path,
                    "sector": sec,
                    "size": size,
                })
            pos += rec_len

    return extracted_records


def decode_lba_table(iso_path):
    """Lit et décode la table LBA du secteur 280."""
    total_iso_bytes = os.path.getsize(iso_path)
    if total_iso_bytes % SECTOR_SIZE != 0:
        raise ValueError(f"Taille ISO non multiple de {SECTOR_SIZE}: {total_iso_bytes}")
    total_iso_sectors = total_iso_bytes // SECTOR_SIZE

    with open(iso_path, "rb") as f:
        f.seek(LBA_TABLE_START_SECTOR * SECTOR_SIZE)
        raw_table = f.read(LBA_TABLE_NUM_SECTORS * SECTOR_SIZE)

    entries = struct.unpack(f"<{TOTAL_TABLE_ENTRIES}I", raw_table)
    valid_entries = []
    for table_idx, val in enumerate(entries):
        start_sec = val & MAX_LBA_SECTOR
        flag = (val >> 22) & 0x3
        pad_div8 = (val >> 24) & 0xFF
        pad_bytes = pad_div8 * 8

        if start_sec != 0 and flag != 2:
            valid_entries.append({
                "table_index": table_idx,
                "raw_uint32": f"0x{val:08x}",
                "start_sector": start_sec,
                "start_offset": start_sec * SECTOR_SIZE,
                "flag": flag,
                "padding_bytes": pad_bytes,
            })

    for i in range(len(valid_entries)):
        cur = valid_entries[i]
        next_sec = valid_entries[i + 1]["start_sector"] if i + 1 < len(valid_entries) else total_iso_sectors
        if next_sec <= cur["start_sector"]:
            raise ValueError(f"Secteurs non strictement croissants à l'entrée {i}")
        alloc_bytes = (next_sec - cur["start_sector"]) * SECTOR_SIZE
        actual_size = alloc_bytes - cur["padding_bytes"]
        if actual_size <= 0:
            raise ValueError(f"Taille réelle invalide ({actual_size}) pour l'entrée {i}")
        cur["allocated_bytes"] = alloc_bytes
        cur["actual_size"] = actual_size
        cur["extracted_index"] = i

    return valid_entries, total_iso_sectors, total_iso_bytes


def find_movie_pairs(iso_path, valid_entries):
    """Détecte les paires de cinématiques (compagnon + vidéo) dans une ISO."""
    movies = []
    with open(iso_path, "rb") as f:
        for i in range(len(valid_entries) - 1):
            f.seek(valid_entries[i]["start_offset"])
            if f.read(8) == COMPANION_MAGIC:
                f.seek(valid_entries[i + 1]["start_offset"])
                h2 = f.read(16)
                movies.append({
                    "pair_id": len(movies),
                    "companion_extracted_index": i,
                    "video_extracted_index": i + 1,
                    "companion_table_index": valid_entries[i]["table_index"],
                    "video_table_index": valid_entries[i + 1]["table_index"],
                    "video_header_hex": h2.hex(),
                })
    return movies


def check_elf_mirror(iso_path, elf_path):
    """Vérifie si la séquence d'entrée LBA est présente de façon statique dans l'ELF."""
    with open(iso_path, "rb") as f:
        f.seek(LBA_TABLE_START_SECTOR * SECTOR_SIZE)
        sample16 = f.read(16)
        sample32 = sample16 + f.read(16)

    with open(elf_path, "rb") as f:
        elf_data = f.read()

    pos16 = elf_data.find(sample16)
    pos32 = elf_data.find(sample32)
    mips_sector280_call = elf_data.find(b"\x18\x01\x04\x24")

    return {
        "lba_table_16b_mirror_offset": pos16 if pos16 != -1 else None,
        "lba_table_32b_mirror_offset": pos32 if pos32 != -1 else None,
        "dynamic_read_sector280_offset": mips_sector280_call if mips_sector280_call != -1 else None,
        "mirror_exists": (pos16 != -1),
    }


def extract_files(iso_path, valid_entries, out_dir):
    """Extrait l'ensemble des fichiers valides indexés dans la table LBA."""
    print(f"Extraction de {len(valid_entries)} fichiers vers {out_dir}...")
    start_time = time.time()
    BUFFER_SIZE = 4 * 1024 * 1024

    with open(iso_path, "rb") as src:
        for item in valid_entries:
            ext_idx = item["extracted_index"]
            size = item["actual_size"]
            offset = item["start_offset"]

            out_filename = f"FILE_{ext_idx:05d}.bin"
            out_filepath = os.path.join(out_dir, out_filename)

            src.seek(offset)
            remaining = size
            with open(out_filepath, "wb") as dst:
                while remaining > 0:
                    buf = src.read(min(remaining, BUFFER_SIZE))
                    if not buf:
                        raise IOError(f"Fin de fichier inattendue lors de l'extraction de {out_filename}")
                    dst.write(buf)
                    remaining -= len(buf)

            if ext_idx % 1000 == 0 or ext_idx == len(valid_entries) - 1:
                print(f"  [{ext_idx:5d}/{len(valid_entries)}] extraits ({time.time() - start_time:.1f}s)")


def main():
    print("=== DÉMARRAGE DE L'ÉTAPE 1 : INSPECTION LBA & EXTRACTION ===")
    ensure_dirs()

    fr_iso9660 = extract_iso9660_files(PATH_PAL_FR, prefix="FR")
    jp_iso9660 = extract_iso9660_files(PATH_NTSC_JP, prefix="JP")
    print(f"  ISO FR : {len(fr_iso9660)} fichiers extraits dans {DIR_ELF}/")
    print(f"  ISO JP : {len(jp_iso9660)} fichiers extraits dans {DIR_ELF}/")

    elf_fr_path = os.path.join(DIR_ELF, "FR_SCES_504.91")
    elf_jp_path = os.path.join(DIR_ELF, "JP_SLPS_250.50")
    if not os.path.exists(elf_fr_path) or not os.path.exists(elf_jp_path):
        raise FileNotFoundError("Exécutable principal FR ou JP manquant après extraction ISO9660")

    valid_fr, sectors_fr, bytes_fr = decode_lba_table(PATH_PAL_FR)
    valid_jp, sectors_jp, bytes_jp = decode_lba_table(PATH_NTSC_JP)
    print(f"  ISO FR : {len(valid_fr)} fichiers valides ({sectors_fr} secteurs)")
    print(f"  ISO JP : {len(valid_jp)} fichiers valides ({sectors_jp} secteurs)")

    mirror_fr = check_elf_mirror(PATH_PAL_FR, elf_fr_path)
    mirror_jp = check_elf_mirror(PATH_NTSC_JP, elf_jp_path)

    movies_fr = find_movie_pairs(PATH_PAL_FR, valid_fr)
    movies_jp = find_movie_pairs(PATH_NTSC_JP, valid_jp)
    print(f"  ISO FR : {len(movies_fr)} paires FMV | ISO JP : {len(movies_jp)} paires FMV")

    for path, serial, iso_file, secs, bts, valids, mir, movs in [
        (os.path.join(DIR_REPORTS, "lba_map_fr.json"), "SCES-50491", PATH_PAL_FR, sectors_fr, bytes_fr, valid_fr, mirror_fr, movies_fr),
        (os.path.join(DIR_REPORTS, "lba_map_jp.json"), "SLPS-25050", PATH_NTSC_JP, sectors_jp, bytes_jp, valid_jp, mirror_jp, movies_jp),
    ]:
        with open(path, "w", encoding="utf-8") as rf:
            json.dump({
                "iso_file": iso_file,
                "serial": serial,
                "total_iso_sectors": secs,
                "total_iso_bytes": bts,
                "total_valid_files": len(valids),
                "elf_mirror_check": mir,
                "movie_pairs_count": len(movs),
                "movie_pairs": movs,
                "files": valids,
            }, rf, indent=2)

    extract_files(PATH_PAL_FR, valid_fr, DIR_EXTRACTED_FR)
    extract_files(PATH_NTSC_JP, valid_jp, DIR_EXTRACTED_JP)

    witness_jp_vid = os.path.join(DIR_EXTRACTED_JP, "FILE_07115.bin")
    with open(witness_jp_vid, "rb") as f:
        if not is_valid_ffx_video_header(f.read(16)):
            raise ValueError("En-tête audio vidéo JP invalide sur couple témoin 7115")

    print("\n>>> ÉTAPE 1 VALIDÉE AVEC SUCCÈS. <<<")


if __name__ == "__main__":
    main()
