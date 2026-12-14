#!/usr/bin/env python3
"""Direct summary seam regression: the codes.n fix must not move Wires bytes.

Usage: pfp_direct_summary_seam.py PATH/TO/TOOLS

The pinned hashes are the four whole-group Wires emitted by the pre-fix
pfp_rows (raw-byte apply_n) for this deterministic fixture.  The fixed
pfp_rows (CodeMap.n apply_n) must reproduce every byte, as must the band
manifest and all row shards.  The per-run composition tests live with the
range-native prototype; this test protects the canonical whole-group Wires.
"""
import hashlib
import os
from pathlib import Path
import random
import shutil
import subprocess as sp
import sys
import tempfile
from pfp_parse import run

_WIRES = {
    "summary.0": "1f51e1f14f568b92a4e23ef912a6474027093d9c42a9c1dae3ecaadae27f9fad",
    "summary.1": "329481ad3845ec9ec780273d6589aad9a6824e6af9ec2b7097abe469217733c4",
    "summary.2": "99d429125d28d1026c3095aa348e454728f4e3007ae4bde0d9c83da638f2ee13",
    "summary.3": "ce7f3be5ca3ee1881e454f8c3b745dadea699a8298dee5e75a73eefbbb6d23a3",
}

def main(tools):
    tools = Path(tools).resolve()
    text = (b"abcde" * 2000 + random.Random(99).randbytes(400000).replace(b"\xff", b"\x00")
            + b"Z" * 10000)
    with tempfile.TemporaryDirectory(prefix="xsa-direct-summary-seam-") as td:
        root = Path(td)
        raw = root / "raw"
        raw.write_bytes(text)
        cols = root / "cols"
        cols.mkdir()
        lanes = 4
        run([tools / "pfp_parse", raw, cols, lanes, 128 << 20, 128 << 20])
        run([tools / "stream_rank", "inverse", cols / "parse.u64", cols / "inverse",
             lanes, 128 << 20])
        run([tools / "pfp_parse", "vocab", raw, cols])
        out = root / "out"
        out.mkdir()
        env = dict(os.environ)
        env.pop("XSA_M20_LOOKUPS", None)
        env["XSA_PFP_ROW_FUNNEL"] = "direct"
        env["XSA_PFP_KEEP_COLUMNS"] = "1"
        pfp_rows = os.environ.get("XSA_PFP_ROWS", str(tools / "pfp_rows"))
        cmd = [pfp_rows, raw, cols, lanes, 128 << 20, 128 << 20,
               "--band-sinks", 4, "--band-sink-glob", out / "rows.%d",
               "--band-manifest", out / "bands.json",
               "--band-summary-glob", out / "summary.%d",
               "--band-summary-histogram", cols / "histogram"]
        p = sp.run([str(x) for x in cmd], capture_output=True, env=env, timeout=180)
        assert p.returncode == 0, p.stderr.decode()[-6000:]
        got = {}
        for name in sorted(_WIRES):
            path = out / name
            assert path.is_file(), path
            got[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        assert got == _WIRES, (got, _WIRES)
        for name in sorted(_WIRES):
            print(f"DIRECT_SUMMARY_WIRE_UNCHANGED {name} sha256={got[name]}")
        print("PASS direct summary seam: CodeMap.n preserves canonical whole-group Wires")

if __name__ == "__main__":
    main(sys.argv[1])
