#!/usr/bin/env python3
"""
patch/experimental/ffx_lzss1.py
Codec LZSS Type 1 (0x01) et Type 2 (0x02) de Final Fantasy X PS2 en Python pur,
avec recompression gloutonne rapide et encodeur exact par programmation dynamique (DP).
"""

import struct
from typing import Dict, List, Optional, Tuple


def decompress_lzss(src: bytes) -> bytes:
    """Décompresse un flux FFX LZSS Type 1 (0x01) ou Type 2 (0x02)."""
    if len(src) < 5:
        raise ValueError(f"Flux LZSS trop court : {len(src)} octets")
    mode = src[0]
    if mode not in (1, 2):
        raise ValueError(f"Type de compression inattendu : 0x{mode:02x} (attendu 0x01 ou 0x02)")

    uncomp_sz = struct.unpack_from("<I", src, 1)[0]
    p = 5
    out = bytearray()

    while p < len(src) and len(out) < uncomp_sz:
        b = src[p]
        p += 1
        if b == 0:
            break
        if b < 0x7E:
            if p + b > len(src):
                raise ValueError(f"Copie littérale hors limites à l'offset {p} ({b} octets)")
            out.extend(src[p : p + b])
            p += b
        elif b == 0x7E:
            if p + 2 > len(src):
                raise ValueError(f"Commande RLE 0x7E tronquée à l'offset {p}")
            cnt = src[p] + 4
            val = src[p + 1]
            p += 2
            out.extend(bytes([val]) * cnt)
        elif b == 0x7F:
            if p + 3 > len(src):
                raise ValueError(f"Commande RLE 0x7F tronquée à l'offset {p}")
            cnt = src[p] | (src[p + 1] << 8)
            val = src[p + 2]
            p += 3
            out.extend(bytes([val]) * cnt)
        else:
            if p >= len(src):
                raise ValueError(f"Référence arrière tronquée à l'offset {p}")
            b2 = src[p]
            p += 1
            if mode == 1:
                length = ((b >> 3) & 0x0F) + 3
                dist = (((b & 0x07) << 8) | b2) + 1
            else:
                length = ((b >> 4) & 0x07) + 3
                dist = (((b & 0x0F) << 8) | b2) + 1
            for _ in range(length):
                out.append(out[-dist] if dist <= len(out) else 0)

    if len(out) != uncomp_sz:
        raise ValueError(
            f"Taille décompressée incohérente (mode={mode}) : {len(out)} octets obtenus (attendu {uncomp_sz})"
        )
    return bytes(out)


def compress_lzss(data: bytes, mode: int = 1) -> bytes:
    """Compresse des données au format FFX LZSS Type 1 ou Type 2 (glouton) avec contrôle round-trip."""
    if mode not in (1, 2):
        raise ValueError(f"Mode LZSS invalide : {mode}")

    n = len(data)
    max_len = 18 if mode == 1 else 10
    max_dist = 2048 if mode == 1 else 4096
    len_shift = 3 if mode == 1 else 4
    dist_mask = 0x07 if mode == 1 else 0x0F

    out = bytearray()
    out.append(mode)
    out.extend(struct.pack("<I", n))

    head: Dict[bytes, List[int]] = {}
    i = 0
    lit_start = 0

    def flush_lits(end: int) -> None:
        nonlocal lit_start
        while lit_start < end:
            chunk = min(end - lit_start, 0x7D)
            out.append(chunk)
            out.extend(data[lit_start : lit_start + chunk])
            lit_start += chunk

    while i < n:
        rle_len = 1
        b0 = data[i]
        rle_max = min(65535, n - i)
        while rle_len < rle_max and data[i + rle_len] == b0:
            rle_len += 1

        best_len = 0
        best_dist = 0
        if i + 3 <= n:
            key = data[i : i + 3]
            positions = head.get(key)
            if positions:
                lim = min(max_len, n - i)
                for pos in reversed(positions[-64:]):
                    dist = i - pos
                    if dist > max_dist:
                        break
                    ml = 3
                    while ml < lim and data[pos + ml] == data[i + ml]:
                        ml += 1
                    if ml > best_len:
                        best_len = ml
                        best_dist = dist
                        if ml == max_len:
                            break

        use_rle = (rle_len >= 4) and (
            rle_len > best_len or (rle_len == best_len and rle_len > max_len)
        )
        if use_rle:
            flush_lits(i)
            for k in range(i, min(i + rle_len, n - 2)):
                head.setdefault(data[k : k + 3], []).append(k)
            if rle_len <= 259:
                out.append(0x7E)
                out.append(rle_len - 4)
                out.append(b0)
            else:
                out.append(0x7F)
                out.extend(struct.pack("<H", rle_len))
                out.append(b0)
            i += rle_len
            lit_start = i
        elif best_len >= 3:
            flush_lits(i)
            for k in range(i, min(i + best_len, n - 2)):
                head.setdefault(data[k : k + 3], []).append(k)
            d = best_dist - 1
            out.append(0x80 | ((best_len - 3) << len_shift) | ((d >> 8) & dist_mask))
            out.append(d & 0xFF)
            i += best_len
            lit_start = i
        else:
            if i + 3 <= n:
                head.setdefault(data[i : i + 3], []).append(i)
            i += 1

    flush_lits(n)
    out.append(0x00)

    compressed = bytes(out)
    if decompress_lzss(compressed) != data:
        raise RuntimeError(f"Échec du contrôle round-trip compress_lzss (mode={mode})")
    return compressed


