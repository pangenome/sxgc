#!/usr/bin/env python3
"""W131-P5 bounded token-path profiler receipt driver.

Historical XSTK2-era receipt driver (frozen pins/W126 A10 container are
historical read-only evidence; superseded for current verification by
`gates/token_space_xstk3_product.py`).  Runs the bounded spot measurements
(A3/100MB builds, 100MB/read-only-A10 queries), reconstructs the exact baseline
stage attribution from the accepted W122/W125/W126/W128 receipts, and writes
`metrics.json` / `checks.json` plus logs and patterns under
`gates/receipts/performance/w131-p5-profiler/`.

No product source edits; no 100GB build/container/raw tokenization; scratch only
under `/mnt/nvme2n1/erikg/w131-p5-*` or nvme1; the live 100GB gate root is never
read or written.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "gates"))
import token_path_stage_profiler as tpp  # noqa: E402
import w119_build_run as br  # noqa: E402

RECEIPTS = ROOT / "gates/receipts/architecture-b/token-space-index"
W126 = RECEIPTS / "bounded-kernel-s3-s4-s5-w126"
W125 = RECEIPTS / "bounded-kernel-completion-w125"
W122 = RECEIPTS / "a10-global-xstk2-gate-w122"
# Frozen historical XSTK2 pins/paths for this W131-P5 receipt replay only.
LEGACY_XSTK2_LOGICAL_PINS = {
    "a3": "69fb6de615392056ea94d5f33b48fe7191ac21cc1d54043bb308314af02717ca",
    "100m": "39bf09c44e7afc48490d20867e21dc6fa5eebaf6068aa83f4e418f0641a9dc5f",
    "a10": "9b8e8748d4764f9f4da2812edb9fdc04a6d502fa7aa5082044068f732caef41f",
}
LEGACY_A10_XSTK2_CONTAINER = Path("/mnt/nvme2n1/erikg/w126/a10/out/a10.xstk2")
W128 = RECEIPTS / "bounded-verifier-w128"
A10_ORACLE_JSONL = W122 / "oracle_direct_scan.jsonl"

DEFAULT_OUT = ROOT / "gates/receipts/performance/w131-p5-profiler"
DEFAULT_WORK = Path("/mnt/nvme2n1/erikg/w131-p5-profiler")

PATTERNS_100M = [[322], [2181], [369, 22923]]


def sha256_file(path: Path) -> str:
    return br.sha256_file(path)


def file_identity(path: Path) -> dict:
    st = path.stat()
    return {"path": str(path), "size": st.st_size, "mtime_ns": st.st_mtime_ns}


def load_json(path: Path) -> dict:
    return json.loads(path.read_text())


def git_head() -> str:
    return subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
        capture_output=True, text=True).stdout.strip()


def query_log_path(name: str) -> Path:
    return W126 / "regression/a10_gate/logs" / name


def parse_query_log(path: Path) -> dict:
    text = path.read_text(errors="replace")
    parsed = tpp.parse_query_stderr(text)
    derived = tpp.derive_query_profile(parsed, br.parse_time_v(text))
    stats = parsed["stats"]
    opn = parsed["open"]
    return {
        "log": str(path.relative_to(ROOT)),
        "log_sha256": sha256_file(path),
        "span_source": opn.get("span_source", "none"),
        "pattern_count": int(stats.get("patterns", 0) or 0),
        "query_total_s": derived["query_total_s"],
        "index_open_validation_s": derived["index_open_validation_s"],
        "startup_s": derived["startup_s"],
        "span_source_open_s": derived["span_source_open_s"],
        "rows_located_sum": int(stats.get("rows_located_sum", 0) or 0),
        "token_lf_steps_sum": int(stats.get("token_lf_steps_sum", 0) or 0),
        "direct_docs_tokenized": derived["direct_docs_tokenized"],
        "direct_tokens_read": derived["direct_tokens_read"],
        "tokens_per_s_retokenize": derived["tokens_per_s_retokenize"],
        "docs_per_s_retokenize": derived["docs_per_s_retokenize"],
        "query_rss_kb": derived["query_rss_kb"],
        "time_v": derived.get("time_v"),
        "retokenize_wall_share": derived.get("retokenize_wall_share"),
    }


def reconstruct_baseline() -> dict:
    """Exact stage attribution from the accepted read-only receipts."""
    sources = []

    def src(path: Path) -> Path:
        sources.append({
            "path": str(path.relative_to(ROOT)),
            "sha256": sha256_file(path),
            "size": path.stat().st_size,
        })
        return path

    # --- W126 A10 current streaming engine (accepted) ---
    w126_a10_log = src(W126 / "logs/a10_build.stderr.log")
    w126_metrics_path = src(W126 / "metrics.json")
    w126_text = w126_a10_log.read_text(errors="replace")
    w126_parsed = tpp.parse_build_stderr(w126_text)
    w126_attr = tpp.derive_build_stage_attribution(w126_parsed)
    w126_m = load_json(w126_metrics_path)
    w126_a10 = {
        "source": "W126 accepted A10 10GB direct mode-2 single build (product source unchanged at base 40860372)",
        "stderr_log": str(w126_a10_log.relative_to(ROOT)),
        "stderr_log_sha256": sha256_file(w126_a10_log),
        "wall_s": w126_m["a10_build"]["wall_s"],
        "time_v": w126_m["a10_build"]["time_v"],
        "tree_rss_peak_kb": w126_m["a10_build"]["tree_rss_peak_kb"],
        "scratch_true_peak_bytes": w126_m["a10_build"]["scratch_true_peak_bytes"],
        "scratch_dir_walk_peak_bytes": w126_m["a10_build"]["scratch_dir_walk_peak_bytes"],
        "scratch_unlinked_or_mapped_peak_bytes": w126_m["a10_build"]["scratch_unlinked_or_mapped_peak_bytes"],
        "out_bytes": w126_m["a10_build"]["out_bytes"],
        "out_sha256": w126_m["a10_build"]["out_sha256"],
        "logical_index_sha256": w126_parsed["stats"].get("logical_index_sha256"),
        "metrics_stage_timings_ms": w126_m.get("a10_build_stage_timings"),
        "stage_attribution": w126_attr,
        "pfp_tool_clock": {
            "id_parse_levels": len(w126_parsed["pfp_id_parse"]),
            "id_parse_section_sum_s": w126_attr["S2_parse_sections_s"],
            "lift_total_s": w126_attr["S2_lift_total_s"],
            "lift_expand_s": w126_attr["S2_lift_expand_s"],
            "largest_lift": w126_attr["S2_largest_lift"],
            "p1_parse": w126_attr["S2_p1_parse"],
            "p1_gather_tail_bytes": w126_attr["S2_p1_gather_tail_bytes"],
            "p1_gather_tied_occurrences": w126_attr["S2_p1_gather_tied_occurrences"],
            "lift_lanes_last": w126_parsed["pfp_lift_lanes"][-2:],
            "lift_buckets": w126_parsed["pfp_lift_buckets"],
            "lift_summary_last": w126_parsed["pfp_lift"][-1:] if w126_parsed["pfp_lift"] else [],
        },
        "queries": {
            "next-token": parse_query_log(src(query_log_path("006_query_a10_next-token.log"))),
            "count": parse_query_log(src(query_log_path("007_query_a10_count.log"))),
            "branch": parse_query_log(src(query_log_path("008_query_a10_branch.log"))),
            "query": parse_query_log(src(query_log_path("009_query_a10_query.log"))),
            "query_sidecar": parse_query_log(src(query_log_path("010_query_a10_query_tier1_sidecar.log"))),
        },
        "accepted_query_metrics": w126_m.get("a10_queries"),
    }
    # Exact occurrence/doc-id reuse analysis from the accepted query JSONL.
    w126_query_jsonl = src(W126 / "regression/a10_gate/query/a10_query.jsonl")
    qjson = tpp.analyze_query_jsonl(w126_query_jsonl)
    qdocs = w126_a10["queries"]["query"]["direct_docs_tokenized"]
    w126_a10["query_span_cache_analysis"] = {
        "source_jsonl": str(w126_query_jsonl.relative_to(ROOT)),
        "source_jsonl_sha256": sha256_file(w126_query_jsonl),
        "jsonl": qjson,
        "direct_docs_tokenized_events": qdocs,
        "retokenize_events_minus_unique_docs": max(0, qdocs - qjson["unique_docs"]),
        "doc_grouping_savings_fraction_of_events": (
            round(1.0 - qjson["unique_docs"] / qdocs, 4) if qdocs and qjson["unique_docs"] else 0.0
        ),
        "note": (
            "Accepted W126 --op query re-tokenized direct_docs_tokenized=15,148 "
            "doc events for 18,287 rows; the same JSONL contains only 9,062 unique "
            "doc_ids. Grouping/caching by doc would remove at least ~40% of "
            "re-tokenization events (doc-length weighted cost not measured here)."
        ),
    }

    # --- W126 100MB bounded engine baseline ---
    w126_100m_log = src(W126 / "logs/token_100m_mon.stderr.log")
    w126_100m_text = w126_100m_log.read_text(errors="replace")
    w126_100m_parsed = tpp.parse_build_stderr(w126_100m_text)
    w126_100m_attr = tpp.derive_build_stage_attribution(w126_100m_parsed)
    w126_100m = {
        "source": "W126 accepted bounded-kernel 100MB direct token build",
        "stderr_log": str(w126_100m_log.relative_to(ROOT)),
        "stderr_log_sha256": sha256_file(w126_100m_log),
        "time_v": br.parse_time_v(w126_100m_text),
        "stage_attribution": w126_100m_attr,
        "logical_index_sha256": w126_100m_parsed["stats"].get("logical_index_sha256"),
        "out_sha256": w126_100m_parsed["stats"].get("out_sha256"),
        "out_bytes": int(w126_100m_parsed["stats"].get("out_bytes", 0) or 0),
    }

    # --- W125 A10 (in-RAM S3/S4/S5; historical comparison) ---
    w125_log = src(W125 / "logs/a10_build.stderr.log")
    w125_text = w125_log.read_text(errors="replace")
    w125_parsed = tpp.parse_build_stderr(w125_text)
    w125_m = load_json(src(W125 / "metrics.json"))
    w125_a10 = {
        "source": "W125 accepted A10 10GB single build (in-RAM S3/S4/S5, streaming S2)",
        "stderr_log": str(w125_log.relative_to(ROOT)),
        "wall_s": w125_m["a10_build"]["wall_s"],
        "time_v": w125_m["a10_build"]["time_v"],
        "tree_rss_peak_kb": w125_m["a10_build"]["tree_rss_peak_kb"],
        "scratch_true_peak_bytes": w125_m["a10_build"]["scratch_true_peak_bytes"],
        "stats": {k: tpp._num(v) for k, v in w125_parsed["stats"].items()},
    }

    # --- W122 A10 k0 (in-RAM expansion + separate verification; historical) ---
    w122_log = src(W122 / "logs/build_k0_direct_mode2.stderr.log")
    w122_text = w122_log.read_text(errors="replace")
    w122_parsed = tpp.parse_build_stderr(w122_text)
    w122_m = load_json(src(W122 / "metrics.json"))
    b = w122_m["builds"]["k0_direct_mode2"]
    w122_a10 = {
        "source": "W122 accepted A10 10GB direct mode-2 k=0 (pre-streaming S3/S4/S5)",
        "stderr_log": str(w122_log.relative_to(ROOT)),
        "wall_s": b["wall_s"],
        "time_v": b["time_v"],
        "tree_rss_peak_kb": b["monitor_peaks"]["tree_rss_kb"],
        "scratch_monitor_peak_bytes": b["monitor_peaks"]["scratch_bytes"],
        "stats": {k: tpp._num(v) for k, v in w122_parsed["stats"].items()},
        "metrics_query_wall_s": w122_m.get("queries", {}).get("wall_s"),
    }

    # --- W128 streaming verifier LF cache/traversal calibration ---
    vdef_path = src(W128 / "a10_verifier_streaming_default_credit24g.json")
    v8_path = src(W128 / "a10_verifier_streaming_credit8g.json")
    vdef = load_json(vdef_path)
    v8 = load_json(v8_path)
    lf_miss_diff = (
        int(v8["streaming"]["lf_block_cache"]["misses"])
        - int(vdef["streaming"]["lf_block_cache"]["misses"])
    )
    lf_wall_diff = float(v8["timings_s"]["lf_traversal"]) - float(vdef["timings_s"]["lf_traversal"])
    w128 = {
        "source": "W128 accepted streaming/bounded independent A10 verifier (read-only container)",
        "default_credit_24g": {
            "json": str(vdef_path.relative_to(ROOT)),
            "credit_bytes": vdef["streaming"]["credit_bytes"],
            "peak_rss_kb": vdef["peak_rss_kb"],
            "timings_s": vdef["timings_s"],
            "lf_block_cache": vdef["streaming"]["lf_block_cache"],
            "q_block_cache": vdef["streaming"]["q_block_cache"],
            "scratch_peak_bytes": vdef["streaming"]["scratch_peak_bytes"],
        },
        "credit_8g": {
            "json": str(v8_path.relative_to(ROOT)),
            "credit_bytes": v8["streaming"]["credit_bytes"],
            "peak_rss_kb": v8["peak_rss_kb"],
            "timings_s": v8["timings_s"],
            "lf_block_cache": v8["streaming"]["lf_block_cache"],
            "q_block_cache": v8["streaming"]["q_block_cache"],
            "scratch_peak_bytes": v8["streaming"]["scratch_peak_bytes"],
        },
        "lf_miss_delta": lf_miss_diff,
        "lf_traversal_wall_delta_s": lf_wall_diff,
        "lf_pread_miss_cost_us_derived": (
            lf_wall_diff / lf_miss_diff * 1e6 if lf_miss_diff else 0.0
        ),
        "lf_traversal_ns_per_step_default": (
            vdef["timings_s"]["lf_traversal"] / vdef["n"] * 1e9
        ),
        "lf_traversal_ns_per_step_8g": (
            v8["timings_s"]["lf_traversal"] / v8["n"] * 1e9
        ),
        "accepted_reported_2us_miss_note": (
            "W128 receipt reports 2,014 ns/miss from credit8g-minus-default LF "
            "cache misses (237,566,148) and LF traversal wall (478.5 s)."
        ),
    }

    # Deduplicate sources by path.
    uniq = {}
    for s in sources:
        uniq[s["path"]] = s
    return {
        "accepted_sources": list(uniq.values()),
        "w126_a10_current_engine": w126_a10,
        "w126_100m_current_engine": w126_100m,
        "w125_a10_inram_s3s4s5": w125_a10,
        "w122_a10_pre_streaming": w122_a10,
        "w128_streaming_verifier_lf": w128,
    }


def stage_ns_per_symbol(attr: dict) -> dict:
    if not attr:
        return {}
    n = float(attr.get("symbols", 0) or 0)
    keys = {
        "S1_tokenize": "S1_tokenize_s",
        "S2_pfp_tool": "S2_pfp_tool_clock_s_lower_bound",
        "S3_expand": "S3_expand_s",
        "S4_wavelet_lf": "S4_wavelet_lf_derived_s",
        "S5_pack": "S5_pack_s",
        "S6_validate": "S6_validate_s",
    }
    return {
        label: (1e9 * float(attr.get(key, 0.0)) / n if n else 0.0)
        for label, key in keys.items()
    }


def run_matrix(args, out_dir: Path) -> dict:
    matrix = args.work_dir / "matrix"
    if matrix.exists():
        shutil.rmtree(matrix)
    (out_dir / "logs").mkdir(parents=True, exist_ok=True)
    (out_dir / "patterns").mkdir(parents=True, exist_ok=True)
    pattern_100m = out_dir / "patterns/100m_bounded.ids"
    pattern_a10 = out_dir / "patterns/a10_bounded.ids"
    tpp.write_patterns(pattern_100m, PATTERNS_100M)
    a10_patterns = tpp.select_low_support_patterns(
        A10_ORACLE_JSONL, min_support=50, max_support=100, take=2)
    if len(a10_patterns) < 2:
        a10_patterns = [[220, 3113, 22627], [322, 24268, 9]]
    tpp.write_patterns(pattern_a10, a10_patterns)

    records = {}
    log_copies = []

    def copy_logs(rec: dict, tag: str):
        for key in ("stderr_log", "stdout_log"):
            src = Path(rec.get(key, ""))
            if src.exists():
                dst = out_dir / "logs" / f"{tag}.{key.replace('_log', '')}.log"
                shutil.copyfile(src, dst)
                log_copies.append(str(dst.relative_to(out_dir)))

    def do_build(tag: str, raw: Path, docs_map: Path, threads: int,
                 expect: str, poll_s: float, keep_output: bool = True):
        rec = tpp.profile_build(
            args.xsa,
            raw=raw, docs_map=docs_map,
            out_path=matrix / tag / "out.xstk2",
            scratch_dir=matrix / tag / "scratch",
            logs_dir=matrix / tag / "logs",
            tag=tag, threads=threads, poll_s=poll_s,
            keep_scratch=False, expect_logical_sha=expect)
        records[tag] = rec
        copy_logs(rec, tag)
        return rec

    do_build("build_a3_j8", tpp.A3_RAW, tpp.A3_MAP, 8, LEGACY_XSTK2_LOGICAL_PINS["a3"], 0.01)
    do_build("build_a3_j1", tpp.A3_RAW, tpp.A3_MAP, 1, LEGACY_XSTK2_LOGICAL_PINS["a3"], 0.01)
    rec100 = do_build("build_100m_j16", tpp.M100_RAW, tpp.M100_MAP, 16,
                      LEGACY_XSTK2_LOGICAL_PINS["100m"], 0.05)
    do_build("build_100m_j1", tpp.M100_RAW, tpp.M100_MAP, 1,
             LEGACY_XSTK2_LOGICAL_PINS["100m"], 0.05)
    container_100m = Path(rec100["out_path"])
    assert container_100m.exists(), "100MB output container missing"

    def do_query(tag: str, container: Path, patterns: Path, op: str,
                 threads: int, limit: int | None, expect: str):
        rec = tpp.profile_query(
            args.xsa, container=container, patterns=patterns, op=op,
            logs_dir=matrix / "query" / "logs", tag=tag,
            work_dir=matrix / "query", threads=threads, limit=limit,
            exact_budget=20000, repeat=1, poll_s=0.1,
            expect_logical_sha=expect)
        records[tag] = rec
        copy_logs(rec, tag)
        return rec

    do_query("query_100m_next_token", container_100m, pattern_100m,
             "next-token", 8, None, LEGACY_XSTK2_LOGICAL_PINS["100m"])
    do_query("query_100m_query", container_100m, pattern_100m,
             "query", 8, 50, LEGACY_XSTK2_LOGICAL_PINS["100m"])
    do_query("query_a10_next_token", LEGACY_A10_XSTK2_CONTAINER, pattern_a10,
             "next-token", 8, None, LEGACY_XSTK2_LOGICAL_PINS["a10"])
    do_query("query_a10_query", LEGACY_A10_XSTK2_CONTAINER, pattern_a10,
             "query", 8, 100, LEGACY_XSTK2_LOGICAL_PINS["a10"])
    return {
        "records": records,
        "patterns": {
            "100m": {"path": str(pattern_100m.relative_to(out_dir)),
                     "patterns": PATTERNS_100M},
            "a10": {"path": str(pattern_a10.relative_to(out_dir)),
                    "patterns": a10_patterns,
                    "selection": "deterministic lowest-support 10<=support<=150 from W122 oracle_direct_scan.jsonl"},
        },
        "log_copies": log_copies,
        "container_100m": str(container_100m),
    }


def build_cross_scale(baseline: dict, records: dict) -> dict:
    rows = {}
    for tag in ("build_a3_j8", "build_a3_j1", "build_100m_j16", "build_100m_j1"):
        rec = records.get(tag)
        if not rec:
            continue
        attr = rec["product_stage_attribution"]
        phases = rec["sampler"]["phase_wall_sampled"]
        s4_parts = {}
        for k in ("S4_wavelet", "S4_inverse"):
            if k in phases:
                s4_parts[k] = phases[k]["wall_s"]
        s3_parts = {}
        for k in ("S3_prelude", "S3_expand_main"):
            if k in phases:
                s3_parts[k] = phases[k]["wall_s"]
        rows[tag] = {
            "symbols": attr.get("symbols"),
            "wall_s": rec["wall_s"],
            "product_stage_attribution": attr,
            "ns_per_symbol": stage_ns_per_symbol(attr),
            "sampled_phases_wall_cpu_rss_scratch": phases,
            "sampled_peaks": rec["sampler"]["peaks"],
            "time_v": rec["time_v"],
            "s3_substage_wall_s_sampled": s3_parts,
            "s3_substage_fractions": (
                {k: v / sum(s3_parts.values()) for k, v in s3_parts.items()}
                if sum(s3_parts.values()) > 0 else {}
            ),
            "s4_substage_wall_s_sampled": s4_parts,
            "s4_substage_fractions": (
                {k: v / sum(s4_parts.values()) for k, v in s4_parts.items()}
                if sum(s4_parts.values()) > 0 else {}
            ),
        }
    # Accepted A10 and 100MB calibrations for comparison.
    for name, attr in (
        ("accepted_w126_100m", baseline["w126_100m_current_engine"]["stage_attribution"]),
        ("accepted_w126_a10", baseline["w126_a10_current_engine"]["stage_attribution"]),
    ):
        rows[name] = {
            "symbols": attr.get("symbols"),
            "wall_s": attr.get("wall_s"),
            "product_stage_attribution": attr,
            "ns_per_symbol": stage_ns_per_symbol(attr),
        }
    # Scale the measured 100MB S4 sub-stage fractions onto the accepted A10 S4.
    fractions = rows.get("build_100m_j16", {}).get("s4_substage_fractions", {})
    a10_s4 = rows["accepted_w126_a10"]["product_stage_attribution"].get(
        "S4_wavelet_lf_derived_s", 0.0)
    if fractions and a10_s4:
        rows["accepted_w126_a10"]["s4_substage_projection_from_100m_s"] = {
            k: round(a10_s4 * v, 2) for k, v in fractions.items()
        }
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--xsa", type=Path, default=ROOT / "xsa/target/release/xsa")
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--manifest-only", action="store_true",
                    help="only recompute MANIFEST.sha256 over the receipt dir")
    args = ap.parse_args()
    tpp.assert_safe_work_dir(args.work_dir)
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.manifest_only:
        m = tpp.write_manifest(out_dir)
        print(json.dumps(m, indent=1))
        return 0
    xsa = args.xsa.resolve()
    if not xsa.exists():
        raise SystemExit(f"xsa binary missing: {xsa}")

    t0 = time.time()
    assets_before = {
        "a3_raw": file_identity(tpp.A3_RAW),
        "a3_map": file_identity(tpp.A3_MAP / "seps.bin"),
        "m100_raw": file_identity(tpp.M100_RAW),
        "m100_map": file_identity(tpp.M100_MAP / "seps.bin"),
        "tokenizer_json": file_identity(tpp.TOKENIZER_JSON),
        "tokenizer_config": file_identity(tpp.TOKENIZER_CONFIG),
        "a10_container": file_identity(LEGACY_A10_XSTK2_CONTAINER),
        "a10_raw": file_identity(tpp.A10_RAW),
        "a10_map": file_identity(tpp.A10_MAP / "seps.bin"),
        "a10_oracle_jsonl": file_identity(A10_ORACLE_JSONL),
    }
    baseline = reconstruct_baseline()
    matrix = run_matrix(args, out_dir)
    records = matrix["records"]
    cross_scale = build_cross_scale(baseline, records)
    assets_after = {k: file_identity(Path(v["path"])) for k, v in assets_before.items()}

    product_diff = subprocess.run(
        ["git", "-C", str(ROOT), "diff", "--name-only", "HEAD", "--", "xsa"],
        capture_output=True, text=True).stdout.strip()
    build_outputs = [
        int(r.get("out_bytes", 0) or 0)
        for tag, r in records.items() if tag.startswith("build_")
    ]
    lane_paths_safe = all(
        not str(p).startswith("/tmp")
        and not str(p).startswith(tpp.GATE_ROOT_PREFIX)
        for p in [args.work_dir, out_dir]
    )
    checks = {
        "no_100gb_build_or_container": (
            max(build_outputs or [0]) < 150_000_000
            and all(not str(c).startswith(tpp.GATE_ROOT_PREFIX)
                    for r in records.values()
                    for c in r.get("command", []))
        ),
        "no_product_source_edit": product_diff == "",
        "assets_unchanged_after": assets_before == assets_after,
        "all_runs_rc_zero": all(r["rc"] == 0 for r in records.values()),
        "all_run_checks_ok": all(r["checks_ok"] for r in records.values()),
        "a3_logical_pin_exact": (
            records["build_a3_j8"]["logical_index_sha256"] == LEGACY_XSTK2_LOGICAL_PINS["a3"]
            and records["build_a3_j1"]["logical_index_sha256"] == LEGACY_XSTK2_LOGICAL_PINS["a3"]
        ),
        "m100_logical_pin_exact": (
            records["build_100m_j16"]["logical_index_sha256"] == LEGACY_XSTK2_LOGICAL_PINS["100m"]
            and records["build_100m_j1"]["logical_index_sha256"] == LEGACY_XSTK2_LOGICAL_PINS["100m"]
        ),
        "a10_readonly_logical_pin_exact": (
            records["query_a10_next_token"]["logical_index_sha256"] == LEGACY_XSTK2_LOGICAL_PINS["a10"]
            and records["query_a10_query"]["logical_index_sha256"] == LEGACY_XSTK2_LOGICAL_PINS["a10"]
        ),
        "a10_container_unchanged_by_queries": (
            records["query_a10_next_token"]["checks"]["container_unchanged"]
            and records["query_a10_query"]["checks"]["container_unchanged"]
        ),
        "s1_tokenize_single_core_observed": (
            records["build_100m_j16"]["sampler"]["phase_wall_sampled"]["S1_tokenize"]["occupancy_cores"] < 1.1
            and records["build_100m_j1"]["sampler"]["phase_wall_sampled"]["S1_tokenize"]["occupancy_cores"] < 1.1
        ),
        "s4_single_core_observed": (
            records["build_100m_j16"]["sampler"]["phase_wall_sampled"]["S4_wavelet"]["occupancy_cores"] < 1.1
            and records["build_100m_j16"]["sampler"]["phase_wall_sampled"]["S4_inverse"]["occupancy_cores"] < 1.1
        ),
        "s3_rayon_pool_uncapped_by_j_observed": (
            records["build_100m_j1"]["sampler"]["peaks"]["threads_max"] > 8
        ),
        "no_tmp_or_gate_root_used": lane_paths_safe,
    }
    metrics = {
        "schema": "sxgc-w131-p5-token-path-profiler-metrics-v1",
        "lane": "W131-P5",
        "base_main_git_head": git_head(),
        "generated_at_unix_s": round(time.time(), 3),
        "driver_wall_s": None,
        "host": {"nproc": os.cpu_count(),
                 "loadavg_start": br.loadavg()},
        "xsa_binary": {"path": str(xsa), "sha256": sha256_file(xsa)},
        "assets_before": assets_before,
        "assets_after": assets_after,
        "baseline_from_accepted_receipts": baseline,
        "bounded_runs": records,
        "patterns": matrix["patterns"],
        "cross_scale_attribution": cross_scale,
        "log_copies": matrix["log_copies"],
        "loadavg_final": br.loadavg(),
        "honest_limits": [
            "No 100GB build, container, raw tokenization, verifier or oracle run in this lane.",
            "Cluster-scale attribution is reconstructed from accepted W122/W125/W126/W128 receipts; only A3/100MB builds and read-only A10/100MB query invocations were measured here.",
            "A10 stage sub-splits (S2/S4) are derived from the accepted W126 stage counters plus the measured 100MB S4 sub-stage fractions; they are not a fresh A10 build measurement.",
            "Sampled phase CPU/IO/faults are lower bounds when a short-lived helper exits between polls; exact product counters (tokenize/expansion/pack/validation) and /usr/bin/time -v totals are reported beside them.",
            "Shared-host loadavg is recorded per run; wall times are contention-sensitive.",
            "Scratch accounting is the corrected W125 true-extent union; page-cache-backed scratch is charged in scratch, not in process RSS.",
        ],
    }
    metrics["driver_wall_s"] = round(time.time() - t0, 3)
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=1, sort_keys=True) + "\n")
    (out_dir / "checks.json").write_text(json.dumps(
        {"schema": "sxgc-w131-p5-token-path-profiler-checks-v1",
         "checks": checks, "all_ok": all(checks.values())},
        indent=1, sort_keys=True) + "\n")
    m = tpp.write_manifest(out_dir)
    print(json.dumps({
        "all_checks_ok": all(checks.values()),
        "checks": checks,
        "manifest": m,
        "driver_wall_s": metrics["driver_wall_s"],
        "key_walls": {
            k: {"wall_s": r["wall_s"], "rc": r["rc"],
                "logical_index_sha256": r.get("logical_index_sha256")}
            for k, r in records.items()
        },
    }, indent=1, sort_keys=True))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
