#!/usr/bin/env python3
"""
patch/builder/ffx_undub_builder.py
Outil autonome de construction communautaire (v1.1) : Final Fantasy X PAL FR Undub 60 Hz.

Ce programme ne contient AUCUN fichier ni actif protégé par le droit d'auteur.
Il reconstruit l'image disque à partir des jeux originaux fournis par l'utilisateur.

Usages :
    # Version 1.1 (objectif principal : PAL FR + voix JP + 60 Hz + retiming EV01 / lip-sync JP)
    python3 ffx_undub_builder.py --fr chemin/ffx_pal_fr.iso --jp chemin/ffx_ntsc_jp.iso --verify

    # Bonus : PAL FR 60 Hz avec voix anglaises d'origine (1 seule ISO requise)
    python3 ffx_undub_builder.py --mode fr60hz --fr chemin/ffx_pal_fr.iso --verify

    # Bonus : Génération du fichier .pnach PCSX2/NetherSX2 (60 Hz FR voix anglaises)
    python3 ffx_undub_builder.py --pnach
"""

import os
import sys
import argparse
import time

# Permettre l'importation locale depuis patch/tools
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PATCH_ROOT = os.path.dirname(CURRENT_DIR)
if PATCH_ROOT not in sys.path:
    sys.path.insert(0, PATCH_ROOT)

from tools.lba_streamer import (
    SECTOR_SIZE,
    decode_lba_table,
    stream_rebuild_iso,
    verify_built_iso,
    stream_build_fr60hz_iso,
    verify_built_fr60hz_iso,
)
from tools.mips_patcher import (
    EXPECTED_PCSX2_ELF_CRC,
    compute_pcsx2_elf_crc,
    generate_fr60hz_pnach,
)

BANNER = r"""
========================================================================
   FINAL FANTASY X (PS2) - BUILDER PAL FR UNDUB 60 HZ (v1.1)
========================================================================
   - Voix japonaises intégrales (in-game + 53 cinématiques FMV)
   - Sous-titres, menus et polices françaises 100% préservés
   - Affichage plein écran 60 Hz NTSC natif sans artefact audio
   - Retiming ATEL EV01 & synchronisation labiale JP intégrés
   - Bonus inclus : mode FR 60Hz (voix EN) & générateur .pnach PCSX2
========================================================================
"""


def find_default_iso(candidates):
    for c in candidates:
        if os.path.exists(c):
            return c
    return None


def print_progress(percent: int, total: int, message: str):
    bar_length = 36
    filled = int(bar_length * percent / 100)
    bar = "█" * filled + "░" * (bar_length - filled)
    sys.stdout.write(f"\r  [{bar}] {percent:3d}% | {message[:45]:<45}")
    sys.stdout.flush()
    if percent == 100:
        sys.stdout.write("\n")


def resolve_fr_elf_crc(iso_fr_path: str) -> str:
    """Calcule le CRC PCSX2 de SCES_504.91 si l'ISO FR est disponible, sinon retourne le CRC connu."""
    if iso_fr_path and os.path.exists(iso_fr_path):
        with open(iso_fr_path, "rb") as f_fr:
            _, by_table, _ = decode_lba_table(f_fr)
            elf_entry = by_table[0]
            f_fr.seek(elf_entry["start_sector"] * SECTOR_SIZE)
            raw_elf = f_fr.read(elf_entry["size"])
            return compute_pcsx2_elf_crc(raw_elf)
    return EXPECTED_PCSX2_ELF_CRC


