#!/usr/bin/env python3
"""
patch/tools/table17_patcher.py
Reconstruction complète de la Table 17 (FILE_00016.bin / descripteurs de voix FFX)
pour les 42 banques (0 à 41).

Règles de sécurité :
1. L'exécutable EE FR_SCES_504.91 alloue dynamiquement max(taille_fichier, 32 768) octets
   pour la Table 17 et résout 100 % des pointeurs dynamiquement (aucun offset figé).
2. Toutes les banques 0..41 sont reconstruites avec les descripteurs japonais exacts,
   à l'exception de la Banque 21 (correspondant à la Table 81 absente en PAL FR),
   qui est maintenue vide (n_sub = 0).
3. Chaque pointeur uint16 est recalculé séquentiellement et la taille finale est
   alignée sur un multiple de 8 octets (<= 65 535 octets).
"""

import struct
import hashlib
from typing import List, Tuple

EXPECTED_PATCHED_T17_SHA256 = "0c4e3f36729162d4242256ef6a5951731a02daf79c6a077d46d4bdff638cd5e5"
MAX_UINT16_OFFSET = 0xFFFF


def _parse_table17_banks(data: bytes) -> List[Tuple[int, List[bytes]]]:
    """Parse les 42 banques et leurs sous-banques depuis un binaire Table 17."""
    if len(data) < 4:
        raise ValueError(f"Table 17 trop courte ({len(data)} octets)")

    count = struct.unpack_from("<H", data, 0)[0]
    if count != 42:
        raise ValueError(f"Nombre de banques invalide dans Table 17 : {count} (attendu: 42)")

    hdr_end = 2 + count * 2
    if len(data) < hdr_end:
        raise ValueError("En-tête Table 17 tronqué")

    bank_offsets = struct.unpack_from(f"<{count}H", data, 2)

    parsed_headers: List[Tuple[int, Tuple[int, ...]]] = []
    first_sub_ptrs: List[int | None] = []
    for b in range(count):
        b_off = bank_offsets[b]
        if b_off + 2 > len(data):
            raise ValueError(f"Offset en-tête banque {b} hors limites : {b_off}")
        n_sub = struct.unpack_from("<H", data, b_off)[0]
        subs_end = b_off + 2 + n_sub * 2
        if subs_end > len(data):
            raise ValueError(f"Table des sous-banques hors limites pour banque {b}")
        subs = struct.unpack_from(f"<{n_sub}H", data, b_off + 2)
        parsed_headers.append((n_sub, subs))
        first_sub_ptrs.append(subs[0] if n_sub > 0 else None)

    banks: List[Tuple[int, List[bytes]]] = []
    for b in range(count):
        n_sub, subs = parsed_headers[b]
        if n_sub == 0:
            banks.append((0, []))
            continue

        data_end = len(data)
        for nb in range(b + 1, count):
            if first_sub_ptrs[nb] is not None:
                data_end = first_sub_ptrs[nb]
                break

        sub_payloads: List[bytes] = []
        for i in range(n_sub):
            s = subs[i]
            e = subs[i + 1] if i + 1 < n_sub else data_end
            if not (0 <= s <= e <= len(data)):
                raise ValueError(f"Plage sous-banque invalide (banque {b}, sub {i}): {s}..{e}")
            sub_payloads.append(data[s:e])

        banks.append((n_sub, sub_payloads))

    return banks


