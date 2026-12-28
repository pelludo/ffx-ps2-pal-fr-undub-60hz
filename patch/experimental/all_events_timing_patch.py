#!/usr/bin/env python3
"""
patch/experimental/all_events_timing_patch.py
Script autonome créant une ISO expérimentale isolée à partir de la Build 11
en restaurant :
1. Les timings ATEL japonais (`WAIT`, `WAIT_F` 5/6 PAL, `WAIT >= 2` insérés), et
2. Les vitesses d'animation / synchronisation labiale natives JP (`0x5021` `setMotionSpeed2`
   et `0x504C` `setActorMotionSpeed`), en neutralisant/restaurant les accélérations PAL/EU,
sans modifier la Build 11 ni les scripts du pipeline principal.
"""

import argparse
import difflib
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
from typing import Any, Dict, List, Set, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from ffx_lzss1 import compress_lzss, compress_lzss_dp, decompress_lzss

SECTOR_SIZE = 2048
LBA_TABLE_START_SECTOR = 280
LBA_TABLE_NUM_SECTORS = 32
TOTAL_TABLE_ENTRIES = 16384
MAX_LBA_SECTOR = 0x3FFFFF

FR_EV01_BASE = 513
JP_EV01_BASE = 485
EV01_STRIDE = 18
MAX_ROOM_ID = 450
MAX_BYTECODE_FOR_DIFF = 500_000

DEFAULT_BASE_ISO = "build/ffx_fr_undub_60hz.iso"
DEFAULT_JP_ISO = "inputs/fx_ntsc_jp.iso"
DEFAULT_OUT_ISO = "build/ffx_fr_undub_60hz_exp_all_events.iso"
DEFAULT_REPORT = "work/reports/exp_all_events_retiming.json"

NOP6 = b"\x00" * 6


def _wait_insn(frames: int) -> bytes:
    """Encode l'instruction ATEL `PUSHII frames; CALL wait(0x0000)` (6 octets)."""
    return struct.pack("<BH", 0xAE, frames) + b"\xd8\x00\x00"


def _mspeed2_insn(speed: int) -> bytes:
    """Encode l'instruction ATEL `PUSHII speed; CALL setMotionSpeed2(0x5021)` (6 octets)."""
    if not (0 <= speed <= 32767):
        raise ValueError(f"Vitesse setMotionSpeed2 hors bornes : {speed}")
    return struct.pack("<BH", 0xAE, speed) + b"\xd8\x21\x50"


def _aspeed_insn(actor: int, speed: int) -> bytes:
    """Encode `PUSHII actor; PUSHII speed; CALL setActorMotionSpeed(0x504C)` (9 octets)."""
    if not (0 <= actor <= 32767) or not (0 <= speed <= 32767):
        raise ValueError(f"Arguments setActorMotionSpeed hors bornes : actor={actor}, speed={speed}")
    return struct.pack("<BHBH", 0xAE, actor, 0xAE, speed) + b"\xd8\x4c\x50"


def _nops(length: int) -> bytes:
    """Retourne une séquence constante de `length` octets NOP (0x00)."""
    return b"\x00" * length


def decode_lba_map(iso_path: str) -> Dict[int, Dict[str, int]]:
    """Lit et décode la table LBA au secteur 280."""
    if not os.path.exists(iso_path):
        raise FileNotFoundError(f"ISO introuvable : {iso_path}")

    with open(iso_path, "rb") as f:
        f.seek(0, os.SEEK_END)
        iso_size = f.tell()
        if iso_size % SECTOR_SIZE != 0:
            raise ValueError(f"Taille ISO non multiple de {SECTOR_SIZE} : {iso_size}")
        total_sectors = iso_size // SECTOR_SIZE

        f.seek(LBA_TABLE_START_SECTOR * SECTOR_SIZE)
        raw_table = f.read(LBA_TABLE_NUM_SECTORS * SECTOR_SIZE)
        if len(raw_table) != TOTAL_TABLE_ENTRIES * 4:
            raise ValueError("Table LBA tronquée au secteur 280")
        entries = struct.unpack(f"<{TOTAL_TABLE_ENTRIES}I", raw_table)

    valid_pts: List[Tuple[int, int, int, int, int]] = []
    for idx, val in enumerate(entries):
        sec = val & MAX_LBA_SECTOR
        flag = (val >> 22) & 0x3
        pad_bytes = ((val >> 24) & 0xFF) * 8
        if sec != 0 and flag != 2:
            valid_pts.append((idx, val, sec, flag, pad_bytes))

    out: Dict[int, Dict[str, int]] = {}
    for pos, (idx, val, sec, flag, pad_bytes) in enumerate(valid_pts):
        next_sec = valid_pts[pos + 1][2] if pos + 1 < len(valid_pts) else total_sectors
        allocated_bytes = (next_sec - sec) * SECTOR_SIZE
        if allocated_bytes <= 0 or pad_bytes >= allocated_bytes:
            raise ValueError(
                f"Plage LBA incohérente pour table {idx} ({iso_path}) : alloc={allocated_bytes}, pad={pad_bytes}"
            )
        out[idx] = {
            "table_index": idx,
            "raw_uint32": val,
            "start_sector": sec,
            "next_sector": next_sec,
            "flag": flag,
            "pad_bytes": pad_bytes,
            "allocated_bytes": allocated_bytes,
            "actual_size": allocated_bytes - pad_bytes,
        }
    return out


