#!/usr/bin/env python3
"""Private W39 selection-driven shared rank cache + sparse index gate.

Builds one shared occurrence-rank cache from the 12 W33 selection files,
uses the sparse rank/group page index in the cache reader, and re-runs the
full W33 100 MB partition/stitch/chi/tail/container gate with:
  * `--compact-selection` (XSBANDS2 delta/varint selection storage), and
  * `--shared-rank-cache` (one cache shared by every band).

Also verifies compact selection byte-equality with XSBANDS1 on every band,
cache build determinism/equivalence from compact vs XSBANDS1 selections,
sparse-index exact tiny-band probes, named index corruption refusals, the
in-process shared reader probe, and (unless skipped) the W35 100 MB gate.

All paths remain private compile+runtime gated; default product paths, pins,
journal v4 and tail-v2 are untouched.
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
FORBIDDEN = ("rows.*", "sideband.*", "*.transport", "*.runs")
HEADER_BYTES = 32768
FNV_OFFSET = 1469598103934665603
FNV_PRIME = 1099511628211
MASK64 = (1 << 64) - 1
PROFILES = {
    "100m": {
        "raw": "/tmp/raw100",
        "columns": "/tmp/range-summary-100m/columns",
        "pin": "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c",
        "bytes": 91598584,
        "workers": 8,
        "grant": 4 << 30,
    },
}
# Header field offsets of XSRKMC01 (stable through the W39 index extension).
HDR = {
    "magic": 0, "version": 8, "page_bytes": 16, "header_bytes": 24,
    "field_bytes": 32, "record_bytes": 40, "records": 48, "record_pages": 56,
    "groups": 64, "group_payload_bytes": 72, "group_pages": 80,
    "n": 88, "m": 96, "k": 104, "terminal_type": 112, "digest": 120,
    "checksum": 128, "index_stride": 136, "record_index_entries": 144,
    "group_index_entries": 152, "record_index_offset": 160,
    "group_index_offset": 168, "index_field_bytes": 176,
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
    for tok in line.split()[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def find_line(text, prefix):
    lines = [s for s in text.splitlines() if s.startswith(prefix + " ")]
    assert lines, f"missing {prefix} line:\n{text[-4000:]}"
    return fields(lines[-1])


def fnv1a(data, h=FNV_OFFSET):
    h = int(h)
    for b in data:
        h ^= b
        h = (h * FNV_PRIME) & MASK64
    return h


def rehash_header(b):
    struct.pack_into("<Q", b, HDR["checksum"], 0)
    c = fnv1a(bytes(b[:HEADER_BYTES]))
    struct.pack_into("<Q", b, HDR["checksum"], c)


def run(cmd, env, timeout=7200, timed_path=None):
    cmd = [str(x) for x in cmd]
    if timed_path is not None:
        tcmd = ["/usr/bin/time", "-f", "WALL_S=%e MAX_RSS_KB=%M", "-o", str(timed_path)] + cmd
        p = sp.run(tcmd, capture_output=True, timeout=timeout, env=env)
        vals = {}
        if Path(timed_path).exists():
            for tok in Path(timed_path).read_text().split():
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    vals[k] = v
        return p, float(vals.get("WALL_S", "nan")), int(float(vals.get("MAX_RSS_KB", "0")))
    return sp.run(cmd, capture_output=True, timeout=timeout, env=env), None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", choices=sorted(PROFILES), default="100m")
    ap.add_argument("--work", type=Path)
    ap.add_argument("--evidence", type=Path)
    ap.add_argument("--full-gate", type=Path,
                    default=ROOT / "xsa" / "tests" / "lexical_superband_full_gate.py")
    ap.add_argument("--reuse-full-work", type=Path,
                    help="reuse an existing W33 full gate work dir (skips the full run)")
    ap.add_argument("--skip-w35", action="store_true")
    ap.add_argument("--timeout", type=int, default=14400)
    a = ap.parse_args()
    prof = PROFILES[a.profile]
    raw = Path(prof["raw"]).resolve()
    cols = Path(prof["columns"]).resolve()
    hist = cols / "histogram"
    work = (a.work or Path("/tmp") / f"xsa-superband-selection-rank-cache-{os.getpid()}").resolve()
    work.mkdir(parents=True, exist_ok=True)
    ev = a.evidence
    if ev:
        ev.mkdir(parents=True, exist_ok=True)
    commands = []

    def rec(cmd):
        commands.append(" ".join(map(str, cmd)))

    def log_ev(name, data):
        if ev:
            p = ev / name
            p.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(data, bytes):
                p.write_bytes(data)
            else:
                p.write_text(data)

    env_base = dict(os.environ)
    for k in ("PFP_COMPRESSED_CHI_CHUNKS", "XSA_CTX_TAIL", "XSA_CTX_ROWS", "XSA_M20_LOOKUPS",
              "XSA_CTX_SIDEBAND", "XSA_CTX_SIDEBAND_FD", "PFP_LEXICAL_SUPERBAND",
              "PFP_SHAPE_RADIX_DIRECTORY", "XSA_PFP_FRAGMENT_WRITER", "XSA_SA_STRIDE",
              "PFP_PAGED_ROUTE_DIRECTORY", "PFP_PARALLEL_ROUTE_REFINE",
              "PFP_RANK_METADATA_CACHE", "PFP_RANK_CACHE_PAGES", "PFP_RANK_CACHE_CREDIT",
              "PFP_RANK_CACHE_VERIFY", "PFP_RANK_CACHE_CAP"):
        env_base.pop(k, None)
    env_lab = dict(env_base, PFP_LEXICAL_SUPERBAND="1",
                   PFP_SHAPE_RADIX_DIRECTORY="1", PFP_RANK_METADATA_CACHE="1")
    env_full = dict(env_lab, PFP_LEXICAL_SUPERBAND_FULL="1")
    env_shape = dict(env_base, PFP_SHAPE_RADIX_DIRECTORY="1")

    full_work = (a.reuse_full_work.resolve() if a.reuse_full_work
                 else (work / "full").resolve())
    full_ev = ev / "full-100m" if ev else None
    if a.reuse_full_work is None:
        cmd = [sys.executable, a.full_gate, "--profile", a.profile,
               "--work", full_work]
        if full_ev is not None:
            cmd += ["--evidence", full_ev]
        cmd += ["--compact-selection", "--shared-rank-cache",
                "--timeout", a.timeout]
        rec(cmd)
        p, wall, rss = run(cmd, env_base, timeout=a.timeout + 300,
                           timed_path=work / "full-gate.time")
        log_ev("full-gate.stderr", p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-6000:]
    else:
        assert full_work.is_dir(), full_work
    if full_ev is None or not (full_ev / "summary.json").exists():
        # reuse evidence from full work only has summary in evidence dir; require it
        raise SystemExit("full gate summary.json missing under --evidence/full-100m")
    full_summary = json.loads((full_ev / "summary.json").read_text())
    assert full_summary.get("result") == "LEXICAL_SUPERBAND_FULL_GATE_PASS"
    assert full_summary["container"]["sha256"] == prof["pin"]
    assert full_summary["container"]["bytes"] == prof["bytes"]
    assert full_summary["container"]["pin_exact"] is True
    assert full_summary["local_total_row_sha256"] == \
        "a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3"
    assert full_summary["coverage"]["rows_total"] == 100000504
    assert full_summary["coverage"]["run_total"] == 38647521
    assert full_summary["forbidden_spools"] == []
    sel_sum = full_summary["selection"]["summary"]
    assert sel_sum["compact_selection"] is True
    assert sel_sum["bands"] == 12
    shared = full_summary["shared_rank_cache"]
    shared_cache = Path(shared["path"])
    assert shared_cache.is_file()
    assert shared_cache.stat().st_size == int(shared["build"]["file_bytes"])

    # ---- compile the combined directory+cache lab (tiny probes/refusals) ----
    lab_cache = work / "lexical_superband_lab_cache_dir"
    cmd = ["g++", "-O2", "-std=c++20", "-fopenmp", "-pthread",
           "-DPFP_LEXICAL_SUPERBAND", "-DPFP_SHAPE_RADIX_DIRECTORY",
           "-DPFP_RANK_METADATA_CACHE", "-I", ROOT / "xsa" / "runtime",
           ROOT / "xsa" / "tests" / "lexical_superband_lab.cpp", "-o", lab_cache]
    rec(cmd)
    p, wall, rss = run(cmd, env_base, timeout=600, timed_path=work / "compile.time")
    log_ev("compile-cache-dir.log", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    full_lab = full_work / "lexical_superband_full_lab"
    srdir_lab = full_work / "shape_radix_directory_lab"
    assert full_lab.is_file(), full_lab
    plan_bin = full_work / "plan.bin"
    dir_path = full_work / "shape-radix.bin"
    sel_dir = full_work / "selection"
    compact_sels = [sel_dir / f"selection-{i}.bin" for i in range(12)]
    assert all(p.is_file() for p in compact_sels)

    summary = {
        "lane": "W39 selection-driven shared occurrence-rank cache + sparse page index + compact selection",
        "profile": a.profile,
        "fixture": {"raw": str(raw), "raw_bytes": raw.stat().st_size,
                    "columns": str(cols)},
        "full_gate": {
            "work": str(full_work), "evidence": str(full_ev),
            "result": full_summary["result"],
            "container_pin": full_summary["container"]["sha256"],
            "container_bytes": full_summary["container"]["bytes"],
            "pin_exact": True,
            "rows_total": full_summary["coverage"]["rows_total"],
            "run_total": full_summary["coverage"]["run_total"],
            "row_sha256": full_summary["local_total_row_sha256"],
            "stitch_members_equal_final": full_summary["container"]["stitched_members_equal_final"],
            "chi_union": True, "tail_fold": True,
            "refusals": len(full_summary["refusals"]),
        },
        "selection": {},
        "cache": {},
        "full_measurements": {},
        "sparse_probe_tiny": {},
        "shared_reader_probe": {},
        "refusals": {},
        "forbidden_spools": [],
    }

    # ---- compact selection byte-equivalence vs XSBANDS1 + sizes ----
    v1_dir = work / "sel-v1"
    if v1_dir.exists():
        shutil.rmtree(v1_dir)
    v1_dir.mkdir(parents=True)
    cmd = [full_lab, "select-all", raw, cols, "--plan-bin", plan_bin,
           "--outdir", v1_dir, "--directory", dir_path,
           "--summary", work / "sel-v1-summary.json"]
    rec(cmd)
    p, wall, rss = run(cmd, env_full, timeout=a.timeout,
                       timed_path=work / "select-v1.time")
    log_ev("select-all-v1.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    v1_bytes = 0
    for i in range(12):
        v1p = v1_dir / f"selection-{i}.bin"
        cp = compact_sels[i]
        v1_bytes += v1p.stat().st_size
        tmp = work / f"conv-{i}.bin"
        cmd = [full_lab, "convert-selection", cp, tmp, "--raw"]
        rec(cmd)
        p, _, _ = run(cmd, env_full, timeout=a.timeout)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-2000:]
        assert tmp.read_bytes() == v1p.read_bytes(), f"band {i} compact selection reconstruction differs"
        tmp.unlink()
    compact_bytes = sum(p.stat().st_size for p in compact_sels)
    assert compact_bytes == sel_sum["selection_file_bytes"]
    assert v1_bytes == 1329240017, v1_bytes
    summary["selection"] = {
        "compact_bytes": compact_bytes, "v1_bytes": v1_bytes,
        "size_ratio": compact_bytes / v1_bytes,
        "v1_over_compact": v1_bytes / compact_bytes,
        "all_12_reconstructed_v1_byte_identical": True,
        "select_compact_scan_s": float(sel_sum["scan_s"]),
        "select_compact_finalize_s": float(sel_sum["finalize_s"]),
        "select_v1_wall_s": wall, "select_v1_max_rss_kb": rss,
        "selected_type_records": int(sel_sum["selected_type_records"]),
    }

    # ---- deterministic cache rebuild from compact and v1 selections ----
    cache_from_compact = work / "shared-from-compact.bin"
    cmd = [full_lab, "build-rank-cache-from-selection", raw, cols,
           cache_from_compact] + compact_sels + ["--verify-cache"]
    rec(cmd)
    p, wall_c, rss_c = run(cmd, env_full, timeout=a.timeout,
                           timed_path=work / "cache-compact.time")
    txt = p.stderr.decode(errors="replace")
    log_ev("cache-from-compact.stderr", p.stderr)
    assert p.returncode == 0, txt[-4000:]
    bc = find_line(txt, "SUPERBAND_RANK_CACHE_BUILD")
    bv = find_line(txt, "SUPERBAND_RANK_CACHE_VERIFY_PASS")
    assert sha_file(cache_from_compact) == shared["sha256"], "cache rebuild not deterministic"
    cache_from_v1 = work / "shared-from-v1.bin"
    cmd = [full_lab, "build-rank-cache-from-selection", raw, cols,
           cache_from_v1] + [v1_dir / f"selection-{i}.bin" for i in range(12)]
    rec(cmd)
    p, wall_v, rss_v = run(cmd, env_full, timeout=a.timeout,
                           timed_path=work / "cache-v1.time")
    txtv = p.stderr.decode(errors="replace")
    log_ev("cache-from-v1.stderr", p.stderr)
    assert p.returncode == 0, txtv[-4000:]
    bv1 = find_line(txtv, "SUPERBAND_RANK_CACHE_BUILD")
    assert sha_file(cache_from_v1) == shared["sha256"], "v1/compact cache build differs"
    cache_from_v1.unlink()
    cache_from_compact.unlink()
    summary["cache"] = {
        "file_bytes": int(bc["file_bytes"]),
        "sha256": shared["sha256"],
        "digest": int(bc["digest"]),
        "records": int(bc["records"]), "groups": int(bc["groups"]),
        "rmq_values": int(bc["rmq_values"]),
        "record_pages": int(bc["record_pages"]),
        "group_pages": int(bc["group_pages"]),
        "group_payload_bytes": int(bc["group_payload_bytes"]),
        "field_bytes": int(bc["field_bytes"]),
        "index_stride": int(bc["index_stride"]),
        "index_field_bytes": int(bc["index_field_bytes"]),
        "record_index_entries": int(bc["record_index_entries"]),
        "group_index_entries": int(bc["group_index_entries"]),
        "index_bytes": int(bc["index_bytes"]),
        "full_gate_build": shared["build"],
        "full_gate_verify": shared["verify"],
        "rebuild_from_compact": dict(bc, wall_s=wall_c, max_rss_kb=rss_c,
                                     verify_page_loads=bv["page_loads"],
                                     verify_page_bytes=bv["page_bytes"]),
        "rebuild_from_v1": dict(bv1, wall_s=wall_v, max_rss_kb=rss_v),
        "deterministic_rebuild": True,
        "from_v1_equals_from_compact": True,
    }
    # free the 1.3 GB XSBANDS1 reference tree after equivalence is proven
    shutil.rmtree(v1_dir)

    # ---- full W33 measurements (from full-100m summary) ----
    w = full_summary["working_set"]
    rc = w["rank_cache"]
    summary["full_measurements"] = {
        "bands": 12,
        "selection_files_bytes": w["selection_files_bytes"],
        "selection_dir_bytes": w["selection_dir_bytes"],
        "cache_file_bytes": rc["cache_file_bytes"],
        "cache_to_local_metadata_ratio": rc["cache_file_bytes"] / w["local_metadata_bytes_sum"],
        "local_metadata_bytes_sum": w["local_metadata_bytes_sum"],
        "global_view_scratch_bytes": w["global_view_scratch_bytes"],
        "metadata_ratio_vs_global_view": w["metadata_ratio_vs_global_view"],
        "local_rank_map_s_sum": w["local_rank_map_s_sum"],
        "local_view_s_sum": w["local_view_s_sum"],
        "local_route_s_sum": w["local_route_s_sum"],
        "local_expand_s_sum": w["local_expand_s_sum"],
        "local_emit_wall_s_sum": w["local_emit_wall_s_sum"],
        "local_emit_maxrss_kb_max": max((b["emit_maxrss_kb"] or 0) for b in full_summary["local_bands"]),
        "cache_manifest_page_loads_sum": rc["manifest_page_loads_sum"],
        "cache_manifest_page_bytes_sum": rc["manifest_page_bytes_sum"],
        "cache_emit_page_loads_sum": rc["emit_page_loads_sum"],
        "cache_emit_page_bytes_sum": rc["emit_page_bytes_sum"],
        "cache_emit_hits_sum": rc["emit_hits_sum"],
        "cache_emit_misses_sum": rc["emit_misses_sum"],
        "cache_emit_hit_rate": rc["emit_hits_sum"] / max(1, rc["emit_hits_sum"] + rc["emit_misses_sum"]),
        "cache_emit_records_cached_sum": rc["emit_records_cached_sum"],
        "cache_emit_records_computed_sum": rc["emit_records_computed_sum"],
        "cache_emit_groups_cached_sum": rc["emit_groups_cached_sum"],
        "cache_build_total_s": float(shared["build"]["total_s"]),
        "cache_build_wall_s": wall_c, "cache_build_max_rss_kb": rss_c,
        "working_total_bytes_before_final": w["work_total_bytes_before_final"],
        "local_groups_bytes": w["local_groups_bytes"],
        "chi_raw_fragments_bytes": w["chi_raw_fragments_bytes"],
        "chi_chunks_bytes": w["chi_chunks_bytes"],
        "tail_partials_bytes": w["tail_partials_bytes"],
        "baseline_w33": {
            "selection_files_bytes": 1329240017,
            "local_metadata_bytes_sum": 5826766336,
            "local_rank_map_s_sum": 39.716117,
            "local_view_s_sum": 42.643977,
            "local_emit_wall_s_sum": 306.453966,
            "local_emit_maxrss_kb_max": 1252948,
            "work_total_bytes_before_final": 2403299803,
        },
        "per_band": [
            {"index": b["index"],
             "rows": b["rows"], "descriptors": b["descriptor_count"],
             "types": b["type_count"], "ranks": b["rank_count"],
             "emit_rank_map_s": float(b["emit"]["rank_map_s"]),
             "emit_view_s": float(b["emit"]["view_s"]),
             "emit_wall_s": float(b["emit"]["total_s"]),
             "emit_maxrss_kb": b["emit_maxrss_kb"],
             "local_metadata_bytes": int(b["emit"]["local_metadata_bytes"]),
             "cache_page_loads": int(b["rank_cache_emit"]["page_loads"]),
             "cache_page_bytes": int(b["rank_cache_emit"]["page_bytes"]),
             "cache_hits": int(b["rank_cache_emit"]["hits"]),
             "cache_misses": int(b["rank_cache_emit"]["misses"]),
             "cache_records_cached": int(b["rank_cache_emit"]["records_cached"]),
             "cache_groups_cached": int(b["rank_cache_emit"]["groups_cached"])}
            for b in full_summary["local_bands"]
        ],
    }

    # ---- sparse index exact tiny-band probe (directory selector) ----
    tiny_c = work / "tiny-manifest-cache.json"
    tiny_n = work / "tiny-manifest-nocache.json"
    cmd = [lab_cache, "manifest", raw, cols, "02", "--dir", dir_path,
           "--rank-cache", shared_cache, "--out", tiny_c]
    rec(cmd)
    p, wall_tc, rss_tc = run(cmd, env_lab, timeout=a.timeout,
                             timed_path=work / "tiny-cache.time")
    txtc = p.stderr.decode(errors="replace")
    log_ev("tiny-manifest-cache.stderr", p.stderr)
    assert p.returncode == 0, txtc[-4000:]
    cmd = [lab_cache, "manifest", raw, cols, "02", "--dir", dir_path,
           "--out", tiny_n]
    rec(cmd)
    p, wall_tn, rss_tn = run(cmd, env_lab, timeout=a.timeout,
                             timed_path=work / "tiny-nocache.time")
    txtn = p.stderr.decode(errors="replace")
    log_ev("tiny-manifest-nocache.stderr", p.stderr)
    assert p.returncode == 0, txtn[-4000:]
    mc = json.loads(tiny_c.read_text()); mn = json.loads(tiny_n.read_text())
    mc.pop("scratch", None); mn.pop("scratch", None)
    assert mc == mn, "tiny cache manifest differs"
    rcline = find_line(txtc, "PFP_SUPERBAND_RANK_CACHE")
    mcache = find_line(txtc, "SUPERBAND_MANIFEST")
    mnocache = find_line(txtn, "SUPERBAND_MANIFEST")
    total_cache_pages = int(bc["record_pages"]) + int(bc["group_pages"])
    # tiny emit rows with and without cache
    emit_c = work / "tiny-emit-cache"; emit_c.mkdir(exist_ok=True)
    emit_n = work / "tiny-emit-nocache"; emit_n.mkdir(exist_ok=True)
    cmd = [lab_cache, "emit-local", raw, cols, "02", "--dir", dir_path,
           "--rank-cache", shared_cache, "--workers", str(prof["workers"]),
           "--grant", str(prof["grant"]), "--work", emit_c]
    rec(cmd)
    p, wall_ec, rss_ec = run(cmd, env_lab, timeout=a.timeout,
                             timed_path=work / "tiny-emit-cache.time")
    rows_c = p.stdout
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    ec_line = find_line(p.stderr.decode(errors="replace"), "SUPERBAND_EMIT_LOCAL")
    ec_rc = find_line(p.stderr.decode(errors="replace"), "PFP_SUPERBAND_RANK_CACHE")
    cmd = [lab_cache, "emit-local", raw, cols, "02", "--dir", dir_path,
           "--workers", str(prof["workers"]), "--grant", str(prof["grant"]),
           "--work", emit_n]
    rec(cmd)
    p, wall_en, rss_en = run(cmd, env_lab, timeout=a.timeout,
                             timed_path=work / "tiny-emit-nocache.time")
    rows_n = p.stdout
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    en_line = find_line(p.stderr.decode(errors="replace"), "SUPERBAND_EMIT_LOCAL")
    assert rows_c == rows_n, "tiny cache rows differ"
    summary["sparse_probe_tiny"] = {
        "key_hi_hex": "02", "manifest_equal": True, "rows_equal": True,
        "rows_sha256": sha(rows_c), "cache_manifest_line": mcache,
        "nocache_manifest_line": mnocache,
        "cache_reader_line": rcline,
        "total_cache_pages": total_cache_pages,
        "page_load_ratio": int(rcline["page_loads"]) / total_cache_pages,
        "cache_view_s": float(mcache["view_s"]),
        "nocache_view_s": float(mnocache["view_s"]),
        "cache_rank_map_s": float(mcache["rank_s"]),
        "nocache_rank_map_s": float(mnocache["rank_s"]),
        "cache_wall_s": wall_tc, "nocache_wall_s": wall_tn,
        "emit": {"cache": ec_line, "nocache": en_line,
                 "cache_rank_cache": ec_rc,
                 "cache_wall_s": wall_ec, "nocache_wall_s": wall_en},
    }

    # ---- named sparse-index corruption refusals ----
    refusals = {}
    def cache_mutation_case(name, mutate, kind):
        path = work / f"corrupt-{name}.bin"
        shutil.copyfile(shared_cache, path)
        b = bytearray(path.read_bytes())
        mutate(b)
        rehash_header(b)
        path.write_bytes(bytes(b))
        cmd = [lab_cache, "verify-rank-cache", path, "--cache-pages", "8"]
        rec(cmd)
        p, _, _ = run(cmd, env_lab, timeout=300)
        txt = p.stderr.decode(errors="replace")
        log_ev(f"refusal-{name}.stderr", p.stderr)
        ok = p.returncode != 0 and f"kind={kind}" in txt
        assert ok, (name, p.returncode, txt[-1000:])
        refusals[name] = {"rc": p.returncode, "kind": kind}
        path.unlink()

    cache_mutation_case(
        "index_stride_not_pow2",
        lambda b: struct.pack_into("<Q", b, HDR["index_stride"], 3),
        "header_index")
    cache_mutation_case(
        "record_index_rank_zero",
        lambda b: struct.pack_into(
            "<I", b, struct.unpack_from("<Q", b, HDR["record_index_offset"])[0], 0),
        "index_corrupt")
    def bad_group_offset(b):
        ifb = struct.unpack_from("<Q", b, HDR["index_field_bytes"])[0]
        goff = struct.unpack_from("<Q", b, HDR["group_index_offset"])[0]
        payload = struct.unpack_from("<Q", b, HDR["group_payload_bytes"])[0]
        if ifb == 4:
            struct.pack_into("<I", b, goff + ifb, int(payload + 1))
        else:
            struct.pack_into("<Q", b, goff + ifb, int(payload + 1))
    cache_mutation_case("group_index_offset_out_of_range", bad_group_offset,
                        "index_corrupt")
    # runtime cache gate refusal on the full lab
    cmd = [full_lab, "build-rank-cache-from-selection", raw, cols,
           work / "gate-refuse.bin"] + compact_sels
    rec(cmd)
    p, _, _ = run(cmd, dict(env_base, PFP_LEXICAL_SUPERBAND="1",
                            PFP_SHAPE_RADIX_DIRECTORY="1"), timeout=60)
    txt = p.stderr.decode(errors="replace")
    log_ev("refusal-rank_cache_runtime_gate.stderr", p.stderr)
    ok = p.returncode == 75 and "runtime gate PFP_RANK_METADATA_CACHE=1 required" in txt
    assert ok, (p.returncode, txt[-1000:])
    refusals["rank_cache_runtime_gate"] = {"rc": 75, "named": True}
    summary["refusals"] = refusals

    # ---- optional W35 regression gate (100 MB) ----
    if not a.skip_w35 and Path("/tmp/srdir100/dir.bin").is_file():
        w35_work = work / "w35"
        w35_ev = ev / "w35-100m" if ev else work / "w35-ev"
        cmd = [sys.executable, ROOT / "xsa" / "tests" / "superband_rank_cache_gate.py",
               "--profile", "100m", "--compile", "--work", w35_work,
               "--evidence", w35_ev]
        rec(cmd)
        p, _, _ = run(cmd, env_base, timeout=a.timeout)
        log_ev("w35-gate.stderr", p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        w35 = json.loads((w35_ev / "summary.json").read_text())
        wp = w35["pairs"]["pair2"]
        summary["w35_regression"] = {
            "evidence": str(w35_ev),
            "prefix_rows_sha256": w35["measurements"]["emit_local_prefix"]["rows12_sha256"],
            "refusals": len(w35["refusals"]),
            "cache_bytes": w35["cache"]["prefix"]["file_bytes"],
            "pair_partial_page_loads": int(wp["cache_b_partial_emit"]["page_loads"]),
            "pair_partial_page_bytes": int(wp["cache_b_partial_emit"]["page_bytes"]),
            "pair_partial_hits": int(wp["cache_b_partial_emit"]["hits"]),
            "pair_partial_misses": int(wp["cache_b_partial_emit"]["misses"]),
            "pair_full_page_loads": int(wp["cache_b_full_emit"]["page_loads"]),
            "old_receipt_pair_partial_page_loads": 6101,
            "old_receipt_pair_full_page_loads": 6123,
            "pair_partial_page_load_reduction":
                1.0 - int(wp["cache_b_partial_emit"]["page_loads"]) / 6101.0,
            "pair_full_page_load_reduction":
                1.0 - int(wp["cache_b_full_emit"]["page_loads"]) / 6123.0,
        }

    # ---- in-process shared reader probe across the 12 bands ----
    probe = {}
    for pages in (8, 20000):
        key = f"{pages}_pages"
        cmd = [full_lab, "shared-rank-probe", raw, cols, shared_cache,
               "--shared-cache-pages", str(pages)] + compact_sels
        rec(cmd)
        p, wall, rss = run(cmd, env_full, timeout=a.timeout,
                           timed_path=work / f"shared-{pages}.time")
        txt = p.stderr.decode(errors="replace")
        log_ev(f"shared-probe-{pages}.stderr", p.stderr)
        assert p.returncode == 0, txt[-4000:]
        line = find_line(txt, "PFP_SUPERBAND_SHARED_PROBE")
        probe[key] = dict(line, wall_s=wall, max_rss_kb=rss)
    assert int(probe["8_pages"]["misses"]) == 0
    assert int(probe["20000_pages"]["misses"]) == 0
    assert int(probe["20000_pages"]["page_loads"]) == total_cache_pages, (
        probe["20000_pages"], total_cache_pages)
    summary["shared_reader_probe"] = probe

    # ---- forbidden spool audit ----
    bad = []
    for base in [work] + ([ev] if ev else []):
        for pat in FORBIDDEN:
            bad.extend(str(x) for x in base.rglob(pat))
    assert not bad, f"forbidden spool artifacts: {bad[:5]}"
    summary["forbidden_spools"] = []
    summary["stitch_selftest_not_applicable"] = True
    summary["commands"] = commands
    summary["result"] = "SUPERBAND_SELECTION_RANK_CACHE_GATE_PASS"
    log_ev("commands.txt", "\n".join(commands) + "\n")
    if ev:
        src = [
            "xsa/runtime/rolling/occurrence_rank_cache.hpp",
            "xsa/runtime/rolling/lexical_superband.hpp",
            "xsa/runtime/rolling/lexical_superband_full.hpp",
            "xsa/tests/lexical_superband_full_lab.cpp",
            "xsa/tests/lexical_superband_full_gate.py",
            "xsa/tests/superband_selection_rank_cache_gate.py",
            "xsa/tests/shape_radix_directory_gate.py",
            "lean/SuperbandRankCache.lean",
            "lean/lakefile.lean",
        ]
        lines = []
        for rel in src:
            q = ROOT / rel
            if q.exists():
                lines.append(f"{sha(q.read_bytes())}  {rel}")
        (ev / "source.sha256").write_text("\n".join(lines) + "\n")
        (ev / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("SUPERBAND_SELECTION_RANK_CACHE_GATE_PASS "
          f"cache_bytes={shared_cache.stat().st_size} "
          f"selection_compact={compact_bytes} selection_ratio={compact_bytes / 1329240017:.3f} "
          f"rank_map_sum={w['local_rank_map_s_sum']:.3f} view_sum={w['local_view_s_sum']:.3f} "
          f"tiny_pages={rcline['page_loads']}/{total_cache_pages} "
          f"shared_20000_pages={probe['20000_pages']['page_loads']} "
          f"pin={prof['pin'][:16]} refusals={len(refusals)} "
          "forbidden_spools=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
