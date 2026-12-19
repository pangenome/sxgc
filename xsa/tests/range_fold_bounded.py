#!/usr/bin/env python3
"""Bounded tail-v2 fold: spilling, bounded tail-list transport and named refusals.

Usage: range_fold_bounded.py XSA [--work DIR] [--evidence DIR] [--metrics FILE]

Builds one tiny valid xsa-range-tail-v2 tail with the production stream-context,
then folds repeated synthetic bands at 128/512/2,500/32,698 paths with a large
credit (no spill) and a small declared credit (spills), asserting byte-identical
trailers, <=16 workers, child spill deletion, and named credit/overflow/resume
refusals.  No product flag, gate or alternate builder is involved.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import resource
import shutil
import struct
import subprocess as sp
import tempfile
import time


MAGIC_LIST = b"XSAFOLDLIST1"
SIZES = (128, 512, 2500, 32698)
# Small credit chosen to force spilling at each size while remaining >= one leaf.
SMALL_CREDIT = {128: 65536, 512: 65536, 2500: 1 << 20, 32698: 4 << 20}
LARGE_CREDIT = 100_000_000


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def write_list(path, tails, magic=MAGIC_LIST, count=None, trailing_newline=True, extra=b""):
    with open(path, "wb") as f:
        f.write(magic + b"\n")
        f.write(f"{len(tails) if count is None else count}\n".encode())
        for t in tails:
            f.write(str(t).encode() + b"\n")
        f.write(extra)
    if not trailing_newline:
        data = path.read_bytes()
        path.write_bytes(data[:-1])


def synth_tail(xsa, root):
    """One valid v2 tail over rows 0:300 of a tiny two-document corpus."""
    root.mkdir(parents=True, exist_ok=True)
    rng = random.Random(7)
    text = bytes(rng.choices(b"abcdef", k=1200))
    n = len(text)
    (root / "raw").write_bytes(text)
    starts = [0, n // 2]
    (root / "seps.bin").write_bytes(
        struct.pack("<4sIII4Q2I2Q", b"XSEP", 1, 0, 1, 2, n, 2, 0, *starts, *starts)
    )
    (root / "reserve").write_bytes(struct.pack("<Q", 0))
    order = sorted(range(n + 1), key=lambda p: text[p:])
    rows = []
    prev = n
    for p in order:
        h = 0
        while max(prev, p) + h < n and text[prev + h] == text[p + h]:
            h += 1
        rows.append(struct.pack("<III", p, h, 1 << 31 | (text[p - 1] if p else 256)))
        prev = p
    lo, hi = 0, 300
    env = dict(
        os.environ,
        XSA_SA_STRIDE="6",
        XSA_CTX_ROWS=f"{lo}:{hi}",
        XSA_CTX_TAIL="xsa-range-tail-v2",
        XSA_M20_LOOKUPS="direct",
    )
    p = sp.run(
        [str(xsa), "stream-context", "raw", "."],
        cwd=root,
        env=env,
        input=b"".join(rows[lo:hi]),
        capture_output=True,
        timeout=60,
        check=True,
    )
    tail = root / "one.tail"
    tail.write_bytes(p.stdout)
    assert p.stdout[:8] == b"XSAFRGT2" and len(p.stdout) > 16
    return root, tail, text


def parse_fields(stderr):
    out = {}
    for line in stderr.splitlines():
        for tok in line.split():
            if "=" in tok:
                k, v = tok.split("=", 1)
                out.setdefault(k, v)
    return out


def run_fold(xsa, root, text_len, credit, tails, out, list_path=None, extra=()):
    argv = [
        str(xsa),
        "range-fold",
        "--map",
        str(root),
        "--text-len",
        str(text_len),
        "--credit",
        str(credit),
    ]
    if list_path is not None:
        argv += ["--tail-list", str(list_path)]
    argv += list(extra)
    argv.append(str(out))
    if list_path is None:
        argv += [str(t) for t in tails]
    t0 = time.monotonic()
    ru0 = resource.getrusage(resource.RUSAGE_CHILDREN)
    p = sp.run(argv, capture_output=True, text=True, timeout=900)
    ru1 = resource.getrusage(resource.RUSAGE_CHILDREN)
    wall = time.monotonic() - t0
    argv_bytes = sum(len(a.encode()) + 1 for a in argv)
    return p, wall, ru1.ru_utime - ru0.ru_utime, ru1.ru_stime - ru0.ru_stime, argv_bytes, argv


def check_refusal(p, reason, evidence, name, checks):
    assert p.returncode != 0, (name, p.stdout[-1000:], p.stderr[-1000:])
    assert "RANGE_FOLD_REFUSED" in p.stderr, (name, p.stderr[-2000:])
    assert reason in p.stderr, (name, reason, p.stderr[-2000:])
    if evidence:
        (evidence / f"refusal-{name}.stderr").write_text(p.stderr)
    checks.append({"check": f"refusal-{name}", "reason": reason, "refused": True})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xsa", type=Path)
    ap.add_argument("--work", type=Path)
    ap.add_argument("--evidence", type=Path)
    ap.add_argument("--metrics", type=Path)
    a = ap.parse_args()
    xsa = a.xsa.resolve()
    assert xsa.is_file(), xsa
    evidence = a.evidence
    if evidence:
        if evidence.exists():
            shutil.rmtree(evidence)
        evidence.mkdir(parents=True)
    tmp = None
    if a.work:
        work = a.work
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
    else:
        tmp = Path(tempfile.mkdtemp(prefix="xsa-range-fold-bounded-"))
        work = tmp
    root, tail, text = synth_tail(xsa, work / "synth")
    n_text = len(text)
    metrics = []
    checks = []
    for n in SIZES:
        list_path = work / f"tails-{n}.list"
        write_list(list_path, [tail] * n)
        out_base = work / f"dup{n}-base.trailer"
        p, wall, user, sys, argv_bytes, argv = run_fold(
            xsa, root, n_text, LARGE_CREDIT, [tail] * n, out_base, list_path
        )
        assert p.returncode == 0, p.stderr[-4000:]
        f = parse_fields(p.stderr)
        assert f.get("shards") == str(n), f
        assert int(f["workers_cap"]) == 16 and int(f["workers_used"]) <= 16, f
        assert int(f["spill_files"]) == 0, f
        assert "RANGE_FOLD_TRANSPORT" in p.stderr, p.stderr[-2000:]
        assert f"tails={n} source=list argv_tail_paths=0" in p.stderr, p.stderr[-2000:]
        if evidence:
            (evidence / f"fold-{n}-base.stderr").write_text(p.stderr)
        base_sha = sha(out_base)
        out_bound = work / f"dup{n}-bounded.trailer"
        credit = SMALL_CREDIT[n]
        p2, wall2, user2, sys2, argv_bytes2, _ = run_fold(
            xsa, root, n_text, credit, [tail] * n, out_bound, list_path
        )
        assert p2.returncode == 0, p2.stderr[-4000:]
        f2 = parse_fields(p2.stderr)
        assert f2.get("shards") == str(n), f2
        assert int(f2["workers_cap"]) == 16 and int(f2["workers_used"]) <= 16, f2
        assert sha(out_bound) == base_sha, f"trailer differs for {n}"
        assert int(f2["spill_files"]) > 0, f2
        assert int(f2["spill_files"]) == int(f2["spill_files_deleted"]), f2
        assert int(f2["spill_bytes"]) > 0 and int(f2["spill_peak_bytes"]) > 0, f2
        assert int(f2["resident_peak_bytes"]) <= credit, f2
        assert f"credit_bytes={credit}" in p2.stderr, p2.stderr[-2000:]
        assert f"tails={n} source=list argv_tail_paths=0" in p2.stderr, p2.stderr[-2000:]
        if evidence:
            (evidence / f"fold-{n}-bounded.stderr").write_text(p2.stderr)
        old_argv = sum(len(str(t).encode()) + 1 for t in [tail] * n) + len(str(out_base))
        assert argv_bytes < 2048 and argv_bytes <= old_argv, (n, argv_bytes, old_argv)
        m = {
            "bands": n,
            "credit_base": LARGE_CREDIT,
            "credit_bounded": credit,
            "trailer_sha256": base_sha,
            "trailer_bytes_base": out_base.stat().st_size,
            "base": {
                "wall_s": wall, "user_s": user, "sys_s": sys,
                "spill_files": int(f["spill_files"]),
                "spill_bytes": int(f["spill_bytes"]),
                "resident_peak_bytes": int(f["resident_peak_bytes"]),
                "workers_used": int(f["workers_used"]),
            },
            "bounded": {
                "wall_s": wall2, "user_s": user2, "sys_s": sys2,
                "spill_files": int(f2["spill_files"]),
                "spill_files_deleted": int(f2["spill_files_deleted"]),
                "spill_bytes": int(f2["spill_bytes"]),
                "spill_bytes_read": int(f2["spill_bytes_read"]),
                "spill_peak_bytes": int(f2["spill_peak_bytes"]),
                "resident_peak_bytes": int(f2["resident_peak_bytes"]),
                "workers_used": int(f2["workers_used"]),
            },
            "argv_bytes_new": argv_bytes2,
            "argv_bytes_old_all_tails": old_argv,
        }
        metrics.append(m)
        checks.append({"check": f"fold-{n}", "trailer_sha256": base_sha,
                       "spill_files": int(f2["spill_files"]),
                       "spill_bytes": int(f2["spill_bytes"])})

    one = work / "one.list"
    write_list(one, [tail])
    # Credit refusal: a credit below one leaf's decoded heap.
    out = work / "refused.trailer"
    p, *_ = run_fold(xsa, root, n_text, 100, [tail], out, one)
    check_refusal(p, "reason=credit_exceeded shard=0", evidence, "credit-exceeded", checks)
    assert not out.exists()
    # Invalid zero credit.
    p, *_ = run_fold(xsa, root, n_text, 0, [tail], out, one, extra=("--credit", "0"))
    check_refusal(p, "reason=credit_invalid credit=0", evidence, "credit-zero", checks)
    # Tail-list overflow: count above the named max, and an unparseable count.
    overflow = work / "overflow.list"
    overflow.write_bytes(b"XSAFOLDLIST1\n1048577\n")
    p, *_ = run_fold(xsa, root, n_text, LARGE_CREDIT, [tail], out, overflow)
    check_refusal(p, "reason=overflow field=tail_count", evidence, "list-overflow-max", checks)
    overflow.write_bytes(b"XSAFOLDLIST1\n99999999999999999999\n")
    p, *_ = run_fold(xsa, root, n_text, LARGE_CREDIT, [tail], out, overflow)
    check_refusal(p, "reason=overflow field=tail_count", evidence, "list-overflow-parse", checks)
    # Missing list.
    p, *_ = run_fold(xsa, root, n_text, LARGE_CREDIT, [tail], out, work / "missing.list")
    check_refusal(p, "reason=tail_list_missing", evidence, "list-missing", checks)
    # Truncated list (no final newline).
    truncated = work / "truncated.list"
    write_list(truncated, [tail], count=2, trailing_newline=False)
    p, *_ = run_fold(xsa, root, n_text, LARGE_CREDIT, [tail], out, truncated)
    check_refusal(p, "reason=tail_list_truncated", evidence, "list-truncated", checks)
    # Trailing extra path.
    trailing = work / "trailing.list"
    write_list(trailing, [tail], count=1, extra=str(tail).encode() + b"\n")
    p, *_ = run_fold(xsa, root, n_text, LARGE_CREDIT, [tail], out, trailing)
    check_refusal(p, "reason=tail_list_trailing", evidence, "list-trailing", checks)
    # Both list and argv tails.
    p, *_ = run_fold(xsa, root, n_text, LARGE_CREDIT, [tail], out, one, extra=(str(tail),))
    check_refusal(p, "reason=tail_list_mixed_with_argv", evidence, "list-mixed", checks)
    # Resume failure: a v2 wrapper with an XSLICE02 payload whose magic is gone.
    bad = work / "resume-failed.tail"
    raw = bytearray(tail.read_bytes())
    raw[16 + 184:16 + 192] = b"BADMAGIC"
    bad.write_bytes(bytes(raw))
    bad_list = work / "resume-failed.list"
    write_list(bad_list, [bad])
    p, *_ = run_fold(xsa, root, n_text, LARGE_CREDIT, [bad], out, bad_list)
    check_refusal(p, "reason=resume_failed shard=0", evidence, "resume-failed", checks)
    # Document-map identity mismatch (text_len field changed).
    bad_ident = work / "identity.tail"
    raw = bytearray(tail.read_bytes())
    payload_len, = struct.unpack_from("<Q", raw, 8)
    at = 16 + payload_len + 8
    struct.pack_into("<Q", raw, at, n_text - 1)
    bad_ident.write_bytes(bytes(raw))
    ident_list = work / "identity.list"
    write_list(ident_list, [bad_ident])
    p, *_ = run_fold(xsa, root, n_text, LARGE_CREDIT, [bad_ident], out, ident_list)
    check_refusal(p, "reason=document_map_identity_differs", evidence, "identity-differs", checks)

    # No spill files may survive anywhere in the declared work directory.
    leftovers = list(work.rglob("fold.spill.*"))
    assert not leftovers, leftovers[:5]
    checks.append({"check": "spill-cleanup", "leftovers": 0})
    summary = {"result": "pass", "checks": checks, "metrics": metrics}
    if evidence:
        (evidence / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    if a.metrics:
        a.metrics.write_text(json.dumps(summary, indent=2) + "\n")
    for line in checks:
        if "trailer_sha256" in line:
            print(
                f"RANGE_FOLD_BOUNDED bands={line['check'].split('-')[1]} "
                f"trailer={line['trailer_sha256'][:12]} spill_files={line['spill_files']} "
                f"spill_bytes={line['spill_bytes']}"
            )
    print(
        "RANGE_FOLD_BOUNDED_PASS "
        f"sizes={','.join(map(str, SIZES))} refusals={len(checks) - len(SIZES) - 1} "
        "exact=all spill_cleanup=1 max_workers=16 transport=list"
    )
    if tmp:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