def parse_ev01_chunk0(ev01: bytes) -> Tuple[int, int, int, str, bytes]:
    """Extrait les bornes et le contenu du chunk 0 (script ATEL) d'un buffer EV01."""
    if len(ev01) < 0x80 or ev01[:4] != b"EV01":
        raise ValueError("En-tête EV01 invalide")
    offs = struct.unpack_from("<6I", ev01, 4)
    c0_off = offs[0]
    if c0_off < 0x40 or c0_off + 0x38 > len(ev01):
        raise ValueError(f"Offset chunk 0 invalide : 0x{c0_off:x}")

    pts = sorted(set([o for o in offs if 0 < o < len(ev01)] + [len(ev01)]))
    c0_end = pts[pts.index(c0_off) + 1]
    c0 = ev01[c0_off:c0_end]

    sid_rel = struct.unpack_from("<I", c0, 0x0C)[0]
    if sid_rel >= len(c0):
        raise ValueError(f"Offset scriptId hors limites : 0x{sid_rel:x}")
    sid = c0[sid_rel : sid_rel + 32].split(b"\x00", 1)[0].decode("ascii", errors="replace")

    code_len = struct.unpack_from("<I", c0, 0x00)[0]
    code_start = struct.unpack_from("<I", c0, 0x30)[0]
    code_abs = c0_off + code_start
    if code_start + code_len > len(c0):
        raise ValueError(f"Bytecode ATEL hors limites sur {sid}")
    return c0_off, code_abs, code_len, sid, c0


def _collect_jump_targets(c0: bytes) -> Set[int]:
    """Recense tous les points d'entrée de fonctions et cibles de sauts internes ATEL."""
    w_cnt = struct.unpack_from("<H", c0, 0x34)[0]
    targets: Set[int] = set()
    for wi in range(w_cnt):
        woff = struct.unpack_from("<I", c0, 0x38 + wi * 4)[0]
        fcnt = struct.unpack_from("<H", c0, woff + 0x08)[0]
        jcnt = struct.unpack_from("<H", c0, woff + 0x0A)[0]
        foff = struct.unpack_from("<I", c0, woff + 0x20)[0]
        joff = struct.unpack_from("<I", c0, woff + 0x24)[0]
        if fcnt > 0 and foff + fcnt * 4 <= len(c0):
            targets.update(struct.unpack_from(f"<{fcnt}I", c0, foff))
        if jcnt > 0 and joff + jcnt * 4 <= len(c0):
            targets.update(struct.unpack_from(f"<{jcnt}I", c0, joff))
    return targets


def _decode_pushf(raw: bytes, c0: bytes, rfo: int) -> float:
    """Décode la valeur flottante d'un opcode `PUSHF` (0xAF)."""
    arg = struct.unpack_from("<H", raw, 1)[0]
    if rfo + arg * 4 + 4 <= len(c0):
        return struct.unpack_from("<f", c0, rfo + arg * 4)[0]
    return float(arg)


