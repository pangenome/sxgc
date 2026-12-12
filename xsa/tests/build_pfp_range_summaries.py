#!/usr/bin/env python3
"""Opt-in range-summary integration gate on the canonical 100 MB pin.

Usage: build_pfp_range_summaries.py PATH/TO/xsa [--inputs DIR] [--keep DIR]

The producer emits one bounded summary per shard while it forwards rows; one
`xsa_finish --summary-prepass` materializes every carry from those summaries;
the writers consume those carries (not a row replay). The gate checks the
canonical container bytes, the summary-only path in the journal, refusal of
corrupt summary/carry artifacts, and resume after deleting the public link.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

PIN_100M = "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c"
DEFAULT_INPUTS = "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs"


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xsa", type=Path)
    ap.add_argument("--inputs", type=Path,
                    default=Path(os.environ.get("XSA_100M_INPUTS", DEFAULT_INPUTS)))
    ap.add_argument("--expected-sha", default=PIN_100M)
    ap.add_argument("--keep", type=Path, help="retain the work dir here")
    a = ap.parse_args()
    xsa = a.xsa.resolve()
    raw, docs_map = a.inputs / "raw", a.inputs / "map"
    assert raw.is_file() and (docs_map / "seps.bin").is_file(), a.inputs
    if a.keep:
        if a.keep.exists():
            shutil.rmtree(a.keep)
        a.keep.mkdir(parents=True)
        tmp = a.keep
        cleanup = False
    else:
        tmp = Path(tempfile.mkdtemp(prefix="xsa-range-summaries-"))
        cleanup = True
    scratch = tmp / "scratch"
    scratch.mkdir()
    index = tmp / "index"
    cmd = [str(xsa), "build", "--pfp", str(raw), "--docs-map", str(docs_map),
           "-T", str(scratch), "-o", str(index), "-j", "4", "-m", "2G",
           "--shards", "4", "--range-summaries"]

    def build(ok=True, extra=()):
        p = subprocess.run([*cmd, *extra], capture_output=True, text=True, timeout=1800)
        assert (p.returncode == 0) == ok, p.stderr[-8000:]
        return p

    first = build(extra=("-v",))
    assert index.is_file()
    digest = sha(index)
    assert digest == a.expected_sha, (digest, a.expected_sha)
    assert index.stat().st_size == 91_598_584, index.stat().st_size
    # The summary prepass ran, and no row-replay carry prepass was invoked.
    assert "XSA_FINISH_SUMMARY_PREPASS ranges=4 carries=3" in first.stderr, first.stderr[-4000:]
    assert "XSA_FINISH_CARRY_PREPASS" not in first.stderr, first.stderr[-4000:]
    assert "source=summary-only rows_read=0" in first.stderr, first.stderr[-4000:]
    assert "reason=summary_carries schedule=concurrent" in first.stderr, first.stderr[-4000:]
    assert "build --pfp: summary-prepass " in first.stderr, first.stderr[-4000:]
    journals = list(scratch.glob(".xsa-pfp-*/checkpoint.journal"))
    assert len(journals) == 1, journals
    journal = journals[0]
    text = journal.read_text()
    assert "PFP_STAGE\tshard-summary-prepass\t" in text, text[-4000:]
    assert "range-summaries/summary.0" in text, text[-4000:]
    assert "summary-carries/carry.1" in text, text[-4000:]
    # Every per-range writer journaled the summary-derived carry as its input.
    assert text.count("PFP_STAGE\tshard.") >= 4, text[-4000:]
    for band in range(4):
        line = next(l for l in text.splitlines() if l.startswith(f"PFP_STAGE\tshard.{band}\t"))
        if band:
            assert f"summary-carries/carry.{band}" in line, line
        assert "range-summaries/summary." not in line, line

    # Re-create the state of a resume that still needs the range stages: the
    # public product is gone, and the top-level `shards` receipt is absent (the
    # crash window before the final receipt). The row split, summaries, prepass
    # carries, per-range writers and trailer are all still journaled. Deleting
    # only the public link would instead adopt the already-sealed scratch
    # container and never consult the summaries, which is not the path being
    # proved here.
    scratch_index = journal.parent / "index"
    def rewind_to_band_stages():
        lines = journal.read_text().splitlines(keepends=True)
        kept = [l for l in lines if not l.startswith("PFP_STAGE\tshards\t")]
        assert len(kept) < len(lines), "top-level shards receipt missing"
        journal.write_text("".join(kept))
        scratch_index.unlink()
        index.unlink()
    rewind_to_band_stages()

    # A corrupt summary is refused by name, not silently rebuilt from rows.
    summary = journal.parent / "range-summaries" / "summary.0"
    saved = summary.read_bytes()
    summary.write_bytes(bytes([saved[0] ^ 1]) + saved[1:])
    bad = build(ok=False, extra=("-v",))
    assert "RESUME_REUSE_REFUSED stage=shard-rows" in bad.stderr, bad.stderr[-4000:]
    assert "summary.0" in bad.stderr, bad.stderr[-4000:]
    assert "XSA_FINISH_SUMMARY_PREPASS" not in bad.stderr, bad.stderr[-4000:]
    assert "XSA_FINISH_CARRY_PREPASS" not in bad.stderr, bad.stderr[-4000:]
    assert not index.exists()
    summary.write_bytes(saved)

    # A corrupt generated carry is likewise refused before any writer starts.
    carry = journal.parent / "summary-carries" / "carry.1"
    saved_carry = carry.read_bytes()
    carry.write_bytes(bytes([saved_carry[0] ^ 1]) + saved_carry[1:])
    bad = build(ok=False, extra=("-v",))
    assert "RESUME_REUSE_REFUSED stage=shard-summary-prepass" in bad.stderr, bad.stderr[-4000:]
    assert "carry.1" in bad.stderr, bad.stderr[-4000:]
    assert "XSA_FINISH_SUMMARY_PREPASS" not in bad.stderr, bad.stderr[-4000:]
    assert not index.exists()
    carry.write_bytes(saved_carry)
    assert not index.exists() and not scratch_index.exists()

    # Resume must adopt rows, summaries, prepass, all four writers and the
    # trailer, then rebuild the identical container by assembly alone.
    again = build(extra=("-v",))
    assert "RESUME_ADOPT stage=shard-rows " in again.stderr, again.stderr[-4000:]
    assert "RESUME_ADOPT stage=shard-summary-prepass " in again.stderr, again.stderr[-4000:]
    for band in range(4):
        assert f"RESUME_ADOPT stage=shard.{band} " in again.stderr, again.stderr[-4000:]
    assert "XSA_FINISH_SUMMARY_PREPASS" not in again.stderr, again.stderr[-4000:]
    assert "XSA_FINISH_CARRY_PREPASS" not in again.stderr, again.stderr[-4000:]
    assert "build --pfp: rows " not in again.stderr, again.stderr[-4000:]
    assert "build --pfp: summary-prepass " not in again.stderr, again.stderr[-4000:]
    assert "BUILD_DONE" in again.stderr, again.stderr[-4000:]
    assert sha(index) == a.expected_sha
    print(f"PASS range-summary build + resume: sha256={digest} bytes={index.stat().st_size}")
    print("SUMMARY_JOURNAL", journal)
    if cleanup:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
