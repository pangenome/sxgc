#!/usr/bin/env python3
"""Differential small-fixture test for the shared byte PFP chain (W10 Phase A).

Usage: pfp_byte_chain.py PATH/TO/xsa

Runs the product `xsa build` byte path on two deterministic small fixtures and
checks the container pins and PFP census/leaf/lift stream against the
pre-refactor binary (main c4da61e7), so the shared recursive PFP chain
orchestration keeps byte output and journals exact:

  * leaf fixture: a 4 KiB non-repetitive block whose census stays `descend=0`
    at level 1 and sorts P1 directly with `stream_rank inverse`;
  * recursive fixture: a repeated 32 KiB block that descends P1=12,725 ->
    P2=349 -> P3=12, then lifts both levels; both a 256M and a 48M grant must
    publish the same container bytes, and a 1M grant must fail closed at P3.

No accepted asset is modified; scratch lives in a temporary directory.
"""
from __future__ import annotations

import hashlib
import struct
import subprocess
import sys
import tempfile
from hashlib import shake_256
from pathlib import Path

xsa = Path(sys.argv[1]).resolve()

LEAF_SHA256 = "4f19c14c87ddb5df6193e8adfc71fa8b4c61e7c438957c2f7fe062506a52e6e7"
RECURSIVE_SHA256 = "9bb2dbe23724941a8d727cc6c2de0f2f3843106a311a26b60d69117679c51f46"


def write_xsep(path: Path, starts: list[int], corpus_bytes: int) -> None:
    anchors = starts[::64]
    out = bytearray(
        struct.pack("<4sIIIQQQQ", b"XSEP", 1, 1, 64, len(starts), corpus_bytes, len(anchors), 0)
    )
    prev = 0
    for start in starts:
        out += struct.pack("<I", start - prev)
        prev = start
    for anchor in anchors:
        out += struct.pack("<Q", anchor)
    path.write_bytes(bytes(out))


def build(root: Path, out: Path, scratch: Path, memory: str, tag: str):
    cmd = [
        str(xsa), "build", str(root / "raw"), "--docs-map", str(root),
        "-T", str(scratch), "-o", str(out), "-j", "1", "-v", "-m", memory,
    ]
    return subprocess.run(cmd, capture_output=True, timeout=120)


def run_ok(root: Path, out: Path, scratch: Path, memory: str, tag: str) -> str:
    for stale in (out, out.with_suffix(".partial")):
        if stale.exists():
            stale.unlink()
    if scratch.exists():
        import shutil
        shutil.rmtree(scratch)
    scratch.mkdir(parents=True)
    proc = build(root, out, scratch, memory, tag)
    assert proc.returncode == 0, (tag, proc.stderr[-2000:])
    assert out.is_file(), tag
    return hashlib.sha256(out.read_bytes()).hexdigest()


def diagnostic_lines(proc) -> list[str]:
    return [
        line
        for line in proc.stderr.decode(errors="replace").splitlines()
        if line.startswith(("PFP_CENSUS", "PFP_LEAF", "PFP_LIFT lower="))
    ]


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="xsa-pfp-byte-chain-") as tmp:
        base = Path(tmp)

        leaf = base / "leaf"
        leaf.mkdir()
        block = shake_256(b"w10-leaf-a").digest(32768).replace(b"\xff", b"\x00")
        leaf_raw = block[:4096]
        (leaf / "raw").write_bytes(leaf_raw)
        write_xsep(leaf / "seps.bin", [0, 2048], len(leaf_raw))
        scratch = base / "leaf_scratch"
        scratch.mkdir()
        out = base / "leaf.sxi2"
        proc = build(leaf, out, scratch, "256M", "leaf")
        assert proc.returncode == 0, proc.stderr[-2000:]
        leaf_sha = hashlib.sha256(out.read_bytes()).hexdigest()
        assert leaf_sha == LEAF_SHA256, (leaf_sha, LEAF_SHA256)
        lines = diagnostic_lines(proc)
        assert any(l.startswith("PFP_CENSUS level=1 lower=128 upper=7 words=7 owned=128") and l.endswith("descend=0") for l in lines), lines
        assert any(l.startswith("PFP_LEAF level=1 symbols=128 alphabet=128") for l in lines), lines
        assert not any(l.startswith("PFP_LIFT lower=") for l in lines), lines

        rec = base / "recursive"
        rec.mkdir()
        rec_block = shake_256(b"xsa-pfp-level-lift").digest(32768).replace(b"\xff", b"\x00")
        rec_raw = rec_block * 12 + rec_block[:117]
        (rec / "raw").write_bytes(rec_raw)
        write_xsep(rec / "seps.bin", [0, len(rec_raw) // 2 - 117], len(rec_raw))
        pins = []
        for memory in ("256M", "48M"):
            scratch = base / f"rec_scratch_{memory}"
            scratch.mkdir()
            out = base / f"rec_{memory}.sxi2"
            proc = build(rec, out, scratch, memory, f"rec_{memory}")
            assert proc.returncode == 0, proc.stderr[-2000:]
            sha = hashlib.sha256(out.read_bytes()).hexdigest()
            assert sha == RECURSIVE_SHA256, (memory, sha, RECURSIVE_SHA256)
            pins.append(sha)
            lines = diagnostic_lines(proc)
            assert any(l.startswith("PFP_LEAF level=3 symbols=12 alphabet=3") for l in lines), lines
            assert any("PFP_LIFT lower=349 upper=12" in l for l in lines), lines
            assert any("PFP_LIFT lower=12725 upper=349" in l for l in lines), lines
        assert pins[0] == pins[1]

        scratch = base / "rec_scratch_1M"
        scratch.mkdir()
        out = base / "rec_1M.sxi2"
        proc = build(rec, out, scratch, "1M", "rec_1M")
        assert proc.returncode != 0 and b"P3 direct rank needs" in proc.stderr, proc.stderr[-2000:]
        assert not out.exists() and not list(base.glob(".xsa-publish-*")), out.exists()

    print("PASS byte PFP chain leaf/recursive differential (pins exact, journals exact)")


if __name__ == "__main__":
    main()
