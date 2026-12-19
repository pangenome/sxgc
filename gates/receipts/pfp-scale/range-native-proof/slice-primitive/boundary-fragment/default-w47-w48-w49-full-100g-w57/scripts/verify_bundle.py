#!/usr/bin/env python3
"""Verify an installed xsa stage bundle against its MANIFEST.sha256."""
import argparse, hashlib, json
from pathlib import Path

def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--expected", required=True)
    ap.add_argument("--name", default="gated")
    a = ap.parse_args()
    mp = a.root / "MANIFEST.sha256"
    ms = sha256(mp)
    d = json.loads(mp.read_text())
    out = [
        f"bundle_name {a.name}",
        f"manifest_path {mp}",
        f"manifest_sha256 {ms}",
        f"expected_bundle {a.expected}",
        f"manifest_git {d.get('git')}",
        f"manifest_source_sha256 {d.get('source_sha256')}",
        f"manifest_version {d.get('package')}",
        f"features {json.dumps(d.get('features'), sort_keys=True)}",
    ]
    files = d.get("files", {})
    mismatches = []
    for name, expected in sorted(files.items()):
        p = a.root / name
        if not p.is_file():
            mismatches.append(f"missing {name}")
            continue
        got = sha256(p)
        if got != expected:
            mismatches.append(f"{name} got={got} expected={expected}")
    out.append(f"files_checked {len(files)}")
    out.append(f"mismatches {mismatches}")
    out.append(f"manifest_matches_expected {ms == a.expected}")
    for name, expected in sorted(files.items()):
        out.append(f"stage {name} {expected}")
    print("\n".join(out))
    if mismatches or ms != a.expected:
        raise SystemExit(1)

if __name__ == "__main__":
    main()