def _group_motion_speed_tokens(
    base: List[Tuple[int, int, str, Any, str, bytes]],
    c0: bytes,
    rfo: int,
    targets: Set[int],
) -> List[Tuple[int, int, str, Any, str, bytes]]:
    """Regroupe en jetons atomiques les appels 0x5021/0x504C sans franchir de cible de saut."""
    out: List[Tuple[int, int, str, Any, str, bytes]] = []
    i = 0
    n = len(base)
    while i < n:
        if (
            i + 4 < n
            and base[i][2] == "OTHER"
            and base[i][5][0] == 0xAE
            and base[i + 1][5][0] == 0x9F
            and base[i + 2][5][0] == 0xAF
            and base[i + 3][5] == b"\x16"
            and base[i + 4][5] == b"\xd8\x4c\x50"
            and not any(base[i + k][0] in targets for k in (1, 2, 3, 4))
        ):
            raw = b"".join(base[i + k][5] for k in range(5))
            actor = struct.unpack_from("<H", base[i][5], 1)[0]
            var = struct.unpack_from("<H", base[i + 1][5], 1)[0]
            mul_val = _decode_pushf(base[i + 2][5], c0, rfo)
            out.append(
                (
                    base[i][0],
                    13,
                    "ASPEED_MUL",
                    (actor, var, mul_val),
                    f"ASPEED_MUL({actor},v{var},{mul_val:.4f})",
                    raw,
                )
            )
            i += 5
            continue

        if (
            i + 2 < n
            and base[i][2] == "OTHER"
            and base[i][5][0] == 0xAE
            and base[i + 1][5][0] in (0xAE, 0xAF, 0x9F)
            and base[i + 2][5] == b"\xd8\x4c\x50"
            and not any(base[i + k][0] in targets for k in (1, 2))
        ):
            raw = b"".join(base[i + k][5] for k in range(3))
            actor = struct.unpack_from("<H", base[i][5], 1)[0]
            op1 = base[i + 1][5][0]
            if op1 == 0xAF:
                fval = _decode_pushf(base[i + 1][5], c0, rfo)
                out.append(
                    (base[i][0], 9, "ASPEED_F", (actor, fval), f"ASPEED_F({actor},{fval:.4f})", raw)
                )
            elif op1 == 0xAE:
                ival = struct.unpack_from("<h", base[i + 1][5], 1)[0]
                out.append(
                    (base[i][0], 9, "ASPEED_I", (actor, ival), f"ASPEED_I({actor},{ival})", raw)
                )
            else:
                var = struct.unpack_from("<H", base[i + 1][5], 1)[0]
                out.append(
                    (base[i][0], 9, "ASPEED_VAR", (actor, var), f"ASPEED_VAR({actor},v{var})", raw)
                )
            i += 3
            continue

        if (
            i + 1 < n
            and base[i][2] == "OTHER"
            and base[i][5][0] == 0xAF
            and base[i + 1][5] == b"\xd8\x21\x50"
            and base[i + 1][0] not in targets
        ):
            raw = base[i][5] + base[i + 1][5]
            fval = _decode_pushf(base[i][5], c0, rfo)
            out.append((base[i][0], 6, "MSPEED2_F", fval, f"MSPEED2_F({fval:.4f})", raw))
            i += 2
            continue

        out.append(base[i])
        i += 1
    return out


def tokenize_atel(c0: bytes) -> List[Tuple[int, int, str, Any, str, bytes]]:
    """Tokenise le bytecode ATEL en isolant WAIT/WAIT_F/MSPEED2/ASPEED sans franchir de cible."""
    code_len = struct.unpack_from("<I", c0, 0x00)[0]
    code_start = struct.unpack_from("<I", c0, 0x30)[0]
    code = c0[code_start : code_start + code_len]
    targets = _collect_jump_targets(c0)

    w0 = struct.unpack_from("<I", c0, 0x38)[0]
    rio = struct.unpack_from("<I", c0, w0 + 0x18)[0]
    rfo = struct.unpack_from("<I", c0, w0 + 0x1C)[0]

    toks: List[Tuple[int, int, str, Any, str, bytes]] = []
    i = 0
    n = len(code)
    while i < n:
        op = code[i]
        # Ignore les drapeaux fenêtre de dialogue US/PAL 0x0256/0x0257 uniquement lors de l'alignement
        if (
            op == 0xAE
            and i + 6 <= n
            and code[i + 3 : i + 6] in (b"\xd8\x56\x02", b"\xd8\x57\x02")
            and (i + 3) not in targets
        ):
            i += 6
            continue

        if (
            op in (0xAE, 0xAD, 0xAF)
            and i + 6 <= n
            and code[i + 3 : i + 6] == b"\xd8\x00\x00"
            and (i + 3) not in targets
        ):
            arg = struct.unpack_from("<H", code, i + 1)[0]
            if op == 0xAE:
                v = struct.unpack("<h", struct.pack("<H", arg))[0]
                toks.append((i, 6, "WAIT", v, f"WAIT({v})", code[i : i + 6]))
            elif op == 0xAD and rio + arg * 4 + 4 <= len(c0):
                v = struct.unpack_from("<i", c0, rio + arg * 4)[0]
                toks.append((i, 6, "WAIT", v, f"WAIT({v})", code[i : i + 6]))
            elif op == 0xAF and rfo + arg * 4 + 4 <= len(c0):
                vf = struct.unpack_from("<f", c0, rfo + arg * 4)[0]
                toks.append((i, 6, "WAIT_F", vf, f"WAIT_F({vf:.2f})", code[i : i + 6]))
            else:
                toks.append((i, 6, "WAIT_UNK", arg, f"WAIT_UNK({arg})", code[i : i + 6]))
            i += 6
            continue

        if (
            op == 0xAE
            and i + 6 <= n
            and code[i + 3 : i + 6] == b"\xd8\x21\x50"
            and (i + 3) not in targets
        ):
            v = struct.unpack_from("<h", code, i + 1)[0]
            toks.append((i, 6, "MSPEED2", v, f"MSPEED2({v})", code[i : i + 6]))
            i += 6
            continue

        if op >= 0x80:
            if i + 3 > n:
                break
            arg = code[i + 1] | (code[i + 2] << 8)
            if op in (0xD8, 0xB5):
                s = f"CALL({arg:04x})"
            elif op == 0xAE:
                s = f"PUSHII({struct.unpack('<h', struct.pack('<H', arg))[0]})"
            elif op == 0xAD:
                val = struct.unpack_from("<i", c0, rio + arg * 4)[0] if rio + arg * 4 + 4 <= len(c0) else arg
                s = f"PUSHI({val})"
            elif op == 0xAF:
                valf = round(struct.unpack_from("<f", c0, rfo + arg * 4)[0], 2) if rfo + arg * 4 + 4 <= len(c0) else arg
                s = f"PUSHF({valf})"
            elif op in (0xB0, 0xD6, 0xD7):
                s = f"JMP_{op:02x}"
            else:
                s = f"OP_{op:02x}_{arg:04x}"
            toks.append((i, 3, "OTHER", None, s, code[i : i + 3]))
            i += 3
        else:
            toks.append((i, 1, "OTHER", None, f"OP_{op:02x}", code[i : i + 1]))
            i += 1

    return _group_motion_speed_tokens(toks, c0, rfo, targets)


