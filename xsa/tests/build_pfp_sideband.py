#!/usr/bin/env python3
"""Opt-in exact LCP context-sideband gate.

Usage: build_pfp_sideband.py PATH/TO/xsa [--inputs DIR] [--keep DIR]
                               [--expected-sha SHA] [--expected-size N]
                               [--range-summaries] [--skip-resume]

The sideband is emitted by pfp_rows' normal --band-sinks forward path: each
private band-pipe packet is framed as (rows, side bytes, row bytes), and the
forwarder that already writes rows.<k> also writes sideband.<k>. There is no
global sideband file and no later row-file repack. The gate proves:

  * the canonical container is byte-identical with XSA_M20_LOOKUPS=sideband;
  * every row's reconstructed first-9-byte context feed equals the direct raw
    path, including shard-first, END and document-boundary rows;
  * shard-rows receipts hash/adopt the sideband artifacts, and corruption,
    truncation or loss is refused by name;
  * the sideband consumer contains no Prefix::at/text.at call.

At 100 MB the default invocation is the K=4 plain-shard sideband build; pass
--range-summaries for the same canonical bytes with the concurrent-carry
schedule (the 1 GB gate uses it). --skip-resume omits the resume/corruption
section for the long 1 GB run.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

PIN_100M = "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c"
SIZE_100M = 91_598_584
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
    ap.add_argument("--expected-size", type=int, default=SIZE_100M)
    ap.add_argument("--range-summaries", action="store_true")
    ap.add_argument("--skip-resume", action="store_true")
    ap.add_argument("--keep", type=Path)
    a = ap.parse_args()
    xsa = a.xsa.resolve()
    tests = Path(__file__).resolve().parent
    raw, docs_map = a.inputs / "raw", a.inputs / "map"
    assert raw.is_file() and (docs_map / "seps.bin").is_file(), a.inputs
    if a.keep:
        if a.keep.exists():
            shutil.rmtree(a.keep)
        a.keep.mkdir(parents=True)
        tmp = a.keep
    else:
        tmp = Path(tempfile.mkdtemp(prefix="xsa-sideband-"))
    scratch = tmp / "scratch"
    scratch.mkdir()
    index = tmp / "index"
    cmd = [str(xsa), "build", "--pfp", str(raw), "--docs-map", str(docs_map),
           "-T", str(scratch), "-o", str(index), "-j", "4", "-m", "48G" if a.range_summaries else "2G",
           "--shards", "4"]
    if a.range_summaries:
        cmd.append("--range-summaries")
    env = dict(os.environ, XSA_M20_LOOKUPS="sideband")
    env.pop("XSA_PFP_SIDEBAND", None)  # the build owns the artifact path

    def build(ok=True, extra=("-v",)):
        p = subprocess.run([*cmd, *extra], capture_output=True, text=True,
                           timeout=7200, env=env)
        assert (p.returncode == 0) == ok, p.stderr[-8000:]
        return p

    # A checker independent of the product: XSBAND01 and XSEP are decoded here,
    # not through the Rust consumer.
    checker = tmp / "sideband_direct_check"
    subprocess.run(["g++", "-O3", "-std=c++20", str(tests / "sideband_direct_check.cpp"),
                    "-o", str(checker)], check=True)

    first = build()
    (tmp / "build.stderr").write_text(first.stderr)
    assert index.is_file()
    digest = sha(index)
    assert digest == a.expected_sha, (digest, a.expected_sha)
    assert index.stat().st_size == a.expected_size, index.stat().st_size
    log = first.stderr
    assert "source=forward_stream" in log, log[-4000:]
    assert "global_sequential_repack" not in log, log[-4000:]
    assert "PFP_CONTEXT_SIDEBAND_DIRECT" in log, log[-4000:]
    assert "text_at_calls=0" in log, log[-4000:]
    assert "XSA_PFP_SIDEBAND" not in log, "build should not require the operator path"

    # Structural: the sideband consumer performs no random text lookup, and the
    # old shard repack is gone from the producer.
    m20 = (tests.parent / "src" / "build_pfp" / "m20.rs").read_text()
    body = m20[m20.index("pub(super) fn sideband("):]
    assert "text.at(" not in body and "Prefix::at" not in body, "sideband consumer does random text lookup"
    rows_cpp = (tests.parent / "runtime" / "pfp" / "rows.cpp").read_text()
    assert "split_sideband" not in rows_cpp, "sequential shard repack still present"
    assert "source=global_sequential_repack" not in rows_cpp

    scratches = list(scratch.glob(".xsa-pfp-*"))
    assert len(scratches) == 1, scratches
    home = scratches[0]
    journal = home / "checkpoint.journal"
    text = journal.read_text()
    receipt = next(l for l in text.splitlines() if l.startswith("PFP_STAGE\tshard-rows\t"))
    assert "sideband=1" in receipt, receipt
    for band in range(4):
        assert f"sideband.{band}" in receipt, receipt
        assert f"rows.{band}" in receipt, receipt
    if a.range_summaries:
        assert "range_summaries=1" in receipt, receipt
    # Every shard receipt binds the matching sideband as an input.
    for band in range(4):
        line = next(l for l in text.splitlines() if l.startswith(f"PFP_STAGE\tshard.{band}\t"))
        assert f"sideband.{band}" in line, line

    sidebands = [home / f"sideband.{b}" for b in range(4)]
    rows = [home / f"rows.{b}" for b in range(4)]
    assert all(p.is_file() for p in sidebands + rows)
    direct = subprocess.run([str(checker), str(raw), str(docs_map), str(home / "bands.json"),
                             str(home / "rows.%d"), str(home / "sideband.%d")],
                            capture_output=True, text=True, timeout=1800)
    assert direct.returncode == 0, direct.stderr[-4000:]
    proof = direct.stdout.strip()
    (tmp / "direct-check.txt").write_text(proof + "\n")
    assert "SIDEBAND_DIRECT_OK shards=4" in proof, proof
    assert f"rows={raw.stat().st_size + 1}" in proof, proof
    assert "end_rows=1" in proof and "shard_first=4" in proof, proof
    assert "doc_boundary=0" not in proof and "doc_start=0" not in proof, proof

    context_times = [float(x) for x in re.findall(r"STREAM_CONTEXT_TIME total=([0-9.]+)", log)]
    shard_peaks = re.findall(r"SHARD_PEAK shard=(\d+) rows=(\d+) ctx_kb=(\d+) writer_kb=(\d+) shard_kb=(\d+)", log)
    emit = next((l for l in log.splitlines() if "PFP_CONTEXT_SIDEBAND_EMIT" in l), "")
    direct_line = next((l for l in log.splitlines() if "PFP_CONTEXT_SIDEBAND_DIRECT" in l), "")
    transport = next((l for l in log.splitlines() if "PFP_SIDEBAND_TRANSPORT" in l), "")
    assert "row_pass_bytes=0" in transport, transport

    if not a.skip_resume:
        # (1) Delete only the PUBLIC link. The sealed scratch product and the
        # sideband artifacts are all present; the build must publish the exact
        # same container.
        before = {p: sha(p) for p in sidebands}
        index.unlink()
        again = build()
        assert sha(index) == a.expected_sha
        assert {p: sha(p) for p in sidebands} == before, "public-link resume rewrote sidebands"
        assert "BUILD_DONE" in again.stderr or "BUILD_ALREADY_DONE" in again.stderr, again.stderr[-3000:]

        # Rewind to the band stages, exactly as the range-summary gate does:
        # the public link and scratch container are gone and the top-level
        # `shards` receipt is absent, while rows/sidebands/shard receipts stay.
        good_journal = journal.read_text()
        good_sidebands = {p: p.read_bytes() for p in sidebands}
        def rewind():
            lines = good_journal.splitlines(keepends=True)
            kept = [l for l in lines if not l.startswith("PFP_STAGE\tshards\t")]
            assert len(kept) < len(lines)
            journal.write_text("".join(kept))
            if (home / "index").exists():
                (home / "index").unlink()
            if index.exists():
                index.unlink()

        # (2) Resume adopts rows AND sidebands, every shard and the trailer;
        # no pfp_rows invocation and no sideband rewrite.
        rewind()
        again = build()
        assert "RESUME_ADOPT stage=shard-rows " in again.stderr, again.stderr[-4000:]
        for band in range(4):
            assert f"RESUME_ADOPT stage=shard.{band} " in again.stderr, again.stderr[-4000:]
        assert "build --pfp: rows " not in again.stderr, again.stderr[-4000:]
        assert "PFP_CONTEXT_SIDEBAND_DIRECT" not in again.stderr, "resume re-emitted sidebands"
        assert {p: p.read_bytes() for p in sidebands} == good_sidebands
        assert sha(index) == a.expected_sha

        # (3) A one-byte corruption of a sideband is refused by name, not
        # silently accepted and not rebuilt into different bytes.
        rewind()
        victim = sidebands[0]
        damaged = bytearray(victim.read_bytes())
        damaged[100] ^= 1
        victim.write_bytes(damaged)
        bad = build(ok=False)
        assert "RESUME_REUSE_REFUSED stage=shard-rows field=output_sha256" in bad.stderr, bad.stderr[-4000:]
        assert "sideband.0" in bad.stderr, bad.stderr[-4000:]
        assert not index.exists()
        victim.write_bytes(good_sidebands[victim])

        # (4) Truncation is likewise a named size refusal.
        rewind()
        victim = sidebands[1]
        victim.write_bytes(good_sidebands[victim][:-1])
        bad = build(ok=False)
        assert "RESUME_REUSE_REFUSED stage=shard-rows field=output_size" in bad.stderr, bad.stderr[-4000:]
        assert "sideband.1" in bad.stderr, bad.stderr[-4000:]
        assert not index.exists()
        victim.write_bytes(good_sidebands[victim])

        # (5) A missing sideband is a named missing-output refusal.
        rewind()
        victim = sidebands[2]
        saved = victim.read_bytes()
        victim.unlink()
        bad = build(ok=False)
        assert "RESUME_REUSE_REFUSED stage=shard-rows field=output_missing" in bad.stderr, bad.stderr[-4000:]
        assert "sideband.2" in bad.stderr, bad.stderr[-4000:]
        assert not index.exists()
        victim.write_bytes(saved)
        journal.write_text(good_journal)
        # The repaired artifacts resume to the same canonical product: rewind
        # the final receipt again and let assembly rebuild the container from
        # the adopted rows/sidebands/shards.
        rewind()
        recovered = build()
        assert sha(index) == a.expected_sha
        assert "RESUME_ADOPT stage=shard-rows " in recovered.stderr, recovered.stderr[-3000:]
        for band in range(4):
            assert f"RESUME_ADOPT stage=shard.{band} " in recovered.stderr, recovered.stderr[-3000:]

    print(f"PASS sideband K=4 exact + direct feed: sha256={digest} bytes={index.stat().st_size}")
    print("DIRECT", proof)
    print("EMIT", emit)
    print("DIRECT_EMIT", direct_line)
    print("TRANSPORT", transport)
    print("CONTEXT_TIMES", " ".join(f"{t:.6f}" for t in context_times),
          "SHARD_PEAKS", " ".join(f"{b}:{c}/{w}/{s}" for b, _r, c, w, s in shard_peaks))
    print("SIDEBAND_JOURNAL", journal)
    if not a.keep:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()