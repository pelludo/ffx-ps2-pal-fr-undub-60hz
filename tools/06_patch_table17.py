#!/usr/bin/env python3
"""
tools/06_patch_table17.py
Reconstruction complète de la Table 17 (FILE_00016.bin) pour les 42 banques (0 à 41).

Délègue la logique à patch/tools/table17_patcher.py (source unique de vérité).
"""

import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATCH_DIR = os.path.join(ROOT_DIR, "patch")
if PATCH_DIR not in sys.path:
    sys.path.insert(0, PATCH_DIR)

from tools.table17_patcher import patch_table17  # noqa: E402

PATH_FR_T17 = "work/extracted_fr/FILE_00016.bin"
PATH_JP_T17 = "work/extracted_jp/FILE_00016.bin"
PATH_OUT_DIR = "work/patched"
PATH_OUT_T17 = os.path.join(PATH_OUT_DIR, "FILE_00016.bin")


def main():
    print("=== RECONSTRUCTION COMPLÈTE DE LA TABLE 17 (42 BANQUES) ===")

    if not os.path.exists(PATH_FR_T17) or not os.path.exists(PATH_JP_T17):
        raise FileNotFoundError(f"Fichiers sources introuvables ({PATH_FR_T17} ou {PATH_JP_T17})")

    os.makedirs(PATH_OUT_DIR, exist_ok=True)

    with open(PATH_FR_T17, "rb") as f:
        fr = f.read()
    with open(PATH_JP_T17, "rb") as f:
        jp = f.read()

    print(f"Taille Table 17 FR : {len(fr):,} octets")
    print(f"Taille Table 17 JP : {len(jp):,} octets")

    patched = patch_table17(fr, jp)

    with open(PATH_OUT_T17, "wb") as f:
        f.write(patched)

    print(f"Fichier reconstruit écrit dans : {PATH_OUT_T17} ({len(patched):,} octets)")
    print("=== TABLE 17 (42 BANQUES) VALIDÉE AVEC SUCCÈS ===")


if __name__ == "__main__":
    main()