def main():
    print(BANNER)

    parser = argparse.ArgumentParser(
        description="Reconstructeur autonome de Final Fantasy X PAL FR Undub 60 Hz (v1.1) pour PS2."
    )
    parser.add_argument(
        "--mode",
        choices=["undub", "fr60hz"],
        default=None,
        help="Mode de build : 'undub' (v1.1 voix JP + retiming EV01, défaut) ou 'fr60hz' (bonus voix anglaises d'origine)"
    )
    parser.add_argument(
        "--fr",
        dest="iso_fr",
        help="Chemin vers l'ISO source PAL FR (SCES-50491 / SCES-504.91)",
        default=find_default_iso([
            "inputs/fx_pal_fr.iso",
            "../inputs/fx_pal_fr.iso",
            "fx_pal_fr.iso",
            "FFX_PAL_FR.iso"
        ])
    )
    parser.add_argument(
        "--jp",
        dest="iso_jp",
        help="Chemin vers l'ISO source NTSC-J originale (SLPS-25050 / SLPS-250.50)",
        default=find_default_iso([
            "inputs/fx_ntsc_jp.iso",
            "../inputs/fx_ntsc_jp.iso",
            "fx_ntsc_jp.iso",
            "FFX_NTSC_JP.iso"
        ])
    )
    parser.add_argument(
        "--out",
        dest="iso_out",
        help="Chemin du fichier ISO de sortie",
        default=None
    )
    parser.add_argument(
        "--pnach",
        action="store_true",
        help="Bonus : génère le fichier .pnach PCSX2/NetherSX2 pour le mode FR 60 Hz (voix anglaises)"
    )
    parser.add_argument(
        "--pnach-dir",
        default="build/pnach",
        help="Dossier de destination du fichier .pnach (défaut : build/pnach)"
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Effectue une vérification d'intégrité approfondie après la génération"
    )

    args = parser.parse_args()

    # Génération bonus du fichier .pnach
    if args.pnach:
        elf_crc = resolve_fr_elf_crc(args.iso_fr)
        pnach_path = generate_fr60hz_pnach(output_dir=args.pnach_dir, elf_crc=elf_crc)
        print(f"[+] Bonus .pnach généré : {pnach_path} (CRC ELF : {elf_crc})")
        if args.mode is None and args.iso_out is None:
            print("    Copiez ce fichier dans le dossier 'cheats' de PCSX2 / NetherSX2.")
            return

    mode = args.mode or "undub"
    iso_out = args.iso_out or (
        "build/ffx_fr_undub_60hz.iso" if mode == "undub" else "build/ffx_fr_60hz.iso"
    )

    # 1. Vérification des fichiers d'entrée
    if not args.iso_fr or not os.path.exists(args.iso_fr):
        print("[-] ERREUR : Image disque PAL FR introuvable.")
        print("    Veuillez spécifier le chemin via : --fr <chemin_vers_iso_fr>")
        sys.exit(1)

    if mode == "undub" and (not args.iso_jp or not os.path.exists(args.iso_jp)):
        print("[-] ERREUR : Image disque NTSC-J introuvable.")
        print("    Veuillez spécifier le chemin via : --jp <chemin_vers_iso_jp>")
        sys.exit(1)

    print(f"[+] Mode sélectionné   : {mode}")
    print(f"[+] ISO Source PAL FR  : {args.iso_fr} ({os.path.getsize(args.iso_fr) / (1024**3):.2f} Go)")
    if mode == "undub":
        print(f"[+] ISO Source NTSC-J  : {args.iso_jp} ({os.path.getsize(args.iso_jp) / (1024**3):.2f} Go)")
    print(f"[+] ISO Cible Générée  : {iso_out}")
    print("\n[*] Démarrage de la reconstruction en streaming direct...")

    start_time = time.time()

    try:
        if mode == "undub":
            report = stream_rebuild_iso(
                iso_fr_path=args.iso_fr,
                iso_jp_path=args.iso_jp,
                output_iso_path=iso_out,
                progress_callback=print_progress
            )
        else:
            report = stream_build_fr60hz_iso(
                iso_fr_path=args.iso_fr,
                output_iso_path=iso_out,
                progress_callback=print_progress
            )
    except Exception as e:
        print(f"\n[-] ERREUR CRITIQUE durant la génération : {e}")
        sys.exit(1)

    elapsed = time.time() - start_time
    size_gib = report["total_bytes"] / (1024**3)

    print(f"\n[+] RECONSTRUCTION TERMINÉE AVEC SUCCÈS en {elapsed:.2f} secondes !")
    print(f"    - Fichier généré : {report['output_path']}")
    print(f"    - Taille totale  : {report['total_bytes']:,} octets ({size_gib:.3f} Go)")
    print(f"    - Secteurs LBA   : {report['total_sectors']:,} secteurs de 2 048 octets")
    print(f"    - Fichiers LBA   : {report['total_files']:,} entrées")
    if mode == "undub" and "ev01_stats" in report:
        ev = report["ev01_stats"]
        print(
            f"    - Retiming EV01  : {ev['rooms_patched']} salles patchées "
            f"({ev['total_patches']:,} patchs ATEL / lip-sync JP)"
        )

    if args.verify:
        print("\n[*] Audit post-génération en cours...")
        try:
            verif = verify_built_iso(iso_out) if mode == "undub" else verify_built_fr60hz_iso(iso_out)
        except Exception as e:
            print(f"[-] ÉCHEC DE VÉRIFICATION : {e}")
            sys.exit(1)
        print(f"    - Exécutable MIPS 60Hz ({len(verif['mips_patches_verified'])} patchs) : VALIDE ({verif['elf_sha256'][:16]}...)")
        if mode == "undub":
            print(f"    - Table 17 (42 banques)            : VALIDE ({verif['table17_sha256'][:16]}...)")
            print(f"    - PVD, LBA, bourrage 0x00, 53 FMV  : VALIDÉS ({verif['total_files']} fichiers)")
        else:
            print(f"    - PVD, LBA, bourrage 0x00, 53 FMV PAL (3 flux) : VALIDÉS ({verif['total_files']} fichiers)")
        print("[+] Vérification d'intégrité : PASSED (ISO prête pour PCSX2 et console PS2 réelle).")


if __name__ == "__main__":
    main()