def _split_by_worker_funcs(
    c0: bytes, toks: List[Tuple[int, int, str, Any, str, bytes]]
) -> List[List[Tuple[int, int, str, Any, str, bytes]]]:
    """Découpe la liste de jetons selon les points d'entrée de fonctions des workers."""
    w_cnt = struct.unpack_from("<H", c0, 0x34)[0]
    starts: Set[int] = set()
    for wi in range(w_cnt):
        woff = struct.unpack_from("<I", c0, 0x38 + wi * 4)[0]
        fcnt = struct.unpack_from("<H", c0, woff + 0x08)[0]
        foff = struct.unpack_from("<I", c0, woff + 0x20)[0]
        if fcnt > 0 and foff + fcnt * 4 <= len(c0):
            starts.update(struct.unpack_from(f"<{fcnt}I", c0, foff))

    funcs: List[List[Tuple[int, int, str, Any, str, bytes]]] = []
    cur: List[Tuple[int, int, str, Any, str, bytes]] = []
    for t in toks:
        if t[0] in starts and cur:
            funcs.append(cur)
            cur = []
        cur.append(t)
    if cur:
        funcs.append(cur)
    return funcs


_SIG_IGNORED_TYPES = frozenset(
    {"WAIT", "WAIT_F", "MSPEED2", "MSPEED2_F", "ASPEED_F", "ASPEED_I", "ASPEED_MUL", "ASPEED_VAR"}
)


def _func_sig(fn: List[Tuple[int, int, str, Any, str, bytes]]) -> str:
    """Empreinte structurelle d'une fonction en ignorant les réglages de timing/vitesse PAL."""
    ks = [t[4] for t in fn if t[2] not in _SIG_IGNORED_TYPES and t[4] != "CALL(024e)"]
    return hashlib.md5("\n".join(ks).encode("ascii")).hexdigest()


def _make_patch(
    tok: Tuple[int, int, str, Any, str, bytes],
    kind: str,
    fr_val: Any,
    jp_val: Any,
    replacement: bytes,
) -> Dict[str, Any]:
    """Construit et valide un descripteur de patch à longueur constante."""
    expected = tok[5]
    if len(expected) != len(replacement):
        raise ValueError(
            f"Longueur de patch incohérente ({kind} @0x{tok[0]:04x}) : {len(expected)} != {len(replacement)}"
        )
    return {
        "code_offset": tok[0],
        "kind": kind,
        "fr_val": fr_val,
        "jp_val": jp_val,
        "expected": expected,
        "replacement": replacement,
    }


def _motion_insert_patch(b: Tuple[int, int, str, Any, str, bytes]) -> Any:
    """Retourne un patch NOP de longueur constante si `b` est une surcouche PAL 0x5021/0x504C."""
    t_kind = b[2]
    val = b[3]
    if t_kind == "MSPEED2" and val == 307:
        return _make_patch(b, "mspeed_307", 307, 0, NOP6)
    if t_kind == "MSPEED2_F":
        return _make_patch(b, "ins_mspeed2_f", round(float(val), 4), 0, NOP6)
    if t_kind == "ASPEED_F":
        return _make_patch(b, "ins_aspeed_f", round(float(val[1]), 4), 0, _nops(9))
    if t_kind == "ASPEED_I" and val[1] == 256:
        return _make_patch(b, "ins_aspeed_i256", 256, 0, _nops(9))
    if t_kind == "ASPEED_MUL":
        return _make_patch(b, "ins_aspeed_mul", round(float(val[2]), 4), 0, _nops(13))
    if t_kind == "ASPEED_VAR":
        return _make_patch(b, "ins_aspeed_var", int(val[1]), 0, _nops(9))
    return None


