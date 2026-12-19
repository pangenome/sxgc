#!/usr/bin/env python3
"""Fixture brute suffix-rank oracle vs current inverse parse ranks."""
import hashlib, json, struct, sys
from pathlib import Path

W = 8
def trigger(word):
    h = 1469598103934665603
    for b in word:
        h = ((h ^ b) * 1099511628211) & ((1 << 64) - 1)
    return h % 31 == 0

def main(raw_path, cols_dir):
    raw = Path(raw_path).read_bytes()
    n = len(raw)
    starts = [0] + [i for i in range(1, n - W + 1) if trigger(raw[i:i+W])]
    m = len(starts)
    parse = struct.unpack(f'<{m}Q', (Path(cols_dir) / 'parse.u64').read_bytes())
    inv = struct.unpack(f'<{m}Q', (Path(cols_dir) / 'inverse').read_bytes())
    order = sorted(range(m), key=lambda j: inv[j])
    poses = [starts[j] for j in order]
    # Brute raw byte-suffix order over phrase starts (fixture is small).
    brute = sorted(starts, key=lambda p: raw[p:])
    inv_perm = sorted(inv)
    out = {
        'raw_bytes': n,
        'occurrences': m,
        'inverse_is_permutation_1_to_m': inv_perm == list(range(1, m + 1)),
        'pfp_rank_order_matches_brute_byte_suffix_order': poses == brute,
        'rank_first_positions': poses[:8],
        'brute_first_positions': brute[:8],
    }
    print(json.dumps(out, indent=2))
    if not (out['inverse_is_permutation_1_to_m'] and out['pfp_rank_order_matches_brute_byte_suffix_order']):
        raise SystemExit(1)

if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
