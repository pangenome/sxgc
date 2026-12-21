#!/usr/bin/env python3
"""Compare per-range Route artifacts between base and candidate default scratches."""
import hashlib, sys
from pathlib import Path

PATTERNS = ("full/range.*/chi", "full/range.*/tail", "fragments/frag.*")


def band(root):
    dirs = list(root.glob(".xsa-pfp-*/range-fragment-work/range-fragment"))
    assert len(dirs) >= 1, root
    return dirs[0]


def collect(rf):
    out = {}
    for pat in PATTERNS:
        files = sorted(rf.glob(pat))
        out[pat] = {str(p.relative_to(rf)): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in files if p.is_file()}
    return out


def main():
    base, cand = Path(sys.argv[1]), Path(sys.argv[2])
    b, c = collect(band(base)), collect(band(cand))
    ok = True
    for pat in PATTERNS:
        same = b[pat] == c[pat]
        agg = lambda d: hashlib.sha256(
            "".join(k + "=" + v + "\n" for k, v in sorted(d.items())).encode()).hexdigest()
        print(f"pattern={pat} files_base={len(b[pat])} files_cand={len(c[pat])} "
              f"identical={1 if same else 0} agg_base={agg(b[pat])[:16]} agg_cand={agg(c[pat])[:16]}")
        if not same:
            ok = False
            for k in sorted(set(b[pat]) | set(c[pat])):
                if b[pat].get(k) != c[pat].get(k):
                    print("  DIFF", k, b[pat].get(k), c[pat].get(k))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
