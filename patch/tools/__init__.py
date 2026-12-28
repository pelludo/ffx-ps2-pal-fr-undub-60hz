"""
FFX PAL FR Undub 60Hz - Tools Suite
Modules modulaires pour l'analyse LBA, le patch MIPS et la chirurgie de la Table 17.
"""

from .mips_patcher import (
    apply_mips_patches,
    parse_elf_pt_load,
    vaddr_to_offset,
    MIPS_PATCHES,
    MIPS_PATCHES_60HZ_ONLY,
    MIPS_PATCHES_FMV_NTSC_JP,
    EXPECTED_PATCHED_ELF_SHA256,
    EXPECTED_PATCHED_ELF_60HZ_ONLY_SHA256,
    EXPECTED_PCSX2_ELF_CRC,
    compute_pcsx2_elf_crc,
    render_fr60hz_pnach,
    generate_fr60hz_pnach,
)
from .table17_patcher import patch_table17, EXPECTED_PATCHED_T17_SHA256
from .lba_streamer import (
    SECTOR_SIZE,
    LBA_TABLE_START_SECTOR,
    LBA_TABLE_NUM_SECTORS,
    TOTAL_TABLE_ENTRIES,
    MAX_LBA_SECTOR,
    decode_lba_table,
    read_iso9660_root_entries,
    detect_movie_pairs,
    detect_voice_tables,
    build_rebuild_plan,
    stream_rebuild_iso,
    verify_built_iso,
    stream_build_fr60hz_iso,
    verify_built_fr60hz_iso,
)

__all__ = [
    "apply_mips_patches",
    "parse_elf_pt_load",
    "vaddr_to_offset",
    "MIPS_PATCHES",
    "MIPS_PATCHES_60HZ_ONLY",
    "MIPS_PATCHES_FMV_NTSC_JP",
    "EXPECTED_PATCHED_ELF_SHA256",
    "EXPECTED_PATCHED_ELF_60HZ_ONLY_SHA256",
    "EXPECTED_PCSX2_ELF_CRC",
    "compute_pcsx2_elf_crc",
    "render_fr60hz_pnach",
    "generate_fr60hz_pnach",
    "patch_table17",
    "EXPECTED_PATCHED_T17_SHA256",
    "SECTOR_SIZE",
    "LBA_TABLE_START_SECTOR",
    "LBA_TABLE_NUM_SECTORS",
    "TOTAL_TABLE_ENTRIES",
    "MAX_LBA_SECTOR",
    "decode_lba_table",
    "read_iso9660_root_entries",
    "detect_movie_pairs",
    "detect_voice_tables",
    "build_rebuild_plan",
    "stream_rebuild_iso",
    "verify_built_iso",
    "stream_build_fr60hz_iso",
    "verify_built_fr60hz_iso",
]