def _wait_restore_patch(
    a: Tuple[int, int, str, Any, str, bytes],
    b: Tuple[int, int, str, Any, str, bytes],
) -> Any:
    """Retourne un patch de restauration WAIT/WAIT_F -> JP WAIT(int) s'il est nécessaire."""
    if a[2] == "WAIT" and isinstance(a[3], int) and 1 <= a[3] <= 32767 and b[2] in ("WAIT", "WAIT_F"):
        if b[2] == "WAIT_F" and abs(b[3] - a[3]) < 0.01:
            return None
        if b[2] == "WAIT" and b[3] == a[3]:
            return None
        kind = "rep_flt" if b[2] == "WAIT_F" else "rep_int"
        fr_val: Any = round(float(b[3]), 3) if b[2] == "WAIT_F" else int(b[3])
        return _make_patch(b, kind, fr_val, int(a[3]), _wait_insn(int(a[3])))
    return None


def _diff_token_slice(
    j_sub: List[Tuple[int, int, str, Any, str, bytes]],
    f_sub: List[Tuple[int, int, str, Any, str, bytes]],
) -> List[Dict[str, Any]]:
    """Diff deux séquences alignées de jetons ATEL et extrait tous les patchs sûrs."""
    sf = [x[4] for x in f_sub]
    sj = [x[4] for x in j_sub]
    if sf == sj:
        return []

    sm = difflib.SequenceMatcher(None, sj, sf, autojunk=False)
    patches: List[Dict[str, Any]] = []

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        jt = j_sub[i1:i2]
        ft = f_sub[j1:j2]

        if tag == "replace" and len(jt) == len(ft):
            for a, b in zip(jt, ft):
                wp = _wait_restore_patch(a, b)
                if wp is not None:
                    patches.append(wp)
                elif b[2] == "MSPEED2_F" and a[2] in ("MSPEED2", "MSPEED2_F"):
                    jp_speed = int(round(float(a[3])))
                    patches.append(
                        _make_patch(
                            b,
                            "rep_mspeed2_f",
                            round(float(b[3]), 4),
                            jp_speed,
                            _mspeed2_insn(jp_speed),
                        )
                    )
                elif b[2] == "ASPEED_F" and a[2] in ("ASPEED_I", "ASPEED_F") and a[3][0] == b[3][0]:
                    jp_speed = int(round(float(a[3][1])))
                    patches.append(
                        _make_patch(
                            b,
                            "rep_aspeed_f",
                            round(float(b[3][1]), 4),
                            jp_speed,
                            _aspeed_insn(int(a[3][0]), jp_speed),
                        )
                    )
        elif tag == "insert":
            if all(b[2] in ("WAIT", "WAIT_F") for b in ft):
                for b in ft:
                    v = b[3]
                    if v == 1 or v == 1.0:
                        continue
                    if v >= 2:
                        fr_val = round(float(v), 3) if b[2] == "WAIT_F" else int(v)
                        patches.append(_make_patch(b, "ins_ge2", fr_val, 0, NOP6))
            else:
                for b in ft:
                    mp = _motion_insert_patch(b)
                    if mp is not None:
                        patches.append(mp)
        elif tag == "replace":
            # Cas mixte (ex. stbv0100) où FR insère ASPEED_* à côté d'un WAIT modifié
            if not any(a[2].startswith("ASPEED_") for a in jt):
                for b in ft:
                    if b[2].startswith("ASPEED_"):
                        mp = _motion_insert_patch(b)
                        if mp is not None:
                            patches.append(mp)
                if len(jt) == 1 and jt[0][2] == "WAIT":
                    rem = [
                        b
                        for b in ft
                        if not (
                            b[2].startswith("ASPEED_")
                            or b[4] == "CALL(024e)"
                            or b[4] == "PUSHII(0)"
                        )
                    ]
                    if len(rem) == 1 and rem[0][2] in ("WAIT", "WAIT_F"):
                        wp = _wait_restore_patch(jt[0], rem[0])
                        if wp is not None:
                            patches.append(wp)

    return patches


