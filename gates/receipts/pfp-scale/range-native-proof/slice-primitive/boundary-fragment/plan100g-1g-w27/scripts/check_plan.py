#!/usr/bin/env python3
"""Compare the W31 100 GB 1 GiB plan with the accepted M5 plan and record diffs.

Reads only; never modifies the M5 reference or the W31 work directory.
"""
import argparse
import hashlib
from pathlib import Path


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", type=Path, required=True)
    ap.add_argument("--expected", default="dfdc4285e1a160d4c976919d17fbb304118ea9dd0d62ea2b6db35e676d50b1c8")
    ap.add_argument("--reference", type=Path, default=Path("/mnt/nvme1n1/erikg/m5/100g-w64-L64/evidence/range-plan.txt"))
    ap.add_argument("--outdir", type=Path, required=True)
    a = ap.parse_args()
    a.outdir.mkdir(parents=True, exist_ok=True)
    plan_sha = sha256(a.plan)
    plan_size = a.plan.stat().st_size
    plan_lines = a.plan.read_text().splitlines()
    out = []
    out.append(f"W31 plan: {a.plan}")
    out.append(f"{plan_sha}  {a.plan}")
    out.append(f"size={plan_size}")
    out.append(f"{len(plan_lines)} {a.plan}")
    (a.outdir / "plan-sha256.txt").write_text("\n".join(out) + "\n")
    if a.reference.is_file():
        ref_sha = sha256(a.reference)
        ref_size = a.reference.stat().st_size
        ref_lines = a.reference.read_text().splitlines()
        d = []
        d.append(f"M5 reference plan: {a.reference}")
        d.append(f"{ref_sha}  {a.reference}")
        d.append(f"size={ref_size}")
        d.append(f"{len(ref_lines)} {a.reference}")
        d.append(f"W31 plan: {a.plan}")
        d.append(f"{plan_sha}  {a.plan}")
        d.append(f"size={plan_size}")
        d.append(f"{len(plan_lines)} {a.plan}")
        d.append(f"Expected M5 plan SHA: {a.expected}")
        d.append(f"M5 reference SHA matches expected: {ref_sha == a.expected}")
        d.append(f"W31 plan SHA matches expected: {plan_sha == a.expected}")
        same = ref_lines == plan_lines
        d.append(f"Byte-identical line sequence: {same}")
        if same:
            d.append("Result: EXACT PLAN PARITY (0 differing lines)")
        else:
            old_only = [x for x in ref_lines if x not in set(plan_lines)]
            new_only = [x for x in plan_lines if x not in set(ref_lines)]
            common = [x for x in ref_lines if x in set(plan_lines)]
            d.append("Header diff:")
            old_h = next((x for x in ref_lines if x.startswith("H ")), "")
            new_h = next((x for x in plan_lines if x.startswith("H ")), "")
            d.append(f"  M5 : {old_h}")
            d.append(f"  W31: {new_h}")
            d.append("diff summary (changed lines):")
            d.append(f"  old-only (M5): {len(old_only)}")
            d.append(f"  new-only (W31): {len(new_only)}")
            d.append(f"  common byte-identical lines: {len(common)}")
            d.append("First 6 differing lines (old -> new):")
            for i in range(min(6, max(len(ref_lines), len(plan_lines)))):
                o = ref_lines[i] if i < len(ref_lines) else ""
                n = plan_lines[i] if i < len(plan_lines) else ""
                if o != n:
                    d.append(f"{o}\t{n}")
            d.append("First 10 old-only lines:")
            d.extend(old_only[:10])
            d.append("First 10 new-only lines:")
            d.extend(new_only[:10])
        (a.outdir / "plan-diff-vs-m5.txt").write_text("\n".join(d) + "\n")
        print("\n".join(d[:12]))
    else:
        (a.outdir / "plan-diff-vs-m5.txt").write_text(
            f"M5 reference missing: {a.reference}\nW31 plan: {plan_sha} size={plan_size}\n")
        print(f"reference missing: {a.reference}")
        print(f"W31 plan: {plan_sha} size={plan_size}")


if __name__ == "__main__":
    main()
