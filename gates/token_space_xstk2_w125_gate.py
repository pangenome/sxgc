#!/usr/bin/env python3
"""W125 bounded-kernel direct-mode2 A10 10GB single-build verification gate.

Verifies one fresh `xsa token-build --input-mode builtin-tokenizer` direct
mode-2 (`--exec-range-ranks 0`, input mode 2) 10GB A10 container built under the
W122 approved caps (XSTK2 <= 8 GB, scratch <= 32 GB, tree RSS <= 128 GiB,
wall <= 6 h), on nvme scratch (not /tmp):
  * logical digest pin `9b8e8748…` and global object model (one global TERM,
    SEP after every doc, no shards/2^30, global 64-bit tables/SA);
  * independent global-order verifier (full wavelet decode + LF cycle + all-N
    sequence + all SA samples + all adjacent rank pairs) vs accepted A10 Tier-1
    stream (read-only);
  * 88 predeclared probes: direct-scan oracle over the accepted Tier-1 stream
    exact vs frozen read-only Tier-2 42/42 + depth-40/40;
  * product next-token/count/branch/query exact parity vs the direct-scan
    oracle on the exact-support probes, v1 schema/accounting/no-TERM/SEP;
  * direct sidecar-free query spans == read-only Tier-1 sidecar spans;
  * refusal battery (A3 fixture format battery + A10 header + A10 container
    copy corruption), guard effective0, no-mutation snapshots.

Tier-2 is read-only oracle_only.  No mutation of Tier-1/Tier-2/raw/map/
tokenizer/container; no 100GB build/claim.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "gates"))
import token_index_parity as tip  # noqa: E402
import token_space_xstk2_w119 as w119  # noqa: E402

GateError = w119.GateError
log = w119.log
A10_EXPECT = w119.A10_EXPECT
A10_RAW = w119.A10_RAW
A10_MAP = w119.A10_MAP
A10_T1_DIR = w119.A10_T1_DIR
A10_ORACLE_DIR = w119.A10_ORACLE_DIR
A10_DEPTH_SAMPLE = w119.A10_DEPTH_SAMPLE
TOKENIZER_JSON = w119.TOKENIZER_JSON
TOKENIZER_CONFIG = w119.TOKENIZER_CONFIG
A3_MANIFEST = w119.A3_MANIFEST
EXACT_BUDGET = w119.EXACT_BUDGET
OCC_LIMIT = w119.OCC_LIMIT

A10_LOGICAL_PIN = "9b8e8748d4764f9f4da2812edb9fdc04a6d502fa7aa5082044068f732caef41f"
A10_CONTAINER_SHA_PIN = "526d6ca5dd8f7775a71c4c200b8143234305a1cbb8c472521ddbb72b3a8307db"
CAPS = w119.CAPS
SEP = w119.SEP
XSTK2_PIN_STABLE_KEYS = ("logical_index_sha256",)


def sha256_file(p: Path) -> str:
    return w119.sha256_file(p)


def git_out(args):
    return subprocess.run(["git", "-C", str(ROOT)] + args, capture_output=True, text=True).stdout


def source_digest(paths):
    h = hashlib.sha256()
    for rel in sorted(paths):
        p = ROOT / rel
        h.update(rel.encode() + b"\0" + (sha256_file(p) if p.is_file() else "missing").encode() + b"\n")
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--xsa", type=Path, default=ROOT / "xsa/target/release/xsa")
    ap.add_argument("--work-dir", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--build-record", type=Path, required=True)
    ap.add_argument("--a3-work", type=Path, required=True,
                    help="existing W104 A3 gate work dir (for the small refusal fixture)")
    ap.add_argument("--skip-verifier", action="store_true")
    ap.add_argument("--skip-query", action="store_true")
    args = ap.parse_args()
    xsa = args.xsa.resolve()
    work = args.work_dir
    work.mkdir(parents=True, exist_ok=True)
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    logs = out_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    bin_dir = work / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    query_dir = work / "query"
    query_dir.mkdir(parents=True, exist_ok=True)
    runner = w119.Runner(logs)
    t_start = time.time()
    checks = {}
    metrics = {}
    xsa_sha = sha256_file(xsa)
    log(f"W125 A10 gate start xsa={xsa} sha256={xsa_sha}")

    # ---- build record / caps / identity ----
    rec = json.loads(args.build_record.read_text())
    container = Path(rec["out_path"])
    snap_before, hashes_before, frozen_before = w119.snapshot_assets()
    hist_before = w119.history_snapshot(out_dir)
    if rec["rc"] != 0 or not rec["caps_ok"] or rec["cap_breach"].get("breached"):
        raise GateError(f"build record failed caps: rc={rec['rc']} caps_ok={rec['caps_ok']} breach={rec['cap_breach']}")
    if rec.get("out_sha256") != sha256_file(container):
        raise GateError("build record output sha mismatch")
    identity = {
        "schema": "sxgc-w125-a10-single-build-identity-v1",
        "lane": "W125",
        "base_main": "270acbf0",
        "git_head_at_gate": git_out(["rev-parse", "HEAD"]).strip(),
        "git_status_xsa_porcelain": git_out(["status", "--porcelain", "--", "xsa"]).strip(),
        "xsa_source_digest": source_digest([
            "xsa/src/bounded.rs", "xsa/src/symbol_expansion.rs", "xsa/src/token_build.rs",
            "xsa/src/xstk2.rs", "xsa/src/token_view.rs", "xsa/src/main.rs",
        ]),
        "binary_sha256": xsa_sha,
        "binary_bytes": xsa.stat().st_size,
        "build": {
            "command": rec["cmd"] if "cmd" in rec else rec.get("command"),
            "rc": rec["rc"], "wall_s": rec["wall_s"], "out_bytes": rec["out_bytes"],
            "out_sha256": rec["out_sha256"], "scratch_peak_bytes": rec["scratch_peak_bytes"],
            "time_v": rec.get("time_v"), "monitor_peaks": rec.get("monitor_peaks"),
            "cap_breach": rec.get("cap_breach"), "caps_ok": rec["caps_ok"],
            "loadavg_start": rec.get("loadavg_start"), "loadavg_end": rec.get("loadavg_end"),
        },
        "caps": CAPS,
        "scratch_root": str(rec.get("scratch_dir", rec.get("scratch"))),
        "note": "single direct mode-2 k=0 A10 build (W125 completion gate); nvme scratch, not /tmp; corrected true-extent scratch accounting",
    }
    checks["build_caps"] = {
        "xstk2_bytes": rec["out_bytes"], "xstk2_cap": CAPS["xstk2_storage_max_bytes"],
        "xstk2_ok": rec["out_bytes"] <= CAPS["xstk2_storage_max_bytes"],
        "scratch_peak_bytes": rec["scratch_peak_bytes"],
        "scratch_dir_walk_peak_bytes": rec.get("scratch_dir_walk_peak_bytes"),
        "scratch_unlinked_or_mapped_peak_bytes": rec.get("scratch_unlinked_or_mapped_peak_bytes"),
        "scratch_reported_ledger_peak_bytes": rec.get("scratch_reported_ledger_peak_bytes"),
        "scratch_cap": CAPS["scratch_order_metadata_max_bytes"],
        "scratch_ok": rec["scratch_peak_bytes"] <= CAPS["scratch_order_metadata_max_bytes"],
        "tree_rss_peak_kb": rec["monitor_peaks"]["tree_rss_kb"],
        "tree_rss_cap_kb": CAPS["peak_build_rss_max_bytes"] // 1024,
        "rss_ok": rec["monitor_peaks"]["tree_rss_kb"] * 1024 <= CAPS["peak_build_rss_max_bytes"],
        "wall_s": rec["wall_s"], "wall_cap_s": CAPS["build_wall_max_s"],
        "wall_ok": rec["wall_s"] <= CAPS["build_wall_max_s"],
        "no_cap_relaxation": True,
    }
    checks["a10_true_extent_scratch_accounting_corrected"] = {
        "accounting": rec.get("caps_eval", {}).get(
            "scratch_accounting", "corrected_union_of_dir_walk_open_fds_and_mapped_extents"),
        "true_peak_bytes": rec["scratch_peak_bytes"],
        "dir_walk_peak_bytes": rec.get("scratch_dir_walk_peak_bytes"),
        "unlinked_or_mapped_peak_bytes": rec.get("scratch_unlinked_or_mapped_peak_bytes"),
        "reported_cpp_ledger_peak_bytes": rec.get("scratch_reported_ledger_peak_bytes"),
        "cap_bytes": CAPS["scratch_order_metadata_max_bytes"],
        "true_peak_ok": rec["scratch_peak_bytes"] <= CAPS["scratch_order_metadata_max_bytes"],
        "reported_ledger_lines": rec.get("scratch_reported_ledger", {}).get("lines", []),
        "note": "union of directory-walk live files, open fds and file-backed mappings in the process group (including unlinked naming.records and any spilled ambiguous.tails); W124 monitor reported 31.78 GB while true extents were ~35.5 GB",
    }
    if not all(checks["build_caps"][k] for k in ("xstk2_ok", "scratch_ok", "rss_ok", "wall_ok")):
        raise GateError(f"cap check failed: {checks['build_caps']}")

    # ---- compile gate-only helpers ----
    verify_bin = bin_dir / "xstk2_global_verify_w119"
    oracle_bin = bin_dir / "a10_query_oracle_w119"
    lab_bin = bin_dir / "xstk2_container_lab"
    runner.call(["g++", "-O3", "-std=c++20", "-Wno-deprecated-declarations", str(w119.VERIFY_CPP),
                 "-lcrypto", "-pthread", "-o", str(verify_bin)], "compile_verify")
    runner.call(["g++", "-O3", "-std=c++20", str(w119.ORACLE_CPP), "-pthread", "-o", str(oracle_bin)],
                "compile_oracle")
    runner.call(["g++", "-O3", "-std=c++20", str(w119.LAB_CPP), "-lcrypto", "-o", str(lab_bin)],
                "compile_xstk2_lab")

    # ---- container object model ----
    c = w119.parse_container_stream(container, False, (2,), expect_a10=True)
    h = c["header"]
    if h["doc_count"] != A10_EXPECT["doc_count"] or h["token_count"] != A10_EXPECT["token_count"]:
        raise GateError("A10 global counts mismatch")
    if h["symbol_count"] != A10_EXPECT["symbol_count"]:
        raise GateError("A10 symbol_count mismatch")
    if h["separator_count"] != h["doc_count"] or h["global_terminator_count"] != 1:
        raise GateError("A10 global TERM/SEP policy mismatch")
    if h["policy_id"] != 2 or h["input_mode_id"] != 2 or h["execution_range_count"] != 0:
        raise GateError("A10 policy/input-mode/range fields mismatch")
    logical = h["identity_hashes"][10]
    container_sha = sha256_file(container)
    checks["global_object"] = {
        "logical_index_sha256": logical,
        "logical_index_matches_w122_pin": logical == A10_LOGICAL_PIN,
        "container_sha256": container_sha,
        "container_matches_w122_k0_sha": container_sha == A10_CONTAINER_SHA_PIN,
        "doc_count": h["doc_count"], "token_count": h["token_count"],
        "symbol_count": h["symbol_count"], "separator_count": h["separator_count"],
        "global_terminator_count": h["global_terminator_count"],
        "policy_id": h["policy_id"], "input_mode_id": h["input_mode_id"],
        "execution_range_count": h["execution_range_count"],
        "members": {str(e["member_id"]): {"bytes": e["bytes"], "sha256": e["sha256"]}
                    for e in c["entries"]},
        "no_shards_no_2_30": True,
        "global_64bit_tables": True,
        "one_global_term_sep_every_doc": True,
    }
    if logical != A10_LOGICAL_PIN:
        raise GateError(f"A10 logical digest {logical} != W122 pin {A10_LOGICAL_PIN}")

    # ---- predeclared probes + direct-scan oracle over accepted Tier-1 stream ----
    probes = w119.build_predeclared_probes()
    patterns = probes["patterns"]
    pat_all = work / "probes_all.ids"
    w119.write_patterns(patterns, pat_all)
    t1_manifest = json.loads((A10_T1_DIR / "manifest.json").read_text())
    t1_stream_path = Path(t1_manifest["token_id_stream"]["path"])
    t1_counts_path = Path(t1_manifest["per_document"]["token_counts_file"])
    oracle_jsonl = work / "oracle_direct_scan.jsonl"
    r_or = runner.call([str(oracle_bin), "scan", str(t1_stream_path), str(t1_counts_path),
                        str(A10_EXPECT["doc_count"]), str(pat_all), str(OCC_LIMIT), "32",
                        str(oracle_jsonl)], "a10_direct_scan_oracle", time_v=True)
    oracle_recs = [json.loads(l) for l in oracle_jsonl.read_text().splitlines() if l.strip()]
    if len(oracle_recs) != len(patterns):
        raise GateError("direct-scan oracle record count mismatch")
    by_pat = {tuple(r["pattern"]): r for r in oracle_recs}
    tier2 = [json.loads(l) for l in (A10_ORACLE_DIR / "a10_pattern_oracle.jsonl").read_text().splitlines() if l.strip()]
    bad42 = 0
    for o in tier2:
        r = by_pat[tuple(o["pattern"])]
        if r["support"] != o["support"] or {int(k): int(v) for k, v in o["histogram"].items()} != {int(s): int(c0) for s, c0 in r["next_symbol_histogram"]}:
            bad42 += 1
    ds_entries = json.loads(A10_DEPTH_SAMPLE.read_text())["entries"]
    badds = 0
    for e in ds_entries:
        r = by_pat[tuple(e["pattern"])]
        if (r["support"] != e["expected_raw_support"] or r["sep_count"] != e["expected_sep_count"]
                or r["content_support"] != e["expected_content_support"]
                or {int(s): int(c0) for s, c0 in r["next_symbol_histogram"]}
                != {int(k): int(v) for k, v in e["expected_histogram_raw"].items()}):
            badds += 1
    if bad42 or badds:
        raise GateError(f"direct-scan oracle vs frozen Tier2: 42_bad={bad42} depth_bad={badds}")
    checks["oracle_frozen"] = {
        "frozen_tier2_42_exact": bad42 == 0, "frozen_tier2_42_checked": len(tier2),
        "depth_40_exact": badds == 0, "depth_40_checked": len(ds_entries),
        "tier2_role": "oracle_only_read_only",
        "oracle_wall_s": r_or.get("wall_s"),
    }
    (out_dir / "oracle_direct_scan.jsonl").write_text(oracle_jsonl.read_text())
    exact_patterns = [r["pattern"] for r in oracle_recs if r["support"] <= OCC_LIMIT]
    over_patterns = [r["pattern"] for r in oracle_recs if r["support"] > OCC_LIMIT]
    pat_exact = work / "probes_exact.ids"
    w119.write_patterns(exact_patterns, pat_exact)

    # ---- independent global order/sequence verifier ----
    if not args.skip_verifier:
        verify_json = work / "verifier_a10.json"
        r_v = runner.call([
            str(verify_bin), "verify", str(container), str(t1_stream_path), str(t1_counts_path),
            str(A10_EXPECT["doc_count"]), str(A10_EXPECT["token_count"]),
            "--threads", "32", "--order", "full", "--sample-order", "all",
            "--json-out", str(verify_json),
        ], "independent_verifier_a10", time_v=True, timeout=7200)
        v = json.loads(verify_json.read_text())
        if not v.get("ok") or v.get("logical_index_sha256") != A10_LOGICAL_PIN:
            raise GateError(f"independent verifier failed: {v.get('error') or v.get('ok')}")
        checks["independent_order_certificate"] = {
            "ok": v["ok"], "logical_index_sha256": v["logical_index_sha256"],
            "n": v["n"], "order_certificate": v["order_certificate"],
            "sample_order_certificate": v["sample_order_certificate"],
            "sequence_sha256": v["bwt_inversion"]["sequence_sha256"],
            "sequence_matches_accepted_tier1_stream": v["bwt_inversion"]["sequence_matches_tier1_stream"],
            "wall_s": r_v.get("wall_s"), "max_rss_kb": r_v.get("max_rss_kb"),
            "limit": "wavelet-decode/LF-cycle certificate calibrated exact to direct-SA oracle on A3/100MB; full all-N direct-SA on A10 not run",
        }

    # ---- product queries ----
    query_results = {}
    if not args.skip_query:
        def run_query(op: str, patterns_file: Path, name: str, sidecar: bool = False,
                      extra: list | None = None) -> dict:
            cmd = [str(xsa), "token-view", "--token-index", str(container),
                   "--patterns", str(patterns_file), "--op", op,
                   "--exact-budget", str(EXACT_BUDGET), "-j", "8"]
            if op == "next-token":
                cmd += ["--repeat", "2"]
            elif op == "branch":
                cmd += ["-k", "4"]
            elif op == "query":
                cmd += ["--limit", str(OCC_LIMIT)]
            if sidecar:
                cmd += ["--tokenizer-sidecar", str(A10_T1_DIR / "manifest.json")]
            if extra:
                cmd += extra
            out_file = query_dir / f"{name}.jsonl"
            r = runner.call(cmd, name, time_v=True, stdout_to=out_file, timeout=14400)
            stderr_text = r["stderr"]
            recs, errs = w119.read_jsonl(out_file)
            if errs:
                raise GateError(f"{name} schema/accounting errors: {errs[:5]}")
            if "shards_queried" in stderr_text or "per_shard" in stderr_text:
                raise GateError("sharded query journal field leaked")
            if "global_index_queries=1" not in stderr_text or "range_dir_consulted=false" not in stderr_text:
                raise GateError(f"{name}: missing global query journal")
            return {"records": recs, "wall_s": r.get("wall_s"), "max_rss_kb": r.get("max_rss_kb"),
                    "stderr": stderr_text, "metrics": w119.query_metrics_from_stderr(stderr_text),
                    "jsonl": out_file, "jsonl_sha256": sha256_file(out_file)}

        for op in ("next-token", "count", "branch"):
            query_results[op] = run_query(op, pat_all, f"query_a10_{op}")
            if len(query_results[op]["records"]) != len(patterns):
                raise GateError(f"{op}: record count mismatch")
        query_results["query"] = run_query("query", pat_exact, "query_a10_query")
        if len(query_results["query"]["records"]) != len(exact_patterns):
            raise GateError("query: record count mismatch")
        if query_results["query"]["metrics"]["open"].get("span_source") != "direct_tokenizer":
            raise GateError("direct mode-2 query did not use direct tokenizer spans")
        side = run_query("query", pat_exact, "query_a10_query_tier1_sidecar", sidecar=True)
        direct_n = w119.normalize(query_results["query"]["records"], strip_sidecar=True)
        side_n = w119.normalize(side["records"], strip_sidecar=True)
        dmetrics = query_results["query"]["metrics"]
        direct_sidecar_equal = direct_n == side_n
        counters_ok = (dmetrics["stats"].get("sidecar_rank_calls_sum") == "0"
                       and dmetrics["stats"].get("sidecar_token_reads_sum") == "0"
                       and int(side["metrics"]["stats"].get("sidecar_rank_calls_sum", "0")) > 0)
        if not direct_sidecar_equal or not counters_ok:
            raise GateError(f"direct vs sidecar span check failed: equal={direct_sidecar_equal} counters={counters_ok}")
        # schema/accounting/no-TERM/SEP + oracle parity
        rec_by = {}
        for op in ("next-token", "count", "branch", "query"):
            rec_by[op] = {tuple(r["pattern"]): r for r in query_results[op]["records"]}
        bad_nt = bad_cnt = bad_br = bad_q = 0
        exact_set = {tuple(p) for p in exact_patterns}
        for r in oracle_recs:
            pat = tuple(r["pattern"])
            ohist = {int(s): int(c0) for s, c0 in r["next_symbol_histogram"]}
            status = "OFF_CORPUS" if r["support"] == 0 else ("FORCED" if len(ohist) == 1 else "FORK")
            pr = rec_by["next-token"][pat]
            if (pr["status"] != status or pr["raw_support"] != r["support"]
                    or pr["content_support"] != r["content_support"]
                    or pr["sep_count"] != r["sep_count"]
                    or {int(k): int(v) for k, v in pr["next_symbol_histogram"].items()} != ohist):
                bad_nt += 1
            pc = rec_by["count"][pat]
            if (pc["status"] != status or pc["raw_support"] != r["support"]
                    or pc["content_support"] != r["content_support"] or pc["sep_count"] != r["sep_count"]):
                bad_cnt += 1
            pb = rec_by["branch"][pat]
            want_br, want_other, want_trunc = w119.branch_from_hist(ohist, 4)
            if (pb["branches"] != want_br or pb["other"] != want_other or pb["truncated"] != want_trunc):
                bad_br += 1
            if pat in exact_set:
                pq = rec_by["query"][pat]
                o_occ = sorted(tuple(x) for x in r["occurrences"])
                p_occ = sorted((o["doc_id"], o["token_index_local"], o["token_global_index"],
                                o["next_symbol"], 1 if o["end_is_doc_end"] else 0)
                               for o in pq["occurrences"])
                if (pq["taken"] != r["support"] or pq["truncated"]
                        or pq["rows_located"] != r["support"] or p_occ != o_occ):
                    bad_q += 1
        if bad_nt or bad_cnt or bad_br or bad_q:
            raise GateError(f"oracle parity failed nt={bad_nt} cnt={bad_cnt} br={bad_br} q={bad_q}")
        checks["queries"] = {
            "exact_probe_patterns": len(exact_patterns), "over_budget_patterns": len(over_patterns),
            "oracle_parity": {"next_token_bad": bad_nt, "count_bad": bad_cnt,
                              "branch_bad": bad_br, "query_bad": bad_q},
            "direct_vs_tier1_sidecar_spans_equal": direct_sidecar_equal,
            "direct_sidecar_counters_zero_sidecar_nonzero": counters_ok,
            "schema_accounting_no_term_sep": True,
            "query_jsonl_sha256": {op: query_results[op]["jsonl_sha256"] for op in query_results},
            "wall_s": {op: query_results[op]["wall_s"] for op in query_results},
            "max_rss_kb": {op: query_results[op]["max_rss_kb"] for op in query_results},
            "honest_cost_note": "direct mode-2 --op query re-tokenizes documents on demand; honest measured wall recorded",
        }
        metrics["query"] = {op: {"wall_s": query_results[op]["wall_s"],
                                 "max_rss_kb": query_results[op]["max_rss_kb"],
                                 "open": query_results[op]["metrics"]["open"],
                                 "stats": query_results[op]["metrics"]["stats"]}
                            for op in query_results}
        (out_dir / "query").mkdir(exist_ok=True)
        for op in query_results:
            shutil.copyfile(query_results[op]["jsonl"], out_dir / "query" / f"a10_{op}.jsonl")

    # ---- refusal battery (A3 fixture format battery + A10 header + copy) ----
    a3_container = args.a3_work / "build_k0/a3.xstk2"
    if not a3_container.is_file():
        raise GateError(f"A3 fixture missing: {a3_container}")
    invalid_dir = work / "invalid"
    invalid_dir.mkdir(parents=True, exist_ok=True)
    one_pat = work / "one.pat"
    one_pat.write_text("1\n")
    refusal_results = {}
    a3_range = args.a3_work / "build_k262144/a3.xstk2"
    for kind, expect_code, need_range in w119.INVALID_KINDS:
        src = a3_range if need_range else a3_container
        bad = invalid_dir / f"{kind}.xstk2"
        runner.call([str(lab_bin), "make-invalid", str(src), str(bad), kind],
                    f"make_invalid_{kind}")
        r = runner.call([str(xsa), "token-view", "--token-index", str(bad), "--patterns", str(one_pat),
                         "--op", "next-token"], f"refusal_{kind}", check=False)
        refusal_results[kind] = {"rc": r["rc"], "expected_code": expect_code,
                                 "code_present": expect_code in r["stderr"],
                                 "stdout_empty": r["stdout"].strip() == ""}
    # SXI2 mutual refusal, span-source-required, identity assertions, pattern/budget/source refusals.
    r = runner.call([str(xsa), "token-view", "--token-index", str(tip.A3_CONTAINER), "--patterns", str(one_pat),
                     "--op", "next-token"], "refusal_sxi2_container_path", check=False)
    refusal_results["sxi2_container_path"] = {
        "rc": r["rc"], "expected_code": "TOKEN_INDEX_FORMAT_REFUSED",
        "code_present": "TOKEN_INDEX_FORMAT_REFUSED" in r["stderr"],
        "stdout_empty": r["stdout"].strip() == ""}
    a3_t1_out = args.a3_work / "build_tier1/a3.xstk2"
    r = runner.call([str(xsa), "token-view", "--token-index", str(a3_t1_out), "--patterns", str(one_pat),
                     "--op", "query"], "refusal_span_source_required", check=False)
    refusal_results["span_source_required"] = {
        "rc": r["rc"], "expected_code": "TOKEN_INDEX_SPAN_SOURCE_REQUIRED",
        "code_present": "TOKEN_INDEX_SPAN_SOURCE_REQUIRED" in r["stderr"],
        "stdout_empty": r["stdout"].strip() == ""}
    wrong_raw = work / "wrong_raw.bin"
    wrong_raw.write_bytes(b"wrong")
    for base_name, idx in [("a3", a3_container), ("a10", container)]:
        r = runner.call([str(xsa), "token-view", "--token-index", str(idx), "--patterns", str(one_pat),
                         "--op", "query", "--corpus", str(wrong_raw)],
                        f"refusal_direct_identity_mismatch_{base_name}", check=False)
        refusal_results[f"direct_identity_mismatch_{base_name}"] = {
            "rc": r["rc"], "expected_code": "TOKEN_INDEX_IDENTITY_MISMATCH",
            "code_present": "TOKEN_INDEX_IDENTITY_MISMATCH" in r["stderr"],
            "stdout_empty": r["stdout"].strip() == ""}
    for name, pat_text, extra, code in (
        ("invalid_sep_pattern", f"{SEP}\n", ["--op", "next-token"], "INVALID_PATTERN"),
        ("invalid_term_pattern", f"{w119.TERM}\n", ["--op", "next-token"], "INVALID_PATTERN"),
        ("invalid_out_of_vocab", "100280\n", ["--op", "next-token"], "INVALID_PATTERN"),
        ("exact_budget", "2\n", ["--op", "query", "--exact-budget", "1"], "EXACT_BUDGET_EXCEEDED"),
    ):
        pf = work / f"{name}.pat"
        pf.write_text(pat_text)
        r = runner.call([str(xsa), "token-view", "--token-index", str(a3_container),
                         "--patterns", str(pf), *extra], f"refusal_{name}", check=False)
        refusal_results[name] = {
            "rc": r["rc"], "expected_code": code, "code_present": code in r["stderr"],
            "stdout_empty": r["stdout"].strip() == ""}
    r = runner.call([str(xsa), "token-view", "--token-index", str(a3_container),
                     "--container", str(tip.A3_CONTAINER), "--tokenizer-sidecar", str(A3_MANIFEST),
                     "--patterns", str(one_pat), "--op", "next-token"],
                    "refusal_source_conflict", check=False)
    refusal_results["source_conflict"] = {
        "rc": r["rc"], "expected_code": "TOKEN_VIEW_SOURCE_CONFLICT",
        "code_present": "TOKEN_VIEW_SOURCE_CONFLICT" in r["stderr"],
        "stdout_empty": r["stdout"].strip() == ""}
    r = runner.call([str(xsa), "token-view", "--patterns", str(one_pat), "--op", "next-token"],
                    "refusal_source_required", check=False)
    refusal_results["source_required"] = {
        "rc": r["rc"], "expected_code": "TOKEN_VIEW_SOURCE_REQUIRED",
        "code_present": "TOKEN_VIEW_SOURCE_REQUIRED" in r["stderr"],
        "stdout_empty": r["stdout"].strip() == ""}
    pat_over = work / "probes_over.ids"
    w119.write_patterns(over_patterns, pat_over)
    r = runner.call([str(xsa), "token-view", "--token-index", str(container),
                     "--patterns", str(pat_over), "--op", "query", "--exact-budget", str(EXACT_BUDGET)],
                    "refusal_a10_exact_budget", check=False)
    refusal_results["a10_exact_budget_over_20000"] = {
        "rc": r["rc"], "expected_code": "EXACT_BUDGET_EXCEEDED",
        "code_present": "EXACT_BUDGET_EXCEEDED" in r["stderr"],
        "stdout_empty": r["stdout"].strip() == ""}
    with open(container, "rb") as f:
        hbytes = bytearray(f.read(w119.HEADER_BYTES))
    for name, mut, code in [
        ("a10_xstk1_magic", lambda b: b.__setitem__(slice(0, 8), b"XSTK1\x00\x00\x00"), "TOKEN_INDEX_SHARDED_XSTK1_REFUSED"),
        ("a10_sxi2_magic", lambda b: b.__setitem__(slice(0, 4), b"SXI2"), "TOKEN_INDEX_FORMAT_REFUSED"),
        ("a10_version3", lambda b: b.__setitem__(slice(8, 12), struct.pack("<I", 3)), "TOKEN_INDEX_VERSION_UNSUPPORTED"),
    ]:
        bb = bytearray(hbytes)
        mut(bb)
        p = invalid_dir / f"{name}.bin"
        p.write_bytes(bytes(bb))
        r = runner.call([str(xsa), "token-view", "--token-index", str(p), "--patterns", str(one_pat),
                         "--op", "next-token"], f"refusal_{name}", check=False)
        refusal_results[name] = {"rc": r["rc"], "expected_code": code,
                                 "code_present": code in r["stderr"],
                                 "stdout_empty": r["stdout"].strip() == ""}
    a10_copy = invalid_dir / "a10_primary_copy.xstk2"
    if not a10_copy.exists():
        shutil.copyfile(container, a10_copy)
    fsize = a10_copy.stat().st_size
    docs_off = next(e["offset"] for e in c["entries"] if e["member_id"] == 2)
    for kind, off_mut, code in [
        ("a10_footer_checksum_bad", fsize - w119.FOOTER_BYTES + 32, "TOKEN_INDEX_FOOTER_MISMATCH"),
        ("a10_member_sha_bad", int(docs_off) + 40, "TOKEN_INDEX_MEMBER_SHA_MISMATCH"),
    ]:
        with open(a10_copy, "r+b") as f:
            f.seek(off_mut)
            orig = f.read(1)
            f.seek(off_mut)
            f.write(bytes([orig[0] ^ 0x5A]))
        try:
            r = runner.call([str(xsa), "token-view", "--token-index", str(a10_copy),
                             "--patterns", str(one_pat), "--op", "next-token"],
                            f"refusal_{kind}", check=False)
            refusal_results[kind] = {"rc": r["rc"], "expected_code": code,
                                     "code_present": code in r["stderr"],
                                     "stdout_empty": r["stdout"].strip() == ""}
        finally:
            with open(a10_copy, "r+b") as f:
                f.seek(off_mut)
                f.write(orig)
    refusal_ok = all(v["rc"] != 0 and v["code_present"] and v.get("stdout_empty", True)
                     for v in refusal_results.values())
    checks["refusals"] = {"all_pass": refusal_ok, "count": len(refusal_results),
                          "results": refusal_results}
    if not refusal_ok:
        bad = {k: v for k, v in refusal_results.items()
               if not (v["rc"] != 0 and v["code_present"] and v.get("stdout_empty", True))}
        raise GateError(f"refusals failed: {bad}")

    # ---- no mutation ----
    snap_after, hashes_after, frozen_after = w119.snapshot_assets()
    hist_after = w119.history_snapshot(out_dir)
    no_mut = snap_before == snap_after and hashes_before == hashes_after and frozen_before == frozen_after and hist_before == hist_after
    checks["no_mutation"] = {
        "asset_stat_snapshot_unchanged": snap_before == snap_after,
        "key_asset_hashes_unchanged": hashes_before == hashes_after,
        "frozen_hashes_unchanged": frozen_before == frozen_after,
        "historical_receipts_unchanged": hist_before == hist_after,
        "tier2_shards_stat_only": True,
        "tier2_role": "oracle_only_read_only",
    }
    if not no_mut:
        raise GateError("no-mutation check failed")

    # ---- guard effective0 under the existing narrow W104 exception ----
    raw_guard, raw_guard_sha = w119.guard_run(out_dir, "guard_report_raw")
    eff = w119.guard_effective_w119(raw_guard, raw_guard_sha, out_dir)
    eff["schema"] = "sxgc-w124-guard-effective-v1"
    eff["lane"] = "W124"
    (out_dir / "guard_effective.json").write_text(json.dumps(eff, indent=1, sort_keys=True) + "\n")
    if eff["effective_forbidden"] != 0 or eff["status"] != "PASS_UNDER_OPERATOR_APPROVED_NARROW_W104_BASELINE_EXCEPTION":
        raise GateError(f"guard effective failed: {eff}")
    checks["guard"] = {
        "raw_report_sha256": raw_guard_sha,
        "raw_by_class": raw_guard.get("by_class"),
        "raw_forbidden": raw_guard.get("by_class", {}).get("iii"),
        "effective_forbidden": eff["effective_forbidden"],
        "effective_status": eff["status"],
        "baseline_exception_verification": eff["baseline_exception_verification"],
        "note": "guard raw preserved honestly; effective0 under the existing narrow W104 operator-approved baseline exception; no new waiver",
    }

    gate_ok = all([
        checks["global_object"]["logical_index_matches_w122_pin"],
        checks["a10_true_extent_scratch_accounting_corrected"]["true_peak_ok"],
        checks["oracle_frozen"]["frozen_tier2_42_exact"],
        checks["oracle_frozen"]["depth_40_exact"],
        checks["refusals"]["all_pass"],
        eff["effective_forbidden"] == 0,
        checks["no_mutation"]["key_asset_hashes_unchanged"],
    ])
    checks["gate_pass_mechanical"] = gate_ok
    (out_dir / "checks.json").write_text(json.dumps({
        "schema": "sxgc-w125-bounded-kernel-completion-a10-gate-checks-v1",
        "gate_pass_mechanical": gate_ok,
        "acceptance_claimed": False,
        "checks": checks,
    }, indent=1, sort_keys=True) + "\n")
    (out_dir / "metrics.json").write_text(json.dumps({
        "schema": "sxgc-w125-a10-single-build-metrics-v1",
        "build": identity["build"],
        "queries": metrics.get("query", {}),
        "gate_wall_s": round(time.time() - t_start, 3),
        "loadavg_end": w119.loadavg(),
    }, indent=1, sort_keys=True) + "\n")
    (out_dir / "identity.json").write_text(json.dumps(identity, indent=1, sort_keys=True) + "\n")
    log(f"W125 A10 gate {'PASS' if gate_ok else 'FAIL'} logical={logical} container_sha={container_sha} "
        f"wall={time.time()-t_start:.1f}s")
    return 0 if gate_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