def patch_table17(fr_t17_bytes: bytes, jp_t17_bytes: bytes, verify_hash: bool = True) -> bytes:
    """
    Reconstruit intégralement la Table 17 à partir des 42 banques japonaises,
    en maintenant la Banque 21 vide (n_sub = 0) pour préserver l'alignement
    avec la Table 81 absente en PAL FR.
    """
    _parse_table17_banks(fr_t17_bytes)  # Validation structurelle de la source FR
    jp_banks = _parse_table17_banks(jp_t17_bytes)

    num_banks = len(jp_banks)

    # Remplacer la Banque 21 (Table 81 vide en PAL FR) par une banque vide
    rebuilt_banks: List[List[bytes]] = []
    for b, (n_sub, payloads) in enumerate(jp_banks):
        if b == 21:
            rebuilt_banks.append([])
        else:
            rebuilt_banks.append(payloads)

    # 1. Calcul des offsets des en-têtes de banques
    curr = 2 + num_banks * 2
    new_bank_offsets: List[int] = []
    for payloads in rebuilt_banks:
        new_bank_offsets.append(curr)
        curr += 2 + len(payloads) * 2

    data_start = curr

    # 2. Sérialisation des données de sous-banques et calcul des pointeurs
    data_buf = bytearray()
    new_sub_ptrs: List[List[int]] = []
    for payloads in rebuilt_banks:
        ptrs: List[int] = []
        for p in payloads:
            if curr > MAX_UINT16_OFFSET:
                raise ValueError(f"Débordement pointeur uint16 dans Table 17 : {curr}")
            ptrs.append(curr)
            data_buf.extend(p)
            curr += len(p)
        new_sub_ptrs.append(ptrs)

    # Alignement multiple de 8 octets requis par le format LBA FFX
    pad_len = (8 - (curr % 8)) % 8
    data_buf.extend(b"\x00" * pad_len)
    total_len = curr + pad_len

    if total_len > MAX_UINT16_OFFSET:
        raise ValueError(f"Taille finale de Table 17 dépasse 65 535 octets : {total_len}")
    if total_len % 8 != 0:
        raise ValueError(f"Taille finale de Table 17 non multiple de 8 : {total_len}")

    # 3. Assemblage final
    out = bytearray(total_len)
    struct.pack_into("<H", out, 0, num_banks)
    struct.pack_into(f"<{num_banks}H", out, 2, *new_bank_offsets)

    for b, ptrs in enumerate(new_sub_ptrs):
        b_off = new_bank_offsets[b]
        struct.pack_into("<H", out, b_off, len(ptrs))
        if ptrs:
            struct.pack_into(f"<{len(ptrs)}H", out, b_off + 2, *ptrs)

    out[data_start : data_start + len(data_buf)] = data_buf

    # 4. Validations post-reconstruction sur toutes les banques
    out_bytes = bytes(out)
    parsed_out = _parse_table17_banks(out_bytes)
    if len(parsed_out[21][1]) != 0:
        raise ValueError("La Banque 21 doit rester vide (n_sub = 0)")

    for b in range(num_banks):
        if b == 21:
            continue
        out_subs = parsed_out[b][1]
        jp_subs = jp_banks[b][1]
        if b == num_banks - 1 and pad_len > 0 and out_subs and jp_subs:
            if out_subs[:-1] != jp_subs[:-1]:
                raise ValueError(f"Discordance des sous-banques reconstruites pour la banque {b}")
            exp_last = jp_subs[-1]
            if out_subs[-1][: len(exp_last)] != exp_last or out_subs[-1][len(exp_last) :] != b"\x00" * pad_len:
                raise ValueError(f"Discordance de la dernière sous-banque (banque {b}) ou du bourrage final")
        elif out_subs != jp_subs:
            raise ValueError(f"Discordance des sous-banques reconstruites pour la banque {b}")

    # Vérification du clip 4 de Tidus (Banque 1, sous-banque 2, mot 8 = secteur 99)
    b1_off = new_bank_offsets[1]
    sub2_ptr = struct.unpack_from("<H", out_bytes, b1_off + 2 + 2 * 2)[0]
    tidus_clip4 = struct.unpack_from("<H", out_bytes, sub2_ptr + 8 * 2)[0]
    if tidus_clip4 != 99:
        raise ValueError(f"Secteur du clip autographe de Tidus incorrect : {tidus_clip4} (attendu: 99)")

    if verify_hash:
        actual_hash = hashlib.sha256(out_bytes).hexdigest()
        if actual_hash != EXPECTED_PATCHED_T17_SHA256:
            raise ValueError(
                f"Hash SHA-256 de Table 17 inattendu : {actual_hash} "
                f"(attendu: {EXPECTED_PATCHED_T17_SHA256})"
            )

    return out_bytes
