#!/usr/bin/env python3
"""
patch/test_builder.py
Suite de tests de validation complète pour le moteur streaming patch/ (v1.1 + bonus).

Tests exécutés :
1. Test Unitaire MIPS Patcher (v1.0) : validation des 18 patchs (PT_LOAD + SHA-256).
2. Test Unitaire Table 17 Patcher (v1.0) : reconstruction complète des 42 banques (SHA-256).
3. Test de Décodage LBA & ISO9660 (v1.0) : 7 353 entrées FR, 53 paires FMV, 41 banques VS.
4. Test de Plan d'Assemblage (v1.0) : bornes LBA 22 bits, flags JP, immuabilité ISO9660.
5. Test End-to-End (v1.0) : reconstruction Undub en streaming + verify_built_iso() complet.
6. Test Unitaire MIPS Patcher FR 60 Hz (bonus) : 8 patchs 60 Hz purs + CRC PCSX2.
7. Test Unitaire Générateur .pnach (bonus) : génération et format de A39517AE.pnach.
8. Test End-to-End FR 60 Hz (bonus) : stream_build_fr60hz_iso + verify_built_fr60hz_iso().
"""

import os
import sys
import time
import struct
import shutil
import hashlib
import tempfile

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from tools.mips_patcher import (  # noqa: E402
    apply_mips_patches,
    EXPECTED_PATCHED_ELF_SHA256,
    EXPECTED_PATCHED_ELF_60HZ_ONLY_SHA256,
    EXPECTED_PCSX2_ELF_CRC,
    MIPS_PATCHES,
    MIPS_PATCHES_60HZ_ONLY,
    MIPS_PATCHES_FMV_NTSC_JP,
    compute_pcsx2_elf_crc,
    generate_fr60hz_pnach,
)
from tools.table17_patcher import patch_table17, EXPECTED_PATCHED_T17_SHA256  # noqa: E402
from tools.lba_streamer import (  # noqa: E402
    SECTOR_SIZE,
    MAX_LBA_SECTOR,
    decode_lba_table,
    detect_movie_pairs,
    detect_voice_tables,
    build_rebuild_plan,
    stream_rebuild_iso,
    verify_built_iso,
    stream_build_fr60hz_iso,
    verify_built_fr60hz_iso,
)

PATH_ISO_FR = "inputs/fx_pal_fr.iso"
PATH_ISO_JP = "inputs/fx_ntsc_jp.iso"


def test_mips_patcher():
    print(f"[1/8] Test Unitaire (v1.0) : MIPS Patcher ({len(MIPS_PATCHES)} correctifs + PT_LOAD)...")
    with open(PATH_ISO_FR, "rb") as f:
        f.seek(345 * SECTOR_SIZE)
        raw_elf = bytearray(f.read(4731160))

    patched = apply_mips_patches(raw_elf)
    actual_hash = hashlib.sha256(patched).hexdigest()
    if actual_hash != EXPECTED_PATCHED_ELF_SHA256:
        raise AssertionError(f"Hash ELF incorrect: {actual_hash}")
    print(f"      -> {len(MIPS_PATCHES)} patchs MIPS validés. SHA-256: {actual_hash}")


def test_table17_patcher():
    print("[2/8] Test Unitaire (v1.0) : Table 17 Patcher (42 banques 0..41)...")
    with open(PATH_ISO_FR, "rb") as f_fr, open(PATH_ISO_JP, "rb") as f_jp:
        f_fr.seek(3014 * SECTOR_SIZE)
        raw_fr = f_fr.read(25688)
        f_jp.seek(2857 * SECTOR_SIZE)
        raw_jp = f_jp.read(25472)

    patched_t17 = patch_table17(raw_fr, raw_jp)
    actual_hash = hashlib.sha256(patched_t17).hexdigest()
    if actual_hash != EXPECTED_PATCHED_T17_SHA256:
        raise AssertionError(f"Hash Table 17 incorrect: {actual_hash}")
    print(f"      -> Table 17 complète validée ({len(patched_t17):,} o). SHA-256: {actual_hash}")


