#!/usr/bin/env python3
"""Compare exact range-fragment artifacts between a base and candidate workdir."""
import argparse, os, sys

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--cand", required=True)
    ap.add_argument("--ranges", type=int, required=True)
    a = ap.parse_args()
    rels = ["range-plan.txt", "ranges.txt"]
    for g in range(a.ranges):
        rels += [f"fragments/frag.{g}", f"full/range.{g}/chi", f"full/range.{g}/tail",
                 f"wires/local.{g}", f"carries/carry.{g}"]
    for st in ("state/m1-direct.ckpt", "state/m1-direct.dir"):
        if os.path.exists(os.path.join(a.base, st)):
            rels.append(st)
    bad = []
    for r in rels:
        pb, pc = os.path.join(a.base, r), os.path.join(a.cand, r)
        if not (os.path.isfile(pb) and os.path.isfile(pc)):
            bad.append((r, "missing"))
            continue
        with open(pb, "rb") as fb, open(pc, "rb") as fc:
            if fb.read() != fc.read():
                bad.append((r, "diff"))
    print(f"ARTIFACT_PARITY ranges={a.ranges} compared={len(rels)} mismatches={len(bad)}")
    if bad:
        print("MISMATCHES", bad[:10])
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
