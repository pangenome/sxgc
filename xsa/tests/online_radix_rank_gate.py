#!/usr/bin/env python3
"""Private W59 online radix-bin/superband key and rank-metadata gate.

Prototype only; not part of the product build.  Checks the private compile /
runtime gates and no-product-reference scan, then verifies on a synthetic
fixture and the 100 MB / 1 GB read-only inputs:

  * exact (type_id, off) -> vocab suffix key mapping, terminal/END rule,
    byte-key radix census (first/two-byte) vs the W30 directory, and online
    plan/refinement equality vs W33/W52 plans (including a multi-level
    refinement stress target);
  * bounded online selection from the sequential type stream with exact
    XSBANDS2 selection output vs W33 byte-for-byte (100 MB and 1 GB), per-band
    manifest fields vs W52, equal-complete-key closure, and types whose
    offsets split across bands with shared head-rank groups;
  * online occurrence-rank closure from the sequential text-order
    (type_id, rank, position) stream: exact W39/W52 shared-cache SHA/bytes/
    digest (100 MB and 1 GB), partial-band closure SHA vs the W35/W52 cache
    builder, per-band closure counts vs the W52 oracle, minimal per-rank
    store bytes, passes/stream bytes/RSS and construction work.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess as sp
import sys

ROOT = Path(__file__).resolve().parents[2]
PAGE_BYTES = 8192
PAGE_HEADER_BYTES = 40
PAGE_PAYLOAD = PAGE_BYTES - PAGE_HEADER_BYTES
HEADER_BYTES = 32768
CHILDREN_PER_PAGE = PAGE_PAYLOAD // 24
DIR_KEYS = ["magic", "version", "page_bytes", "header_bytes", "block_types", "n", "m",
            "k", "descriptors", "terminal_type", "terminal_width", "end_pred_byte",
            "pair_entries", "short_key_desc", "short_key_rows", "block_count",
            "block_pages", "child_pages", "dispatch_bytes", "dispatch_pages",
            "list_cap", "broad_lists", "list_entries", "digest", "checksum"]

PROFILES = {
    "100m": {
        "raw": "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw",
        "columns": "/tmp/range-summary-100m/columns",
        "n": 100000503,
        "target_rows": 10000000,
        "bands": 12,
        "mapping_stride": 1000,
        "selection_bytes": 145032347,
        "selection_records": 23735396,
        "selection_sha_reference": None,
        "cache_bytes": 146677760,
        "cache_sha256": "ca725f478f00143ebe23e342c518a261264093df5dbc759e2194f55fa2ed21f8",
        "cache_digest": 3720131787763375058,
        "cache_records": 3170531,
        "cache_groups": 2689467,
        "raw_lce_calls": 3170530,
        "raw_lce_bytes": 135238448,
        "multi_band_types": 2643648,
        "per_band": {
            "selected_ranks": 25862317,
            "records": 35813591,
            "groups": 23735396,
            "rmq_values": 52963802,
            "w52_record_bytes": 859526184,
            "min_record_bytes": 573017456,
            "w52_group_bytes": 591621544,
            "min_group_bytes": 496679960,
        },
        "plan_reference": "gates/receipts/pfp-scale/range-native-proof/slice-primitive/"
                          "boundary-fragment/lexical-superband-full-w34-w35-integration/"
                          "w33-full-100m/plan.json",
        "bands_reference": "gates/receipts/pfp-scale/range-native-proof/slice-primitive/"
                           "boundary-fragment/superband-selection-rank-cache/full-100m/summary.json",
    },
    "1g": {
        "raw": "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw",
        "columns": "/tmp/rowadm-parallel-16/columns",
        "n": 1000000665,
        "target_rows": 50000000,
        "bands": 23,
        "mapping_stride": 10000,
        "selection_bytes": 2220450086,
        "selection_records": 359980181,
        "selection_sha_reference": None,
        "cache_bytes": 1449984000,
        "cache_sha256": "35cc6c9044dc1c12496f55945d0399790b5a2a4daa0083e0f9ab15f6e52893bb",
        "cache_digest": 15238473416912294135,
        "cache_records": 31784026,
        "cache_groups": 25336659,
        "raw_lce_calls": 31784025,
        "raw_lce_bytes": 1758157542,
        "multi_band_types": 25062034,
        "per_band": {
            "selected_ranks": 397411099,
            "records": 646875577,
            "groups": 359980181,
            "rmq_values": 818878080,
            "w52_record_bytes": 15525013848,
            "min_record_bytes": 10350009232,
            "w52_group_bytes": 9035195216,
            "min_group_bytes": 7595274492,
        },
        "plan_reference": "gates/receipts/pfp-scale/range-native-proof/slice-primitive/"
                          "boundary-fragment/lexical-superband/1g-full-w52/full-1g/plan.json",
        "bands_reference": "gates/receipts/pfp-scale/range-native-proof/slice-primitive/"
                           "boundary-fragment/lexical-superband/1g-full-w52/full-1g/summary.json",
    },
}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fields(line):
    out = {}
    for t in line.split()[1:]:
        if "=" in t:
            k, v = t.split("=", 1)
            out[k] = v
    return out


def find_line(stderr, prefix):
    lines = [s for s in stderr.splitlines() if s.startswith(prefix + " ")]
    assert lines, f"missing {prefix} line:\n{stderr[-4000:]}"
    return fields(lines[-1])


def find_lines(stderr, prefix):
    return [fields(s) for s in stderr.splitlines() if s.startswith(prefix + " ")]


def run(cmd, env, timeout=3600, cwd=None):
    return sp.run([str(x) for x in cmd], capture_output=True, timeout=timeout, env=env, cwd=cwd)


def parse_w30_dir(path):
    b = Path(path).read_bytes()
    vals = struct.unpack_from("<8s24Q", b, 0)
    d = dict(zip(DIR_KEYS, vals))
    d["magic"] = d["magic"].decode("ascii", "replace")
    first = []
    for i in range(256):
        v = struct.unpack_from("<10Q", b, 512 + i * 80)
        first.append((v[0], v[1]))
    pairs = {}
    for i in range(d["pair_entries"]):
        page = i // CHILDREN_PER_PAGE
        slot = i % CHILDREN_PER_PAGE
        off = HEADER_BYTES + (d["block_pages"] + page) * PAGE_BYTES + PAGE_HEADER_BYTES + slot * 24
        v = struct.unpack_from("<QQQ", b, off)
        pairs[v[2]] = (v[0], v[1])
    return d, first, pairs


def parse_online_census(path):
    b = Path(path).read_bytes()
    vals = struct.unpack(f"<{len(b) // 8}Q", b)
    first = [(vals[2 * i], vals[2 * i + 1]) for i in range(256)]
    pairs = {}
    for i in range(65536):
        d, r = vals[512 + 2 * i], vals[512 + 2 * i + 1]
        if d or r:
            pairs[i] = (d, r)
    return first, pairs


def parse_selection_header(path):
    b = Path(path).read_bytes()
    off = 8
    magic = b[:8].decode("ascii", "replace")

    def u():
        nonlocal off
        v = struct.unpack_from("<Q", b, off)[0]
        off += 8
        return v

    ver = u()
    names = ["n", "m", "k", "terminal_type", "row_base", "rows", "run_base", "row_end",
             "rows_before", "rows_after", "descriptor_count", "descriptor_rows",
             "type_count", "type_lo", "type_hi", "rank_lo", "rank_hi", "rank_count",
             "head_group_count", "excluded_left_descriptors", "excluded_left_rows",
             "excluded_right_descriptors", "excluded_right_rows", "excluded_descriptors",
             "excluded_rows", "total_descriptors", "total_rows", "row0_included",
             "row0_p", "row0_h", "row0_b", "closure_ok", "equal_split", "left_strict",
             "right_strict", "have_left_excluded", "have_right_excluded",
             "first_included_type", "first_included_off", "last_included_type",
             "last_included_off", "last_excluded_left_type", "last_excluded_left_off",
             "first_excluded_type", "first_excluded_off"]
    d = {k: u() for k in names}
    for name in ["key_lo", "key_hi", "first_included_key", "last_included_key",
                 "last_excluded_left_key", "first_excluded_key"]:
        ln = u()
        d[name] = b[off:off + ln].hex()
        off += ln
    d["metadata_bytes"] = u()
    d["scanned_shapes"] = u()
    d["scanned_types"] = u()
    d["scanned_bytes"] = u()
    d["radix_desc"] = [u() for _ in range(256)]
    d["radix_rows"] = [u() for _ in range(256)]
    for g in range(3):
        cnt = u()
        d[f"group{g}"] = [(u(), u(), u(), u()) for _ in range(cnt)]
    d["type_count2"] = u()
    d["magic"] = magic
    d["version"] = ver
    return d


def parse_selection_types(path):
    """Return [(id, head, freq, payload_off, word_len, selected_offsets)] by
    skipping the exact header and decoding delta varints."""
    b = Path(path).read_bytes()
    off = 8

    def u():
        nonlocal off
        v = struct.unpack_from("<Q", b, off)[0]
        off += 8
        return v

    u()  # version
    for _ in range(4):  # n,m,k,terminal
        u()
    for _ in range(8):
        u()
    type_count = u()
    for _ in range(32):
        u()
    for _ in range(6):
        ln = u()
        off += ln
    for _ in range(4):
        u()
    for _ in range(512):
        u()
    for _ in range(3):
        cnt = u()
        off += cnt * 32
    tc2 = u()
    assert tc2 == type_count
    out = []
    prev_id = prev_head = prev_po = 0
    for i in range(type_count):
        vals = []
        for _ in range(6):
            v = 0
            shift = 0
            while True:
                c = b[off]
                off += 1
                v |= (c & 0x7f) << shift
                if not (c & 0x80):
                    break
                shift += 7
            vals.append(v)
        did, dh, freq, dpo, wlen, soff = vals
        pid = prev_id + did
        phead = prev_head + dh
        ppo = prev_po + dpo
        out.append((pid, phead, freq, ppo, wlen, soff))
        prev_id, prev_head, prev_po = pid, phead, ppo
    assert off == len(b), (path, off, len(b))
    return out


def make_fixture(root):
    """Small valid structural PFP fixture: periodic raw, duplicate complete
    keys across two nonterminal types and a terminal type whose byte string
    equals them at length 16, plus a one-byte END shape and offsets that can
    split across bands."""
    cols = root / "cols"
    cols.mkdir(parents=True, exist_ok=True)
    raw = b"AB" * 16
    assert len(raw) == 32
    (root / "raw").write_bytes(raw)
    types = [(0, 8, 1, raw[0:16]), (8, 8, 1, raw[8:24]), (16, 16, 1, raw[16:32])]
    vox = [8 * (len(types) + 1)]
    blob = b""
    for _p, _w, _f, payload in types:
        blob += payload
        vox.append(vox[-1] + len(payload))
    vocab = struct.pack(f"<{len(vox)}Q", *vox) + blob
    refs = b"".join(struct.pack("<QQQ", p, w, f) for p, w, f, _pay in types)
    (cols / "vocab").write_bytes(vocab)
    (cols / "phrases.ref").write_bytes(refs)
    (cols / "histogram").write_bytes(b"\0" * 2048)
    (cols / "parse.u64").write_bytes(struct.pack("<3Q", 0, 1, 2))
    (cols / "inverse").write_bytes(struct.pack("<3Q", 1, 2, 3))
    return {
        "raw": root / "raw", "cols": cols, "n": 32, "k": 3, "m": 3, "descriptors": 32,
        "terminal_type": 2, "terminal_width": 16, "end_pred_byte": ord("B"),
        "equal_key": ("41424142414241424142414241424142"),  # "AB"*8, 16 bytes
    }


def compile_lab(work, evidence, log_evidence, commands, env_base):
    lab = work / "online_radix_rank_lab"
    lib = work / "libs"
    lib.mkdir(parents=True, exist_ok=True)
    srdir_lab = lib / "srdir_lab"
    lab_full = lib / "lab_full"
    cmd = ["g++", "-O2", "-std=c++20", "-fopenmp", "-pthread",
           "-DPFP_ONLINE_RADIX_RANK", "-DPFP_RANK_METADATA_CACHE",
           "-I", ROOT / "xsa" / "runtime", "-I", ROOT / "xsa" / "runtime" / "bit6",
           ROOT / "xsa" / "tests" / "online_radix_rank_lab.cpp", "-o", lab]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_base, timeout=600)
    log_evidence("compile.log", p.stdout + p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    # private compile gate refuses without the macro
    bad = ["g++", "-O2", "-std=c++20", "-fopenmp", "-pthread",
           "-DPFP_RANK_METADATA_CACHE", "-I", ROOT / "xsa" / "runtime",
           "-I", ROOT / "xsa" / "runtime" / "bit6",
           ROOT / "xsa" / "tests" / "online_radix_rank_lab.cpp", "-o", work / "bad_lab"]
    commands.append(" ".join(map(str, bad)))
    pb = run(bad, env_base, timeout=300)
    log_evidence("compile-nogate.log", pb.stdout + pb.stderr)
    assert pb.returncode != 0 and b"private to the gated PFP_ONLINE_RADIX_RANK prototype" in pb.stderr
    # W30/W33/W35 oracle labs (existing private prototypes)
    for out, flags, src in (
        (srdir_lab, ["-DPFP_SHAPE_RADIX_DIRECTORY"],
         ROOT / "xsa" / "tests" / "shape_radix_directory_lab.cpp"),
        (lab_full, ["-DPFP_LEXICAL_SUPERBAND", "-DPFP_SHAPE_RADIX_DIRECTORY",
                    "-DPFP_LEXICAL_SUPERBAND_FULL", "-DPFP_RANK_METADATA_CACHE"],
         ROOT / "xsa" / "tests" / "lexical_superband_full_lab.cpp"),
    ):
        c = ["g++", "-O2", "-std=c++20", "-fopenmp", "-pthread"] + flags + [
            "-I", ROOT / "xsa" / "runtime", "-I", ROOT / "xsa" / "runtime" / "bit6",
            src, "-o", out]
        commands.append(" ".join(map(str, c)))
        q = run(c, env_base, timeout=600)
        assert q.returncode == 0, q.stderr.decode(errors="replace")[-4000:]
    # runtime gate refusal
    env_plain = dict(env_base)
    env_plain.pop("PFP_ONLINE_RADIX_RANK", None)
    p = run([lab, "census-plan", "/nonexistent", "--n", "1", "--target-rows", "1"],
            env_plain, timeout=60)
    assert p.returncode == 75 and b"runtime gate PFP_ONLINE_RADIX_RANK=1 required" in p.stderr
    # no product build/source references the private prototype
    allowed = {
        "xsa/runtime/rolling/online_radix_rank.hpp",
        "xsa/tests/online_radix_rank_lab.cpp",
        "xsa/tests/online_radix_rank_gate.py",
    }
    outside = []
    for pth in (ROOT / "xsa").rglob("*"):
        if "target" in pth.relative_to(ROOT).parts:
            continue
        if pth.is_file() and pth.suffix in (".hpp", ".h", ".cpp", ".rs", ".py", ".sh"):
            rel = str(pth.relative_to(ROOT))
            if rel in allowed:
                continue
            try:
                txt = pth.read_text(errors="ignore")
            except Exception:
                continue
            if "online_radix_rank.hpp" in txt or "online_radix_rank_lab" in txt or \
               "PFP_ONLINE_RADIX_RANK" in txt:
                outside.append(rel)
    assert not outside, f"private W59 prototype referenced outside lab/gate: {outside}"
    return lab, srdir_lab, lab_full


def synthetic_phase(work, evidence, log_evidence, commands, lab, srdir_lab, lab_full,
                    env_lab, env_srdir, env_full, summary):
    syn_root = work / "fixture"
    if syn_root.exists():
        shutil.rmtree(syn_root)
    syn = make_fixture(syn_root)
    cols = syn["cols"]
    raw = syn["raw"]
    # W30 directory on fixture for census parity
    sd_tmp = syn_root / "srdir-tmp"
    sd_tmp.mkdir(parents=True, exist_ok=True)
    srdir_bin = syn_root / "srdir.bin"
    p = run([srdir_lab, "build", cols, srdir_bin, "--n", str(syn["n"]), "--temp", sd_tmp],
            env_srdir, timeout=120)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    w30d, w30f, w30p = parse_w30_dir(srdir_bin)
    # online census + plan with refinement target 8, full mapping check
    plan_online = syn_root / "plan-online.json"
    census_bin = syn_root / "census.bin"
    p = run([lab, "census-plan", cols, "--n", str(syn["n"]), "--target-rows", "8",
             "--raw", raw, "--mapping-stride", "1", "--census-bin", census_bin,
             "--plan-out", plan_online], env_lab, timeout=120)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    log_evidence("fixture/census-plan.stderr", p.stderr)
    cf = find_line(p.stderr.decode(errors="replace"), "ONLINE_CENSUS")
    rf = find_line(p.stderr.decode(errors="replace"), "ONLINE_REFINE")
    assert int(cf["n"]) == syn["n"] and int(cf["m"]) == syn["m"] and int(cf["k"]) == syn["k"]
    assert int(cf["descriptors"]) == syn["descriptors"]
    assert int(cf["terminal_type"]) == syn["terminal_type"]
    assert int(cf["terminal_width"]) == syn["terminal_width"]
    assert int(cf["end_pred_byte"]) == syn["end_pred_byte"]
    assert int(cf["short_key_desc"]) == 1 and int(cf["short_key_rows"]) == 1
    assert int(cf["mapping_mismatches"]) == 0
    assert int(cf["mapping_checked_types"]) == syn["k"]
    assert int(cf["bucket_bytes"]) == 1052672
    assert int(rf["passes"]) >= 1
    first, pairs = parse_online_census(census_bin)
    assert first == w30f and pairs == w30p, "fixture census differs from W30 directory"
    for k in ("n", "m", "k", "descriptors", "terminal_type", "terminal_width",
              "end_pred_byte", "short_key_desc", "short_key_rows"):
        assert w30d[k] == int(cf[k]), (k, w30d[k], cf[k])
    # fresh W33 plan from the W30 directory must equal online plan
    w33_plan_bin = syn_root / "w33-plan.bin"
    w33_plan_json = syn_root / "w33-plan.json"
    p = run([lab_full, "plan", raw, cols, "--directory", srdir_bin, "--target-rows", "8",
             "--plan-bin", w33_plan_bin, "--out", w33_plan_json], env_full, timeout=120)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    on = json.loads(plan_online.read_text())
    ref = json.loads(w33_plan_json.read_text())
    assert all(on[k] == ref[k] for k in ("n", "m", "k", "descriptors", "terminal_type",
                                         "target_rows", "bands", "trace")), "fixture plan differs"
    # online selection + offsets split across bands + exact W35/W52 cache
    sel_dir = syn_root / "sel"
    sel_dir.mkdir(parents=True, exist_ok=True)
    p = run([lab, "run", cols, "--n", str(syn["n"]), "--target-rows", "8",
             "--outdir", sel_dir, "--raw", raw, "--mapping-stride", "1"],
            env_lab, timeout=120)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    log_evidence("fixture/run.stderr", p.stderr)
    sf = find_line(p.stderr.decode(errors="replace"), "ONLINE_SELECT")
    assert int(sf["descriptors"]) == syn["descriptors"]
    assert int(sf["census_desc"]) == syn["descriptors"]
    assert int(sf["census_rows"]) == syn["n"]
    sel_files = sorted(sel_dir.glob("selection-*.bin"),
                       key=lambda q: int(q.name.split("-")[1].split(".")[0]))
    assert len(sel_files) == len(on["bands"])
    per_type_offsets = {}
    per_type_head = {}
    per_type_bands = {}
    for bi, sfpath in enumerate(sel_files):
        h = parse_selection_header(sfpath)
        assert h["closure_ok"] == 1 and h["equal_split"] == 0
        assert h["magic"] == "XSBANDS2" and h["version"] == 1
        for tid, head, freq, po, wlen, soff in parse_selection_types(sfpath):
            per_type_offsets[tid] = per_type_offsets.get(tid, 0) + soff
            per_type_head.setdefault(tid, (head, freq))
            assert per_type_head[tid] == (head, freq)
            per_type_bands.setdefault(tid, set()).add(bi)
    widths = {0: 8, 1: 8, 2: 16}
    assert per_type_offsets == widths, per_type_offsets
    multi = sum(1 for tid in per_type_bands if len(per_type_bands[tid]) > 1)
    assert multi == 3, per_type_bands
    # equal complete byte-key closure at the 16-byte duplicate key
    eq_dir = syn_root / "eq"
    eq_dir.mkdir(parents=True, exist_ok=True)
    p = run([lab, "select-split", cols, "--n", str(syn["n"]), "--split-hex",
             syn["equal_key"], "--outdir", eq_dir], env_lab, timeout=120)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    e0 = parse_selection_header(eq_dir / "selection-0.bin")
    e1 = parse_selection_header(eq_dir / "selection-1.bin")
    assert e0["closure_ok"] == 1 and e1["closure_ok"] == 1
    assert e0["equal_split"] == 0 and e1["equal_split"] == 0
    assert e0["descriptor_count"] + e1["descriptor_count"] == syn["descriptors"]
    # The 3 shapes with the exact 16-byte key (t0 off0, t1 off0, terminal off0)
    # all lie in band 1; the strict byte bound does not split equal keys.
    assert e0["first_excluded_key"] == syn["equal_key"]
    assert e1["key_lo"] == syn["equal_key"]
    # Two equal nonterminal 16-byte keys share the byte min_group; the terminal
    # 16-byte shape with the same bytes sorts after them by the terminal flag
    # and is also in band 1 (equal byte keys are never split).
    assert len(e0["group2"]) == 2, len(e0["group2"])
    assert e0["descriptor_count"] == 13 and e1["descriptor_count"] == 19
    # exact W35/W52 rank cache on the fixture
    online_cache = syn_root / "online-cache.bin"
    p = run([lab, "rank-cache", raw, cols, "--selection-dir", sel_dir,
             "--out", online_cache, "--verify"], env_lab, timeout=120)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    log_evidence("fixture/rank-cache.stderr", p.stderr)
    uf = find_line(p.stderr.decode(errors="replace"), "ONLINE_UNION")
    assert int(uf["union_types"]) == 3 and int(uf["multi_band_types"]) == 3
    oracle_cache = syn_root / "oracle-cache.bin"
    p = run([lab_full, "build-rank-cache-from-selection", raw, cols, oracle_cache] +
            [str(x) for x in sel_files] + ["--verify-cache"], env_full, timeout=120)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    assert sha_file(online_cache) == sha_file(oracle_cache), "fixture rank cache differs"
    # ---- W61 streamed canonical XSRKMC01 writer on the fixture ----
    stream_tmp = syn_root / "stream-tmp"
    stream_tmp.mkdir(parents=True, exist_ok=True)
    stream_cache = syn_root / "stream-cache.bin"
    cmd = [lab, "rank-cache-stream", raw, cols, "--n", str(syn["n"]), "--full",
           "--out", stream_cache, "--temp", stream_tmp, "--verify"]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_lab, timeout=120)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    log_evidence("fixture/rank-cache-stream.stderr", p.stderr)
    swtext = p.stderr.decode(errors="replace")
    swf = find_line(swtext, "ONLINE_STREAM_WRITE")
    swrss = find_line(swtext, "ONLINE_RSS")
    assert sha_file(stream_cache) == sha_file(oracle_cache), "fixture streamed cache differs"
    assert int(swf["records"]) == 3 and int(swf["groups"]) == 3
    assert int(swf["field_bytes"]) == 4
    # exact band-0 partial streamed cache vs the W59 builder
    old_band0 = syn_root / "online-band0-cache.bin"
    p = run([lab, "rank-cache-single", raw, cols, "--selection-file", sel_files[0],
             "--out", old_band0, "--verify"], env_lab, timeout=120)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    stream_band0 = syn_root / "stream-band0-cache.bin"
    cmd = [lab, "rank-cache-stream", raw, cols, "--selection-file", sel_files[0],
           "--out", stream_band0, "--temp", stream_tmp, "--verify"]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_lab, timeout=120)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    log_evidence("fixture/rank-cache-stream-band0.stderr", p.stderr)
    sb0 = find_line(p.stderr.decode(errors="replace"), "ONLINE_STREAM_WRITE")
    assert sha_file(stream_band0) == sha_file(old_band0), "fixture streamed band0 differs"
    # named streamed-writer refusals (all unlink partial output)
    refusal_probes = [
        (["--leaf-credit", "64"], "leaf_credit_exceeded"),
        (["--bucket-credit", "1024"], "bucket_credit_shortfall"),
        (["--temp-cap", "10"], "temp_cap"),
        (["--raw-credit", "1024"], "raw_cache_credit"),
        (["--group-tree-credit", "8"], "group_tree_credit"),
        (["--max-bytes", "1000"], "cache_cap"),
        (["--bitmap-credit", "8"], "bitmap_credit_exceeded"),
        (["--bucket-buffer", "8"], "bucket_buffer_extent"),
        (["--bucket-fanout", "1"], "invalid_control"),
    ]
    refusal_results = {}
    for flags, kind in refusal_probes:
        rout = syn_root / f"refuse-{kind}.bin"
        rout.unlink(missing_ok=True)
        cmd = [lab, "rank-cache-stream", raw, cols, "--n", str(syn["n"]), "--full",
               "--out", rout, "--temp", stream_tmp] + flags
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, env_lab, timeout=120)
        err = p.stderr.decode(errors="replace")
        assert p.returncode != 0 and f"kind={kind}" in err, (kind, err[-2000:])
        assert not rout.exists(), f"refusal left partial output for {kind}"
        refusal_results[kind] = True
    # sizing + chunked rank addressing helpers exercised on fixture
    p = run([lab, "sizing", "--records", "3", "--groups", "3", "--rmq-values", "6",
             "--field-bytes", "4", "--m", "3", "--n", "32", "--chunk-ranks", "2"],
            env_lab, timeout=60)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-2000:]
    log_evidence("fixture/sizing.stderr", p.stderr)
    siz = find_line(p.stderr.decode(errors="replace"), "ONLINE_SIZING")
    chunk = find_line(p.stderr.decode(errors="replace"), "ONLINE_RANK_CHUNK")
    assert int(siz["min_data_bytes"]) == 108 and int(siz["min_file_bytes"]) == 49152
    assert int(chunk["chunk_count"]) == 2 and int(chunk["index_bytes"]) == 16
    stream_fixture = {
        "rank_cache_sha256": sha_file(stream_cache),
        "rank_cache_bytes": stream_cache.stat().st_size,
        "equal_w35_w52_w59_oracle": True,
        "digest": int(swf["digest"]),
        "records": int(swf["records"]), "groups": int(swf["groups"]),
        "leaf_peak_bytes": int(swf["leaf_peak_bytes"]),
        "leaf_credit_bytes": int(swf["leaf_credit_bytes"]),
        "bucket_buffer_total_bytes": int(swf["bucket_buffer_total_bytes"]),
        "bucket_credit_bytes": int(swf["bucket_credit_bytes"]),
        "raw_cache_credit_bytes": int(swf["raw_cache_credit_bytes"]),
        "raw_page_loads": int(swf["raw_page_loads"]),
        "temp_peak_bytes": int(swf["temp_peak_bytes"]),
        "finalize_read_bytes": int(swf["finalize_read_bytes"]),
        "band0_sha256": sha_file(stream_band0),
        "band0_bytes": stream_band0.stat().st_size,
        "band0_equal_w59_builder": True,
        "refusals": refusal_results,
        "sizing_fixture": {"min_data_bytes": int(siz["min_data_bytes"]),
                           "min_file_bytes": int(siz["min_file_bytes"]),
                           "chunk_count": int(chunk["chunk_count"]),
                           "chunk_index_bytes": int(chunk["index_bytes"])},
        "rss": swrss,
    }
    summary["fixture"] = {
        "n": syn["n"], "k": syn["k"], "m": syn["m"], "descriptors": syn["descriptors"],
        "terminal_type": syn["terminal_type"], "terminal_width": syn["terminal_width"],
        "end_pred_byte": syn["end_pred_byte"], "short_key_desc": 1,
        "mapping_checked_types": int(cf["mapping_checked_types"]),
        "mapping_checked_bytes": int(cf["mapping_checked_bytes"]),
        "mapping_mismatches": 0,
        "census_first_pair_equal_w30": True,
        "plan_equal_w33": True,
        "refine_passes": int(rf["passes"]),
        "refine_peak_bucket_bytes": int(rf["peak_bucket_bytes"]),
        "bands": len(sel_files), "per_type_offsets_sum_equals_width": True,
        "multi_band_types": int(uf["multi_band_types"]),
        "equal_key_split": {
            "split_hex": syn["equal_key"], "band0_descriptors": e0["descriptor_count"],
            "band1_descriptors": e1["descriptor_count"],
            "band0_rows": e0["descriptor_rows"], "band1_rows": e1["descriptor_rows"],
            "first_excluded_key": e0["first_excluded_key"],
            "equal_group_shapes": len(e0["group2"]),
            "closure_ok": True, "equal_split": False,
        },
        "rank_cache_sha256": sha_file(online_cache),
        "rank_cache_bytes": online_cache.stat().st_size,
        "rank_cache_equal_w35_w52_oracle": True,
        "bucket_bytes": int(cf["bucket_bytes"]),
        "streamed_rank_cache": stream_fixture,
    }


def profile_phase(profile, args, work, evidence, log_evidence, commands, lab, srdir_lab,
                  lab_full, env_lab, env_srdir, env_full, env_base, summary):
    prof = PROFILES[profile]
    raw = Path(args.raw or prof["raw"])
    cols = Path(args.columns or prof["columns"])
    n = prof["n"]
    target = prof["target_rows"]
    wdir = work / profile
    wdir.mkdir(parents=True, exist_ok=True)
    rss_lines = []
    # ---- W30 directory fresh + verify ----
    srdir_bin = wdir / "srdir.bin"
    srdir_tmp = wdir / "srdir-tmp"
    if srdir_tmp.exists():
        shutil.rmtree(srdir_tmp)
    srdir_tmp.mkdir(parents=True)
    cmd = ["PFP_SHAPE_RADIX_DIRECTORY=1", srdir_lab, "build", cols, srdir_bin,
           "--n", str(n), "--temp", srdir_tmp]
    commands.append(" ".join(map(str, cmd)))
    p = run([srdir_lab, "build", cols, srdir_bin, "--n", str(n), "--temp", srdir_tmp],
            env_srdir, timeout=1800)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    log_evidence(f"{profile}/srdir-build.stderr", p.stderr)
    w30_build = find_line(p.stderr.decode(errors="replace"), "SRDIR_BUILD")
    p = run([srdir_lab, "verify", srdir_bin], env_srdir, timeout=600)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    log_evidence(f"{profile}/srdir-verify.stderr", p.stderr)
    w30d, w30f, w30p = parse_w30_dir(srdir_bin)
    w30 = {
        "bytes": srdir_bin.stat().st_size,
        "sha256": sha_file(srdir_bin),
        "build": w30_build,
    }
    # ---- online census + plan ----
    online_dir = wdir / "online"
    sel_dir = online_dir / "sel"
    if sel_dir.exists():
        shutil.rmtree(sel_dir)
    sel_dir.mkdir(parents=True)
    plan_online = online_dir / "plan.json"
    census_bin = online_dir / "census.bin"
    cmd = [lab, "run", cols, "--n", str(n), "--target-rows", str(target),
           "--outdir", sel_dir, "--raw", raw, "--mapping-stride", str(prof["mapping_stride"]),
           "--census-bin", census_bin, "--plan-out", plan_online]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_lab, timeout=3600)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    log_evidence(f"{profile}/online-run.stderr", p.stderr)
    text = p.stderr.decode(errors="replace")
    cf = find_line(text, "ONLINE_CENSUS")
    rf = find_line(text, "ONLINE_REFINE")
    pf = find_line(text, "ONLINE_PLAN")
    sf = find_line(text, "ONLINE_SELECT")
    phf = find_line(text, "ONLINE_PHASE")
    rss = find_line(text, "ONLINE_RSS")
    rss_lines.append(rss)
    # census header exact vs W30
    for k in ("n", "m", "k", "descriptors", "terminal_type", "terminal_width",
              "end_pred_byte", "short_key_desc", "short_key_rows"):
        assert int(cf[k]) == int(w30d[k]), (profile, k, cf[k], w30d[k])
    first, pairs = parse_online_census(census_bin)
    assert first == w30f and pairs == w30p, f"{profile}: census differs from W30 directory"
    assert int(cf["mapping_mismatches"]) == 0
    assert int(cf["bucket_bytes"]) == 1052672
    # plan exact vs committed reference and fresh W33 plan
    on_plan = json.loads(plan_online.read_text())
    ref_plan = json.loads((ROOT / prof["plan_reference"]).read_text())
    plan_keys = ("n", "m", "k", "descriptors", "terminal_type", "target_rows", "bands", "trace")
    assert all(on_plan[k] == ref_plan[k] for k in plan_keys), f"{profile}: plan differs from receipt"
    w33_plan_bin = wdir / "w33-plan.bin"
    w33_plan_json = wdir / "w33-plan.json"
    p = run([lab_full, "plan", raw, cols, "--directory", srdir_bin,
             "--target-rows", str(target), "--plan-bin", w33_plan_bin,
             "--out", w33_plan_json], env_full, timeout=1200)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    log_evidence(f"{profile}/w33-plan.stderr", p.stderr)
    ref_fresh = json.loads(w33_plan_json.read_text())
    assert all(on_plan[k] == ref_fresh[k] for k in plan_keys), f"{profile}: fresh W33 plan differs"
    # selection summary exact
    assert int(sf["selection_file_bytes"]) == prof["selection_bytes"], (profile, sf)
    assert int(sf["selected_type_records"]) == prof["selection_records"]
    assert int(sf["bands"]) == prof["bands"]
    assert int(sf["descriptors"]) == int(w30d["descriptors"])
    # parse all selection headers: manifest/boundary partition + W52 band fields
    sel_files = sorted(sel_dir.glob("selection-*.bin"),
                       key=lambda q: int(q.name.split("-")[1].split(".")[0]))
    assert len(sel_files) == prof["bands"]
    ref_bands = json.loads((ROOT / prof["bands_reference"]).read_text())["local_bands"]
    assert len(ref_bands) == prof["bands"]
    sum_desc = sum_rows = sum_types = sum_ranks = 0
    sel_sizes = []
    for i, (sp, rb) in enumerate(zip(sel_files, ref_bands)):
        h = parse_selection_header(sp)
        assert h["magic"] == "XSBANDS2" and h["version"] == 1
        assert h["closure_ok"] == 1 and h["equal_split"] == 0
        assert h["key_lo"] == rb["lo_hex"] and h["key_hi"] == rb["hi_hex"]
        for k in ("descriptor_count", "descriptor_rows", "type_count", "rank_count",
                  "rows", "row_base", "row_end"):
            assert h[k] == int(rb[k]), (profile, i, k, h[k], rb[k])
        assert h["type_count2"] == h["type_count"]
        sel_sizes.append(sp.stat().st_size)
        sum_desc += h["descriptor_count"]
        sum_rows += h["rows"]
        sum_types += h["type_count"]
        sum_ranks += h["rank_count"]
    assert sum_desc == int(w30d["descriptors"])
    assert sum_rows == n + 1
    # Active-band window union audit: how much a shared per-window rank store
    # would touch (types whose offsets split across bands are shared groups).
    window_audit = {}
    for nwin in (2, 4, 8):
        if nwin >= len(sel_files):
            continue
        cmd = [lab, "union-audit"] + [str(x) for x in sel_files[:nwin]]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, env_lab, timeout=1800)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
        fa = find_line(p.stderr.decode(errors="replace"), "ONLINE_UNION_AUDIT")
        window_audit[str(nwin)] = {
            "selection_files": int(fa["selection_files"]),
            "type_band_records": int(fa["type_band_records"]),
            "union_types": int(fa["union_types"]),
            "multi_band_types": int(fa["multi_band_types"]),
            "selected_rank_total": int(fa["selected_rank_total"]),
        }
    window_audit[str(len(sel_files))] = {
        "selection_files": len(sel_files),
        "note": "full union measured by rank-cache",
    }
    # selection SHA byte-identical vs fresh W33 oracle
    w33_sel = wdir / "w33sel"
    w33_sha_equal = None
    if args.w33_select_oracle:
        if w33_sel.exists():
            shutil.rmtree(w33_sel)
        w33_sel.mkdir(parents=True)
        cmd = [lab_full, "select-all", raw, cols, "--plan-bin", w33_plan_bin,
               "--outdir", w33_sel, "--directory", srdir_bin, "--compact-selection"]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, env_full, timeout=3600)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        log_evidence(f"{profile}/w33-select-all.stderr", p.stderr)
        w33_files = sorted(w33_sel.glob("selection-*.bin"),
                           key=lambda q: int(q.name.split("-")[1].split(".")[0]))
        assert len(w33_files) == len(sel_files)
        for a, b in zip(sel_files, w33_files):
            assert sha_file(a) == sha_file(b), f"{profile}: selection differs {a.name}"
        w33_sha_equal = True
        shutil.rmtree(w33_sel)
        # keep work disk bounded; selection files are deterministic
    # equal-key closure probe at K9 on 100m; also offset split count from union
    equal_probe = None
    if profile == "100m":
        eq_dir = wdir / "eq"
        if eq_dir.exists():
            shutil.rmtree(eq_dir)
        eq_dir.mkdir(parents=True)
        K = "09090909097d0a0909"
        p = run([lab, "select-split", cols, "--n", str(n), "--split-hex", K,
                 "--outdir", eq_dir], env_lab, timeout=600)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
        log_evidence(f"{profile}/equal-key-split.stderr", p.stderr)
        e0 = parse_selection_header(eq_dir / "selection-0.bin")
        e1 = parse_selection_header(eq_dir / "selection-1.bin")
        assert e0["closure_ok"] == 1 and e1["closure_ok"] == 1
        assert e0["equal_split"] == 0 and e1["equal_split"] == 0
        assert e0["descriptor_count"] == 3021 and e1["descriptor_count"] == 95431495
        assert e0["descriptor_rows"] == 3354 and e1["descriptor_rows"] == 99997149
        assert e0["first_excluded_key"] == K and e1["key_lo"] == K
        assert len(e0["group2"]) == 80
        equal_probe = {
            "split_hex": K, "band0_descriptors": e0["descriptor_count"],
            "band1_descriptors": e1["descriptor_count"],
            "band0_rows": e0["descriptor_rows"], "band1_rows": e1["descriptor_rows"],
            "equal_key_group_shapes": len(e0["group2"]),
            "closure_ok": True, "equal_split": False,
        }
        shutil.rmtree(eq_dir)
    # online refinement stress: target 2M on 100m, exact plan vs fresh W33 plan
    refine_probe = None
    if profile == "100m":
        rdir = wdir / "refine2m"
        rdir.mkdir(parents=True, exist_ok=True)
        rp_on = rdir / "online.json"
        rp_w33 = rdir / "w33.json"
        rp_bin = rdir / "w33.bin"
        rcmd = [lab, "census-plan", cols, "--n", str(n), "--target-rows", "2000000",
                "--plan-out", rp_on]
        commands.append(" ".join(map(str, rcmd)))
        p = run(rcmd, env_lab, timeout=1200)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
        log_evidence(f"{profile}/refine2m-online.stderr", p.stderr)
        rrf = find_line(p.stderr.decode(errors="replace"), "ONLINE_REFINE")
        p = run([lab_full, "plan", raw, cols, "--directory", srdir_bin,
                 "--target-rows", "2000000", "--plan-bin", rp_bin, "--out", rp_w33],
                env_full, timeout=1200)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
        a = json.loads(rp_on.read_text())
        b = json.loads(rp_w33.read_text())
        assert all(a[k] == b[k] for k in plan_keys), "refine 2M plan differs from W33"
        refine_probe = {
            "target_rows": 2000000, "bands": len(a["bands"]),
            "refine_passes": int(rrf["passes"]),
            "over_targets": int(rrf["over_targets"]),
            "peak_bucket_bytes": int(rrf["peak_bucket_bytes"]),
            "total_bucket_bytes": int(rrf["total_bucket_bytes"]),
            "stream_bytes": int(rrf["stream_bytes"]),
            "plan_equal_w33": True, "trace": a["trace"],
        }
        # named refine bucket budget refusal
        p = run([lab, "census-plan", cols, "--n", str(n), "--target-rows", "100"],
                env_lab, timeout=300)
        assert p.returncode != 0 and b"kind=refine_bucket_budget" in p.stderr
        refine_probe["bucket_budget_refusal"] = True
        rp_bin.unlink(missing_ok=True)
    # ---- online rank cache full union vs W39/W52 oracle ----
    online_cache = online_dir / "shared-rank-cache.bin"
    cmd = [lab, "rank-cache", raw, cols, "--selection-dir", sel_dir,
           "--out", online_cache, "--verify"]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_lab, timeout=3600)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    log_evidence(f"{profile}/rank-cache.stderr", p.stderr)
    rtext = p.stderr.decode(errors="replace")
    uf = find_line(rtext, "ONLINE_UNION")
    wif = find_line(rtext, "ONLINE_WIDTH_INDEX")
    rk = find_line(rtext, "ONLINE_RANK")
    cb = find_line(rtext, "ONLINE_CACHE_BUILD")
    rph = find_line(rtext, "ONLINE_RANK_PHASE")
    rrss = find_line(rtext, "ONLINE_RSS")
    rss_lines.append(rrss)
    assert int(uf["multi_band_types"]) == prof["multi_band_types"], (profile, uf)
    assert online_cache.stat().st_size == prof["cache_bytes"]
    assert sha_file(online_cache) == prof["cache_sha256"], f"{profile}: rank cache sha differs"
    assert int(cb["digest"]) == prof["cache_digest"]
    assert int(cb["records"]) == prof["cache_records"]
    assert int(cb["groups"]) == prof["cache_groups"]
    assert int(rk["raw_lce_calls"]) == prof["raw_lce_calls"]
    assert int(rk["raw_lce_bytes"]) == prof["raw_lce_bytes"]
    assert int(rk["passes"]) == 2
    assert int(rk["events"]) == 2 * int(w30d["m"])
    assert int(rk["stream_bytes"]) == 2 * 16 * int(w30d["m"])
    # minimal store bytes vs W52
    w52_data = int(rk["w52_record_bytes"]) + int(rk["w52_group_bytes"])
    min_data = int(rk["min_record_bytes"]) + int(rk["min_group_bytes"])
    overhead = online_cache.stat().st_size - w52_data
    min_file_bytes = min_data + overhead
    # ---- W61 streamed XSRKMC01 writer full shared union (no records/groups) ----
    stream_tmp = wdir / "stream-tmp"
    if stream_tmp.exists():
        shutil.rmtree(stream_tmp)
    stream_tmp.mkdir(parents=True)
    stream_cache = online_dir / "stream-rank-cache.bin"
    cmd = [lab, "rank-cache-stream", raw, cols, "--n", str(n), "--full",
           "--out", stream_cache, "--temp", stream_tmp, "--verify"]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_lab, timeout=3600)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    log_evidence(f"{profile}/rank-cache-stream.stderr", p.stderr)
    swtext = p.stderr.decode(errors="replace")
    swf = find_line(swtext, "ONLINE_STREAM_WRITE")
    swph = find_line(swtext, "ONLINE_STREAM_PHASE")
    swrss = find_line(swtext, "ONLINE_RSS")
    rss_lines.append(swrss)
    assert stream_cache.stat().st_size == prof["cache_bytes"]
    assert sha_file(stream_cache) == prof["cache_sha256"], f"{profile}: streamed cache sha differs"
    for k in ("records", "groups", "rmq_values", "record_pages", "group_pages",
              "group_payload_bytes", "field_bytes", "index_stride",
              "index_field_bytes", "record_index_entries", "group_index_entries",
              "index_bytes", "digest", "file_bytes"):
        assert int(swf[k]) == int(cb[k]), (profile, k, swf[k], cb[k])
    for k in ("raw_lce_calls", "raw_lce_bytes"):
        assert int(swf[k]) == int(rk[k]), (profile, k, swf[k], rk[k])
    for k in ("selected_ranks", "base_ranks", "extra_only_ranks", "need_ranks"):
        assert int(swf[k]) == int(rk[k]), (profile, k, swf[k], rk[k])
    assert int(swf["passes"]) == 2
    assert int(swf["events"]) == 2 * int(w30d["m"])
    assert int(swf["stream_bytes"]) == 2 * 16 * int(w30d["m"])
    assert int(swf["leaf_peak_bytes"]) <= int(swf["leaf_credit_bytes"])
    assert int(swf["bucket_peak_buffer_bytes"]) <= int(swf["bucket_credit_bytes"])
    assert int(swf["raw_cache_credit_bytes"]) <= 64 * 1024 * 1024
    sw_vmhwm = int(swrss["vmhwm_kib"])
    assert sw_vmhwm < 512 * 1024, (profile, sw_vmhwm)
    # ---- bounded paged window over the shared store ----
    cmd = [lab, "rank-window", stream_cache, "--cache-pages", "8",
           "--credit", "65536", "--count", "4096", "--stride", "1"]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_lab, timeout=600)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    log_evidence(f"{profile}/rank-window.stderr", p.stderr)
    rw = find_line(p.stderr.decode(errors="replace"), "ONLINE_RANK_WINDOW")
    assert int(rw["found"]) == int(rw["requested"]) == 4096
    assert int(rw["cache_pages"]) * 8192 <= int(rw["credit_bytes"])
    # ---- minimal-store sizing and 64-bit rank-chunk plan ----
    def sizing_call(records, groups, rmq_values, fb, mm, nn, chunk_ranks):
        cmd = [lab, "sizing", "--records", str(records), "--groups", str(groups),
               "--rmq-values", str(rmq_values), "--field-bytes", str(fb),
               "--m", str(mm), "--n", str(nn), "--chunk-ranks", str(chunk_ranks)]
        commands.append(" ".join(map(str, cmd)))
        q = run(cmd, env_lab, timeout=120)
        assert q.returncode == 0, q.stderr.decode(errors="replace")[-2000:]
        t = q.stderr.decode(errors="replace")
        return find_line(t, "ONLINE_SIZING"), find_line(t, "ONLINE_RANK_CHUNK")
    recs = int(swf["records"]); grps = int(swf["groups"]); rmqv = int(swf["rmq_values"])
    mm0 = int(w30d["m"]); nn0 = int(w30d["n"]); kk0 = int(w30d["k"])
    sizes = {}
    for tag, fb in (("measured_fb4", 4), ("measured_fb8", 8)):
        a, b = sizing_call(recs, grps, rmqv, fb, mm0, nn0, 262144)
        sizes[tag] = {"sizing": a, "rank_chunk": b}
    for tag, target_bytes in (("100g", 100_000_000_000), ("pile", 1_307_910_000_000)):
        sc = target_bytes / raw.stat().st_size
        pr = int(round(recs * sc)); pg = int(round(grps * sc)); pq = int(round(rmqv * sc))
        pm = int(round(mm0 * sc)); pn = int(round(nn0 * sc)); pk = int(round(kk0 * sc))
        pf8 = 8 if (pn >= 2 ** 32 or pm >= 2 ** 32 or pk >= 2 ** 32) else 4
        a, b = sizing_call(pr, pg, pq, pf8, pm, pn, 262144)
        sizes[tag] = {"scale": sc, "projected": {"records": pr, "groups": pg,
                     "rmq_values": pq, "m": pm, "n": pn, "k": pk},
                     "field_bytes_geometry": pf8, "sizing": a, "rank_chunk": b}
    # ---- partial-band exact closure vs W33/W35 oracle builder ----
    band0_online = online_dir / "band0-cache.bin"
    cmd = [lab, "rank-cache-single", raw, cols, "--selection-file", sel_files[0],
           "--out", band0_online, "--verify"]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_lab, timeout=3600)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    log_evidence(f"{profile}/band0-rank.stderr", p.stderr)
    b0text = p.stderr.decode(errors="replace")
    b0rk = find_line(b0text, "ONLINE_RANK")
    b0rss = find_line(b0text, "ONLINE_RSS")
    rss_lines.append(b0rss)
    band0_oracle = wdir / "band0-oracle-cache.bin"
    cmd = [lab_full, "build-rank-cache-from-selection", raw, cols, band0_oracle,
           sel_files[0], "--verify-cache"]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_full, timeout=3600)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    log_evidence(f"{profile}/band0-oracle.stderr", p.stderr)
    b0_of = find_line(p.stderr.decode(errors="replace"), "SUPERBAND_RANK_CACHE_BUILD")
    band0_online_sha = sha_file(band0_online)
    band0_oracle_sha = sha_file(band0_oracle)
    assert band0_online_sha == band0_oracle_sha, f"{profile}: band0 cache differs"
    assert int(b0rk["records"]) == int(b0_of["records"])
    assert int(b0rk["groups"]) == int(b0_of["groups"])
    assert int(b0rk["raw_lce_calls"]) == int(b0_of["raw_lce_calls"])
    assert int(b0rk["raw_lce_bytes"]) == int(b0_of["raw_lce_bytes"])
    band0_oracle.unlink(missing_ok=True)
    # W61 streamed partial band-0 closure, exact vs W35/W52/W59 builder
    stream_band0 = online_dir / "stream-band0-cache.bin"
    cmd = [lab, "rank-cache-stream", raw, cols, "--selection-file", sel_files[0],
           "--out", stream_band0, "--temp", stream_tmp, "--verify"]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_lab, timeout=3600)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    log_evidence(f"{profile}/rank-cache-stream-band0.stderr", p.stderr)
    sb0text = p.stderr.decode(errors="replace")
    sb0f = find_line(sb0text, "ONLINE_STREAM_WRITE")
    sb0rss = find_line(sb0text, "ONLINE_RSS")
    rss_lines.append(sb0rss)
    assert sha_file(stream_band0) == band0_oracle_sha, f"{profile}: streamed band0 differs"
    assert stream_band0.stat().st_size == band0_online.stat().st_size
    for k in ("records", "groups", "base_ranks", "extra_only_ranks", "need_ranks",
              "rmq_values", "raw_lce_calls", "raw_lce_bytes", "field_bytes"):
        assert int(sb0f[k]) == int(b0rk[k]), (profile, "band0", k, sb0f[k], b0rk[k])
    assert int(sb0f["leaf_peak_bytes"]) <= int(sb0f["leaf_credit_bytes"])
    # ---- per-band closure counts vs W52 oracle aggregate ----
    cmd = [lab, "rank-band-counts", cols, "--selection-dir", sel_dir]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_lab, timeout=3600)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    log_evidence(f"{profile}/rank-band-counts.stderr", p.stderr)
    btext = p.stderr.decode(errors="replace")
    bands = find_lines(btext, "ONLINE_BAND")
    bt = find_line(btext, "ONLINE_BAND_TOTAL")
    brss = find_line(btext, "ONLINE_RSS")
    rss_lines.append(brss)
    assert len(bands) == prof["bands"]
    for i, (bf, rb) in enumerate(zip(bands, ref_bands)):
        assert int(bf["types"]) == int(rb["type_count"]), (profile, i, "types")
        assert int(bf["selected_ranks"]) == int(rb["rank_count"]), (profile, i, "ranks")
        assert int(bf["records"]) == int(rb["rank_cache_emit"]["records_cached"]), (profile, i, "records")
        assert int(bf["groups"]) == int(rb["rank_cache_emit"]["groups_cached"]), (profile, i, "groups")
    pbx = prof["per_band"]
    for k in ("selected_ranks", "records", "groups", "rmq_values", "w52_record_bytes",
              "min_record_bytes", "w52_group_bytes", "min_group_bytes"):
        assert int(bt[k]) == pbx[k], (profile, k, bt[k], pbx[k])
    # test input sizes and load
    summary[profile] = {
        "inputs": {
            "raw": str(raw), "raw_bytes": raw.stat().st_size,
            "columns": str(cols),
            "vocab_bytes": (cols / "vocab").stat().st_size,
            "phrases_ref_bytes": (cols / "phrases.ref").stat().st_size,
            "parse_bytes": (cols / "parse.u64").stat().st_size,
            "inverse_bytes": (cols / "inverse").stat().st_size,
        },
        "w30_directory": {
            "bytes": w30["bytes"], "sha256": w30["sha256"],
            "build": w30_build,
            "census_first_pair_equal": True,
        },
        "census": {
            "n": int(cf["n"]), "m": int(cf["m"]), "k": int(cf["k"]),
            "descriptors": int(cf["descriptors"]),
            "terminal_type": int(cf["terminal_type"]),
            "terminal_width": int(cf["terminal_width"]),
            "end_pred_byte": int(cf["end_pred_byte"]),
            "short_key_desc": int(cf["short_key_desc"]),
            "short_key_rows": int(cf["short_key_rows"]),
            "nonempty_pairs": int(cf["nonempty_pairs"]),
            "types": int(cf["types"]), "shapes": int(cf["shapes"]),
            "bytes_read": int(cf["bytes_read"]),
            "bucket_bytes": int(cf["bucket_bytes"]),
            "mapping_checked_types": int(cf["mapping_checked_types"]),
            "mapping_checked_bytes": int(cf["mapping_checked_bytes"]),
            "mapping_mismatches": int(cf["mapping_mismatches"]),
            "scan_s": float(cf["scan_s"]),
        },
        "plan": {
            "target_rows": int(pf["target_rows"]), "bands": len(on_plan["bands"]),
            "trace": on_plan["trace"],
            "refine_passes": int(rf["passes"]),
            "over_targets": int(rf["over_targets"]),
            "peak_bucket_bytes": int(rf["peak_bucket_bytes"]),
            "total_bucket_bytes": int(rf["total_bucket_bytes"]),
            "stream_bytes": int(rf["stream_bytes"]),
            "equal_w33_fresh_plan": True,
            "equal_receipt_plan": True,
        },
        "selection": {
            "bands": int(sf["bands"]),
            "selected_type_records": int(sf["selected_type_records"]),
            "selection_file_bytes": int(sf["selection_file_bytes"]),
            "temp_bytes_peak": int(sf["temp_bytes_peak"]),
            "temp_bytes_total": int(sf["temp_bytes_total"]),
            "band_buffer_bytes": int(sf["band_buffer_bytes"]),
            "scan_s": float(sf["scan_s"]),
            "finalize_s": float(sf["finalize_s"]),
            "sum_descriptors": sum_desc, "sum_rows": sum_rows,
            "sum_types": sum_types, "sum_ranks": sum_ranks,
            "scan_bytes": int(sf["scan_bytes"]),
            "selection_file_bytes_max": max(sel_sizes),
            "selection_file_bytes_avg": sum(sel_sizes) // len(sel_sizes),
            "window_audit": window_audit,
            "bands_match_w52_manifests": True,
            "files_sha256_equal_w33_oracle": w33_sha_equal,
            "equal_key_closure_probe": equal_probe,
            "refine_2m_probe": refine_probe,
        },
        "rank_cache": {
            "union_selection_files": int(uf["selection_files"]),
            "type_band_records": int(uf["type_band_records"]),
            "union_types": int(uf["union_types"]),
            "multi_band_types": int(uf["multi_band_types"]),
            "selected_rank_total": int(uf["selected_rank_total"]),
            "width_index_bytes": int(wif["bytes"]),
            "records": int(rk["records"]), "groups": int(rk["groups"]),
            "rmq_values": int(rk["rmq_values"]),
            "passes": int(rk["passes"]), "events": int(rk["events"]),
            "stream_bytes": int(rk["stream_bytes"]),
            "raw_lce_calls": int(rk["raw_lce_calls"]),
            "raw_lce_bytes": int(rk["raw_lce_bytes"]),
            "field_bytes": int(rk["field_bytes"]),
            "w52_record_bytes": int(rk["w52_record_bytes"]),
            "min_record_bytes": int(rk["min_record_bytes"]),
            "w52_group_bytes": int(rk["w52_group_bytes"]),
            "min_group_bytes": int(rk["min_group_bytes"]),
            "rmq_bytes": int(rk["rmq_bytes"]),
            "peak_bitset_bytes": int(rk["peak_bitset_bytes"]),
            "peak_need_bytes": int(rk["peak_need_bytes"]),
            "peak_record_bytes": int(rk["peak_record_bytes"]),
            "rank_slot_bytes": int(rk["rank_slot_bytes"]),
            "pass1_s": float(rk["pass1_s"]),
            "pass2_s": float(rk["pass2_s"]),
            "plcp_s": float(rk["plcp_s"]),
            "group_s": float(rk["group_s"]),
            "closure_s": float(rph["closure_s"]),
            "write_s": float(rph["write_s"]),
            "total_s": float(rph["total_s"]),
            "file_bytes": online_cache.stat().st_size,
            "sha256": prof["cache_sha256"],
            "digest": prof["cache_digest"],
            "equal_w39_w52_oracle": True,
            "minimal_store": {
                "w52_data_bytes": w52_data,
                "min_data_bytes": min_data,
                "data_saved_bytes": w52_data - min_data,
                "data_saved_ratio": (w52_data - min_data) / w52_data,
                "w52_file_bytes": online_cache.stat().st_size,
                "min_file_bytes_estimate": min_file_bytes,
                "file_saved_ratio": 1.0 - min_file_bytes / online_cache.stat().st_size,
            },
        },
        "band0_partial_rank_cache": {
            "records": int(b0rk["records"]), "groups": int(b0rk["groups"]),
            "base_ranks": int(b0rk["base_ranks"]),
            "extra_only_ranks": int(b0rk["extra_only_ranks"]),
            "rmq_values": int(b0rk["rmq_values"]),
            "raw_lce_calls": int(b0rk["raw_lce_calls"]),
            "raw_lce_bytes": int(b0rk["raw_lce_bytes"]),
            "file_bytes": band0_online.stat().st_size,
            "sha256": sha_file(band0_online),
            "equal_w35_w52_builder": True,
            "closure_s": float(find_line(b0text, "ONLINE_RANK_PHASE")["closure_s"]),
            "write_s": float(find_line(b0text, "ONLINE_RANK_PHASE")["write_s"]),
        },
        "per_band_closure_counts": {
            "bands": len(bands),
            "selected_ranks": int(bt["selected_ranks"]),
            "records": int(bt["records"]),
            "groups": int(bt["groups"]),
            "rmq_values": int(bt["rmq_values"]),
            "w52_record_bytes": int(bt["w52_record_bytes"]),
            "min_record_bytes": int(bt["min_record_bytes"]),
            "w52_group_bytes": int(bt["w52_group_bytes"]),
            "min_group_bytes": int(bt["min_group_bytes"]),
            "rmq_bytes": int(bt["rmq_bytes"]),
            "passes": int(bt["passes"]), "events": int(bt["events"]),
            "stream_bytes": int(bt["stream_bytes"]),
            "total_s": float(bt["total_s"]),
            "matches_w52_oracle": True,
            "per_band_matches_reference": True,
        },
        "streamed_rank_cache": {
            "source": "columns full-union type stream (no materialised type list)",
            "file_bytes": stream_cache.stat().st_size,
            "sha256": prof["cache_sha256"],
            "digest": int(swf["digest"]),
            "equal_w35_w52_w59_oracle": True,
            "records": int(swf["records"]), "groups": int(swf["groups"]),
            "rmq_values": int(swf["rmq_values"]),
            "passes": int(swf["passes"]), "events": int(swf["events"]),
            "stream_bytes": int(swf["stream_bytes"]),
            "raw_lce_calls": int(swf["raw_lce_calls"]),
            "raw_lce_bytes": int(swf["raw_lce_bytes"]),
            "field_bytes": int(swf["field_bytes"]),
            "record_bytes": int(swf["record_bytes"]),
            "w52_record_bytes": int(swf["w52_record_bytes"]),
            "min_record_bytes": int(swf["min_record_bytes"]),
            "w52_group_bytes": int(swf["w52_group_bytes"]),
            "min_group_bytes": int(swf["min_group_bytes"]),
            "record_pages": int(swf["record_pages"]),
            "group_pages": int(swf["group_pages"]),
            "index_stride": int(swf["index_stride"]),
            "index_field_bytes": int(swf["index_field_bytes"]),
            "index_bytes": int(swf["index_bytes"]),
            "bitmap_bytes": int(swf["bitmap_bytes"]),
            "root_buckets": int(swf["root_buckets"]),
            "bucket_buffer_total_bytes": int(swf["bucket_buffer_total_bytes"]),
            "bucket_peak_buffer_bytes": int(swf["bucket_peak_buffer_bytes"]),
            "bucket_credit_bytes": int(swf["bucket_credit_bytes"]),
            "leaf_span_target": int(swf["leaf_span_target"]),
            "leaf_windows": int(swf["leaf_windows"]),
            "leaf_max_span": int(swf["leaf_max_span"]),
            "leaf_peak_bytes": int(swf["leaf_peak_bytes"]),
            "leaf_credit_bytes": int(swf["leaf_credit_bytes"]),
            "group_tree_peak_bytes": int(swf["group_tree_peak_bytes"]),
            "group_tree_credit_bytes": int(swf["group_tree_credit_bytes"]),
            "raw_page_bytes": int(swf["raw_page_bytes"]),
            "raw_page_loads": int(swf["raw_page_loads"]),
            "raw_page_hits": int(swf["raw_page_hits"]),
            "raw_page_load_bytes": int(swf["raw_page_load_bytes"]),
            "raw_cache_credit_bytes": int(swf["raw_cache_credit_bytes"]),
            "temp_files_created": int(swf["temp_files_created"]),
            "temp_bytes_written": int(swf["temp_bytes_written"]),
            "temp_bytes_read": int(swf["temp_bytes_read"]),
            "temp_peak_bytes": int(swf["temp_peak_bytes"]),
            "finalize_read_bytes": int(swf["finalize_read_bytes"]),
            "finalize_verified_pages": int(swf["finalize_verified_pages"]),
            "geometry_s": float(swph["geometry_s"]),
            "pass1_s": float(swph["pass1_s"]),
            "pass2_s": float(swph["pass2_s"]),
            "emit_s": float(swph["emit_s"]),
            "finalize_s": float(swph["finalize_s"]),
            "total_s": float(swph["total_s"]),
            "rss": swrss,
            "vmhwm_kib": sw_vmhwm,
            "band0_partial": {
                "file_bytes": stream_band0.stat().st_size,
                "sha256": band0_oracle_sha,
                "equal_w35_w52_w59_builder": True,
                "records": int(sb0f["records"]), "groups": int(sb0f["groups"]),
                "base_ranks": int(sb0f["base_ranks"]),
                "extra_only_ranks": int(sb0f["extra_only_ranks"]),
                "need_ranks": int(sb0f["need_ranks"]),
                "rmq_values": int(sb0f["rmq_values"]),
                "raw_lce_calls": int(sb0f["raw_lce_calls"]),
                "raw_lce_bytes": int(sb0f["raw_lce_bytes"]),
                "leaf_peak_bytes": int(sb0f["leaf_peak_bytes"]),
                "bucket_buffer_total_bytes": int(sb0f["bucket_buffer_total_bytes"]),
                "temp_peak_bytes": int(sb0f["temp_peak_bytes"]),
                "rss": sb0rss,
            },
            "window": {
                "cache_pages": int(rw["cache_pages"]),
                "credit_bytes": int(rw["credit_bytes"]),
                "requested": int(rw["requested"]), "found": int(rw["found"]),
                "page_loads": int(rw["page_loads"]),
                "page_bytes": int(rw["page_bytes"]),
                "index_stride": int(rw["index_stride"]),
            },
            "sizing": sizes,
        },
        "rss": {"online_run": rss, "rank_cache": rrss, "band0_rank": b0rss,
                "rank_band_counts": brss, "streamed_rank_cache": swrss,
                "streamed_band0": sb0rss},
        "phase": {
            "census_s": float(phf["census_s"]), "plan_s": float(phf["plan_s"]),
            "select_s": float(phf["select_s"]), "total_s": float(phf["total_s"]),
        },
    }
    # remove huge scratch outputs after hashing/summarizing (evidence keeps stats)
    for big in (online_cache, band0_online, stream_cache, stream_band0, stream_tmp,
                sel_dir, srdir_bin):
        if big.is_dir():
            shutil.rmtree(big)
        else:
            big.unlink(missing_ok=True)
    return w30


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", choices=("synthetic", "100m", "1g", "all"), default="synthetic")
    ap.add_argument("--work", type=Path)
    ap.add_argument("--evidence", type=Path)
    ap.add_argument("--raw", type=Path)
    ap.add_argument("--columns", type=Path)
    ap.add_argument("--w33-select-oracle", action="store_true", default=False)
    a = ap.parse_args()
    work = a.work or Path("/tmp") / f"w59-online-radix-rank-{os.getpid()}"
    work.mkdir(parents=True, exist_ok=True)
    ev = a.evidence
    if ev:
        ev.mkdir(parents=True, exist_ok=True)
    commands = []

    def log_evidence(name, data):
        if ev:
            p = ev / name
            p.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(data, bytes):
                p.write_bytes(data)
            else:
                p.write_text(data)

    env_base = dict(os.environ)
    for k in ("PFP_ONLINE_RADIX_RANK", "PFP_RANK_METADATA_CACHE", "PFP_LEXICAL_SUPERBAND",
              "PFP_SHAPE_RADIX_DIRECTORY", "PFP_LEXICAL_SUPERBAND_FULL"):
        env_base.pop(k, None)
    env_lab = dict(env_base, PFP_ONLINE_RADIX_RANK="1", PFP_RANK_METADATA_CACHE="1")
    env_srdir = dict(env_base, PFP_SHAPE_RADIX_DIRECTORY="1")
    env_full = dict(env_base, PFP_LEXICAL_SUPERBAND="1", PFP_SHAPE_RADIX_DIRECTORY="1",
                    PFP_RANK_METADATA_CACHE="1")
    summary = {"lane": "W59 online radix-bin/superband key and rank metadata", "profile": a.profile}
    try:
        summary["loadavg_start"] = Path("/proc/loadavg").read_text().strip()
    except Exception:
        summary["loadavg_start"] = ""
    summary["host_cpus"] = os.cpu_count()
    lab, srdir_lab, lab_full = compile_lab(work, ev, log_evidence, commands, env_base)
    synthetic_phase(work, ev, log_evidence, commands, lab, srdir_lab, lab_full,
                    env_lab, env_srdir, env_full, summary)
    if a.profile in ("100m", "1g"):
        profile_phase(a.profile, a, work, ev, log_evidence, commands, lab, srdir_lab,
                      lab_full, env_lab, env_srdir, env_full, env_base, summary)
    elif a.profile == "all":
        for prof in ("100m", "1g"):
            profile_phase(prof, a, work, ev, log_evidence, commands, lab, srdir_lab,
                          lab_full, env_lab, env_srdir, env_full, env_base, summary)
    # host load recorded at end
    try:
        summary["loadavg"] = Path("/proc/loadavg").read_text().strip()
    except Exception:
        summary["loadavg"] = ""
    if ev:
        log_evidence("commands.txt", "\n".join(commands) + "\n")
        (ev / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({"profile": a.profile, "result": "PASS",
                      "summary": str(ev / "summary.json") if ev else str(work / "summary.json")}))


if __name__ == "__main__":
    main()
