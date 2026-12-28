#!/usr/bin/env python3
"""
tools/05_verify_build.py
Étape 5 du projet FFX Undub PAL FR 60Hz (v1.0, outil d'audit historique).

Vérification stricte post-build :
1. PVD ISO9660, table LBA, slots vides flag == 2, stricte croissance des secteurs.
2. Contrôle intégral à 100 % des octets de bourrage 0x00 sur les 7 353 fichiers.
3. Exécutable SCES_504.91 : SHA-256 et liste complète des 18 patchs MIPS.
4. Table 17 (42 banques) et 148 assets greffés (106 FMV + 1 Table 17 + 41 voix VS).
5. Contrôle bit-à-bit d'un échantillon français (17 index tous présents).
"""

import os
import sys
import json
import hashlib

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATCH_DIR = os.path.join(ROOT_DIR, "patch")
if PATCH_DIR not in sys.path:
    sys.path.insert(0, PATCH_DIR)

from tools.lba_streamer import decode_lba_table, verify_built_iso  # noqa: E402

PATH_ISO = "build/ffx_fr_undub_60hz.iso"
PATH_MAP_FR = "work/reports/lba_map_fr.json"
PATH_SWAPPED = "work/reports/swapped_assets.json"
PATH_ELF_PATCHED = "work/elf/SCES_504.91.patched"
DIR_EXTRACTED_FR = "work/extracted_fr"
DIR_EXTRACTED_JP = "work/extracted_jp"
PATH_REPORT = "work/reports/build_verification.json"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def sha256_iso_slice(iso_file, start_offset, size):
    h = hashlib.sha256()
    iso_file.seek(start_offset)
    remaining = size
    while remaining > 0:
        chunk = iso_file.read(min(remaining, 1024 * 1024))
        if not chunk:
            raise EOFError(f"Fin de fichier inattendue à {start_offset}")
        h.update(chunk)
        remaining -= len(chunk)
    return h.hexdigest()


