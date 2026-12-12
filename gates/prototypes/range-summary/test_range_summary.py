#!/usr/bin/env python3
"""100 MB-max gate for first-class range summaries.

The row producer emits one bounded summary per range while it is already
forwarding rows.  The test then proves the summary-only prepass's carries are
byte-identical to the production row-replay prepass, runs every range writer in
parallel from those carries, and (when the pinned trailer is supplied) checks
the assembled container's full bytes.

The old row-replay prepass is executed here ONLY as the independent reference;
the production summary path does not need it.
"""
import argparse
import concurrent.futures
import filecmp
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import time

PIN_100M = "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c"


def run(argv, *, stdout, stderr, env=None, stdin=None, timeout=300):
    start = time.monotonic()
    with open(stdout, "wb") as out, open(stderr, "wb") as err:
        if stdin is None:
            p = subprocess.run([str(x) for x in argv], stdout=out, stderr=err, env=env)
        else:
            with open(stdin, "rb") as src:
                p = subprocess.run([str(x) for x in argv], stdin=src, stdout=out,
                                   stderr=err, env=env)
    elapsed = time.monotonic() - start
    if p.returncode:
        raise AssertionError(f"rc={p.returncode}: {' '.join(map(str, argv))}\n"
                             f"{Path(stderr).read_text()[-4000:]}")
    return elapsed


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pfp-rows", type=Path, required=True)
    ap.add_argument("--xsa-finish", type=Path, required=True)
    ap.add_argument("--raw", type=Path, required=True)
    ap.add_argument("--columns", type=Path, required=True,
                    help="private column fixture; copied so the producer cannot retire it")
    ap.add_argument("--histogram", type=Path, required=True)
    ap.add_argument("--trailer", type=Path, required=True,
                    help="exact context trailer used by the production byte pin")
    ap.add_argument("--work-dir", type=Path, required=True)
    ap.add_argument("--shards", type=int, default=4)
    ap.add_argument("--producer-workers", type=int, default=8)
    ap.add_argument("--grant", type=int, default=1 << 30)
    ap.add_argument("--posting-cap", type=int, default=1 << 30)
    ap.add_argument("--expected-sha", default=PIN_100M)
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    assert 2 <= a.shards <= 64
    assert a.raw.stat().st_size <= 100_000_503, "lane contract: no >100 MB fixture"
    if a.work_dir.exists():
        shutil.rmtree(a.work_dir)
    a.work_dir.mkdir(parents=True)
    w = a.work_dir
    cols = w / "columns"
    shutil.copytree(a.columns, cols)
    shutil.copyfile(a.histogram, cols / "histogram")
    env = dict(os.environ, XSA_PFP_KEEP_COLUMNS="1", XSA_SA_STRIDE="6")

    produce_s = run([
        a.pfp_rows, a.raw, cols, a.producer_workers, a.grant, a.posting_cap,
        "--band-sinks", a.shards,
        "--band-sink-glob", w / "rows.%d",
        "--band-manifest", w / "bands.json",
        "--band-summary-glob", w / "summary.%d",
        "--band-summary-histogram", cols / "histogram",
    ], stdout=w / "producer.stdout", stderr=w / "producer.stderr", env=env)
    manifest = json.loads((w / "bands.json").read_text())
    groups = manifest["groups"]
    assert len(groups) == a.shards
    summary_sizes = []
    for k in range(a.shards):
        summary = w / f"summary.{k}"
        assert summary.stat().st_size == (w / "summary.0").stat().st_size
        assert summary.stat().st_size < 64 * 1024, "a summary must stay bounded per range"
        summary_sizes.append(summary.stat().st_size)
        rows = w / f"rows.{k}"
        assert rows.stat().st_size == 12 * groups[k]["rows"]

    # Independent row-replay reference.  Production would not run this pass.
    ref = w / "ref"; ref.mkdir()
    ref_s = run([
        a.xsa_finish, "--carry-prepass", w / "bands.json",
        *[w / f"rows.{k}" for k in range(a.shards)],
        "--carries-out", ref, "--histogram", cols / "histogram",
    ], stdout=w / "ref.stdout", stderr=w / "ref.stderr")

    got = w / "summary-carries"; got.mkdir()
    sum_s = run([
        a.xsa_finish, "--summary-prepass", w / "bands.json",
        *[w / f"summary.{k}" for k in range(a.shards)],
        "--carries-out", got, "--histogram", cols / "histogram",
        "--check-against", ref,
    ], stdout=w / "summary-prepass.stdout", stderr=w / "summary-prepass.stderr")
    for k in range(1, a.shards):
        name = f"carry.{k}"
        assert filecmp.cmp(ref / name, got / name, shallow=False), name
        print(f"CARRY_BYTE_EXACT {name} sha256={sha(got / name)}")

    # Negative control: the checker must name the differing state field, not
    # merely report a digest mismatch.  rr_len[0] is the first word after the
    # 21-word GroupCarry header.
    bad = w / "badref"
    shutil.copytree(ref, bad)
    with open(bad / "carry.1", "r+b") as f:
        f.seek(21 * 8)
        old = f.read(8)
        f.seek(21 * 8)
        f.write(bytes([old[0] ^ 1]) + old[1:])
    bad_out = w / "bad-summary-carries"; bad_out.mkdir()
    p = subprocess.run([
        str(a.xsa_finish), "--summary-prepass", str(w / "bands.json"),
        *[str(w / f"summary.{k}") for k in range(a.shards)],
        "--carries-out", str(bad_out), "--histogram", str(cols / "histogram"),
        "--check-against", str(bad),
    ], stdout=open(w / "bad.stdout", "wb"), stderr=subprocess.PIPE)
    assert p.returncode != 0 and b"field rr_len" in p.stderr, p.stderr.decode()
    print("CARRY_CHECKER_NEGATIVE_CONTROL field=rr_len detected=1")

    # Every writer can now start at once from its summary-derived carry.
    out = w / "writers"; out.mkdir()
    groups_dir = w / "groups"; groups_dir.mkdir()
    carries = w / "writer-carries"; carries.mkdir()
    chi = w / "chi"; chi.mkdir()
    scratch = w / "scratch"; scratch.mkdir()

    def writer(k):
        g = groups[k]
        argv = [
            a.xsa_finish, "--from-rows", cols / "histogram", scratch / f"g{k}",
            groups_dir / f"group.{k}", "--rows", f"{g['first_row']}:{g['first_row'] + g['rows']}",
            "--carry-out", carries / f"carry.{k}", "--chi-fragment", chi / f"chi.{k}",
        ]
        if k:
            argv += ["--carry-in", got / f"carry.{k}"]
        if k + 1 < a.shards:
            argv += ["--end-boundary", "fresh" if groups[k + 1]["fresh"] else "continue"]
        return k, run(argv, stdout=out / f"g{k}.stdout", stderr=out / f"g{k}.stderr",
                      stdin=w / f"rows.{k}", env=env)

    with concurrent.futures.ThreadPoolExecutor(max_workers=a.shards) as pool:
        walls = dict(pool.map(writer, range(a.shards)))
    for k in range(a.shards - 1):
        name = f"carry.{k + 1}"
        assert filecmp.cmp(carries / f"carry.{k}", got / name, shallow=False), name
        print(f"WRITER_CARRY_BYTE_EXACT group={k} -> {name}")

    index = w / "index"
    assemble_s = run([
        a.xsa_finish, "--assemble", index,
        *[groups_dir / f"group.{k}" for k in range(a.shards)],
        *[x for k in range(a.shards) for x in ("--carry", carries / f"carry.{k}")],
        *[x for k in range(a.shards) for x in ("--chi", chi / f"chi.{k}")],
        "--grant", a.grant, "--chi-union", w / "chi.union", "--trailer", a.trailer,
    ], stdout=w / "assemble.stdout", stderr=w / "assemble.stderr")
    digest = sha(index)
    assert digest == a.expected_sha, (digest, a.expected_sha)
    print(f"PRODUCER_SECONDS {produce_s:.3f}")
    print(f"ROW_REPLAY_PREPASS_SECONDS {ref_s:.3f}")
    print(f"SUMMARY_PREPASS_SECONDS {sum_s:.6f}")
    print(f"SUMMARY_BYTES total={sum(summary_sizes)} per_range={summary_sizes[0]}")
    print(f"PARALLEL_WRITER_SECONDS {walls}")
    print(f"ASSEMBLE_SECONDS {assemble_s:.3f}")
    print(f"CONTAINER_BYTE_EXACT sha256={digest} bytes={index.stat().st_size}")
    if not a.keep:
        # Keep the small logs/carries/summaries; remove the 1.2 GB row spool.
        for k in range(a.shards):
            (w / f"rows.{k}").unlink()
        shutil.rmtree(scratch)
    print("PASS range summaries replaced the row-replay prepass; writers ran independently")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"FAIL {e}", file=sys.stderr)
        raise