def test_lba_decoding():
    print("[3/8] Test Fonctionnel (v1.0) : Décodage LBA et Détection d'Assets...")
    with open(PATH_ISO_FR, "rb") as f_fr, open(PATH_ISO_JP, "rb") as f_jp:
        valid_fr, fr_by_table, _ = decode_lba_table(f_fr)
        valid_jp, jp_by_table, _ = decode_lba_table(f_jp)

        if len(valid_fr) != 7353:
            raise AssertionError(f"Attendu 7353 fichiers FR, obtenu {len(valid_fr)}")
        if len(valid_jp) != 7228:
            raise AssertionError(f"Attendu 7228 fichiers JP, obtenu {len(valid_jp)}")

        mov_fr = detect_movie_pairs(f_fr, valid_fr)
        mov_jp = detect_movie_pairs(f_jp, valid_jp)
        if len(mov_fr) != 53 or len(mov_jp) != 53:
            raise AssertionError(f"Attendu 53 cinématiques, obtenu FR={len(mov_fr)}, JP={len(mov_jp)}")

        vs_fr = detect_voice_tables(f_fr, fr_by_table)
        vs_jp = detect_voice_tables(f_jp, jp_by_table)
        if len(vs_fr) != 41 or len(vs_jp) != 41:
            raise AssertionError("Attendu 41 banques audio VS")

    print("      -> Décodage LBA, 53 paires FMV et 41 banques audio validés.")


def test_rebuild_plan():
    print("[4/8] Test d'Intégrité (v1.1) : Plan d'Assemblage, EV01, ISO9660 & borne 22 bits...")
    with open(PATH_ISO_FR, "rb") as f_fr, open(PATH_ISO_JP, "rb") as f_jp:
        plan = build_rebuild_plan(f_fr, f_jp)

    final_sectors = plan["final_total_sectors"]
    if not (0 < final_sectors <= MAX_LBA_SECTOR):
        raise AssertionError(f"Total secteurs hors limites 22 bits: {final_sectors}")
    if plan["swapped_count"] != 148:
        raise AssertionError(f"Attendu 148 assets échangés, obtenu {plan['swapped_count']}")
    ev = plan["ev01_stats"]
    if ev["rooms_patched"] <= 0 or ev["total_patches"] <= 0:
        raise AssertionError(f"Retiming EV01 non appliqué : {ev}")
    print(
        f"      -> Plan LBA validé ({final_sectors:,} secteurs, {plan['swapped_count']} assets, "
        f"{ev['rooms_patched']} salles EV01 / {ev['total_patches']:,} patchs)."
    )


def test_end_to_end_rebuild():
    print("[5/8] Test End-to-End (v1.1) : Reconstruction ISO Undub et Audit Strict...")
    temp_dir = tempfile.mkdtemp(prefix="ffx_undub_test_")
    test_iso_path = os.path.join(temp_dir, "test_output.iso")

    try:
        report = stream_rebuild_iso(PATH_ISO_FR, PATH_ISO_JP, test_iso_path)
        if not report["final_sectors_match"]:
            raise AssertionError("Incohérence sur le nombre final de secteurs")
        if report["ev01_stats"]["rooms_patched"] <= 0:
            raise AssertionError("Aucune salle EV01 patchée dans l'ISO finale")

        verif = verify_built_iso(test_iso_path)
        if verif["verdict"] != "PASSED":
            raise AssertionError(f"Échec de vérification post-build : {verif}")

        print(
            f"      -> ISO test générée et auditée ({verif['total_files']} fichiers, bourrage 100 % nul, "
            f"{len(MIPS_PATCHES)} patchs MIPS, {report['ev01_stats']['rooms_patched']} salles EV01)."
        )
    finally:
        if os.path.exists(test_iso_path):
            os.remove(test_iso_path)
        if os.path.exists(temp_dir):
            os.rmdir(temp_dir)