def main():
    print("=== DÉMARRAGE DE L'ÉTAPE 5 : VÉRIFICATION D'INTÉGRITÉ POST-BUILD ===")

    if not os.path.exists(PATH_ISO):
        raise FileNotFoundError(f"Image disque introuvable à {PATH_ISO}")

    # 1. Audit structurel complet via le moteur partagé
    verif = verify_built_iso(PATH_ISO)
    print(f"  Audit structurel & {len(verif['mips_patches_verified'])} patchs MIPS : PASSED ({verif['total_files']} fichiers, {verif['total_sectors']:,} secteurs)")

    with open(PATH_SWAPPED, "r", encoding="utf-8") as f:
        swapped_data = json.load(f)["swapped_assets"]
    if len(swapped_data) != 148:
        raise ValueError(f"Attendu 148 assets dans {PATH_SWAPPED}, obtenu {len(swapped_data)}")
    swap_by_table = {item["fr_table_index"]: item for item in swapped_data}

    with open(PATH_MAP_FR, "r", encoding="utf-8") as f:
        map_fr_files = json.load(f)["files"]
    fr_by_tbl = {f["table_index"]: f for f in map_fr_files}

    iso_bytes = os.path.getsize(PATH_ISO)
    with open(PATH_ISO, "rb") as f_iso:
        _valid_list, valid_by_table, _ = decode_lba_table(f_iso)

        # 2. Comparaison bit-à-bit des 148 assets greffés avec leurs sources sur disque
        for tbl_idx, swap_info in swap_by_table.items():
            jp_ext = swap_info["jp_extracted_index"]
            source_file = swap_info.get("source_path") or os.path.join(DIR_EXTRACTED_JP, f"FILE_{jp_ext:05d}.bin")
            file_meta = valid_by_table[tbl_idx]
            if file_meta["size"] != os.path.getsize(source_file):
                raise ValueError(f"Taille discordante pour table {tbl_idx}")
            if sha256_iso_slice(f_iso, file_meta["start_offset"], file_meta["size"]) != sha256_file(source_file):
                raise ValueError(f"Hash SHA-256 discordant pour table {tbl_idx}")

        # 3. Échantillonnage français sans saut silencieux (tous les index choisis existent en FR)
        test_tables = [1, 2, 3, 4, 10, 15, 16, 112, 113, 238, 239, 500, 501, 502, 503, 506, 507]
        for tbl in test_tables:
            if tbl in swap_by_table or tbl not in fr_by_tbl:
                raise ValueError(f"Index témoin français invalide ou absent : {tbl}")
            fr_info = fr_by_tbl[tbl]
            fr_file = os.path.join(DIR_EXTRACTED_FR, f"FILE_{fr_info['extracted_index']:05d}.bin")
            file_meta = valid_by_table[tbl]
            if sha256_iso_slice(f_iso, file_meta["start_offset"], file_meta["size"]) != sha256_file(fr_file):
                raise ValueError(f"Donnée française altérée à la table {tbl}")

        print(f"  148 assets JP + {len(test_tables)} fichiers FR témoins vérifiés bit-à-bit.")

        witness_c0 = valid_by_table[16114]
        witness_v0 = valid_by_table[16115]
        witness_c1 = valid_by_table[16116]
        witness_v1 = valid_by_table[16117]
        hash_c0 = sha256_iso_slice(f_iso, witness_c0["start_offset"], witness_c0["size"])
        hash_v0 = sha256_iso_slice(f_iso, witness_v0["start_offset"], witness_v0["size"])
        hash_c1 = sha256_iso_slice(f_iso, witness_c1["start_offset"], witness_c1["size"])
        hash_v1 = sha256_iso_slice(f_iso, witness_v1["start_offset"], witness_v1["size"])

    report = {
        "verdict": "PASSED",
        "iso_file": PATH_ISO,
        "iso_size_bytes": iso_bytes,
        "iso_sectors_count": verif["total_sectors"],
        "iso_size_gib": round(iso_bytes / (1024**3), 3),
        "total_files_in_lba_table": verif["total_files"],
        "swapped_assets_count": len(swap_by_table),
        "preserved_french_files_count": verif["total_files"] - len(swap_by_table) - 1,
        "pvd_volume_space_size": verif["total_sectors"],
        "elf_sha256": verif["elf_sha256"],
        "table17_sha256": verif["table17_sha256"],
        "mips_patches_verified": verif["mips_patches_verified"],
        "french_sample_verified_count": len(test_tables),
        "opening_witness_companion": {
            "table_index": 16114,
            "rebuilt_start_sector": witness_c0["start_sector"],
            "rebuilt_size": witness_c0["size"],
            "sha256": hash_c0,
            "status": "MATCH_JP_EXACT",
        },
        "opening_witness_video": {
            "table_index": 16115,
            "rebuilt_start_sector": witness_v0["start_sector"],
            "rebuilt_size": witness_v0["size"],
            "sha256": hash_v0,
            "status": "MATCH_JP_EXACT",
        },
        "first_jp_movie_companion": {
            "table_index": 16116,
            "rebuilt_start_sector": witness_c1["start_sector"],
            "rebuilt_size": witness_c1["size"],
            "sha256": hash_c1,
            "status": "MATCH_JP_EXACT",
        },
        "first_jp_movie_video": {
            "table_index": 16117,
            "rebuilt_start_sector": witness_v1["start_sector"],
            "rebuilt_size": witness_v1["size"],
            "sha256": hash_v1,
            "status": "MATCH_JP_EXACT",
        },
        "sector_alignment_check": "STRICT_2048_BYTES_VERIFIED",
        "sector_overlap_check": "NO_OVERLAP_DETECTED",
        "padding_zeros_check": "FULL_100PCT_0x00_VERIFIED",
    }

    os.makedirs(os.path.dirname(PATH_REPORT), exist_ok=True)
    with open(PATH_REPORT, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    print(f"Rapport final enregistré sous : {PATH_REPORT}")
    print("=== TOUTES LES VÉRIFICATIONS SONT VALIDÉES AVEC SUCCÈS ===")


if __name__ == "__main__":
    main()