def compute_room_patches(c0_fr: bytes, c0_jp: bytes) -> List[Dict[str, Any]]:
    """Calcule les patchs de retiming et de vitesse motion/lip-sync sûrs pour un EV01."""
    tf = tokenize_atel(c0_fr)
    tj = tokenize_atel(c0_jp)
    ff = _split_by_worker_funcs(c0_fr, tf)
    jf = _split_by_worker_funcs(c0_jp, tj)

    fsigs = [_func_sig(fn) for fn in ff]
    jsigs = [_func_sig(fn) for fn in jf]
    fsm = difflib.SequenceMatcher(None, jsigs, fsigs, autojunk=False)

    patches: List[Dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in fsm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                patches.extend(_diff_token_slice(jf[i1 + k], ff[j1 + k]))
        elif tag == "replace":
            if (i2 - i1) == 1 and (j2 - j1) == 1:
                patches.extend(_diff_token_slice(jf[i1], ff[j1]))
            else:
                jflat = [t for fn in jf[i1:i2] for t in fn]
                fflat = [t for fn in ff[j1:j2] for t in fn]
                patches.extend(_diff_token_slice(jflat, fflat))
        # tag == "insert" (fonctions International ajoutées) ou "delete" -> ignoré

    # Déduplication + validation stricte de non-chevauchement
    patches.sort(key=lambda p: p["code_offset"])
    deduped: List[Dict[str, Any]] = []
    for p in patches:
        if deduped and deduped[-1]["code_offset"] == p["code_offset"]:
            if deduped[-1]["replacement"] != p["replacement"]:
                raise ValueError(f"Patchs contradictoires @0x{p['code_offset']:04x}")
            continue
        if deduped:
            prev = deduped[-1]
            if prev["code_offset"] + len(prev["expected"]) > p["code_offset"]:
                raise ValueError(
                    f"Chevauchement de patchs : 0x{prev['code_offset']:04x}+{len(prev['expected'])} > 0x{p['code_offset']:04x}"
                )
        deduped.append(p)
    return deduped


def recompress_fitting(patched_ev01: bytes, orig_mode: int, allocated_bytes: int) -> Tuple[bytes, int, str]:
    """Recompresse patched_ev01 pour tenir strictement dans allocated_bytes (glouton puis DP)."""
    rc = compress_lzss(patched_ev01, mode=orig_mode)
    if len(rc) <= allocated_bytes:
        return rc, orig_mode, "greedy"

    rc_dp = compress_lzss_dp(patched_ev01, mode=orig_mode)
    if len(rc_dp) <= allocated_bytes:
        return rc_dp, orig_mode, "dp"

    alt_mode = 2 if orig_mode == 1 else 1
    rc_dp_alt = compress_lzss_dp(patched_ev01, mode=alt_mode)
    if len(rc_dp_alt) <= allocated_bytes:
        return rc_dp_alt, alt_mode, "dp_alt"

    raise ValueError(
        f"Débordement LZSS irréductible : min={min(len(rc), len(rc_dp), len(rc_dp_alt))} o > alloué {allocated_bytes} o"
    )


def _clone_iso(base_iso: str, out_iso: str) -> str:
    """Clone base_iso vers out_iso (CoW APFS via `cp -c` si disponible, sinon copie standard)."""
    os.makedirs(os.path.dirname(os.path.abspath(out_iso)), exist_ok=True)
    if os.path.exists(out_iso):
        os.remove(out_iso)

    try:
        subprocess.run(
            ["cp", "-c", base_iso, out_iso],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return "APFS CoW (cp -c)"
    except (subprocess.CalledProcessError, FileNotFoundError):
        shutil.copyfile(base_iso, out_iso)
        return "copie standard"


PATCH_KINDS = (
    "rep_int",
    "rep_flt",
    "ins_ge2",
    "mspeed_307",
    "ins_mspeed2_f",
    "rep_mspeed2_f",
    "ins_aspeed_f",
    "ins_aspeed_i256",
    "ins_aspeed_mul",
    "ins_aspeed_var",
    "rep_aspeed_f",
)


def _new_counts() -> Dict[str, int]:
    return {k: 0 for k in PATCH_KINDS}


def build_all_events_iso(base_iso: str, jp_iso: str, out_iso: str, report_path: str) -> None:
    """Audite, patche, recompile et vérifie tous les EV01 sur une ISO expérimentale isolée."""
    if os.path.abspath(base_iso) == os.path.abspath(out_iso):
        raise ValueError("base_iso et out_iso doivent être distincts")
    if os.path.abspath(jp_iso) == os.path.abspath(out_iso):
        raise ValueError("jp_iso et out_iso doivent être distincts")

    b11_map = decode_lba_map(base_iso)
    jp_map = decode_lba_map(jp_iso)

    rooms_scanned = 0
    rooms_skipped_huge: List[str] = []
    staged: List[Dict[str, Any]] = []
    totals = _new_counts()

    with open(base_iso, "rb") as f_base, open(jp_iso, "rb") as f_jp:
        for rid in range(MAX_ROOM_ID):
            tidx_fr = FR_EV01_BASE + rid * EV01_STRIDE
            tidx_jp = JP_EV01_BASE + rid * EV01_STRIDE
            ef = b11_map.get(tidx_fr)
            ej = jp_map.get(tidx_jp)
            if not ef or not ej or ef["flag"] != 1 or ej["flag"] != 1:
                continue

            f_base.seek(ef["start_sector"] * SECTOR_SIZE)
            rf = f_base.read(ef["actual_size"])
            f_jp.seek(ej["start_sector"] * SECTOR_SIZE)
            rj = f_jp.read(ej["actual_size"])
            if b"EV01" not in rf[:12] or b"EV01" not in rj[:12]:
                continue

            df = decompress_lzss(rf)
            dj = decompress_lzss(rj)
            if df[:4] != b"EV01" or dj[:4] != b"EV01":
                continue

            _, code_abs_f, code_len_f, sid_f, c0_f = parse_ev01_chunk0(df)
            _, _, code_len_j, sid_j, c0_j = parse_ev01_chunk0(dj)
            if sid_f != sid_j:
                continue

            rooms_scanned += 1
            bcf = c0_f[
                struct.unpack_from("<I", c0_f, 0x30)[0] : struct.unpack_from("<I", c0_f, 0x30)[0] + code_len_f
            ]
            bcj = c0_j[
                struct.unpack_from("<I", c0_j, 0x30)[0] : struct.unpack_from("<I", c0_j, 0x30)[0] + code_len_j
            ]
            if bcf == bcj:
                continue
            if code_len_f > MAX_BYTECODE_FOR_DIFF:
                rooms_skipped_huge.append(sid_f)
                continue

            patches = compute_room_patches(c0_f, c0_j)
            if not patches:
                continue

            buf = bytearray(df)
            counts = _new_counts()
            for p in patches:
                abs_off = code_abs_f + p["code_offset"]
                plen = len(p["expected"])
                if len(p["replacement"]) != plen:
                    raise ValueError(f"Longueur de remplacement invalide sur {sid_f} @0x{p['code_offset']:04x}")
                actual = bytes(buf[abs_off : abs_off + plen])
                if actual != p["expected"]:
                    raise ValueError(
                        f"Signature inattendue sur {sid_f} @0x{p['code_offset']:04x} : {actual.hex()} != {p['expected'].hex()}"
                    )
                buf[abs_off : abs_off + plen] = p["replacement"]
                counts[p["kind"]] += 1
                totals[p["kind"]] += 1

            patched_ev01 = bytes(buf)
            allocated_bytes = ef["allocated_bytes"]
            recomp, used_mode, encoder_name = recompress_fitting(patched_ev01, rf[0], allocated_bytes)

            aligned_size = (len(recomp) + 7) & ~7
            if allocated_bytes - aligned_size > 255 * 8:
                aligned_size = allocated_bytes - 255 * 8
            new_pad_bytes = allocated_bytes - aligned_size
            if new_pad_bytes % 8 != 0 or not (0 <= new_pad_bytes // 8 <= 255):
                raise ValueError(f"Padding invalide sur {sid_f} : {new_pad_bytes}")

            new_raw_u32 = ((new_pad_bytes // 8) << 24) | (ef["flag"] << 22) | ef["start_sector"]
            sector_payload = recomp + b"\x00" * (allocated_bytes - len(recomp))
            if len(sector_payload) != allocated_bytes:
                raise RuntimeError(f"Longueur payload invalide sur {sid_f}")

            staged.append(
                {
                    "rid": rid,
                    "sid": sid_f,
                    "table_index": tidx_fr,
                    "start_sector": ef["start_sector"],
                    "allocated_bytes": allocated_bytes,
                    "orig_raw_u32": ef["raw_uint32"],
                    "orig_actual_size": ef["actual_size"],
                    "orig_sha256": hashlib.sha256(rf).hexdigest(),
                    "orig_mode": rf[0],
                    "used_mode": used_mode,
                    "encoder": encoder_name,
                    "recomp_size": len(recomp),
                    "aligned_size": aligned_size,
                    "new_pad_bytes": new_pad_bytes,
                    "new_raw_u32": new_raw_u32,
                    "sector_payload": sector_payload,
                    "patched_ev01": patched_ev01,
                    "code_abs": code_abs_f,
                    "patches": patches,
                    "counts": counts,
                }
            )

    if not staged:
        raise RuntimeError("Aucune salle EV01 à patcher détectée")

    clone_mode = _clone_iso(base_iso, out_iso)

    with open(out_iso, "r+b") as f_out:
        for item in staged:
            f_out.seek(item["start_sector"] * SECTOR_SIZE)
            f_out.write(item["sector_payload"])
            f_out.seek(LBA_TABLE_START_SECTOR * SECTOR_SIZE + item["table_index"] * 4)
            f_out.write(struct.pack("<I", item["new_raw_u32"]))

    # Vérification stricte post-écriture sur out_iso ET immutabilité de base_iso
    out_map = decode_lba_map(out_iso)
    base_after_map = decode_lba_map(base_iso)

    report_rooms = []
    with open(out_iso, "rb") as f_out, open(base_iso, "rb") as f_base:
        for item in staged:
            tidx = item["table_index"]
            sid = item["sid"]

            oe = out_map[tidx]
            if oe["raw_uint32"] != item["new_raw_u32"]:
                raise RuntimeError(f"Entrée LBA incohérente dans out_iso pour {sid} (table {tidx})")

            f_out.seek(oe["start_sector"] * SECTOR_SIZE)
            disk_alloc = f_out.read(item["allocated_bytes"])
            if disk_alloc[item["aligned_size"] :] != b"\x00" * item["new_pad_bytes"]:
                raise RuntimeError(f"Bourrage 0x00 invalide dans out_iso pour {sid}")

            disk_actual = disk_alloc[: item["aligned_size"]]
            disk_ev01 = decompress_lzss(disk_actual)
            if disk_ev01 != item["patched_ev01"]:
                raise RuntimeError(f"Contenu EV01 relu incohérent pour {sid}")

            for p in item["patches"]:
                abs_off = item["code_abs"] + p["code_offset"]
                plen = len(p["expected"])
                if disk_ev01[abs_off : abs_off + plen] != p["replacement"]:
                    raise RuntimeError(f"Patch non vérifié sur {sid} @0x{p['code_offset']:04x}")

            be = base_after_map[tidx]
            f_base.seek(be["start_sector"] * SECTOR_SIZE)
            base_actual = f_base.read(be["actual_size"])
            if (
                be["raw_uint32"] != item["orig_raw_u32"]
                or hashlib.sha256(base_actual).hexdigest() != item["orig_sha256"]
            ):
                raise RuntimeError(f"L'ISO de base a été modifiée sur {sid} !")

            report_rooms.append(
                {
                    "rid": item["rid"],
                    "sid": sid,
                    "table_index": tidx,
                    "start_sector": item["start_sector"],
                    "allocated_bytes": item["allocated_bytes"],
                    "orig_actual_size": item["orig_actual_size"],
                    "patched_aligned_size": item["aligned_size"],
                    "recomp_stream_size": item["recomp_size"],
                    "pad_bytes": item["new_pad_bytes"],
                    "orig_mode": item["orig_mode"],
                    "used_mode": item["used_mode"],
                    "encoder": item["encoder"],
                    "patch_count": len(item["patches"]),
                    "counts": item["counts"],
                    "orig_sha256": item["orig_sha256"],
                    "patched_sha256": hashlib.sha256(disk_actual).hexdigest(),
                }
            )

    total_patches = sum(totals.values())
    report = {
        "base_iso": base_iso,
        "jp_iso": jp_iso,
        "output_iso": out_iso,
        "clone_mode": clone_mode,
        "rooms_scanned": rooms_scanned,
        "rooms_skipped_huge": rooms_skipped_huge,
        "rooms_patched": len(staged),
        "total_patches": total_patches,
        "totals_by_kind": totals,
        "rooms": sorted(report_rooms, key=lambda r: (-r["patch_count"], r["rid"])),
    }
    os.makedirs(os.path.dirname(os.path.abspath(report_path)), exist_ok=True)
    with open(report_path, "w", encoding="utf-8") as f_rep:
        json.dump(report, f_rep, indent=2, ensure_ascii=False)

    wait_total = totals["rep_int"] + totals["rep_flt"] + totals["ins_ge2"]
    motion_total = total_patches - wait_total
    print("=== BUILD EXPERIMENTALE TOUS EVENEMENTS EV01 + LIP-SYNC JP (ISOLÉE) ===")
    print(f"ISO base (intacte) : {base_iso}")
    print(f"ISO expérimentale  : {out_iso} ({clone_mode})")
    print(f"Salles EV01 lues   : {rooms_scanned} (exclues >500Ko : {rooms_skipped_huge})")
    print(f"Salles patchées    : {len(staged)}")
    print(
        f"Timings WAIT       : {wait_total} vérifiés "
        f"(rep_int={totals['rep_int']}, rep_flt={totals['rep_flt']}, ins_ge2={totals['ins_ge2']})"
    )
    print(
        f"Vitesses 0x5021/4C : {motion_total} vérifiés "
        f"(mspeed_307={totals['mspeed_307']}, ins_mspeed2_f={totals['ins_mspeed2_f']}, "
        f"rep_mspeed2_f={totals['rep_mspeed2_f']}, ins_aspeed_f={totals['ins_aspeed_f']}, "
        f"ins_aspeed_i256={totals['ins_aspeed_i256']}, ins_aspeed_mul={totals['ins_aspeed_mul']}, "
        f"ins_aspeed_var={totals['ins_aspeed_var']}, rep_aspeed_f={totals['rep_aspeed_f']})"
    )
    print(f"Total patchs ATEL  : {total_patches}")
    print(f"Rapport JSON       : {report_path}")
    print("[SUCCÈS] ISO expérimentale globale générée et vérifiée.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Génère une ISO expérimentale isolée avec retiming JP ATEL sur tous les EV01."
    )
    parser.add_argument("--base", default=DEFAULT_BASE_ISO, help="ISO Build 11 source (lecture seule)")
    parser.add_argument("--jp", default=DEFAULT_JP_ISO, help="ISO NTSC-J source (lecture seule)")
    parser.add_argument("--output", default=DEFAULT_OUT_ISO, help="ISO expérimentale de sortie")
    parser.add_argument("--report", default=DEFAULT_REPORT, help="Rapport JSON généré")
    args = parser.parse_args()
    build_all_events_iso(args.base, args.jp, args.output, args.report)


if __name__ == "__main__":
    main()