def test_mips_patcher_fr60hz():
    print(f"[6/8] Test Unitaire (Bonus) : MIPS Patcher FR 60 Hz ({len(MIPS_PATCHES_60HZ_ONLY)} patchs + CRC PCSX2)...")
    with open(PATH_ISO_FR, "rb") as f:
        f.seek(345 * SECTOR_SIZE)
        raw_elf = bytearray(f.read(4731160))

    crc = compute_pcsx2_elf_crc(bytes(raw_elf))
    if crc != EXPECTED_PCSX2_ELF_CRC:
        raise AssertionError(f"CRC PCSX2 incorrect : {crc} != {EXPECTED_PCSX2_ELF_CRC}")

    patched = apply_mips_patches(raw_elf, mode="fr60hz")
    actual_hash = hashlib.sha256(patched).hexdigest()
    if actual_hash != EXPECTED_PATCHED_ELF_60HZ_ONLY_SHA256:
        raise AssertionError(f"Hash ELF FR 60 Hz incorrect : {actual_hash}")

    for p in MIPS_PATCHES_FMV_NTSC_JP:
        off = p["offset"]
        if bytes(patched[off : off + len(p["original"])]) != p["original"]:
            raise AssertionError(f"Patch FMV {p['id']} modifié à tort en mode fr60hz")

    print(f"      -> {len(MIPS_PATCHES_60HZ_ONLY)} patchs 60 Hz validés, 10 patchs FMV intacts, CRC={crc}, SHA-256={actual_hash[:16]}...")


def test_pnach_generator():
    print("[7/8] Test Unitaire (Bonus) : Générateur .pnach PCSX2/NetherSX2...")
    temp_dir = tempfile.mkdtemp(prefix="ffx_pnach_test_")
    try:
        pnach_path = generate_fr60hz_pnach(output_dir=temp_dir, elf_crc=EXPECTED_PCSX2_ELF_CRC)
        if os.path.basename(pnach_path) != f"{EXPECTED_PCSX2_ELF_CRC}.pnach":
            raise AssertionError(f"Nom de fichier .pnach inattendu : {pnach_path}")
        with open(pnach_path, "r", encoding="utf-8") as f:
            content = f.read()

        patch_lines = [line for line in content.splitlines() if line.startswith("patch=1,EE,")]
        if len(patch_lines) != len(MIPS_PATCHES_60HZ_ONLY):
            raise AssertionError(f"Attendu {len(MIPS_PATCHES_60HZ_ONLY)} lignes patch=, obtenu {len(patch_lines)}")
        for p in MIPS_PATCHES_60HZ_ONLY:
            word = struct.unpack("<I", p["patched"])[0]
            expected_line = f"patch=1,EE,{p['vaddr']:08X},word,{word:08X}"
            if expected_line not in patch_lines:
                raise AssertionError(f"Ligne attendue absente du .pnach : {expected_line}")
        print(f"      -> {os.path.basename(pnach_path)} validé ({len(patch_lines)} lignes patch=1,EE,...).")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_end_to_end_fr60hz():
    print("[8/8] Test End-to-End (Bonus) : Reconstruction ISO FR 60 Hz (voix EN) et Audit Strict...")
    temp_dir = tempfile.mkdtemp(prefix="ffx_fr60hz_test_")
    test_iso_path = os.path.join(temp_dir, "test_fr60hz.iso")
    try:
        report = stream_build_fr60hz_iso(PATH_ISO_FR, test_iso_path)
        if report["total_bytes"] != os.path.getsize(PATH_ISO_FR):
            raise AssertionError("La taille de l'ISO FR 60 Hz diffère de l'ISO FR source")

        verif = verify_built_fr60hz_iso(test_iso_path)
        if verif["verdict"] != "PASSED":
            raise AssertionError(f"Échec de vérification FR 60 Hz : {verif}")

        print(f"      -> ISO FR 60 Hz auditée ({verif['total_files']} fichiers, {len(verif['mips_patches_verified'])} patchs MIPS).")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def main():
    print("=" * 70)
    print("   LANCEMENT DE LA SUITE DE TESTS DU BUILDER FFX (v1.1 + BONUS)")
    print("=" * 70)

    start_time = time.time()
    test_mips_patcher()
    test_table17_patcher()
    test_lba_decoding()
    test_rebuild_plan()
    test_end_to_end_rebuild()
    test_mips_patcher_fr60hz()
    test_pnach_generator()
    test_end_to_end_fr60hz()

    total_time = time.time() - start_time
    print("=" * 70)
    print(f"   TOUS LES TESTS ONT RÉUSSI AVEC SUCCÈS en {total_time:.2f}s !")
    print("=" * 70)


if __name__ == "__main__":
    main()
