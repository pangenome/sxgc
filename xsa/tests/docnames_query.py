#!/usr/bin/env python3
"""Embedded names at nonzero m15 bases and with non-UTF8 filename bytes."""
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

xsa = Path(sys.argv[1]).resolve()


def run(*args):
    p = subprocess.run([xsa, *args], capture_output=True, timeout=60)
    assert p.returncode == 0, (args, p.stdout, p.stderr)
    return p.stdout.decode()


with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp)
    files = d / "files"
    files.mkdir()
    # Enough repetitions to retain depth 1 in the actual in-build m20.
    unit = b"abc " * 1299 + b"!tag"
    (files / "chrI").write_bytes(unit)
    name = b"chrII\xff"
    (files / os.fsdecode(name)).write_bytes(b"xyz " * 1298 + b"two!two!")
    ix = d / "named"
    run("build", "--input", files, "-o", ix, "-j", "1", "-m", "256M")
    dataset, = d.glob(".xsa-dataset-*")
    corpus = dataset / "corpus.bin"
    assert (dataset / "names.tsv").read_bytes() == b"0\tchrI\n1\t" + name + b"\n"
    cursor = run("trie-member", "cursor", ix, "--text", corpus, "--docset", "0",
                 "--corpus", corpus, "--limit", "1")
    assert "docid=0 in_docset=1 location=chrI:0" in cursor, cursor

    text = d / "context"
    text.write_bytes(b"x")
    tokens = d / "tokens"
    run("trie-member", "cursor", ix, "--text", text, "--tokens-out", tokens)
    tok = tokens.read_text().strip()
    assert "top_doc=1 " in (stats := run("trie-stat", ix, "--node", tok))
    assert r"top_name=chrII\xff" in stats, stats
    reads = run("read", ix, "--node", tok, "--corpus", corpus, "--limit", "2")
    project = run("project", ix, "--node", tok, "--docs", "1", "--corpus", corpus, "--reads", "2")
    sample = run("trie-member", "sample", ix, "--node", tok, "--k", "2")
    for output, prefix in [(reads, "READ row="), (project, "PROJECT read row="), (sample, "SAMPLE i=")]:
        lines = [line for line in output.splitlines() if line.startswith(prefix)]
        assert len(lines) == 2, output
        for line in lines:
            pos = int(re.search(r"\bpos=(\d+)\b", line)[1])
            assert "docid=1 " in line and line.endswith(r"location=chrII\xff:" + str(pos - len(unit))), line

    # Exercise the existing JSON doc objects. The sidecar title stays exactly
    # what it was; the container supplies the independent name and m15 ordinal.
    sidecars = d / "sidecars"
    sidecars.mkdir()
    (sidecars / "corpus.bin").write_bytes(corpus.read_bytes())
    (sidecars / "seps.bin").write_bytes(struct.pack("<4sIII4QIIQ", b"XSEP", 1, 0, 64,
                                                   2, 2 * len(unit), 1, 0, 0, len(unit), 0))
    (sidecars / "titles.bin").write_bytes(struct.pack("<4sIIQ", b"XTIT", 1, 2, 2) + b"AB" + struct.pack("<2I2H", 0, 1, 1, 1))
    for pattern, doc, expected in [("abc", 0, "chrI"), ("xyz", 1, list(name))]:
        (obj,) = map(json.loads, run("mem", ix, pattern, "--jsonl", "--min-len", "3",
                                      "--limit", "1", "--docs", sidecars).splitlines())
        (hit,) = obj["docs"]
        assert type(hit["doc_id"]) is int and hit["doc_id"] == doc and hit["name"] == expected, hit
        assert hit["title"] == "AB"[doc] and hit["offset"] == hit["pos"] - doc * len(unit), hit

    text.write_bytes(b"two!")
    seeds = list(map(json.loads, run("seeds", ix, text, "--jsonl", "--min-len", "3",
                                     "--target-mult", "2", "--limit", "1", "--docs", sidecars).splitlines()))
    assert seeds and all(s["docs"][0]["doc_id"] == 1 and s["docs"][0]["name"] == list(name) for s in seeds), seeds
    fanout = list(map(json.loads, run("fanout", ix, text, "--jsonl", "--min-len", "3", "--docs", sidecars,
                                      "--max-rows", "4", "--keep-source").splitlines()))
    for kind in ["document", "region"]:
        ranked = [hit for hit in fanout if hit.get("kind") == kind]
        assert ranked and all(hit["doc_id"] == 1 and hit["name"] == list(name) for hit in ranked), fanout

    # The worker packs numeric hit triples, not JSON hit objects. Optional
    # names must line up with these tuples without changing their shape.
    pattern = b"!tag"
    payload = struct.pack("<BH", 1, len(pattern)) + pattern
    wire = struct.pack("<I", len(payload)) + payload
    p = subprocess.run([xsa, "positional-worker", ix, corpus], input=wire,
                       capture_output=True, timeout=60, check=True)
    _, answers, _ = map(json.loads, p.stdout.splitlines())
    (row,) = answers["rows"]
    assert row["hits"] == [[len(unit)-4, 0, len(unit)-4]] and row["names"] == ["chrI"], row

print("docnames: cursor, trie-stat, read, project, sample, JSON numeric IDs and verbatim filename bytes passed")
