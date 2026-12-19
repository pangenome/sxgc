#!/usr/bin/env python3
"""Private tests for the compressed chi witness chunks prototype (W15).

Subcommands:
  unit      compile and run the synthetic/multiset/corruption selftest
  convert   convert existing raw u64 chi fragments and verify the exact multiset
  check     compare a default raw-chi range work tree with a gated chunk work tree

Gate contract (W56): the compressed chi witness chunk format is the
unconditional default product format; no XSA_BUILD_* or runtime env gate is
needed and a stale PFP_COMPRESSED_CHI_CHUNKS disable value is refused.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess as sp
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
TEST_CPP = ROOT / "xsa" / "tests" / "chi_witness_chunks_test.cpp"
INCLUDE = ROOT / "xsa" / "runtime" / "bit6"
MAGIC = b"XSCHIWC1"


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def compile_unit(out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    binary = out_dir / "chi_witness_chunks_test"
    cmd = ["g++", "-std=c++17", "-O2", "-Wall", "-Wextra",
           "-DPFP_COMPRESSED_CHI_CHUNKS", f"-I{INCLUDE}", str(TEST_CPP),
           "-o", str(binary)]
    p = sp.run(cmd, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return binary


def unit(a):
    work = Path(a.work) if a.work else Path(tempfile.mkdtemp(prefix="chi-chunks-unit-"))
    binary = a.binary or compile_unit(work / "build")
    case_dir = work / "selftest"
    if case_dir.exists():
        shutil.rmtree(case_dir)
    case_dir.mkdir(parents=True)
    p = sp.run([str(binary), "selftest", str(case_dir)], capture_output=True, text=True)
    assert p.returncode == 0, (p.stdout[-2000:], p.stderr[-8000:])
    line = [s for s in p.stdout.splitlines() if s.startswith("CHI_CHUNKS_SELFTEST_PASS ")]
    assert line, p.stdout[-4000:]
    refusals = [s for s in p.stdout.splitlines() if s.startswith("REFUSAL_PASS ")]
    if a.evidence:
        ev = Path(a.evidence)
        ev.mkdir(parents=True, exist_ok=True)
        (ev / "unit.stdout.log").write_text(p.stdout)
        (ev / "unit.stderr.log").write_text(p.stderr)
    print(line[-1])
    print(f"CHI_CHUNKS_UNIT_PASS refusals={len(refusals)} binary={binary}")
    return binary, work


def find_range_base(path):
    path = Path(path)
    if (path / "range-fragment").is_dir():
        return path / "range-fragment"
    return path


def parse_log_line(log, prefix):
    lines = [s for s in log.splitlines() if s.startswith(prefix + " ")]
    assert lines, f"missing {prefix} in assembly log"
    return dict(tok.split("=", 1) for tok in lines[-1].split()[1:])


def check_work(a):
    default_base = find_range_base(a.default_work)
    chunk_base = find_range_base(a.chunk_work)
    frags = sorted((chunk_base / "fragments").glob("frag.*"),
                   key=lambda p: int(p.name.split(".")[-1]))
    assert frags, "no fragments in chunk work tree"
    groups = len(frags)
    if a.groups:
        assert groups == a.groups, (groups, a.groups)

    def rels():
        out = [f"fragments/frag.{g}" for g in range(groups)]
        out += [f"full/range.{g}/tail" for g in range(groups)]
        out += [f"full/range.{g}/chi-carry" for g in range(groups)]
        out += [f"full/range.{g}/writer-carry" for g in range(groups)]
        out += [f"wires/local.{g}" for g in range(groups)]
        out += ["trailer", "index"]
        return out

    diffs = []
    for rel in rels():
        if sha(default_base / rel) != sha(chunk_base / rel):
            diffs.append(rel)
    assert not diffs, f"default/chunk artifact differs: {diffs[:10]}"

    # chi artifacts: both default arms now use the chunk format.
    raw_bytes = 0
    chunk_bytes = 0
    raw_count_meta = 0
    for g in range(groups):
        rp = default_base / "full" / f"range.{g}" / "chi"
        cp = chunk_base / "full" / f"range.{g}" / "chi"
        assert rp.stat().st_size == cp.stat().st_size, (g, rp.stat().st_size, cp.stat().st_size)
        for path in (rp, cp):
            with open(path, "rb") as f:
                head = f.read(8)
            assert head == MAGIC, (path, head)
        with open(cp, "rb") as f:
            head = f.read(192)
        raw_count, unique_count = struct.unpack_from("<QQ", head, 40)
        raw_count_meta += raw_count
        raw_bytes += raw_count * 8
        chunk_bytes += cp.stat().st_size
    assert chunk_bytes < raw_bytes, (chunk_bytes, raw_bytes)

    # journal/tail contracts and no group/spool artifacts
    for label, base in (("default", default_base), ("chunk", chunk_base)):
        j = json.loads((base / "journal.json").read_text())
        assert j.get("format") == "xsa-range-fragment-v4", (label, j.get("format"))
        assert j.get("writer_mode") == "chi-only", (label, j.get("writer_mode"))
        assert j.get("tail_contract") == "xsa-range-tail-v2", (label, j.get("tail_contract"))
        assert j.get("groups", {}).get("count") == groups, (label, j.get("groups"))
        assert not list(base.glob("full/range.*/group")), f"{label}: group artifact"
        for t in (base / "full").glob("range.*/tail"):
            with open(t, "rb") as f:
                assert f.read(8) == b"XSAFRGT2", (label, t)
        for pat in ("rows.*", "sideband.*", "*.transport", "*.runs", "*.chi-*"):
            bad = list(base.rglob(pat))
            assert not bad, f"{label}: forbidden scratch {pat}: {bad[:3]}"
        stage = (base / "logs" / "stages.stderr").read_text()
        assert stage.count("RANGE_FRAG_ROUTE_BUILD builds=1") == 1, label

    def assembly(base):
        return (base / "logs" / "assemble.stderr").read_text()

    dlog, clog = assembly(default_base), assembly(chunk_base)
    ds = parse_log_line(dlog, "XSA_CHI_UNION_SORTED")
    cs = parse_log_line(clog, "XSA_CHI_UNION_SORTED")
    for key in ("raw", "distinct", "duplicates", "ranges"):
        assert ds[key] == cs[key], (key, ds, cs)
    assert int(cs["raw"]) == raw_count_meta, (cs["raw"], raw_count_meta)
    layout = parse_log_line(clog, "XSA_CHI_CHUNKS_LAYOUT")
    assert int(layout["fragments"]) == groups
    assert int(layout["raw"]) == raw_count_meta
    assert int(layout["raw_bytes"]) == raw_bytes
    assert int(layout["chunk_bytes"]) == chunk_bytes
    assert int(layout["saved_bytes"]) == raw_bytes - chunk_bytes
    m5 = parse_log_line(clog, "BOUNDARY_FULL_M5")
    dm5 = parse_log_line(dlog, "BOUNDARY_FULL_M5")
    for key in ("raw", "chi", "overlaps", "bytes"):
        assert dm5[key] == m5[key], (key, dm5, m5)
    dmerge = parse_log_line(dlog, "XSA_CHI_CHUNK_MERGE")
    merge = parse_log_line(clog, "XSA_CHI_CHUNK_MERGE")
    for key in ("fragments", "chunks", "ranges", "reader_fds", "fd_cache_max",
                "fanin_limit", "max_block_bytes", "cursor_buffer_credit_bytes",
                "budget_bytes", "windows"):
        assert dmerge[key] == merge[key], (key, dmerge, merge)
    assert int(merge["fragments"]) == groups, merge
    assert int(merge["chunks"]) == int(layout["chunks"]), merge
    assert int(merge["ranges"]) == int(cs["ranges"]), merge
    assert int(merge["reader_fds"]) <= min(groups, 64), merge
    assert int(merge["fd_cache_max"]) == 64, merge
    assert int(merge["fanin_limit"]) == 64, merge
    assert int(merge["max_tree_fanin"]) <= 64, merge
    assert int(merge["max_block_bytes"]) <= 8192, merge
    assert int(merge["cursor_buffer_credit_bytes"]) <= int(merge["budget_bytes"]), merge
    assert int(merge["windows"]) > 0, merge

    if a.pin and a.size:
        for label, base in (("default", default_base), ("chunk", chunk_base)):
            assert (base / "index").stat().st_size == a.size, label
            assert sha(base / "index") == a.pin, label

    print(f"CHI_CHUNKS_CHECK_PASS groups={groups} raw_multiset={raw_count_meta} "
          f"distinct={cs['distinct']} duplicates={cs['duplicates']} "
          f"raw_chi_bytes={raw_bytes} chunk_chi_bytes={chunk_bytes} "
          f"saved_bytes={raw_bytes - chunk_bytes} "
          f"ratio={raw_bytes / chunk_bytes:.3f} "
          f"chunks={layout['chunks']} chunk_windows={merge['windows']} "
          f"max_block_bytes={merge['max_block_bytes']} "
          f"cursor_buffer_credit_bytes={merge['cursor_buffer_credit_bytes']} "
          f"fragment_tail_carry_wires_trailer_index=identical "
          f"journal_v4_chi_only_tail_v2=1 no_group=1 no_spool=1")
    return


def convert(a):
    work = Path(a.work) if a.work else Path(tempfile.mkdtemp(prefix="chi-chunks-convert-"))
    binary = a.binary or compile_unit(work / "build")
    out_dir = Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if a.raw_chi:
        items = [(Path(a.raw_chi), Path(a.raw_chi).name)]
        corpus_n = a.corpus_n
    else:
        base = find_range_base(a.raw_dir)
        items = []
        for p in sorted((base / "full").glob("range.*/chi"),
                        key=lambda p: int(p.parent.name.split(".")[-1])):
            items.append((p, p.parent.name + ".chi"))
        if not a.corpus_n:
            # corpus n = text length + sentinel; derive from the raw corpus if given
            raise SystemExit("--corpus-n is required for a work directory")
        corpus_n = a.corpus_n
    raw_total = 0
    chunk_total = 0
    exact = 0
    gated_identical = 0
    for raw, name in items:
        out = out_dir / name
        p = sp.run([str(binary), "convert", str(raw), str(out), str(corpus_n)],
                   capture_output=True, text=True)
        assert p.returncode == 0, (raw, p.stdout[-2000:], p.stderr[-4000:])
        line = [s for s in p.stdout.splitlines() if s.startswith("CHI_CHUNKS_CONVERT ")]
        assert line, p.stdout
        f = dict(tok.split("=", 1) for tok in line[-1].split()[1:])
        raw_total += int(f["raw_bytes"])
        chunk_total += int(f["chunk_bytes"])
        exact += 1
        if a.gated_work:
            gbase = find_range_base(a.gated_work)
            idx = int(raw.parent.name.split(".")[-1])
            gated = gbase / "full" / f"range.{idx}" / "chi"
            assert sha(out) == sha(gated), f"converted chunk differs from gated writer: {raw}"
            gated_identical += 1
    assert raw_total > chunk_total
    print(f"CHI_CHUNKS_CONVERT_PASS fragments={exact} raw_bytes={raw_total} "
          f"chunk_bytes={chunk_total} saved_bytes={raw_total - chunk_total} "
          f"exact_multiset=1 gated_byte_identical={gated_identical}")
    return


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("unit")
    u.add_argument("--work", type=Path)
    u.add_argument("--binary", type=Path)
    u.add_argument("--evidence", type=Path)
    u.set_defaults(func=unit)

    c = sub.add_parser("check")
    c.add_argument("--default-work", type=Path, required=True)
    c.add_argument("--chunk-work", type=Path, required=True)
    c.add_argument("--groups", type=int)
    c.add_argument("--pin")
    c.add_argument("--size", type=int)
    c.set_defaults(func=check_work)

    v = sub.add_parser("convert")
    v.add_argument("--work", type=Path)
    v.add_argument("--binary", type=Path)
    v.add_argument("--raw-dir", type=Path)
    v.add_argument("--raw-chi", type=Path)
    v.add_argument("--out-dir", type=Path, required=True)
    v.add_argument("--corpus-n", type=int, required=True)
    v.add_argument("--gated-work", type=Path)
    v.set_defaults(func=convert)

    a = ap.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()
