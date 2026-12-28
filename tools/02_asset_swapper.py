#!/usr/bin/env python3
"""
tools/02_asset_swapper.py
Étape 2 du projet FFX Undub PAL FR 60Hz (v1.0, outil d'audit historique).

Fonctionnalités :
1. Corrélation des 53 paires de cinématiques JP (compagnon + vidéo = 106 fichiers)
2. Intégration de la Table 17 reconstruite (42 banques 0..41, Banque 21 vide)
   - Tables 15 et 16 : préservées 100 % françaises (pilote IOP FR 2.3.4)
3. Corrélation des 41 banques de voix in-game JP (Tables 18..38 et 82..101 ; Table 81 vide)
4. Génération du manifeste work/reports/swapped_assets.json (148 assets)
"""

import os
import json

DIR_EXTRACTED_FR = "work/extracted_fr"
DIR_EXTRACTED_JP = "work/extracted_jp"
DIR_PATCHED = "work/patched"
DIR_REPORTS = "work/reports"

PATH_MAP_FR = os.path.join(DIR_REPORTS, "lba_map_fr.json")
PATH_MAP_JP = os.path.join(DIR_REPORTS, "lba_map_jp.json")
PATH_SWAPPED_REPORT = os.path.join(DIR_REPORTS, "swapped_assets.json")
PATH_PATCHED_T17 = os.path.join(DIR_PATCHED, "FILE_00016.bin")


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def main():
    print("=== DÉMARRAGE DE L'ÉTAPE 2 : AUDIT ET GREFFE DES ASSETS AUDIO/VIDÉO ===")

    if not os.path.exists(PATH_MAP_FR) or not os.path.exists(PATH_MAP_JP):
        raise FileNotFoundError("Rapports LBA de l'Étape 1 introuvables.")
    if not os.path.exists(PATH_PATCHED_T17):
        raise FileNotFoundError(f"Table 17 patchée introuvable à {PATH_PATCHED_T17}. Lancez tools/06_patch_table17.py d'abord.")

    map_fr = load_json(PATH_MAP_FR)
    map_jp = load_json(PATH_MAP_JP)

    fr_by_table = {item["table_index"]: item for item in map_fr["files"]}
    jp_by_table = {item["table_index"]: item for item in map_jp["files"]}

    swapped_manifest = []

    pairs_fr = map_fr.get("movie_pairs", [])
    pairs_jp = map_jp.get("movie_pairs", [])
    if len(pairs_fr) != 53 or len(pairs_jp) != 53:
        raise ValueError(f"Nombre de paires FMV incorrect : FR={len(pairs_fr)}, JP={len(pairs_jp)}")

    for pair_idx in range(53):
        p_fr = pairs_fr[pair_idx]
        p_jp = pairs_jp[pair_idx]

        for cat, key_ext, key_tbl in [
            ("movie_companion", "companion_extracted_index", "companion_table_index"),
            ("movie_video", "video_extracted_index", "video_table_index"),
        ]:
            fr_ext = p_fr[key_ext]
            jp_ext = p_jp[key_ext]
            fr_file = f"FILE_{fr_ext:05d}.bin"
            jp_file = f"FILE_{jp_ext:05d}.bin"
            fr_path = os.path.join(DIR_EXTRACTED_FR, fr_file)
            jp_path = os.path.join(DIR_EXTRACTED_JP, jp_file)

            with open(fr_path, "rb") as f:
                h_fr = f.read(16)
            with open(jp_path, "rb") as f:
                h_jp = f.read(16)

            entry = {
                "category": cat,
                "pair_id": pair_idx,
                "fr_extracted_index": fr_ext,
                "fr_table_index": p_fr[key_tbl],
                "jp_extracted_index": jp_ext,
                "jp_table_index": p_jp[key_tbl],
                "fr_file": fr_file,
                "jp_file": jp_file,
                "source_path": jp_path,
                "fr_size": os.path.getsize(fr_path),
                "jp_size": os.path.getsize(jp_path),
                "fr_header_hex": h_fr.hex(),
                "jp_header_hex": h_jp.hex(),
            }
            if cat == "movie_video":
                entry["fr_audio_streams"] = h_fr[9]
                entry["jp_audio_streams"] = h_jp[9]
            swapped_manifest.append(entry)

    # Table 17 reconstruite (42 banques)
    tbl_idx = 17
    fr_ext = fr_by_table[tbl_idx]["extracted_index"]
    jp_ext = jp_by_table[tbl_idx]["extracted_index"]
    fr_f = f"FILE_{fr_ext:05d}.bin"
    fr_p = os.path.join(DIR_EXTRACTED_FR, fr_f)

    with open(fr_p, "rb") as f:
        fr_t17_head = f.read(8).hex()
    with open(PATH_PATCHED_T17, "rb") as f:
        jp_t17_head = f.read(8).hex()

    swapped_manifest.append({
        "category": "sound_metadata",
        "sub_category": "voice_descriptors",
        "description": "Table 17: descripteurs de voix reconstruits (42 banques, Banque 21 vide)",
        "fr_extracted_index": fr_ext,
        "fr_table_index": tbl_idx,
        "jp_extracted_index": jp_ext,
        "jp_table_index": tbl_idx,
        "fr_file": fr_f,
        "jp_file": f"FILE_{jp_ext:05d}.bin (rebuilt)",
        "source_path": PATH_PATCHED_T17,
        "fr_size": os.path.getsize(fr_p),
        "jp_size": os.path.getsize(PATH_PATCHED_T17),
        "fr_header_hex": fr_t17_head,
        "jp_header_hex": jp_t17_head,
    })

    # 41 banques de voix in-game (VS)
    vs_tables = list(range(18, 39)) + list(range(82, 102))
    for t in vs_tables:
        if t not in jp_by_table or t not in fr_by_table:
            raise ValueError(f"Table {t} introuvable dans la cartographie FR ou JP")

        jp_ext = jp_by_table[t]["extracted_index"]
        fr_ext = fr_by_table[t]["extracted_index"]
        jp_f = f"FILE_{jp_ext:05d}.bin"
        fr_f = f"FILE_{fr_ext:05d}.bin"
        jp_p = os.path.join(DIR_EXTRACTED_JP, jp_f)
        fr_p = os.path.join(DIR_EXTRACTED_FR, fr_f)

        with open(jp_p, "rb") as f:
            jp_head = f.read(4)
        if jp_head != b"VS\x00\x00":
            raise ValueError(f"Le fichier JP {jp_p} n'a pas la signature VS")

        with open(fr_p, "rb") as f:
            fr_head = f.read(4)
        if fr_head != b"VS\x00\x00":
            raise ValueError(f"Le fichier FR {fr_p} n'a pas la signature VS")

        swapped_manifest.append({
            "category": "in_game_voice",
            "fr_extracted_index": fr_ext,
            "fr_table_index": t,
            "jp_extracted_index": jp_ext,
            "jp_table_index": t,
            "fr_file": fr_f,
            "jp_file": jp_f,
            "source_path": jp_p,
            "fr_size": os.path.getsize(fr_p),
            "jp_size": os.path.getsize(jp_p),
            "fr_header_hex": fr_head.hex(),
            "jp_header_hex": jp_head.hex(),
        })

    if len(swapped_manifest) != 148:
        raise ValueError(f"Attendu 148 assets, obtenu {len(swapped_manifest)}")

    total_fr_size = sum(item["fr_size"] for item in swapped_manifest)
    total_jp_size = sum(item["jp_size"] for item in swapped_manifest)

    report_data = {
        "summary": {
            "total_swapped_files": len(swapped_manifest),
            "movie_pairs_count": 53,
            "movie_companion_count": 53,
            "movie_video_count": 53,
            "sound_metadata_count": 1,
            "in_game_voice_count": 41,
            "total_fr_assets_bytes": total_fr_size,
            "total_jp_assets_bytes": total_jp_size,
            "size_difference_bytes": total_jp_size - total_fr_size,
        },
        "swapped_assets": swapped_manifest,
    }

    with open(PATH_SWAPPED_REPORT, "w", encoding="utf-8") as f:
        json.dump(report_data, f, indent=2, ensure_ascii=False)

    print(f"Rapport sauvegardé dans {PATH_SWAPPED_REPORT} (148 assets).")
    print(">>> ÉTAPE 2 ACHEVÉE AVEC SUCCÈS. <<<")


if __name__ == "__main__":
    main()
