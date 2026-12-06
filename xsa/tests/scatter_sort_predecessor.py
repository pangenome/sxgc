#!/usr/bin/env python3
"""Check every local-sweep predecessor, including keys whose lookahead crosses EOF.

Usage: python3 xsa/tests/scatter_sort_predecessor.py /path/to/bundled/scatter_sort
"""
import os
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile

sorter = Path(sys.argv[1]).resolve()
rng = random.Random(5729)
text = bytes(rng.randrange(65, 81) for _ in range(4096))
# Order-preserving on the present bytes, nonidentity, no present byte owns END.
remap = bytes((b - 64) % 256 for b in range(256))
order = sorted(range(len(text) + 1), key=lambda p: text[p:])
with tempfile.TemporaryDirectory(prefix="scatter-sort-predecessor-") as tmp:
    root = Path(tmp)
    (root / "text").write_bytes(text)
    (root / "remap").write_bytes(remap)
    # Same scatter/kernel as --tape-bands; separate columns for an independent
    # oracle, no consumer or minimum-size band handshake in this unit test.
    cmd = [sorter, "--corpus", root / "text", "--remap", root / "remap",
           "--scratch", root / "work", "--out", root / "sa", "--threads", "1",
           "--sample", "1024", "--subdiv-strategy=local", "--wave-run-cap=512",
           "--budget-bytes", "500000000", "--scratch-budget-bytes", "268435456",
           "--scratch-cap-gb", "0.01"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("XSA_")}
    env["XSA_SUBDIV_SCRATCH_MARGIN_BYTES"] = "1048576"
    run = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=60)
    assert run.returncode == 0, run.stderr
    assert "SS_SUBDIV_EXACT " in run.stderr, "local sweep not exercised"
    sa = (root / "sa").read_bytes()[48:]
    assert [p for (p,) in struct.iter_unpack("<Q", sa)] == order
    syms = (root / "sa.sym").read_bytes()
    assert len(syms) == len(order)
    wrong = sorted(len(text) - p for p, c in zip(order, syms)
                   if c != (remap[text[p - 1]] if p else 0))
    assert not wrong, (f"{len(wrong)} wrong predecessors; "
                       f"EOF distances {wrong[0]}..{wrong[-1]}; "
                       f"symbol-zero rows={syms.count(0)}")
    print(f"PASS rows={len(order)} symbol_zero_rows={syms.count(0)} wrong_predecessors=0")
