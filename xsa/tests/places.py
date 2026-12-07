#!/usr/bin/env python3
"""Consumer oracle: xsa query --all gives the SA-ordered positions, not doc IDs."""
import bisect
from collections import Counter
import itertools
import json
import math
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import time

xsa = Path(sys.argv[1]).resolve()


def run(*args, timeout=30, ok=True):
    p = subprocess.run([xsa, *args], capture_output=True, timeout=timeout)
    assert (p.returncode == 0) == ok, (args, p.returncode, p.stdout, p.stderr)
    return p.stdout if ok else p.stderr


with tempfile.TemporaryDirectory() as scratch:
    root = Path(scratch)
    files = root / "files"
    files.mkdir()
    rng = random.Random(347)
    docs = []
    for i, n in enumerate((10, 30, 60, 0)):
        # Lexical neighborhoods interleave the docs. The fourth document is
        # deliberately absent from XQPTR; Gini uses only occupied bins.
        doc = b"".join(b"XQPTR" + rng.randbytes(4).hex().encode() for _ in range(n))
        doc += b"".join(b"burst" + rng.randbytes(8).hex().encode() for _ in range(120))
        doc += b"\xff\x00\r\x1e\n" + b"z" * 2048
        docs.append(doc)
        (files / str(i)).write_bytes(doc)
    index = root / "index.sxi2"
    run("build", "--input", files, "-o", index, "-j", "2", "-m", "256M", timeout=90)
    dataset, = root.glob(".xsa-dataset-*")
    assert (dataset / "corpus.bin").read_bytes() == b"".join(docs)
    ends = list(itertools.accumulate(map(len, docs)))
    # Positional inspection per public usage; keep the flag spelling working.
    for args in [("stats", index), ("stats", "--sxi", index), ("sxi-info", index)]:
        assert b"member=15 " in run(*args)

    patterns = root / "patterns"
    cmd = ["places", "--container", index, "--patterns", patterns, "--jsonl"]

    def places(data, *args, timeout=10):
        patterns.write_bytes(data)
        head, *rows = map(json.loads, run(*cmd, *args, timeout=timeout).splitlines())
        assert head["type"] == "header" and head["doc_source"] == "m15", head
        assert head["gini_population"] == "occupied_sampled_bins", head
        for row in rows:
            assert row["sampling"] == head["sampling"]
            assert len(row["walk_steps_bins"]) == len(head["walk_steps_bin_upper_inclusive"]) + 1
            assert sum(row["walk_steps_bins"]) == row["sampled"], row
            assert 0 <= row["walk_steps_mean"] <= row["walk_steps_max"], row
        return rows

    query = subprocess.run([xsa, "query", index, "--all", "--output", "jsonl", "XQPTR"],
                           env={**os.environ, "XSA_TRACE": "1"}, capture_output=True,
                           timeout=30, check=True)
    offsets = json.loads(query.stdout)["offsets"]
    steps, max_steps = map(int, re.search(rb"TRACE_PATTERN [^\n]*? steps=(\d+) max_steps=(\d+)",
                                         query.stderr).groups())
    assert len(offsets) == len(set(offsets)) == 100
    assert all(b"".join(docs)[p:p + 5] == b"XQPTR" for p in offsets)
    ids = [bisect.bisect_right(ends, p) for p in offsets]
    assert Counter(ids) == {0: 10, 1: 30, 2: 60}

    def check(row, sampled_ids, top=10):
        counts = Counter(sampled_ids)
        ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        n = len(sampled_ids)
        expected = [dict(id=i, count=c, share=c/n) for i, c in ranked[:top]]
        assert row["docs"] == expected, (expected, row)
        assert row["total_m"] == 100 and row["sampled"] == n and not row["truncated"]
        assert row["occupied_docs"] == len(counts)
        gini = sum(abs(a-b) for a in counts.values() for b in counts.values()) / (2 * n * len(counts))
        entropy = -sum(c/n * math.log2(c/n) for c in counts.values())
        assert math.isclose(row["gini"], gini) and math.isclose(row["entropy_bits"], entropy)

    full, absent = places(b"XQPTR\nnot-here", "--sample", "200")
    check(full, ids)
    assert full["walk_steps_mean"] == steps / 100 and full["walk_steps_max"] == max_steps
    assert absent["pattern"] == "not-here" and absent["total_m"] == absent["sampled"] == 0
    assert absent["docs"] == [] and absent["gini"] == absent["entropy_bits"] == 0
    stride, = places(b"XQPTR\n", "--stride", "2")
    check(stride, ids[::2])
    assert stride["sampling"] == {"mode": "stride", "s_or_k": 2}
    sample, = places(b"XQPTR\n", "--sample", "13", "--top", "1")
    check(sample, [ids[i*100//13] for i in range(13)], top=1)
    with_map, = places(b"XQPTR\n", "--docs-map", dataset)
    assert with_map["docs"] == full["docs"] and with_map["sampling"] == {"mode": "sample", "s_or_k": 256}
    partial, = places(b"burst", "--sample", "1000", "--budget-ms", "1", timeout=5)
    assert partial["budget_ms"] == 1 and partial["truncated"] and 0 < partial["sampled"] < 480, partial
    assert partial["total_m"] == 480 and sum(d["count"] for d in partial["docs"]) == partial["sampled"]
    t0 = time.monotonic()
    high, = places(b"z", "--sample", "32", timeout=5)
    assert time.monotonic() - t0 < 4 and high["elapsed_ms"] < 4000, high
    assert high["total_m"] == 8192 and high["sampled"] == 32 and not high["truncated"]
    binary, = places(b"\xff\x00\r\x1e\n")
    assert binary["pattern"] == [255, 0, 13, 30] and binary["total_m"] == 4
    assert [d["id"] for d in binary["docs"]] == [0, 1, 2, 3]  # tied counts
    binary, = places(b"\nz\x1e", "--patterns-format", "records")
    assert binary["pattern"] == "\nz" and binary["total_m"] == 4
    assert b"only one" in run(*cmd, "--stride", "2", "--sample", "4", ok=False)
    for flag in ("--stride", "--sample"):
        assert b"positive" in run(*cmd, flag, "0", ok=False)
    for invalid in (b"\n", b"\xff" * 65537):
        patterns.write_bytes(invalid)
        assert b"record 0 length" in run(*cmd, ok=False)

print(f"places: oracle=10/30/60, stride2={stride['docs']}, budget={partial['sampled']}/480, "
      f"asymmetry=32/8192 in {high['elapsed_ms']:.1f}ms; embedded map, byte patterns, inspection passed")
