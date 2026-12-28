#!/usr/bin/env python3
"""
tools/03_patch_elf.py
Étape 3 du projet FFX Undub PAL FR 60Hz (v1.0, outil d'audit historique).

Délègue la liste des 18 patchs MIPS et la validation PT_LOAD à
patch/tools/mips_patcher.py, puis génère le désassemblage Capstone
avant/après et le rapport work/reports/elf_patches.json.
"""

import os
import sys
import json
import capstone

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATCH_DIR = os.path.join(ROOT_DIR, "patch")
if PATCH_DIR not in sys.path:
    sys.path.insert(0, PATCH_DIR)

from tools.mips_patcher import (  # noqa: E402
    MIPS_PATCHES,
    apply_mips_patches,
    parse_elf_pt_load,
    vaddr_to_offset,
)

PATH_ELF_IN = "work/elf/FR_SCES_504.91"
PATH_ELF_OUT = "work/elf/SCES_504.91.patched"
PATH_REPORT = "work/reports/elf_patches.json"


def disassemble_snippet(cs, code_bytes, base_vaddr):
    return [
        f"0x{inst.address:08x}: {inst.mnemonic:7s} {inst.op_str}"
        for inst in cs.disasm(code_bytes, base_vaddr)
    ]


def main():
    print("=== DÉMARRAGE DE L'ÉTAPE 3 : DÉSASSEMBLAGE MIPS ET PATCH DE L'ELF ===")

    if not os.path.exists(PATH_ELF_IN):
        raise FileNotFoundError(f"Exécutable source introuvable à {PATH_ELF_IN}")

    with open(PATH_ELF_IN, "rb") as f:
        orig_elf = f.read()

    print(f"ELF source chargé : {len(orig_elf):,} octets.")
    segments = parse_elf_pt_load(orig_elf)
    patched_elf = apply_mips_patches(bytearray(orig_elf))

    cs = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS64 + capstone.CS_MODE_LITTLE_ENDIAN)
    patch_records = []

    for patch in MIPS_PATCHES:
        offset = vaddr_to_offset(segments, patch["vaddr"])
        vaddr = patch["vaddr"]
        sz = len(patch["original"])

        ctx_start = max(0, offset - 16)
        ctx_end = min(len(orig_elf), offset + sz + 16)
        base_va = vaddr - (offset - ctx_start)

        disasm_before = disassemble_snippet(cs, orig_elf[ctx_start:ctx_end], base_va)
        disasm_after = disassemble_snippet(cs, bytes(patched_elf[ctx_start:ctx_end]), base_va)

        print(f"  [OK] {patch['id']} @ {hex(offset)} (vaddr {hex(vaddr)})")
        patch_records.append({
            "id": patch["id"],
            "description": patch["description"],
            "vaddr": hex(vaddr),
            "file_offset": hex(offset),
            "bytes_before": patch["original"].hex(),
            "bytes_after": patch["patched"].hex(),
            "disasm_before": disasm_before,
            "disasm_after": disasm_after,
        })

    os.makedirs(os.path.dirname(PATH_ELF_OUT), exist_ok=True)
    with open(PATH_ELF_OUT, "wb") as f:
        f.write(patched_elf)
    print(f"\nExécutable patché enregistré sous : {PATH_ELF_OUT}")

    report = {
        "source_elf": PATH_ELF_IN,
        "patched_elf": PATH_ELF_OUT,
        "total_patches_applied": len(patch_records),
        "patches": patch_records,
    }

    os.makedirs(os.path.dirname(PATH_REPORT), exist_ok=True)
    with open(PATH_REPORT, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    print(f"Rapport d'audit enregistré sous : {PATH_REPORT}")
    print("\n=== ÉTAPE 3 TERMINÉE AVEC SUCCÈS ===")


if __name__ == "__main__":
    main()