def compress_lzss_dp(data: bytes, mode: int = 2) -> bytes:
    """Compresse des données au format FFX LZSS par programmation dynamique (taille minimale)."""
    if mode not in (1, 2):
        raise ValueError(f"Mode LZSS invalide : {mode}")

    n = len(data)
    max_len = 18 if mode == 1 else 10
    max_dist = 2048 if mode == 1 else 4096
    len_shift = 3 if mode == 1 else 4
    dist_mask = 0x07 if mode == 1 else 0x0F

    head: Dict[bytes, List[int]] = {}
    matches: List[Optional[Tuple[int, int]]] = [None] * n
    for i in range(n):
        if i + 3 <= n:
            key = data[i : i + 3]
            lst = head.get(key)
            if lst:
                bl = 0
                bd = 0
                lim = min(max_len, n - i)
                for p in reversed(lst):
                    d = i - p
                    if d > max_dist:
                        break
                    ml = 3
                    while ml < lim and data[p + ml] == data[i + ml]:
                        ml += 1
                    if ml > bl:
                        bl = ml
                        bd = d
                        if ml == max_len:
                            break
                if bl >= 3:
                    matches[i] = (bl, bd)
                if len(lst) > 512:
                    lst[:] = lst[-256:]
            head.setdefault(key, []).append(i)

    rle = [1] * n
    for i in range(n - 2, -1, -1):
        if data[i] == data[i + 1]:
            rle[i] = min(65535, rle[i + 1] + 1)

    inf = 10**9
    cost = [inf] * (n + 1)
    choice: List[Optional[Tuple]] = [None] * n
    cost[n] = 0

    for i in range(n - 1, -1, -1):
        best_c = inf
        best_ch = None

        rl = rle[i]
        if rl >= 4:
            c = (3 if rl <= 259 else 4) + cost[i + rl]
            if c < best_c:
                best_c = c
                best_ch = ("RLE", rl)
            if rl > 259:
                c2 = 3 + cost[i + 259]
                if c2 < best_c:
                    best_c = c2
                    best_ch = ("RLE", 259)

        m = matches[i]
        if m is not None:
            bl, bd = m
            for ml in range(bl, 2, -1):
                c = 2 + cost[i + ml]
                if c < best_c:
                    best_c = c
                    best_ch = ("LZ", ml, bd)

        max_lit = min(0x7D, n - i)
        for ll in range(1, min(25, max_lit + 1)):
            c = 1 + ll + cost[i + ll]
            if c < best_c:
                best_c = c
                best_ch = ("LIT", ll)
        if max_lit > 24:
            c = 1 + max_lit + cost[i + max_lit]
            if c < best_c:
                best_c = c
                best_ch = ("LIT", max_lit)

        cost[i] = best_c
        choice[i] = best_ch

    out = bytearray([mode]) + bytearray(struct.pack("<I", n))
    i = 0
    lit_buf = bytearray()

    def flush_lit_buf() -> None:
        p = 0
        while p < len(lit_buf):
            ck = min(len(lit_buf) - p, 0x7D)
            out.append(ck)
            out.extend(lit_buf[p : p + ck])
            p += ck
        lit_buf.clear()

    while i < n:
        ch = choice[i]
        if ch is None:
            raise RuntimeError(f"Choix DP manquant à l'offset {i}")
        if ch[0] == "LIT":
            ll = ch[1]
            lit_buf.extend(data[i : i + ll])
            i += ll
        elif ch[0] == "RLE":
            flush_lit_buf()
            rl = ch[1]
            if rl <= 259:
                out.append(0x7E)
                out.append(rl - 4)
                out.append(data[i])
            else:
                out.append(0x7F)
                out.extend(struct.pack("<H", rl))
                out.append(data[i])
            i += rl
        else:
            flush_lit_buf()
            _, ml, bd = ch
            d = bd - 1
            out.append(0x80 | ((ml - 3) << len_shift) | ((d >> 8) & dist_mask))
            out.append(d & 0xFF)
            i += ml

    flush_lit_buf()
    out.append(0x00)

    compressed = bytes(out)
    if decompress_lzss(compressed) != data:
        raise RuntimeError(f"Échec du contrôle round-trip compress_lzss_dp (mode={mode})")
    return compressed


def decompress_lzss1(src: bytes) -> bytes:
    """Alias rétrocompatible de decompress_lzss pour Flux Type 1."""
    if len(src) >= 1 and src[0] != 0x01:
        raise ValueError(f"Type de compression inattendu : 0x{src[0]:02x} (attendu 0x01)")
    return decompress_lzss(src)


def compress_lzss1(data: bytes) -> bytes:
    """Alias rétrocompatible de compress_lzss(data, mode=1)."""
    return compress_lzss(data, mode=1)
