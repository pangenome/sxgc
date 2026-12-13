#!/usr/bin/env python3
"""Exactness test for the range-summary sweep heap.

The summary tracker's rr_len/rr_pos/rr_act transition must match the original
256-entry scalar scan for every run. Compile the standalone oracle against the
header and run 2.4 million randomized advances.
"""
from pathlib import Path
import subprocess
import tempfile

XSA = Path(__file__).resolve().parents[1]

with tempfile.TemporaryDirectory(prefix="xsa-range-sweep-") as tmp:
    binary = Path(tmp) / "range_summary_sweep"
    subprocess.run([
        "g++", "-O2", "-std=c++20", "-I", str(XSA / "runtime" / "bit6"),
        str(XSA / "tests" / "range_summary_sweep.cpp"), "-o", str(binary),
    ], check=True)
    subprocess.run([str(binary)], check=True)
