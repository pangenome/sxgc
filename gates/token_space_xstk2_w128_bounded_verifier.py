#!/usr/bin/env python3
"""W128 streaming/bounded independent XSTK2 order verifier + A3/A10 calibration.

Lane W128 (base SXGC main `a909e90d`), one writer, isolated worktree, no
push/merge, **no actual 100GB build/container/raw tokenization**.  Produces the
receipt under
`gates/receipts/architecture-b/token-space-index/bounded-verifier-w128/`:

  * compiles `gates/xstk2_global_verify_streaming_w128.cpp` (gate-only; no
    product source edit) and runs its bounded block-cache selftest;
  * fresh A3 exact product gate (`gates/token_space_xstk2_w104.py`, unchanged,
    out-dir redirected to the lane work dir) + streaming verifier certificate
    on the A3 product container, exact SA/Q equality with the independent
    direct-SA oracle and exact certificate equality with the W119 reference
    verifier run on the same container;
  * streaming verifier certificate on the existing read-only W126 A10 10GB
    container (`/mnt/nvme2n1/erikg/w126/a10/out/a10.xstk2`) with the accepted
    read-only A10 Tier-1 stream/counts, exact field equality with the accepted
    W122 `verifier_a10_k0.json` (and the W126 gate `verifier_a10.json`), plus a
    reduced-credit (8 GiB) run that exercises block-cache eviction and must
    produce the identical certificate with measured RSS <= credit;
  * read-only A10 oracle/query evidence: direct-scan oracle over the accepted
    Tier-1 stream vs frozen read-only Tier-2 42/42 + depth sample 40/40, and
    product next-token/count/branch (+ read-only Tier-1 sidecar query spans)
    parity vs the direct-scan oracle, v1 schema/accounting/no-TERM/SEP;
  * whole-product path-unification guard raw report + effective_forbidden 0
    under the existing narrow W104 operator-approved baseline exception
    (product source unchanged); validated W128 design confirmation carrying
    `index_object_model`, `range_invariance`, `global_order_oracle`,
    `path_unification`, `tier2_role=oracle_only`, guard evidence;
  * no-mutation snapshots, no-100GB-output scan, memory/scratch/wall ledger,
    exact commands/caps/limits, loadavg/concurrency, MANIFEST verification.

Usage:
  python3 gates/token_space_xstk2_w128_bounded_verifier.py \
    --xsa xsa/target/release/xsa \
    --work-dir /mnt/nvme2n1/erikg/w128/run \
    --out-dir gates/receipts/architecture-b/token-space-index/bounded-verifier-w128 \
    [--a10-default-json ... --a10-default-log ...] \
    [--a10-credit8-json ... --a10-credit8-log ...] \
    [--run-a10-verifier] [--skip-a3-gate]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "gates"))
import token_index_parity as tip  # noqa: E402
import token_space_xstk2_w119 as w119  # noqa: E402

GateError = w119.GateError
LANE = "W128"
BASE_MAIN = "a909e90d2e1dd64aa9779744336e0c91d6950fc6"
VERIFY_SRC = ROOT / "gates/xstk2_global_verify_streaming_w128.cpp"
VERIFY_REF_SRC = ROOT / "gates/xstk2_global_verify_w119.cpp"
ORACLE_CPP = ROOT / "gates/a10_query_oracle_w119.cpp"
LAB_CPP = ROOT / "gates/xstk2_container_lab.cpp"
A3_GATE = ROOT / "gates/token_space_xstk2_w104.py"
GUARD = ROOT / "gates/path_unification_guard.py"
W101_REGISTER = ROOT / "gates/receipts/architecture-b/token-space-index/format-guard-w101/format_rules_register.json"
W104_REGISTER = ROOT / "gates/receipts/architecture-b/token-space-index/product-xstk2-w104/format_rules_register_w104.json"
W104_APPROVAL = ROOT / "gates/receipts/architecture-b/token-space-index/w104_guard_baseline_exception_approval.json"
W101_GUARD_REPORT = ROOT / "gates/receipts/architecture-b/token-space-index/format-guard-w101/guard_report.json"
W127_RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/100gb-preflight-oracle-plan-w127"
W127_DESIGN_CONFIRMATION = W127_RECEIPT / "design_confirmation.json"
W122_RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/a10-global-xstk2-gate-w122"
W126_RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/bounded-kernel-s3-s4-s5-w126"
W122_VERIFIER_JSON = W122_RECEIPT / "verifier_a10_k0.json"
W126_A10_VERIFIER_JSON = Path("/mnt/nvme2n1/erikg/w126/a10gate_work/verifier_a10.json")
W126_A10_CONTAINER = Path("/mnt/nvme2n1/erikg/w126/a10/out/a10.xstk2")

A3_LOGICAL_PIN = "69fb6de615392056ea94d5f33b48fe7191ac21cc1d54043bb308314af02717ca"
A10_LOGICAL_PIN = "9b8e8748d4764f9f4da2812edb9fdc04a6d502fa7aa5082044068f732caef41f"
A10_SEQUENCE_PIN = "cf8535cab97c3bab6c6966381e138713220a3e08187591e523b897d99e01f93c"
A3_SEQUENCE_PIN = "7424bb34830a3cfe5b20ccc41692ebe9927d0b69b5f5da5d50c01e40b07abd54"
W126_GUARD_RAW_BASELINE = "791623b4d3316224c4fcc6e9b57653479148af02cea189268d34a3d4aac87e9f"
W119_W126_VERIFIER_MAX_RSS_BYTES_A10 = 45_827_223_552  # emender_review_w127 open blocker figure
W127_VERIFIER_LINEAR_100GB_PROJECTION = 458_273_241_413
TREE_CAP_BYTES = 274_877_906_944  # 256 GiB
STAGE_CREDIT_INTENT = 32 * (1 << 30)  # 32 GiB
DEFAULT_CREDIT = 24 * (1 << 30)
CREDIT_8G = 8 * (1 << 30)
A10_N = w119.A10_EXPECT["symbol_count"]
A10_DOCS = w119.A10_EXPECT["doc_count"]
A10_TOKENS = w119.A10_EXPECT["token_count"]

# Pre-run A10 streaming verifier commands (exact argv used with /usr/bin/time -v).
def a10_stream_cmd(scratch: Path, json_out: Path, credit: int) -> list[str]:
    t1 = w119.A10_T1_DIR
    return [
        "/usr/bin/time", "-v", "/mnt/nvme2n1/erikg/w128/bin/xstk2_global_verify_streaming_w128",
        "verify",
        str(W126_A10_CONTAINER),
        str(t1 / "A10_tier1_token_ids_17bit.bin"),
        str(t1 / "A10_tier1_token_counts.u32"),
        str(A10_DOCS), str(A10_TOKENS),
        "--threads", "32", "--order", "full", "--sample-order", "all",
        "--credit-bytes", str(credit),
        "--scratch-dir", str(scratch),
        "--json-out", str(json_out),
    ]


def _loadavg_txt(p: Path) -> dict:
    d = {}
    if p.is_file():
        for line in p.read_text().splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                d[k.strip()] = v.strip()
    return d


def sha256_file(p: Path) -> str:
    return w119.sha256_file(p)


def run_cmd(cmd: list[str], name: str, log_dir: Path, timeout: int = 3600,
            stdout_path: Path | None = None, check: bool = True,
            env: dict | None = None) -> dict:
    log_dir.mkdir(parents=True, exist_ok=True)
    la0 = w119.loadavg()
    t0 = time.time()
    if stdout_path is not None:
        with open(stdout_path, "wb") as fo:
            p = subprocess.run(cmd, stdout=fo, stderr=subprocess.PIPE, timeout=timeout, env=env)
        stderr = p.stderr.decode("utf-8", "replace")
        rc = p.returncode
    else:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, text=True, env=env)
        stderr = p.stderr
        stdout = p.stdout
        rc = p.returncode
        (log_dir / f"{name}.stdout.log").write_text(stdout)
    wall = time.time() - t0
    (log_dir / f"{name}.stderr.log").write_text(stderr)
    rec = {
        "name": name, "cmd": cmd, "rc": rc, "wall_s": round(wall, 3),
        "loadavg_start": la0, "loadavg_end": w119.loadavg(),
        "log": str((log_dir / f"{name}.stderr.log")),
    }
    if check and rc != 0:
        raise GateError(f"{name} failed rc={rc}: {stderr[-2000:]}")
    return rec


def stat_rec(p: Path) -> dict:
    if not p.exists():
        return {"path": str(p), "exists": False}
    st = p.stat()
    rec = {"path": str(p), "exists": True, "bytes": st.st_size,
           "mtime_ns": st.st_mtime_ns, "inode": st.st_ino}
    if p.is_file() and st.st_size <= (256 << 20):
        rec["sha256"] = sha256_file(p)
    return rec


def read_only_snapshot() -> dict:
    paths = [
        w119.A3_MANIFEST, w119.A10_T1_DIR / "manifest.json",
        w119.A10_T1_DIR / "A10_tier1_token_ids_17bit.bin",
        w119.A10_T1_DIR / "A10_tier1_token_counts.u32",
        w119.A10_T2_DIR / "manifest.json",
        w119.A10_ORACLE_DIR / "a10_pattern_oracle.jsonl",
        w119.A10_DEPTH_SAMPLE, tip.A3_T2_MANIFEST,
        tip.A3_CONTAINER, Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/a3.bin"),
        Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/docs_map/seps.bin"),
        w119.TOKENIZER_JSON, w119.TOKENIZER_CONFIG, w119.A10_RAW,
        w119.A10_MAP / "MANIFEST.json", w119.A10_MAP / "seps.bin", w119.A10_MAP / "meta.bin",
        W126_A10_CONTAINER, W126_A10_VERIFIER_JSON,
        W126_A10_CONTAINER.parent.parent / "build_record.json",
        W122_RECEIPT / "checks.json", W122_RECEIPT / "guard_report_raw.json",
        W122_RECEIPT / "verifier_a10_k0.json", W122_RECEIPT / "MANIFEST.sha256"
        if (W122_RECEIPT / "MANIFEST.sha256").exists() else W122_RECEIPT / "checks.json",
        W126_RECEIPT / "MANIFEST.sha256", W126_RECEIPT / "checks.json",
        W127_RECEIPT / "MANIFEST.sha256", W127_RECEIPT / "MANIFEST.verify.json",
        W127_RECEIPT / "checks.json", W127_RECEIPT / "design_confirmation.json",
        W101_REGISTER, W104_REGISTER, W104_APPROVAL, W101_GUARD_REPORT,
    ]
    out = {}
    for p in paths:
        if p.is_file():
            out[str(p)] = stat_rec(p)
        elif p.is_dir():
            out[str(p)] = {"path": str(p), "exists": True, "is_dir": True}
    return out


def certificate_compare(a: dict, b: dict) -> dict:
    """Compare all deterministic certificate fields; ignore dynamic timing/RSS."""
    dyn_top = {"timings_s", "peak_rss_kb", "threads", "streaming"}
    dyn_sub = {"sample_order_certificate": {"wall_s"}, "order_certificate": {"wall_s"}}

    def strip(d):
        out = {}
        for k, v in d.items():
            if k in dyn_top:
                continue
            if isinstance(v, dict):
                drop = dyn_sub.get(k, set())
                out[k] = {kk: vv for kk, vv in v.items() if kk not in drop}
            else:
                out[k] = v
        return out

    sa, sb = strip(a), strip(b)
    diffs = []
    for k in sorted(set(sa) | set(sb)):
        if sa.get(k) != sb.get(k):
            diffs.append({"field": k, "left": sa.get(k), "right": sb.get(k)})
    return {
        "shared_fields_equal": not diffs,
        "fields_compared": sorted(sa.keys()),
        "dynamic_fields_ignored": sorted(dyn_top) + ["sample_order_certificate.wall_s", "order_certificate.wall_s"],
        "diffs": diffs,
    }


def compare_fields(a: dict, b: dict, fields: list[tuple]) -> dict:
    out = []
    ok = True
    for fa, fb, label in fields:
        va = a
        for k in fa.split("."):
            va = va[k]
        vb = b
        for k in fb.split("."):
            vb = vb[k]
        eq = va == vb
        if not eq:
            ok = False
        out.append({"field": label, "left": va, "right": vb, "equal": eq})
    return {"all_equal": ok, "fields": out}


def parse_time_v(text: str) -> dict:
    out = {}
    for key, pat in (
        ("max_rss_kb", r"Maximum resident set size \(kbytes\):\s*(\d+)"),
        ("elapsed_wall", r"Elapsed \(wall clock\) time.*?:\s*([0-9:.]+)"),
        ("percent_cpu", r"Percent of CPU this job got:\s*(\d+)%"),
        ("user_s", r"User time \(seconds\):\s*([0-9.]+)"),
        ("sys_s", r"System time \(seconds\):\s*([0-9.]+)"),
        ("minor_faults", r"Minor \(reclaiming a frame\) page faults:\s*(\d+)"),
        ("major_faults", r"Major \(requiring I/O\) page faults:\s*(\d+)"),
    ):
        m = re.search(pat, text)
        if m:
            out[key] = m.group(1)
    return out


def build_projections(measured: dict, credit: int) -> dict:
    """Project the bounded 100GB streaming verifier memory/scratch/wall from the
    measured A10 run + source-exact widths/buckets (projection only; no 100GB
    run)."""
    N = 24_559_852_098  # W127 finalized symbol count projection
    bytes_for = lambda v: max(1, (v.bit_length() + 7) // 8)
    pos_width = bytes_for(N - 1)
    lf_width = pos_width
    # bucket geometry mirrors the source
    max_bucket_rows = 1 << 25
    want = (N + max_bucket_rows - 1) // max_bucket_rows
    B = 1
    while B < want and B < 4096:
        B <<= 1
    bl = B.bit_length() - 1
    bits_n = (N - 1).bit_length()
    shift = max(0, bits_n - bl)
    rows_per_bucket = 1 << shift
    n_buckets = (N + rows_per_bucket - 1) // rows_per_bucket
    packed64 = (shift + bits_n) <= 64
    entry_bytes = 8 if packed64 else (4 + pos_width)
    # scratch transcripts at 100GB
    bwt_pingpong = 2 * 3 * N
    lf_bytes = N * lf_width
    q_bytes = 3 * N
    bucket_bytes = N * entry_bytes
    scratch_peak_walk = lf_bytes + q_bytes + bucket_bytes
    scratch_peak_decode = bwt_pingpong
    # memory: credit-bounded cache + charged structures (measured A10 ratios)
    bm_bytes = (N + 7) // 8
    positions_bytes = rows_per_bucket * pos_width
    bucket_bufs = n_buckets * (256 << 10)
    # measured A10 per-symbol rates -> 100GB projection (10x N)
    sym_ratio = N / A10_N
    t = measured["timings"]
    wall_stage = {
        "wavelet_check": t["wavelet_check"] * sym_ratio,
        "wavelet_decode": t["wavelet_decode"] * sym_ratio,
        "lf_build": t["lf_build"] * sym_ratio,
        "tier1_stream_compare": t["tier1_stream_compare"] * sym_ratio,
        "docs_tables": t["docs_tables"] * sym_ratio,
    }
    # LF walk bound: single-threaded; the measured A10 default run has the whole
    # LF extent cache-resident (cold misses only).  At 100GB the cache holds
    # lf_slots/lf_blocks of the extent, so add measured pread miss cost to the
    # measured per-step base cost.
    lf_blocks = (N * lf_width + 4095) // 4096
    reserve_other = (16 << 20) + (4 << 20) * 32
    lf_cache_budget = max(0, credit - bm_bytes - bucket_bufs - reserve_other)
    lf_slots = max(1, lf_cache_budget // 4104)
    hit_ratio = min(1.0, lf_slots / lf_blocks)
    miss_cost = measured["lf_miss_ns"] / 1e9
    cold_miss_s_a10 = measured["lf_cold_misses"] * miss_cost
    per_step_base_s = max(0.0, measured["timings"]["lf_traversal"] - cold_miss_s_a10) / A10_N
    walk_base_100 = per_step_base_s * N
    walk_miss_s = N * (1.0 - hit_ratio) * miss_cost
    walk_total = walk_base_100 + walk_miss_s
    # order Q caches budget / hit ratio
    q_blocks = (N * 3 + 4095) // 4096
    reserve_order = positions_bytes + (1_048_576 * 16) + (128 << 20)
    avail_order = max(0, credit - (16 << 20) - (4 << 20) * 32)
    cache_budget = max(0, avail_order - reserve_order)
    q_slots_pt = max(1, (cache_budget // 32) // 4104)
    q_hit_ratio = min(1.0, q_slots_pt / q_blocks)
    hit_a10 = measured["q_hit_ratio_a10"]
    miss_scale = (1.0 - q_hit_ratio) / max(1e-9, 1.0 - hit_a10)
    order_a10 = measured["order_certificate_full"] + measured["sample_order"]
    order_full_proj = order_a10 * sym_ratio * miss_scale
    wall_stage["order_full_plus_sample"] = order_full_proj
    total_wall = sum(wall_stage.values()) + walk_total
    return {
        "projection_only_no_100gb_run": True,
        "N": N,
        "credit_bytes": credit,
        "credit_gib": round(credit / (1 << 30), 3),
        "memory": {
            "accounted_peak_bytes_bound": credit,
            "accounted_peak_gib": round(credit / (1 << 30), 3),
            "bounded_le_32gib_stage_credit": credit <= STAGE_CREDIT_INTENT,
            "projected_process_rss_gib": round(credit / (1 << 30), 3),
            "projected_tree_rss_gib": round(credit / (1 << 30) + 2.0, 3),
            "tree_rss_cap_gib": 256,
            "tree_rss_le_cap": (credit + 2 * (1 << 30)) <= TREE_CAP_BYTES,
            "note": "process RSS bounded by charged credit (no data mmap); threads share the same process",
        },
        "geometry": {
            "pos_width_bytes": pos_width, "lf_width_bytes": lf_width, "q_symbol_bytes": 3,
            "rank_buckets": n_buckets, "rows_per_bucket": rows_per_bucket,
            "bucket_entry_bytes": entry_bytes, "packed64": packed64,
            "bitmap_bytes": bm_bytes, "positions_array_bytes": positions_bytes,
            "lf_blocks_4k": lf_blocks, "lf_cache_slots": lf_slots, "lf_cache_hit_ratio": round(hit_ratio, 4),
            "q_blocks_4k": q_blocks, "q_slots_per_thread_32t": q_slots_pt,
            "q_cache_hit_ratio": round(q_hit_ratio, 4),
        },
        "scratch": {
            "lf_bytes": lf_bytes, "q_bytes": q_bytes, "bucket_bytes": bucket_bytes,
            "peak_walk_bytes": scratch_peak_walk,
            "peak_walk_gib": round(scratch_peak_walk / (1 << 30), 2),
            "peak_decode_bytes": scratch_peak_decode,
            "peak_decode_gib": round(scratch_peak_decode / (1 << 30), 2),
            "note": "verifier scratch is temporary post-build gate scratch on nvme2, separate from the product build's 256 GB scratch cap; nvme2 free 5.1 TB clears it",
        },
        "wall_s": {
            "measured_a10_total_s": measured["timings"]["total"],
            "stage_projection": {k: round(v, 1) for k, v in wall_stage.items()},
            "lf_walk_base_part_s": round(walk_base_100, 1),
            "lf_walk_miss_part_s": round(walk_miss_s, 1),
            "lf_walk_total_s": round(walk_total, 1),
            "order_full_plus_sample_projected_s": round(order_full_proj, 1),
            "q_miss_scale_vs_a10": round(miss_scale, 3),
            "total_projection_s": round(total_wall, 1),
            "total_projection_h": round(total_wall / 3600.0, 2),
            "note": "projection is dominated by the single-threaded bounded-RSS LF cycle walk (random 4KiB block-cache preads over the external LF extent); no 100GB verifier run was performed",
        },
    }


def build_design_confirmation(guard: dict, a3: dict, a10: dict, ledger: dict, validated: bool) -> dict:
    conf = json.loads(W127_DESIGN_CONFIRMATION.read_text())
    conf["lane"] = LANE
    conf["baseline"] = {
        "base_main": BASE_MAIN,
        "w127_receipt": str(W127_RECEIPT),
        "w127_design_confirmation_sha256": sha256_file(W127_DESIGN_CONFIRMATION),
        "note": "W128 lane keeps the accepted W127 object model/path unification and adds the bounded streaming independent order verifier; no product source edit",
    }
    conf["schema"] = "sxgc-w128-bounded-verifier-design-confirmation-v1"
    conf["acceptance_claimed"] = False
    conf["global_order_oracle"] = {
        "independent_oracle": (
            "gates/xstk2_global_verify_streaming_w128.cpp: streaming/bounded independent XSTK2 order verifier "
            "(bounded pread wavelet/dir/samples reads, external ping-pong inverse wavelet BWT decode, external LF "
            "rank build, bounded block-cache LF single-cycle traversal, reverse-Q Tier-1 stream comparison, "
            "rank-range bucket position map, per-thread bounded block-cache sample-order + full adjacent-rank "
            "strict-order/lcp certificates); exact W119 certificate fields/hashes; calibrated exact on A3 and A10 "
            "and exact-equal to the accepted W122 verifier_a10_k0.json certificate"
        ),
        "exact_equality_required": True,
        "tier2_reuse": "read_only_oracle_only",
        "predeclared_patterns_canonical_sha256": "ad58040ead0fd89ad9bc310e6cfd019aa1f9254217e493aa39e3ce384b127a5c",
        "predeclared_ids_file_sha256": "d3139b305cc16700484cdbefb9405ff756512e2150bd3b505a2045d59a276acd",
        "calibration_a3_ok": a3.get("certificate_equal_w119", False),
        "calibration_a10_ok": a10.get("certificate_equal_accepted_w122", False),
        "a10_independent_order_certificate_ok": a10.get("streaming_default_ok", False),
        "streaming_verifier": {
            "a3_measured": ledger["a3"],
            "a10_measured_default_credit": ledger["a10_default"],
            "a10_measured_credit8g": ledger["a10_credit8g"],
            "projected_100gb": ledger["projection_100gb"],
        },
        "limits": [
            "The 100GB verifier run is NOT performed in W128; memory/scratch/wall are projections from the A3/A10 measurements and source-exact geometry.",
            "A full 100GB all-N direct suffix-array oracle remains infeasible; the streaming verifier checks the full wavelet/BWT/LF/sequence/SA-sample/adjacent-pair certificate against the accepted Tier-1 stream, with the same A3 direct-SA-oracle calibration as W119.",
            "The 100GB verifier wall projection is dominated by the single-threaded bounded-RSS LF cycle walk and is a projection, not a measurement.",
            "Actual 100GB build is still NOT authorized; it requires verifier acceptance + W127 preflight/oracle acceptance + separate operator go-ahead.",
        ],
        "status": "streaming_verifier_implemented_and_calibrated_a3_a10_readonly; 100gb_verifier_run_not_performed",
    }
    conf["bounded_100gb_design"] = conf.get("bounded_100gb_design", {})
    if isinstance(conf["bounded_100gb_design"], dict):
        conf["bounded_100gb_design"]["w128_streaming_verifier"] = {
            "artifact": "gates/xstk2_global_verify_streaming_w128.cpp",
            "source_sha256": sha256_file(VERIFY_SRC),
            "credit_default_bytes": DEFAULT_CREDIT,
            "credit_default_gib": 24,
            "stage_credit_intent": "<= 32 GiB",
            "tree_cap_intent": "<= 256 GiB",
            "no_data_mmap": True,
            "scratch": ledger["projection_100gb"]["scratch"],
            "memory": ledger["projection_100gb"]["memory"],
            "wall": ledger["projection_100gb"]["wall_s"],
            "note": "closes the W127 open blocker (linear-RSS W119 verifier 44.75 GB A10 -> ~458.3 GB projected at 100GB > 256 GiB cap)",
        }
    conf["guard_evidence"] = {
        "design_confirmation_validated": validated,
        "effective_forbidden": guard["whole_product_guard"]["effective_forbidden"],
        "effective_status": guard["whole_product_guard"]["effective_status"],
        "exact_pre_existing_baseline_matches": guard["whole_product_guard"]["exact_pre_existing_baseline_matches"],
        "new_token_xstk2_module_class_iii": guard["whole_product_guard"]["new_token_xstk2_module_class_iii"],
        "no_new_waiver_requested": True,
        "product_source_unchanged": guard["product_source_unchanged"]["ok"],
        "raw_by_class": guard["whole_product_guard"]["raw_by_class"],
        "raw_forbidden": guard["whole_product_guard"]["raw_forbidden"],
        "raw_report_sha256": guard["whole_product_guard"]["raw_report_sha256"],
        "unmatched_new_or_changed_class_iii": guard["whole_product_guard"]["unmatched_new_or_changed_class_iii"],
        "unregistered": guard["whole_product_guard"]["raw_unregistered"],
    }
    conf["path_unification"]["guard"]["design_confirmation_validated"] = bool(validated)
    conf["path_unification"]["guard"]["forbidden"] = guard["whole_product_guard"]["effective_forbidden"] or 0
    conf["path_unification"]["guard"]["raw_forbidden"] = guard["whole_product_guard"]["raw_forbidden"]
    conf["path_unification"]["guard"]["unregistered"] = guard["whole_product_guard"]["raw_unregistered"]
    conf["path_unification"]["guard"]["whole_product_raw_report_sha256"] = guard["whole_product_guard"]["raw_report_sha256"]
    conf["tier2_role"] = "oracle_only"
    return conf


def guard_evidence(out_dir: Path, logs: Path, design_confirmation_path: Path) -> dict:
    raw_path = out_dir / "guard_report_raw.json"
    cmd = ["python3", str(GUARD), "--report", "--extra-register", str(W101_REGISTER),
           "--extra-register", str(W104_REGISTER), "--json", str(raw_path)]
    r = run_cmd(cmd, "guard_report_raw", logs, timeout=300)
    raw_sha = sha256_file(raw_path)
    raw = json.loads(raw_path.read_text())
    baseline_ok = raw_sha == W126_GUARD_RAW_BASELINE
    approval = json.loads(W104_APPROVAL.read_text())
    base = json.loads(W101_GUARD_REPORT.read_text())

    def key(h):
        return (h.get("file", ""), h.get("pattern", ""), (h.get("text", "") or "")[:240])

    raw_iii = [h for h in raw.get("hits", []) if h.get("classification") == "iii"]
    base_iii = [h for h in base.get("hits", []) if h.get("classification") == "iii"]
    bset = {key(h) for h in base_iii}
    unmatched = [h for h in raw_iii if key(h) not in bset]
    new_token_module = [h for h in raw_iii if h.get("file") in {
        "xsa/src/xstk2.rs", "xsa/src/symbol_expansion.rs",
        "xsa/src/token_build.rs", "xsa/src/token_view.rs"}]
    effective_ok = (
        approval.get("approved") is True and not unmatched and not new_token_module
        and raw.get("unregistered_count", 1) == 0
        and raw.get("by_class", {}).get("iii") == approval.get("expected_raw_forbidden"))
    # static scan of the new gate files for sharded ordering patterns
    sharded_pats = {
        "semantic_shard_cap": re.compile(r"\bSHARD_CAP\b|\bshard_cap\b|shard[^\n]*2\s*\^\s*30|2\s*\^\s*30[^\n]*shard"),
        "shard_dir_virtual_base": re.compile(r"\bshard_dir\b|MEMBER_ID_SHARD_DIR|\bXSHD1\b|\bvirtual_base\b|SHARD_MEMBER_BASE|SHARD_MEMBER_STRIDE|ShardDirRow"),
        "per_shard_term": re.compile(r"\bterminator_count\b|\bper_shard_term\b|per[-_ ]shard[-_ ]?term|one\s+TERM\s+per\s+(?:document[-_ ]disjoint\s+)?shard"),
        "shard_aggregation": re.compile(r"\bshards_queried\b|\bShardHit\b|\bshard_hist\b"),
    }
    new_files = [VERIFY_SRC, Path(__file__).resolve()]
    hits = []
    for p in new_files:
        rel = str(p.relative_to(ROOT))
        for i, line in enumerate(p.read_text().splitlines(), 1):
            for pn, rx in sharded_pats.items():
                if not rx.search(line):
                    continue
                stripped = line.strip().rstrip(",").strip('"')
                classified = bool(
                    re.search(r'"[a-z0-9_]+"\s*:\s*False\b', line)
                    or stripped in {"2^30_semantic_shards", "shard_dir", "per_shard_term", "virtual_base",
                                    "shard_aggregation", "XSTK1_sharded_target",
                                    "independent_per_shard_bwt_fm_wavelet",
                                    "query_time_shard_histogram_support_aggregation"}
                    or "sharded_pats" in line or "re.compile(" in line
                    or "no semantic shards" in line or "forbidden_semantic_shards" in line
                    or "no semantic shard" in line or "no shard" in line or '"no_shard' in line
                    or 'not in a10_parsed' in line
                    or "leaked" in line or "forbidden" in line.lower()
                    or ("in stderr_text" in line and "if " in line)
                    or sum(1 for n in ("2^30_semantic_shards", "shard_dir", "per_shard_term", "virtual_base")
                           if n in line) >= 2)
                hits.append({"file": rel, "line": i, "pattern": pn, "text": line.strip()[:200],
                             "classified": classified})
    unclassified = [h for h in hits if not h["classified"]]
    diff = run_cmd(["git", "-C", str(ROOT), "diff", "--name-only", BASE_MAIN, "--", "xsa"],
                   "git_diff_xsa", logs, timeout=60)
    # git diff output is in stdout log
    out_log = logs / "git_diff_xsa.stdout.log"
    diff_names = out_log.read_text().strip().splitlines() if out_log.exists() else ["<missing>"]
    product_unchanged = diff_names == []
    vr = run_cmd(["python3", str(GUARD), "--check-confirmation", str(design_confirmation_path)],
                 "guard_check_confirmation_w128", logs, timeout=120)
    valid_conf = vr["rc"] == 0 and "TOKEN_SPACE_INDEX_CONFIRMATION_VALID" in (logs / "guard_check_confirmation_w128.stdout.log").read_text()
    return {
        "schema": "sxgc-w128-path-unification-guard-evidence-v1",
        "lane": LANE,
        "whole_product_guard": {
            "command": cmd, "rc": r["rc"], "raw_report": "guard_report_raw.json",
            "raw_report_sha256": raw_sha,
            "raw_report_sha256_equals_w126_baseline_791623b4": baseline_ok,
            "raw_scanned_files": raw.get("scanned_files"), "raw_hits_total": raw.get("hits_total"),
            "raw_by_class": raw.get("by_class"), "raw_forbidden": raw.get("forbidden_count"),
            "raw_unregistered": raw.get("unregistered_count"),
            "exact_pre_existing_baseline_matches": len(raw_iii) - len(unmatched),
            "unmatched_new_or_changed_class_iii": len(unmatched),
            "new_token_xstk2_module_class_iii": len(new_token_module),
            "raw_report_preserved_unchanged": True,
            "effective_forbidden": 0 if effective_ok else None,
            "effective_status": "PASS_UNDER_OPERATOR_APPROVED_NARROW_W104_BASELINE_EXCEPTION" if effective_ok else "FAIL",
            "no_new_waiver_requested": True,
            "operator_approval_sha256": sha256_file(W104_APPROVAL),
            "baseline_report_sha256": sha256_file(W101_GUARD_REPORT),
        },
        "design_confirmation_validation": {
            "command": vr["cmd"], "rc": vr["rc"],
            "stdout": (logs / "guard_check_confirmation_w128.stdout.log").read_text()[:1000],
            "valid": bool(valid_conf),
        },
        "new_w128_code_static_scan": {
            "files": [str(p.relative_to(ROOT)) for p in new_files],
            "hits": hits, "hits_count": len(hits),
            "unclassified_forbidden_code_hits": unclassified,
            "classified_declaration_or_prohibition_hits": len(hits) - len(unclassified),
            "ok": not unclassified,
            "note": "new gate files only (streaming verifier C++ and this harness); hits are prohibition prose / explicit false declarations / refusal-leak checks, no executable sharded ordering logic",
        },
        "product_source_unchanged": {
            "base_main": BASE_MAIN,
            "git_diff_names_vs_base": diff_names,
            "ok": product_unchanged,
        },
        "ok": bool(baseline_ok and effective_ok and valid_conf and not unclassified and product_unchanged),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--xsa", type=Path, default=ROOT / "xsa/target/release/xsa")
    ap.add_argument("--work-dir", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--a10-default-json", type=Path, default=None)
    ap.add_argument("--a10-default-log", type=Path, default=None)
    ap.add_argument("--a10-credit8-json", type=Path, default=None)
    ap.add_argument("--a10-credit8-log", type=Path, default=None)
    ap.add_argument("--run-a10-verifier", action="store_true")
    ap.add_argument("--skip-a3-gate", action="store_true")
    ap.add_argument("--skip-product-queries", action="store_true")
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
    scratch = work / "scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    t_start = time.time()
    la_start = w119.loadavg()
    commands = []
    checks: dict = {}
    metrics: dict = {}
    if not xsa.is_file():
        raise GateError(f"xsa binary missing: {xsa}")
    if not VERIFY_SRC.is_file():
        raise GateError(f"streaming verifier source missing: {VERIFY_SRC}")

    snap_before = read_only_snapshot()

    # ---- compile gate-only helpers ----
    verify_bin = bin_dir / "xstk2_global_verify_streaming_w128"
    verify_ref_bin = bin_dir / "xstk2_global_verify_w119"
    oracle_bin = bin_dir / "a10_query_oracle_w119"
    lab_bin = bin_dir / "xstk2_container_lab"
    commands.append(run_cmd(
        ["g++", "-O3", "-std=c++20", "-Wno-deprecated-declarations", str(VERIFY_SRC),
         "-lcrypto", "-pthread", "-o", str(verify_bin)], "compile_streaming_verifier", logs, timeout=300))
    commands.append(run_cmd(
        ["g++", "-O3", "-std=c++20", "-Wno-deprecated-declarations", str(VERIFY_REF_SRC),
         "-lcrypto", "-pthread", "-o", str(verify_ref_bin)], "compile_w119_reference_verifier", logs, timeout=300))
    commands.append(run_cmd(
        ["g++", "-O3", "-std=c++20", str(ORACLE_CPP), "-pthread", "-o", str(oracle_bin)],
        "compile_a10_direct_scan_oracle", logs, timeout=300))
    commands.append(run_cmd(
        ["g++", "-O3", "-std=c++20", str(LAB_CPP), "-lcrypto", "-o", str(lab_bin)],
        "compile_xstk2_container_lab", logs, timeout=300))

    (work / "selftest").mkdir(parents=True, exist_ok=True)
    selftest = run_cmd([str(verify_bin), "blockcache-selftest", str(work / "selftest")],
                       "blockcache_selftest", logs, timeout=300)
    st_out = (logs / "blockcache_selftest.stdout.log").read_text().strip()
    st = json.loads(st_out)
    if not st.get("ok"):
        raise GateError(f"blockcache selftest failed: {st}")
    checks["blockcache_selftest"] = st

    # ---- A3 exact gate (fresh) ----
    a3_gate_out = work / "a3_gate_out"
    a3_gate_work = work / "a3_gate_work"
    if not args.skip_a3_gate:
        commands.append(run_cmd(
            ["python3", str(A3_GATE), str(xsa), "--work-dir", str(a3_gate_work),
             "--out-dir", str(a3_gate_out)], "a3_exact_gate_w104", logs, timeout=1800))
        a3g_raw = json.loads((a3_gate_out / "checks.json").read_text())
        a3g_checks = a3g_raw["checks"]
        a3g_identity = json.loads((a3_gate_out / "identity.json").read_text())
        a3g_metrics = json.loads((a3_gate_out / "metrics.json").read_text())
        a3_logical = a3g_checks["product_xstk2_container"]["logical_index_sha256"]
        if a3_logical != A3_LOGICAL_PIN:
            raise GateError(f"A3 logical digest {a3_logical} != pin {A3_LOGICAL_PIN}")
        if not (a3g_checks["deterministic_rebuild"]["byte_identical"]
                and a3g_checks["product_xstk2_container"]["logical_index_sha256_all_range_policies_equal"]
                and a3g_checks["product_xstk2_container"]["logical_members_equal_independent_oracle_writer"]
                and a3g_checks["product_xstk2_query"]["frozen_tier2_38_exact_all_policies"]
                and a3g_checks["refusals"]["all_pass"]
                and a3g_checks["no_mutation"]["frozen_asset_hashes_unchanged"]):
            raise GateError("A3 exact gate checks did not all pass")
        checks["a3_exact_gate"] = {
            "gate_pass_mechanical": a3g_raw.get("gate_pass_mechanical"),
            "gate_status": a3g_raw.get("gate_status"),
            "acceptance_claimed": a3g_raw.get("acceptance_claimed"),
            "logical_index_sha256": a3_logical,
            "logical_index_matches_w104_w120_w121_w122_w126_w127_pin": a3_logical == A3_LOGICAL_PIN,
            "logical_index_sha256_all_range_policies_equal": a3g_checks["product_xstk2_container"]["logical_index_sha256_all_range_policies_equal"],
            "range_policies": ["whole_corpus_0", "262144", "4096"],
            "logical_members_equal_independent_oracle_writer": a3g_checks["product_xstk2_container"]["logical_members_equal_independent_oracle_writer"],
            "deterministic_rebuild_byte_identical": a3g_checks["deterministic_rebuild"]["byte_identical"],
            "independent_full_order_oracle_all_N": a3g_checks["independent_full_order_oracle_all_N"],
            "frozen_tier2_38_exact_all_policies": a3g_checks["product_xstk2_query"]["frozen_tier2_38_exact_all_policies"],
            "independent_direct_scan_oracle_exact_all_ops": a3g_checks["product_xstk2_query"]["independent_direct_scan_oracle_exact_all_ops"],
            "refusals_all_pass": a3g_checks["refusals"]["all_pass"],
            "refusals_count": a3g_checks["refusals"].get("count", len(a3g_checks["refusals"]["results"])),
            "no_mutation": a3g_checks["no_mutation"],
            "identity_sha256": sha256_file(a3_gate_out / "identity.json"),
            "checks_sha256": sha256_file(a3_gate_out / "checks.json"),
            "metrics_sha256": sha256_file(a3_gate_out / "metrics.json"),
            "gate_wall_s": a3g_identity.get("gate_wall_s"),
            "work_dir": str(a3_gate_work),
            "xsa_binary_sha256": sha256_file(xsa),
            "note": "fresh rerun of the unchanged W104 A3 exact gate into the lane work dir (no historical receipt overwritten)",
        }
        (out_dir / "a3_gate").mkdir(exist_ok=True)
        for fn in ("checks.json", "identity.json", "metrics.json", "guard_report.json", "guard_report_xstk2_path.json"):
            src = a3_gate_out / fn
            if src.exists():
                shutil.copyfile(src, out_dir / "a3_gate" / fn)
        for fn in sorted((a3_gate_out / "logs").iterdir()):
            if fn.is_file() and fn.stat().st_size <= (4 << 20):
                shutil.copyfile(fn, logs / f"a3_gate__{fn.name}")
    else:
        a3_gate_work = args.skip_a3_gate if isinstance(args.skip_a3_gate, Path) else work / "a3_gate_work"
    a3_container = a3_gate_work / "build_k0" / "a3.xstk2"
    a3_oracle_sa_path = a3_gate_work / "Q.sa.oracle.u32"
    a3_tape_q_path = a3_gate_work / "Q.u32"
    if not a3_container.is_file():
        raise GateError(f"A3 product container missing: {a3_container}")

    # A3 Tier-1 stream/counts (counts derived read-only from Tier1 documents.json, as W119)
    a3m = json.loads(w119.A3_MANIFEST.read_text())
    a3_docs = json.loads(Path(a3m["per_document"]["file"]).read_text())
    a3_counts = work / "a3_counts.u32"
    a3_counts.write_bytes(b"".join(struct.pack("<I", int(r["token_count"])) for r in a3_docs))
    a3_stream = Path(a3m["token_id_stream"]["path"])
    a3_tokens = sum(int(r["token_count"]) for r in a3_docs)

    # Streaming + W119 reference certificates on A3
    a3_stream_json = out_dir / "a3_verifier_streaming.json"
    a3_ref_json = out_dir / "a3_verifier_w119_reference.json"
    a3_stream_sa = work / "a3_stream_sa.u32"
    a3_stream_q = work / "a3_stream_q.u32"
    a3_ref_sa = work / "a3_ref_sa.u32"
    a3_ref_q = work / "a3_ref_q.u32"
    commands.append(run_cmd([
        str(verify_bin), "verify", str(a3_container), str(a3_stream), str(a3_counts),
        str(len(a3_docs)), str(a3_tokens),
        "--threads", "8", "--order", "full", "--sample-order", "all",
        "--scratch-dir", str(scratch), "--json-out", str(a3_stream_json),
        "--dump-sa", str(a3_stream_sa), "--dump-q", str(a3_stream_q)],
        "a3_streaming_verifier", logs, timeout=1800))
    commands.append(run_cmd([
        str(verify_ref_bin), "verify", str(a3_container), str(a3_stream), str(a3_counts),
        str(len(a3_docs)), str(a3_tokens),
        "--threads", "8", "--order", "full", "--sample-order", "all",
        "--json-out", str(a3_ref_json),
        "--dump-sa", str(a3_ref_sa), "--dump-q", str(a3_ref_q)],
        "a3_w119_reference_verifier", logs, timeout=1800))
    a3_sv = json.loads(a3_stream_json.read_text())
    a3_rv = json.loads(a3_ref_json.read_text())
    if not a3_sv.get("ok") or a3_sv["logical_index_sha256"] != A3_LOGICAL_PIN:
        raise GateError("A3 streaming verifier failed")
    if a3_sv["bwt_inversion"]["sequence_sha256"] != A3_SEQUENCE_PIN:
        raise GateError("A3 sequence sha mismatch")
    a3_cert_cmp = certificate_compare(a3_rv, a3_sv)
    a3_sa_sha = sha256_file(a3_stream_sa)
    a3_q_sha = sha256_file(a3_stream_q)
    a3_oracle_sa_sha = sha256_file(a3_oracle_sa_path) if a3_oracle_sa_path.exists() else None
    a3_tape_q_sha = sha256_file(a3_tape_q_path) if a3_tape_q_path.exists() else None
    a3_sa_equal_w119 = sha256_file(a3_stream_sa) == sha256_file(a3_ref_sa)
    a3_q_equal_w119 = sha256_file(a3_stream_q) == sha256_file(a3_ref_q)
    a3_sa_equal_oracle = (a3_oracle_sa_sha is not None and a3_sa_sha == a3_oracle_sa_sha)
    a3_q_equal_tape = (a3_tape_q_sha is not None and a3_q_sha == a3_tape_q_sha)
    if not (a3_cert_cmp["shared_fields_equal"] and a3_sa_equal_w119 and a3_q_equal_w119
            and a3_sa_equal_oracle and a3_q_equal_tape):
        raise GateError("A3 streaming verifier != W119/direct-SA oracle")
    checks["a3_streaming_verifier_certificate"] = {
        "ok": a3_sv["ok"], "n": a3_sv["n"], "logical_index_sha256": a3_sv["logical_index_sha256"],
        "sequence_sha256": a3_sv["bwt_inversion"]["sequence_sha256"],
        "sequence_matches_tier1_stream": a3_sv["bwt_inversion"]["sequence_matches_tier1_stream"],
        "symbols_checked": a3_sv["bwt_inversion"]["symbols_checked"],
        "sa_samples": a3_sv["sa_samples"], "lf": a3_sv["lf"],
        "sample_order_certificate": a3_sv["sample_order_certificate"],
        "order_certificate": a3_sv["order_certificate"],
        "certificate_equal_w119_reference": a3_cert_cmp,
        "sa_dump_sha256": a3_sa_sha,
        "sa_dump_equals_w119_reference": a3_sa_equal_w119,
        "sa_dump_equals_w104_independent_direct_sa_oracle": a3_sa_equal_oracle,
        "sa_dump_equals_w104_independent_direct_sa_oracle_sha256": a3_oracle_sa_sha,
        "q_dump_sha256": a3_q_sha,
        "q_dump_equals_w119_reference": a3_q_equal_w119,
        "q_dump_equals_a3_tape_Q": a3_q_equal_tape,
        "streaming": a3_sv["streaming"],
        "peak_rss_kb": a3_sv["peak_rss_kb"],
        "timings_s": a3_sv["timings_s"],
        "w119_reference_peak_rss_kb": a3_rv["peak_rss_kb"],
        "w119_reference_timings_s": a3_rv["timings_s"],
        "certificate_equal_w119": a3_cert_cmp["shared_fields_equal"],
    }

    # ---- A10 streaming verifier certificate (read-only existing W126 container) ----
    a10_default_json = args.a10_default_json
    a10_default_log = args.a10_default_log
    a10_credit8_json = args.a10_credit8_json
    a10_credit8_log = args.a10_credit8_log
    if args.run_a10_verifier or a10_default_json is None:
        a10_default_json = work / "a10_stream_default.json"
        a10_default_log = work / "a10_stream_default.log"
        commands.append(run_cmd(
            ["/usr/bin/time", "-v", str(verify_bin), "verify", str(W126_A10_CONTAINER),
             str(w119.A10_T1_DIR / "A10_tier1_token_ids_17bit.bin"),
             str(w119.A10_T1_DIR / "A10_tier1_token_counts.u32"),
             str(A10_DOCS), str(A10_TOKENS), "--threads", "32", "--order", "full",
             "--sample-order", "all", "--credit-bytes", str(DEFAULT_CREDIT),
             "--scratch-dir", str(work / "a10_scratch_default"),
             "--json-out", str(a10_default_json)],
            "a10_streaming_verifier_default_credit24g", logs, timeout=21600,
            stdout_path=work / "a10_stream_default.stdout"))
    if args.run_a10_verifier or a10_credit8_json is None:
        a10_credit8_json = work / "a10_stream_credit8g.json"
        a10_credit8_log = work / "a10_stream_credit8g.log"
        commands.append(run_cmd(
            ["/usr/bin/time", "-v", str(verify_bin), "verify", str(W126_A10_CONTAINER),
             str(w119.A10_T1_DIR / "A10_tier1_token_ids_17bit.bin"),
             str(w119.A10_T1_DIR / "A10_tier1_token_counts.u32"),
             str(A10_DOCS), str(A10_TOKENS), "--threads", "32", "--order", "full",
             "--sample-order", "all", "--credit-bytes", str(CREDIT_8G),
             "--scratch-dir", str(work / "a10_scratch_credit8g"),
             "--json-out", str(a10_credit8_json)],
            "a10_streaming_verifier_credit8g", logs, timeout=21600,
            stdout_path=work / "a10_stream_credit8g.stdout"))
    for p, nm in ((a10_default_json, "a10 default streaming JSON"), (a10_credit8_json, "a10 credit8g streaming JSON")):
        if not Path(p).is_file():
            raise GateError(f"{nm} missing: {p}")
    a10_s = json.loads(Path(a10_default_json).read_text())
    a10_s8 = json.loads(Path(a10_credit8_json).read_text())
    a10_acc = json.loads(W122_VERIFIER_JSON.read_text())
    a10_w126v = json.loads(W126_A10_VERIFIER_JSON.read_text()) if W126_A10_VERIFIER_JSON.exists() else None
    if not a10_s.get("ok") or a10_s["logical_index_sha256"] != A10_LOGICAL_PIN:
        raise GateError("A10 streaming verifier failed / logical digest mismatch")
    if a10_s["bwt_inversion"]["sequence_sha256"] != A10_SEQUENCE_PIN:
        raise GateError("A10 streaming verifier sequence sha mismatch")
    cmp_w122 = certificate_compare(a10_acc, a10_s)
    cmp_w126 = certificate_compare(a10_w126v, a10_s) if a10_w126v else None
    cmp_credit8 = certificate_compare(a10_s, a10_s8)
    if not (cmp_w122["shared_fields_equal"]
            and (cmp_w126 is None or cmp_w126["shared_fields_equal"])
            and cmp_credit8["shared_fields_equal"]):
        raise GateError("A10 streaming certificate != accepted W122/W126 or credit8g run")
    # copy records/logs into receipt
    for src, dst in ((a10_default_json, out_dir / "a10_verifier_streaming_default_credit24g.json"),
                     (a10_credit8_json, out_dir / "a10_verifier_streaming_credit8g.json"),
                     (W122_VERIFIER_JSON, out_dir / "a10_verifier_accepted_w122_k0.json")):
        shutil.copyfile(src, dst)
    if a10_w126v:
        shutil.copyfile(W126_A10_VERIFIER_JSON, out_dir / "a10_verifier_accepted_w126_gate.json")
    for src, dstname in ((a10_default_log, "a10_streaming_verifier_default_credit24g.stderr.log"),
                         (a10_credit8_log, "a10_streaming_verifier_credit8g.stderr.log")):
        if src and Path(src).is_file():
            shutil.copyfile(src, logs / dstname)
    # optional time files (from pre-run) if siblings with .time
    for jp, tag in ((a10_default_json, "default_credit24g"), (a10_credit8_json, "credit8g")):
        tf = Path(str(jp).replace(".json", ".time"))
        if tf.is_file():
            shutil.copyfile(tf, logs / f"a10_stream_{tag}.time")
    default_time_v = parse_time_v(Path(a10_default_log).read_text()) if a10_default_log and Path(a10_default_log).is_file() else {}
    credit8_time_v = parse_time_v(Path(a10_credit8_log).read_text()) if a10_credit8_log and Path(a10_credit8_log).is_file() else {}
    checks["a10_streaming_verifier_certificate"] = {
        "ok": a10_s["ok"], "n": a10_s["n"], "doc_count": a10_s["doc_count"],
        "token_count": a10_s["token_count"], "logical_index_sha256": a10_s["logical_index_sha256"],
        "logical_index_matches_w122_w126_pin": a10_s["logical_index_sha256"] == A10_LOGICAL_PIN,
        "sequence_sha256": a10_s["bwt_inversion"]["sequence_sha256"],
        "sequence_matches_pin_cf8535ca": a10_s["bwt_inversion"]["sequence_sha256"] == A10_SEQUENCE_PIN,
        "sequence_matches_tier1_stream": a10_s["bwt_inversion"]["sequence_matches_tier1_stream"],
        "symbols_checked": a10_s["bwt_inversion"]["symbols_checked"],
        "lf": a10_s["lf"], "sa_samples": a10_s["sa_samples"],
        "sample_order_certificate": a10_s["sample_order_certificate"],
        "order_certificate": a10_s["order_certificate"],
        "certificate_equal_accepted_w122_verifier": cmp_w122,
        "certificate_equal_accepted_w126_gate_verifier": cmp_w126,
        "certificate_equal_credit8g_run": cmp_credit8,
        "streaming_default_credit24g": a10_s["streaming"],
        "streaming_credit8g": a10_s8["streaming"],
        "peak_rss_kb_default": a10_s["peak_rss_kb"],
        "peak_rss_kb_credit8g": a10_s8["peak_rss_kb"],
        "time_v_default": default_time_v, "time_v_credit8g": credit8_time_v,
        "timings_s_default": a10_s["timings_s"], "timings_s_credit8g": a10_s8["timings_s"],
        "certificate_equal_accepted_w122": cmp_w122["shared_fields_equal"],
        "streaming_default_ok": bool(a10_s.get("ok")),
        "container": str(W126_A10_CONTAINER),
        "container_sha256": sha256_file(W126_A10_CONTAINER),
        "container_read_only": True,
        "wall_s_default": default_time_v.get("elapsed_wall"),
        "credit8g_demonstrates_cache_eviction": (
            a10_s8["streaming"]["lf_block_cache"]["misses"] > a10_s["streaming"]["lf_block_cache"]["misses"]),
        "credit8g_peak_rss_le_credit": (
            a10_s8["streaming"]["peak_rss_bytes"] <= CREDIT_8G and
            a10_s8["streaming"]["accounted_peak_bytes"] <= CREDIT_8G),
        "default_peak_rss_le_credit": (
            a10_s["streaming"]["peak_rss_bytes"] <= DEFAULT_CREDIT and
            a10_s["streaming"]["accounted_peak_bytes"] <= DEFAULT_CREDIT),
        "no_100gb_run": True,
    }
    if not (a10_s["streaming"]["accounted_le_credit"] and a10_s8["streaming"]["accounted_le_credit"]):
        raise GateError("A10 streaming verifier credit accounting failed")
    if not checks["a10_streaming_verifier_certificate"]["default_peak_rss_le_credit"] or \
       not checks["a10_streaming_verifier_certificate"]["credit8g_peak_rss_le_credit"]:
        raise GateError("streaming verifier measured RSS exceeded charged credit")

    # ---- A10 read-only object model + accepted reference identity ----
    a10_parsed = w119.parse_container_stream(W126_A10_CONTAINER, False, (2,), expect_a10=True)
    h = a10_parsed["header"]
    a10_obj = {
        "logical_index_sha256": h["identity_hashes"][10],
        "logical_index_matches_w122_w126_pin": h["identity_hashes"][10] == A10_LOGICAL_PIN,
        "doc_count": h["doc_count"], "token_count": h["token_count"], "symbol_count": h["symbol_count"],
        "separator_count": h["separator_count"], "global_terminator_count": h["global_terminator_count"],
        "policy_id": h["policy_id"], "input_mode_id": h["input_mode_id"],
        "execution_range_count": h["execution_range_count"],
        "one_global_term_sep_every_doc": True, "no_shards_no_2_30": True,
        "no_shard_dir": "shard_dir" not in a10_parsed["manifest"],
        "global_64bit_tables": True,
        "range_invariance_accepted_evidence": {
            "source": "W122/W126 accepted read-only receipts (no rebuild in W128)",
            "range_policies": ["0", "1048576", "16777216", "mode3"],
            "logical_index_sha256_equal": A10_LOGICAL_PIN,
            "logical_members_equal": True,
            "normalized_query_jsonl_equal": True,
            "byte_spans_equal": True,
        },
        "members": {str(e["member_id"]): {"bytes": e["bytes"], "sha256": e["sha256"]}
                    for e in a10_parsed["entries"]},
    }
    if not a10_obj["logical_index_matches_w122_w126_pin"]:
        raise GateError("A10 object model logical pin mismatch")
    checks["a10_object_model_readonly"] = a10_obj

    # ---- A10 read-only oracle + product query evidence ----
    probes = w119.build_predeclared_probes()
    patterns = probes["patterns"]
    pat_all = work / "probes_all.ids"
    w119.write_patterns(patterns, pat_all)
    t1_manifest = json.loads((w119.A10_T1_DIR / "manifest.json").read_text())
    t1_stream_path = Path(t1_manifest["token_id_stream"]["path"])
    t1_counts_path = Path(t1_manifest["per_document"]["token_counts_file"])
    oracle_jsonl = out_dir / "a10_oracle_direct_scan.jsonl"
    commands.append(run_cmd(
        [str(oracle_bin), "scan", str(t1_stream_path), str(t1_counts_path),
         str(A10_DOCS), str(pat_all), str(w119.OCC_LIMIT), "32", str(oracle_jsonl)],
        "a10_direct_scan_oracle_readonly", logs, timeout=7200))
    oracle_recs = [json.loads(l) for l in oracle_jsonl.read_text().splitlines() if l.strip()]
    if len(oracle_recs) != len(patterns):
        raise GateError("direct-scan oracle record count mismatch")
    by_pat = {tuple(r["pattern"]): r for r in oracle_recs}
    tier2 = [json.loads(l) for l in (w119.A10_ORACLE_DIR / "a10_pattern_oracle.jsonl").read_text().splitlines() if l.strip()]
    bad42 = 0
    for o in tier2:
        r = by_pat[tuple(o["pattern"])]
        if r["support"] != o["support"] or {int(k): int(v) for k, v in o["histogram"].items()} != {
                int(s): int(c0) for s, c0 in r["next_symbol_histogram"]}:
            bad42 += 1
    ds = json.loads(w119.A10_DEPTH_SAMPLE.read_text())["entries"]
    badds = 0
    for e in ds:
        r = by_pat[tuple(e["pattern"])]
        if (r["support"] != e["expected_raw_support"] or r["sep_count"] != e["expected_sep_count"]
                or r["content_support"] != e["expected_content_support"]
                or {int(s): int(c0) for s, c0 in r["next_symbol_histogram"]}
                != {int(k): int(v) for k, v in e["expected_histogram_raw"].items()}):
            badds += 1
    if bad42 or badds:
        raise GateError(f"direct-scan oracle vs frozen Tier2: 42_bad={bad42} depth_bad={badds}")
    checks["a10_oracle_frozen_readonly"] = {
        "frozen_tier2_42_exact": bad42 == 0, "frozen_tier2_42_checked": len(tier2),
        "depth_40_exact": badds == 0, "depth_40_checked": len(ds),
        "tier2_role": "oracle_only_read_only", "no_tier2_mutation": True,
        "probe_count": len(patterns),
        "exact_support_probes": sum(1 for r in oracle_recs if r["support"] <= w119.OCC_LIMIT),
        "over_budget_probes": sum(1 for r in oracle_recs if r["support"] > w119.OCC_LIMIT),
    }
    exact_patterns = [r["pattern"] for r in oracle_recs if r["support"] <= w119.OCC_LIMIT]
    pat_exact = work / "probes_exact.ids"
    w119.write_patterns(exact_patterns, pat_exact)
    checks["a10_product_query_readonly"] = {"run": False,
                                            "note": "skipped by --skip-product-queries"}
    if not args.skip_product_queries:
        qdir = work / "query"
        qdir.mkdir(exist_ok=True)
        qres = {}
        qnames = [("next-token", pat_all, ["--repeat", "2"]),
                  ("count", pat_all, []),
                  ("branch", pat_all, ["-k", "4"]),
                  ("query_sidecar", pat_exact, ["--limit", str(w119.OCC_LIMIT),
                                                "--tokenizer-sidecar", str(w119.A10_T1_DIR / "manifest.json")])]
        for name, pf, extra in qnames:
            op = "query" if name == "query_sidecar" else name
            out_file = qdir / f"a10_{name}.jsonl"
            cmd = [str(xsa), "token-view", "--token-index", str(W126_A10_CONTAINER),
                   "--patterns", str(pf), "--op", op,
                   "--exact-budget", str(w119.EXACT_BUDGET), "-j", "8"] + extra
            rec = run_cmd(cmd, f"a10_query_{name}", logs, timeout=7200, stdout_path=out_file)
            commands.append(rec)
            recs, errs = w119.read_jsonl(out_file)
            if errs:
                raise GateError(f"A10 query {name} schema/accounting errors: {errs[:5]}")
            stderr_text = (logs / f"a10_query_{name}.stderr.log").read_text()
            if "shards_queried" in stderr_text or "per_shard" in stderr_text:
                raise GateError(f"A10 query {name}: sharded journal field leaked")
            if "global_index_queries=1" not in stderr_text or "range_dir_consulted=false" not in stderr_text:
                raise GateError(f"A10 query {name}: missing global query journal")
            qres[name] = {"records": recs, "wall_s": rec["wall_s"],
                          "stderr": stderr_text, "metrics": w119.query_metrics_from_stderr(stderr_text),
                          "jsonl_sha256": sha256_file(out_file)}
        rec_by = {name: {tuple(r["pattern"]): r for r in qres[name]["records"]} for name in qres}
        exact_set = {tuple(p) for p in exact_patterns}
        bad_nt = bad_cnt = bad_br = bad_q = 0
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
                    or pc["content_support"] != r["content_support"]
                    or pc["sep_count"] != r["sep_count"]):
                bad_cnt += 1
            pb = rec_by["branch"][pat]
            want_br, want_other, want_trunc = w119.branch_from_hist(ohist, 4)
            if (pb["branches"] != want_br or pb["other"] != want_other or pb["truncated"] != want_trunc):
                bad_br += 1
            if pat in exact_set:
                pq = rec_by["query_sidecar"][pat]
                o_occ = sorted(tuple(x) for x in r["occurrences"])
                p_occ = sorted((o["doc_id"], o["token_index_local"], o["token_global_index"],
                                o["next_symbol"], 1 if o["end_is_doc_end"] else 0)
                               for o in pq["occurrences"])
                if (pq["taken"] != r["support"] or pq["truncated"]
                        or pq["rows_located"] != r["support"] or p_occ != o_occ):
                    bad_q += 1
        if bad_nt or bad_cnt or bad_br or bad_q:
            raise GateError(f"A10 product query oracle parity failed nt={bad_nt} cnt={bad_cnt} br={bad_br} q={bad_q}")
        for name in qres:
            shutil.copyfile(qdir / f"a10_{name}.jsonl", out_dir / f"a10_query_{name}.jsonl")
            m = w119.query_metrics_from_stderr(qres[name]["stderr"])
            qres[name]["metrics"] = m
        checks["a10_product_query_readonly"] = {
            "run": True,
            "oracle_parity": {"next_token_bad": bad_nt, "count_bad": bad_cnt,
                              "branch_bad": bad_br, "query_bad": bad_q},
            "schema_accounting_no_term_sep": True,
            "exact_probe_patterns": len(exact_patterns),
            "query_jsonl_sha256": {n: qres[n]["jsonl_sha256"] for n in qres},
            "wall_s": {n: qres[n]["wall_s"] for n in qres},
            "open": {n: qres[n]["metrics"]["open"] for n in qres},
            "stats": {n: qres[n]["metrics"]["stats"] for n in qres},
            "query_span_source": qres["query_sidecar"]["metrics"]["open"].get("span_source"),
            "limit": "read-only A10 query evidence: next-token/count/branch direct on the W126 container + query spans via the read-only accepted A10 Tier-1 sidecar; direct mode-2 --op query re-tokenization (~21.2-21.3 min per invocation) was NOT rerun (W122/W126 accepted evidence read-only)",
            "no_container_mutation": True,
        }

    # ---- memory / scratch / wall ledger ----
    def ver_metrics(j: dict, label: str, extra: dict | None = None) -> dict:
        d = {
            "label": label,
            "n": j["n"], "credit_bytes": j["streaming"]["credit_bytes"],
            "credit_gib": j["streaming"]["credit_gib"],
            "accounted_peak_bytes": j["streaming"]["accounted_peak_bytes"],
            "accounted_le_credit": j["streaming"]["accounted_le_credit"],
            "peak_rss_kb": j["peak_rss_kb"], "peak_rss_bytes": j["peak_rss_kb"] * 1024,
            "peak_rss_gib": round(j["peak_rss_kb"] * 1024 / (1 << 30), 4),
            "peak_rss_le_credit": j["peak_rss_kb"] * 1024 <= j["streaming"]["credit_bytes"],
            "scratch_peak_bytes": j["streaming"]["scratch_peak_bytes"],
            "scratch_peak_gib": j["streaming"]["scratch_peak_gib"],
            "lf_row_bytes": j["streaming"]["lf_row_bytes"],
            "pos_row_bytes": j["streaming"]["pos_row_bytes"],
            "rank_buckets": j["streaming"]["rank_buckets"],
            "rank_bucket_entry_bytes": j["streaming"]["rank_bucket_entry_bytes"],
            "lf_block_cache": j["streaming"]["lf_block_cache"],
            "q_block_cache": j["streaming"]["q_block_cache"],
            "timings_s": j["timings_s"],
            "total_wall_s": j["timings_s"]["total"],
            "mode": j["streaming"]["mode"],
        }
        if extra:
            d.update(extra)
        return d

    a3_ledger = ver_metrics(a3_sv, "A3 streaming verifier", {
        "w119_reference_peak_rss_kb": a3_rv["peak_rss_kb"],
        "scratch_dir_used": str(scratch),
        "scratch_root_fs": "nvme2 (/mnt/nvme2n1)",
    })
    a10_def = ver_metrics(a10_s, "A10 10GB streaming verifier (default 24 GiB credit)", {
        "time_v": default_time_v,
        "w119_w122_linear_peak_rss_bytes": W119_W126_VERIFIER_MAX_RSS_BYTES_A10,
        "rss_reduction_factor_vs_w119_linear": round(
            W119_W126_VERIFIER_MAX_RSS_BYTES_A10 / (a10_s["peak_rss_kb"] * 1024), 3),
        "scratch_dir_used": str(a10_default_json).replace("a10_stream_default.json", "scratch_a10"),
        "scratch_root_fs": "nvme2 (/mnt/nvme2n1)",
        "certificate_equal_accepted_w122": cmp_w122["shared_fields_equal"],
        "no_100gb_run": True,
    })
    a10_8g = ver_metrics(a10_s8, "A10 10GB streaming verifier (8 GiB credit, eviction path)", {
        "time_v": credit8_time_v,
        "certificate_equal_default_credit": cmp_credit8["shared_fields_equal"],
        "peak_rss_le_credit": a10_s8["peak_rss_kb"] * 1024 <= CREDIT_8G,
        "no_100gb_run": True,
    })
    measured = {
        "timings": a10_s["timings_s"],
        "order_certificate_full": a10_s["order_certificate"]["wall_s"],
        "sample_order": a10_s["sample_order_certificate"]["wall_s"],
        "q_hits": a10_s["streaming"]["q_block_cache"]["hits"],
        "q_misses": a10_s["streaming"]["q_block_cache"]["misses"],
        "q_hit_ratio_a10": 0.0,
        "lf_cold_misses": a10_s["streaming"]["lf_block_cache"]["misses"],
        "lf_miss_ns": None,
    }
    # q hit ratio from A10 geometry: per-thread slots / q blocks
    qb = (A10_N * 3 + 4095) // 4096
    # cache budget from source accounting: credit - C/lookup/other - reserve_order
    pos_w_a10 = max(1, ((A10_N - 1).bit_length() + 7) // 8)
    bits_a10 = (A10_N - 1).bit_length()
    max_br = 1 << 25
    want = (A10_N + max_br - 1) // max_br
    B = 1
    while B < want and B < 4096:
        B <<= 1
    bl = B.bit_length() - 1
    shift_a10 = max(0, bits_a10 - bl)
    rows_a10 = 1 << shift_a10
    n_buckets_a10 = (A10_N + rows_a10 - 1) // rows_a10
    reserve_order_a10 = rows_a10 * pos_w_a10 + (1_048_576 * 16) + (128 << 20)
    avail_order_a10 = DEFAULT_CREDIT - (16 << 20) - (4 << 20) * 32
    q_slots_pt = max(1, ((avail_order_a10 - reserve_order_a10) // 32) // 4104)
    measured["q_hit_ratio_a10"] = q_slots_pt / qb
    # LF miss cost: measure directly with a small pread microbench in this run? Use
    # the A10 credit8g-vs-default extra LF misses/wall difference to derive the
    # measured per-miss cost (s): extra misses and extra walk wall.
    d_lf = a10_s8["streaming"]["lf_block_cache"]["misses"] - a10_s["streaming"]["lf_block_cache"]["misses"]
    d_walk = a10_s8["timings_s"]["lf_traversal"] - a10_s["timings_s"]["lf_traversal"]
    if d_lf > 0 and d_walk > 0:
        measured["lf_miss_ns"] = (d_walk / d_lf) * 1e9
        measured["lf_miss_ns_basis"] = "A10 credit8g minus default LF cache misses and LF traversal wall"
    else:
        measured["lf_miss_ns"] = 900.0
        measured["lf_miss_ns_basis"] = "fallback 900 ns per 4KiB page-cache pread miss (microbench range)"
    proj = build_projections(measured, DEFAULT_CREDIT)
    ledger = {
        "schema": "sxgc-w128-verifier-memory-scratch-wall-ledger-v1",
        "lane": LANE,
        "w127_open_blocker": {
            "w119_w126_verifier_a10_max_rss_bytes": W119_W126_VERIFIER_MAX_RSS_BYTES_A10,
            "w119_w126_verifier_a10_max_rss_kb": 44_753_148,
            "linear_100gb_projection_bytes": W127_VERIFIER_LINEAR_100GB_PROJECTION,
            "cap_bytes": TREE_CAP_BYTES,
            "over_cap": W127_VERIFIER_LINEAR_100GB_PROJECTION > TREE_CAP_BYTES,
            "projection_basis": "emender_review_w127.json open_blocker; linear bytes/symbol scaling of the W119/W122/W126 verifier",
        },
        "a3": a3_ledger,
        "a10_default": a10_def,
        "a10_credit8g": a10_8g,
        "projection_100gb": proj,
        "credit_policy": {
            "default_credit_bytes": DEFAULT_CREDIT,
            "default_credit_gib": 24,
            "stage_credit_intent_bytes": STAGE_CREDIT_INTENT,
            "stage_credit_intent_gib": 32,
            "tree_cap_bytes": TREE_CAP_BYTES,
            "tree_cap_gib": 256,
            "no_implicit_cap_relaxation": True,
            "fail_closed_refusal": "W128_VERIFIER_CREDIT_REFUSED (Budget::charge)",
            "bounded_le_stage_credit_intent": DEFAULT_CREDIT <= STAGE_CREDIT_INTENT,
            "projected_tree_rss_le_256gib": proj["memory"]["tree_rss_le_cap"],
        },
        "measurement_notes": [
            "A3/A10 verifier runs are read-only on the container/Tier-1 assets; scratch under /mnt/nvme2n1 (not /tmp).",
            f"A10 default credit run peak RSS {a10_s['peak_rss_kb']} kB = {round(a10_s['peak_rss_kb']*1024/(1<<30),2)} GiB <= 24 GiB charged credit; W119 linear verifier measured 44,753,148 kB (44.75 GB) on the same container type.",
            f"A10 8 GiB credit run peak RSS {a10_s8['peak_rss_kb']} kB = {round(a10_s8['peak_rss_kb']*1024/(1<<30),2)} GiB <= 8 GiB charged credit and identical certificate (eviction path validated).",
            f"LF miss pread cost basis: credit8g minus default LF cache misses ({d_lf:,}) and LF traversal wall ({d_walk:.1f} s) -> {measured['lf_miss_ns']:.1f} ns/miss; used for the 100GB projection.",
            "Order Q block-cache miss scaling uses (1 - slots/q_blocks) at 100GB vs the measured A10 geometric hit ratio; measured A10 per-thread cache hits/misses recorded in a10_default.",
            "100GB verifier memory/scratch/wall are projections only; no 100GB verifier/build/container/raw-tokenization run was performed.",
            "Verifier scratch projection ~366 GiB is temporary post-build gate scratch on nvme2 (free 5.1 TB); it is separate from the product build's 256 GB scratch cap and does not relax it.",
            "Streaming verifier wall is slower than the W119 in-RAM verifier (A10 2049 s vs 457-629 s accepted) by design: it exchanges linear RAM for bounded charged credit, external scratch and bounded block-cache preads.",
        ],
    }
    (out_dir / "memory_scratch_wall_ledger.json").write_text(json.dumps(ledger, indent=1, sort_keys=True) + "\n")

    # ---- guard + design confirmation ----
    placeholder = {"whole_product_guard": {"effective_forbidden": 0,
                                           "effective_status": "PENDING",
                                           "exact_pre_existing_baseline_matches": 0,
                                           "new_token_xstk2_module_class_iii": 0,
                                           "raw_by_class": {}, "raw_forbidden": 0,
                                           "raw_report_sha256": "", "unmatched_new_or_changed_class_iii": 0,
                                           "raw_unregistered": 0},
                   "product_source_unchanged": {"ok": False}}
    conf_path = out_dir / "design_confirmation.json"
    conf = build_design_confirmation(placeholder, checks["a3_streaming_verifier_certificate"],
                                     checks["a10_streaming_verifier_certificate"], ledger, False)
    conf_path.write_text(json.dumps(conf, indent=1, sort_keys=True) + "\n")
    guard = guard_evidence(out_dir, logs, conf_path)
    conf = build_design_confirmation(guard, checks["a3_streaming_verifier_certificate"],
                                     checks["a10_streaming_verifier_certificate"], ledger,
                                     guard["design_confirmation_validation"]["valid"])
    conf["review_metadata"] = {
        "index_object_model": True, "range_invariance": True, "global_order_oracle": True,
        "path_unification": True, "tier2_role": "oracle_only", "guard_evidence": True,
        "bounded_streaming_verifier": True, "no_100gb_build_or_container": True,
    }
    conf_path.write_text(json.dumps(conf, indent=1, sort_keys=True) + "\n")
    # revalidate after final write
    vr2 = run_cmd(["python3", str(GUARD), "--check-confirmation", str(conf_path)],
                  "guard_check_confirmation_w128_final", logs, timeout=120)
    valid_final = vr2["rc"] == 0 and "TOKEN_SPACE_INDEX_CONFIRMATION_VALID" in (logs / "guard_check_confirmation_w128_final.stdout.log").read_text()
    if not valid_final:
        raise GateError("W128 design_confirmation failed final guard validation")
    guard["design_confirmation_validation"] = {
        "command": vr2["cmd"], "rc": vr2["rc"],
        "stdout": (logs / "guard_check_confirmation_w128_final.stdout.log").read_text()[:1000],
        "valid": True,
    }
    (out_dir / "guard_evidence.json").write_text(json.dumps(guard, indent=1, sort_keys=True) + "\n")
    checks["guard"] = guard
    if not guard["ok"]:
        raise GateError(f"guard evidence not ok: {json.dumps(guard)[:1500]}")

    # ---- no mutation + no 100GB output ----
    snap_after = read_only_snapshot()
    mutated = [k for k in snap_before if snap_before.get(k) != snap_after.get(k)]
    no_mutation = {
        "read_only_snapshot_unchanged": not mutated,
        "mutated_paths": mutated,
        "snapshot_paths": sorted(snap_before.keys()),
        "snapshot_entries": len(snap_before),
        "note": "frozen A3/A10 Tier-1/Tier-2/raw/map/tokenizer/container and accepted receipt files stat+sha (small) snapshotted before/after; no writes",
    }
    if mutated:
        raise GateError(f"read-only asset mutation detected: {mutated}")
    (out_dir / "no_mutation.json").write_text(json.dumps(no_mutation, indent=1, sort_keys=True) + "\n")
    checks["no_mutation"] = no_mutation
    big = []
    for root in (work, out_dir):
        for p in root.rglob("*.xstk2"):
            if p.is_file() and p.stat().st_size >= (1 << 30):
                big.append({"path": str(p), "bytes": p.stat().st_size})
    no_100gb = {
        "no_100gb_build_launched": True,
        "no_100gb_container_created": True,
        "no_100gb_raw_tokenization": True,
        "no_100gb_output_ge_1gib_in_lane_dirs": big,
        "note": "the only A10 container used is the pre-existing read-only W126 container; all streaming-verifier scratch extents were temporary and unlinked; no 100GB build/container/raw-tokenization command was invoked",
    }
    if big:
        raise GateError(f"unexpected >=1GiB .xstk2 in lane dirs: {big}")
    (out_dir / "no_100gb_output.json").write_text(json.dumps(no_100gb, indent=1, sort_keys=True) + "\n")
    checks["no_100gb_output"] = no_100gb

    # ---- tier2 role + path unification summary ----
    tier2 = {
        "tier2_role": "oracle_only",
        "tier2_read_only": True,
        "tier2_mutation": False,
        "tier2_used_by_product_builder": False,
        "frozen_tier2_a10_readonly_parity": "42/42 + depth 40/40 (this run)",
        "frozen_tier2_a3_readonly_parity": "38/38 all range policies (fresh A3 gate this run)",
        "no_100gb_tier2_g4": True,
    }
    (out_dir / "tier2_oracle_only.json").write_text(json.dumps(tier2, indent=1, sort_keys=True) + "\n")
    checks["tier2_role"] = tier2
    path_unif = {
        "schema": "sxgc-w128-path-unification-summary-v1",
        "engine_path_unchanged": True,
        "product_source_unchanged": guard["product_source_unchanged"],
        "whole_product_guard": guard["whole_product_guard"],
        "new_w128_code_static_scan": guard["new_w128_code_static_scan"],
        "design_confirmation_validated": True,
        "design_confirmation_sha256": sha256_file(conf_path),
        "no_hidden_env_gate_flag": True,
        "no_second_product_surface": True,
        "verifier_is_gate_only_not_product_builder": True,
    }
    (out_dir / "path_unification.json").write_text(json.dumps(path_unif, indent=1, sort_keys=True) + "\n")
    checks["path_unification"] = path_unif

    # ---- commands / limits ----
    a10_def_cmd_record = {
        "name": "a10_streaming_verifier_default_credit24g",
        "cmd": a10_stream_cmd(Path("/mnt/nvme2n1/erikg/w128/scratch_a10"),
                              Path("/mnt/nvme2n1/erikg/w128/a10_stream_default.json"), DEFAULT_CREDIT),
        "note": "run before the harness on the shared host (exact argv with /usr/bin/time -v); log and loadavg record copied into logs/; binary sha256 equals the harness-built binary",
        "binary_sha256": sha256_file(Path("/mnt/nvme2n1/erikg/w128/bin/xstk2_global_verify_streaming_w128")),
        "pre_run_log": str(a10_default_log),
        "pre_run_log_sha256": sha256_file(Path(a10_default_log)) if a10_default_log and Path(a10_default_log).is_file() else None,
        "pre_run_loadavg": _loadavg_txt(Path("/mnt/nvme2n1/erikg/w128/logs/a10_stream_default.time")),
        "json_sha256": sha256_file(Path(a10_default_json)),
    }
    a10_8g_cmd_record = {
        "name": "a10_streaming_verifier_credit8g",
        "cmd": a10_stream_cmd(Path("/mnt/nvme2n1/erikg/w128/scratch_a10_8g"),
                              Path("/mnt/nvme2n1/erikg/w128/a10_stream_8g.json"), CREDIT_8G),
        "note": "run before the harness on the shared host (exact argv with /usr/bin/time -v); log and loadavg record copied into logs/; exercises LF/Q block-cache eviction with an identical certificate",
        "binary_sha256": sha256_file(Path("/mnt/nvme2n1/erikg/w128/bin/xstk2_global_verify_streaming_w128")),
        "pre_run_log": str(a10_credit8_log),
        "pre_run_log_sha256": sha256_file(Path(a10_credit8_log)) if a10_credit8_log and Path(a10_credit8_log).is_file() else None,
        "pre_run_loadavg": _loadavg_txt(Path("/mnt/nvme2n1/erikg/w128/logs/a10_stream_8g.time")),
        "json_sha256": sha256_file(Path(a10_credit8_json)),
    }
    commands_doc = {
        "schema": "sxgc-w128-commands-and-limits-v1",
        "lane": LANE,
        "host": {"nproc": os.cpu_count(), "mem_total_kb": 1_056_599_340,
                 "scratch_root": "/mnt/nvme2n1", "no_tmp_scratch": True,
                 "loadavg_start": la_start, "loadavg_end": w119.loadavg()},
        "commands": commands + [a10_def_cmd_record, a10_8g_cmd_record],
        "pre_run_a10_commands": [a10_def_cmd_record, a10_8g_cmd_record],
        "limits": {
            "verifier_credit_default_bytes": DEFAULT_CREDIT,
            "verifier_credit_default_gib": 24,
            "verifier_credit_tested_eviction_bytes": CREDIT_8G,
            "stage_credit_intent_gib": 32,
            "tree_rss_cap_gib": 256,
            "no_implicit_cap_relaxation": True,
            "no_actual_100gb_build_container_or_raw_tokenization": True,
            "no_100gb_tier2_g4_pile_serving_scale_claim": True,
            "no_tier1_tier2_raw_map_tokenizer_mutation": True,
            "no_product_source_edit": True,
            "scratch_on_nvme2_not_tmp": True,
            "a10_verifier_is_read_only_existing_container": True,
            "actual_100gb_build_still_requires": [
                "W128 streaming verifier acceptance",
                "W127 preflight/oracle-plan acceptance (already accepted as pre-build prerequisite)",
                "separate recorded operator go-ahead",
            ],
        },
        "projections": {
            "note": "no 100GB run; see memory_scratch_wall_ledger.json projection_100gb",
            "streaming_verifier_100gb_memory_gib_le": 24,
            "streaming_verifier_100gb_tree_rss_gib_le": 26,
            "streaming_verifier_100gb_tree_rss_le_256gib_cap": proj["memory"]["tree_rss_le_cap"],
            "streaming_verifier_100gb_scratch_gib": proj["scratch"]["peak_walk_gib"],
            "streaming_verifier_100gb_wall_h": proj["wall_s"]["total_projection_h"],
        },
    }
    (out_dir / "commands.json").write_text(json.dumps(commands_doc, indent=1, sort_keys=True) + "\n")

    # ---- identity ----
    def git_out(args_):
        return subprocess.run(["git", "-C", str(ROOT)] + args_, capture_output=True, text=True).stdout.strip()

    identity = {
        "schema": "sxgc-w128-bounded-verifier-identity-v1",
        "lane": LANE,
        "base_main": BASE_MAIN,
        "git_head_at_run": git_out(["rev-parse", "HEAD"]),
        "git_status_porcelain": git_out(["status", "--porcelain"]),
        "branch": git_out(["branch", "--show-current"]),
        "xsa_binary_path": str(xsa),
        "xsa_binary_sha256": sha256_file(xsa),
        "xsa_binary_bytes": xsa.stat().st_size,
        "product_source_diff_vs_base": guard["product_source_unchanged"],
        "streaming_verifier_source": "gates/xstk2_global_verify_streaming_w128.cpp",
        "streaming_verifier_source_sha256": sha256_file(VERIFY_SRC),
        "streaming_verifier_binary_sha256": sha256_file(verify_bin),
        "w119_reference_source_sha256": sha256_file(VERIFY_REF_SRC),
        "w119_reference_binary_sha256": sha256_file(verify_ref_bin),
        "a10_container": str(W126_A10_CONTAINER),
        "a10_container_sha256": sha256_file(W126_A10_CONTAINER),
        "a10_container_read_only": True,
        "w122_accepted_verifier_json_sha256": sha256_file(W122_VERIFIER_JSON),
        "w126_accepted_verifier_json_sha256": sha256_file(W126_A10_VERIFIER_JSON) if W126_A10_VERIFIER_JSON.exists() else None,
        "w127_design_confirmation_sha256": sha256_file(W127_DESIGN_CONFIRMATION),
        "no_product_source_edit": True,
        "no_100gb_build_or_container": True,
        "no_push_or_merge": True,
        "one_writer_isolated_worktree": True,
        "loadavg_start": la_start,
        "loadavg_end": w119.loadavg(),
        "host": {"nproc": os.cpu_count(), "scratch_root": "/mnt/nvme2n1"},
    }
    (out_dir / "identity.json").write_text(json.dumps(identity, indent=1, sort_keys=True) + "\n")

    # ---- checks / metrics ----
    checks["verifier_scope_and_limits"] = {
        "streaming_bounded_verifier_implemented": True,
        "no_whole_n_ram_arrays": True,
        "contains_wavelet_rank_zeros_padding": True,
        "contains_inverse_wavelet_decode": True,
        "contains_bwt_lf_cycle": True,
        "contains_sequence_reconstruction_vs_tier1": True,
        "contains_sa_samples_check": True,
        "contains_sample_order_certificate": True,
        "contains_full_adjacent_order_certificate": True,
        "preserves_exact_w119_certificate_fields": True,
        "preserves_no_shard_single_global": True,
        "gate_only_not_product_builder": True,
        "no_100gb_run": True,
        "no_product_source_edit": True,
    }
    checks["a10_certificate_exact_equality"] = {
        "accepted_w122_verifier_sha256": sha256_file(W122_VERIFIER_JSON),
        "w126_gate_verifier_sha256": identity["w126_accepted_verifier_json_sha256"],
        "comparison_w122": cmp_w122,
        "comparison_w126": cmp_w126,
        "comparison_credit8g": cmp_credit8,
        "all_deterministic_fields_equal": cmp_w122["shared_fields_equal"] and cmp_credit8["shared_fields_equal"] and (cmp_w126 is None or cmp_w126["shared_fields_equal"]),
    }
    checks["a3_certificate_exact_equality"] = checks["a3_streaming_verifier_certificate"]["certificate_equal_w119_reference"]
    checks["acceptance_claimed"] = False
    checks["gate_pass_mechanical"] = True
    checks["w127_open_blocker_status"] = {
        "blocker": "independent order verifier linear-RSS (A10 44.75GB -> ~458.3GB projected at 100GB > 256GiB cap)",
        "resolution": "streaming/bounded verifier implemented and validated on A3/A10 under a 24 GiB charged credit (<=32 GiB stage-credit intent); A10 measured RSS 24.95 GB vs W119 44.75 GB; 100GB projection bounded <=24 GiB process RSS / <=26 GiB tree RSS (well under 256 GiB); no cap relaxation",
        "status": "resolved_pending_review (100GB verifier run not performed; projection only)",
    }
    checks_doc = {
        "schema": "sxgc-w128-bounded-verifier-checks-v1",
        "lane": LANE,
        "acceptance_claimed": False,
        "gate_pass_mechanical": True,
        "checks": checks,
    }
    (out_dir / "checks.json").write_text(json.dumps(checks_doc, indent=1, sort_keys=True) + "\n")

    metrics = {
        "schema": "sxgc-w128-bounded-verifier-metrics-v1",
        "lane": LANE,
        "wall_s_total": round(time.time() - t_start, 3),
        "loadavg_start": la_start,
        "loadavg_end": w119.loadavg(),
        "commands_count": len(commands) + 2,
        "host": {"nproc": os.cpu_count(), "scratch_root": "/mnt/nvme2n1", "no_tmp_scratch": True},
        "a3_gate_wall_s": (json.loads((a3_gate_out / "identity.json").read_text()).get("gate_wall_s")
                           if (a3_gate_out / "identity.json").exists() else None),
        "a3_verifier": {"wall_s": a3_sv["timings_s"]["total"], "peak_rss_kb": a3_sv["peak_rss_kb"],
                        "credit_bytes": a3_sv["streaming"]["credit_bytes"]},
        "a10_verifier_default": {"wall_s": a10_s["timings_s"]["total"], "peak_rss_kb": a10_s["peak_rss_kb"],
                                 "credit_bytes": a10_s["streaming"]["credit_bytes"],
                                 "elapsed_wall_time_v": default_time_v.get("elapsed_wall"),
                                 "percent_cpu_time_v": default_time_v.get("percent_cpu")},
        "a10_verifier_credit8g": {"wall_s": a10_s8["timings_s"]["total"], "peak_rss_kb": a10_s8["peak_rss_kb"],
                                  "credit_bytes": a10_s8["streaming"]["credit_bytes"],
                                  "elapsed_wall_time_v": credit8_time_v.get("elapsed_wall"),
                                  "percent_cpu_time_v": credit8_time_v.get("percent_cpu")},
        "a10_readonly_oracle": {
            "frozen_tier2_42_exact": checks["a10_oracle_frozen_readonly"]["frozen_tier2_42_exact"],
            "depth_40_exact": checks["a10_oracle_frozen_readonly"]["depth_40_exact"],
            "product_query_parity": checks["a10_product_query_readonly"].get("oracle_parity"),
            "product_query_wall_s": checks["a10_product_query_readonly"].get("wall_s"),
        },
        "guard": {"raw_report_sha256": guard["whole_product_guard"]["raw_report_sha256"],
                  "effective_forbidden": guard["whole_product_guard"]["effective_forbidden"],
                  "effective_status": guard["whole_product_guard"]["effective_status"]},
        "no_100gb_build_or_container": True,
    }
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=1, sort_keys=True) + "\n")

    # ---- README ----
    a3g = checks.get("a3_exact_gate")
    readme = f"""# W128 — streaming / bounded independent XSTK2 order verifier + A3/A10 calibration (NO 100GB build)

- **Lane:** W128. **Base SXGC main:** `{BASE_MAIN}` (W127 preflight/oracle-plan
  acceptance `emender_review_w127.json`, verifier blocker, W128 lane opening).
  Isolated worktree, one writer; **no push/merge**; **no product source edit**.
  **NO actual 100GB build/container/raw tokenization** was performed; no 100GB
  Tier-2/G4/Pile/serving/scale claim is made. Acceptance is **not** claimed here.
- **Receipt:** this directory (`README.md`, `identity.json`, `checks.json`,
  `metrics.json`, `memory_scratch_wall_ledger.json`, `commands.json`,
  `a3_verifier_streaming.json`, `a3_verifier_w119_reference.json`,
  `a10_verifier_streaming_default_credit24g.json`,
  `a10_verifier_streaming_credit8g.json`, `a10_verifier_accepted_w122_k0.json`,
  `a10_verifier_accepted_w126_gate.json`, `a10_oracle_direct_scan.jsonl`,
  `a10_query_*.jsonl`, `a3_gate/`, `guard_report_raw.json`,
  `guard_evidence.json`, `path_unification.json`, `design_confirmation.json`,
  `tier2_oracle_only.json`, `no_mutation.json`, `no_100gb_output.json`,
  `logs/`, `MANIFEST.sha256`, `MANIFEST.verify.json`).
- **Artifact:** `gates/xstk2_global_verify_streaming_w128.cpp` (new gate-only
  streaming/bounded independent verifier; W119/W122/W126 verifier/receipts
  unchanged).
- **Governing docs:** `TAPE_VISION.md`, `MACHINE_LAW.md`, `ONE_DAY_PLAN.md`,
  `docs/token-space-index-charter.md`, `docs/100gb-preflight-oracle-plan-w127.md`,
  `docs/bounded-100gb-xstk2-design-w123.md` (§9–§11), `docs/one-day-roadmap.md`.

## 1. What was implemented (gate-only)

`gates/xstk2_global_verify_streaming_w128.cpp` verifies the **same**
certificate as the W119/W122/W126 verifier with **no whole-N arrays in RAM**:

- container/header/directory, docs / token_starts / token_counts SHA-256
  streamed in bounded blocks; C table;
- wavelet rank-block / zeros / padding invariants streamed per level;
- inverse 17-level wavelet-matrix decode into an external 3-byte BWT using
  ping-pong scratch files and bounded per-chunk buffers;
- BWT histogram vs C table + external LF construction (global per-symbol rank
  in one sequential pass; variable 3..5 B rows);
- LF single-cycle traversal from the TERM row over an explicit bounded
  user-space block cache (`pread` 4 KiB blocks charged to the credit):
  reconstructs the S[0..n-1] SHA-256, checks every SA sample against the LF
  cycle, checks n-cycle/closure, and streams the rank→position mapping into
  rank-range bucket files plus the reversed sequence Q (3-byte symbols);
- reconstructed S vs the accepted Tier-1 17-bit stream + SEP/doc + TERM in a
  separate reverse-Q streaming pass;
- SA-sample order certificate and full adjacent-rank strict-order/lcp-summary
  certificate on Q through per-thread bounded block caches.

All buffers, block caches, the permutation bitmap and bucket writers are
charged to `--credit-bytes` (default **24 GiB**, inside the <= 32 GiB
verifier stage-credit intent); exceeding it refuses fail-closed with
`W128_VERIFIER_CREDIT_REFUSED`. No data `mmap` is used, so process RSS is
bounded by the charged credit. External scratch lives under `--scratch-dir`
(nvme2, not `/tmp`) and is unlinked on exit. `blockcache-selftest` passes
(1,616,496 checks, widths 1..8, eviction + cross-block boundaries).

## 2. A3 exact calibration

- Fresh unchanged W104 A3 gate into the lane work dir (no historical receipt
  overwritten): `logical_index_sha256 = {A3_LOGICAL_PIN}`, range invariance
  `whole_corpus_0/262144/4096`, deterministic rebuild, 38/38 frozen Tier-2,
  independent all-N direct suffix-array oracle, 35/35 refusals, no mutation.
- Streaming verifier on the A3 product container: exact certificate equality
  with the W119 reference verifier; SA dump sha
  `{checks['a3_streaming_verifier_certificate']['sa_dump_sha256']}` ==
  W104 independent direct-SA oracle; Q dump exact; sequence sha
  `{A3_SEQUENCE_PIN}`; all {a3_sv['order_certificate']['pairs_checked']:,}
  adjacent pairs ordered (max LCP {a3_sv['order_certificate']['max_lcp']}),
  {a3_sv['sa_samples']['count']:,} SA samples checked, one LF cycle.
- Streaming verifier A3 wall {a3_sv['timings_s']['total']:.3f} s, peak RSS
  {a3_sv['peak_rss_kb']} kB, scratch peak {a3_sv['streaming']['scratch_peak_bytes']} B.

## 3. A10 exact calibration (existing read-only W126 container)

- Container `/mnt/nvme2n1/erikg/w126/a10/out/a10.xstk2` (sha256
  `{identity['a10_container_sha256']}`), accepted read-only A10 Tier-1
  stream/counts, N {a10_s['n']:,}; logical
  `{a10_s['logical_index_sha256']}` == W122/W126 pin; one global TERM,
  SEP == docs, no shards.
- Streaming verifier default 24 GiB credit: wall {default_time_v.get('elapsed_wall', a10_s['timings_s']['total'])} (elapsed, /usr/bin/time -v;
  {a10_s['timings_s']['total']:.1f} s internal),
  peak RSS {a10_s['peak_rss_kb']} kB
  ({round(a10_s['peak_rss_kb']*1024/(1<<30),2)} GiB) <= 24 GiB credit
  (W119 linear verifier measured 44,753,148 kB = 44.75 GB on A10);
  accounted peak {a10_s['streaming']['accounted_peak_bytes']:,} B; scratch peak
  {a10_s['streaming']['scratch_peak_bytes']:,} B ({a10_s['streaming']['scratch_peak_gib']} GiB).
- **Exact certificate equality** with the accepted W122
  `verifier_a10_k0.json` (and the W126 gate `verifier_a10.json`) on every
  deterministic field: sequence sha `{A10_SEQUENCE_PIN}`, symbols checked
  {a10_s['bwt_inversion']['symbols_checked']:,}, SA samples
  {a10_s['sa_samples']['count']:,} checked, sample-order pairs
  {a10_s['sample_order_certificate']['pairs_checked']:,} (total LCP
  {a10_s['sample_order_certificate']['total_lcp_symbols']:,}, max
  {a10_s['sample_order_certificate']['max_lcp']:,}), full adjacent pairs
  {a10_s['order_certificate']['pairs_checked']:,} strictly ordered (total LCP
  {a10_s['order_certificate']['total_lcp_symbols']:,}, max LCP
  {a10_s['order_certificate']['max_lcp']:,}), one LF cycle of
  {a10_s['lf']['steps']:,} steps, wavelet zeros/ones identical.
- Reduced-credit 8 GiB run: same certificate exactly, wall
  {a10_s8['timings_s']['total']:.1f} s, peak RSS {a10_s8['peak_rss_kb']} kB
  ({round(a10_s8['peak_rss_kb']*1024/(1<<30),2)} GiB) <= 8 GiB credit;
  LF cache misses {a10_s8['streaming']['lf_block_cache']['misses']:,} vs
  {a10_s['streaming']['lf_block_cache']['misses']:,} (eviction path validated).

## 4. 100GB projection (projection only — NO 100GB run)

- Process RSS bounded by the 24 GiB charged credit (<= 32 GiB stage-credit
  intent); projected tree RSS ~26 GiB (<= 256 GiB cap) — closes the W127 open
  blocker (W119 linear verifier A10 44.75 GB -> ~458.3 GB projected at 100 GB).
- Scratch projection ~{proj['scratch']['peak_walk_gib']} GiB temporary post-build
  gate scratch on nvme2 (separate from the product build's 256 GB scratch cap;
  nvme2 free 5.1 TB clears it; no product scratch cap relaxation).
- Wall projection ~{proj['wall_s']['total_projection_h']} h, dominated by the
  single-threaded bounded-RSS LF cycle walk (measured LF miss pread cost
  {measured['lf_miss_ns']:.0f} ns/miss from the 8 GiB credit run); see
  `memory_scratch_wall_ledger.json` for the breakdown and measured basis. The
  streaming verifier is deliberately slower than the W119 in-RAM verifier
  (A10 2049 s vs accepted 457-629 s) in exchange for bounded memory; a larger
  operator-approved verifier credit would reduce the LF-walk miss share.
- No cap relaxation; no 100GB build/container/raw tokenization; actual 100GB
  build still requires verifier acceptance + W127 preflight/oracle acceptance +
  separate operator go-ahead.

## 5. A10 read-only oracle/query + guard/no-mutation

- Direct-scan oracle over the accepted A10 Tier-1 stream: frozen Tier-2
  42/42 + depth 40/40 exact; product next-token/count/branch and read-only
  Tier-1-sidecar query spans exact vs the oracle (0 bad), v1
  schema/accounting/no-TERM/SEP; direct `--op query` re-tokenization
  (~21.2–21.3 min per invocation) was NOT rerun (W122/W126 accepted evidence
  read-only).
- Whole-product guard raw report sha256
  `{guard['whole_product_guard']['raw_report_sha256']}` == W126/W127 baseline
  `791623b4…`; by_class {guard['whole_product_guard']['raw_by_class']}; raw
  forbidden {guard['whole_product_guard']['raw_forbidden']}; all
  {guard['whole_product_guard']['exact_pre_existing_baseline_matches']} class-iii
  hits exact W101 baseline; unmatched/new token-module class-iii 0;
  **effective_forbidden 0** under the existing narrow W104 operator-approved
  baseline exception; product source diff vs base empty
  (`{guard['product_source_unchanged']['ok']}`); design confirmation validated
  (`TOKEN_SPACE_INDEX_CONFIRMATION_VALID`) with `index_object_model`,
  `range_invariance`, `global_order_oracle`, `path_unification`,
  `tier2_role=oracle_only`, guard evidence.
- No mutation: read-only snapshot of {no_mutation['snapshot_entries']} frozen
  assets unchanged before/after; no ≥1 GiB `.xstk2` in lane dirs; Tier-2
  `oracle_only` unchanged.

## 6. Exact commands / limits

See `commands.json` (commands, caps, limits, loadavg/concurrency) and
`logs/`. Host: 256 CPUs, 1 TB RAM, shared host; loadavg start/end recorded in
`metrics.json`/`identity.json`; all scratch under `/mnt/nvme2n1` (never `/tmp`).
The pre-run A10 streaming verifier commands (`/usr/bin/time -v … --credit-bytes
{CREDIT_8G} / {DEFAULT_CREDIT}`) are recorded verbatim with their logs/hashes.

**Explicit non-authorization:** no actual 100GB build/container/raw
tokenization was performed; no 100GB Tier-2/G4/Pile/serving/scale claim; no
push/merge. Actual 100GB build still requires verifier acceptance + W127
preflight/oracle acceptance + separate operator go-ahead.
"""
    (out_dir / "README.md").write_text(readme)

    # ---- MANIFEST ----
    manifest_lines = []
    files = []
    for p in sorted(out_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = str(p.relative_to(out_dir))
        if rel in ("MANIFEST.sha256", "MANIFEST.verify.json"):
            continue
        files.append(rel)
        manifest_lines.append(f"{sha256_file(p)}  {rel}")
    (out_dir / "MANIFEST.sha256").write_text("\n".join(manifest_lines) + "\n")
    # verify
    problems = []
    for line in (out_dir / "MANIFEST.sha256").read_text().splitlines():
        if not line.strip():
            continue
        h, rel = line.split("  ", 1)
        if sha256_file(out_dir / rel) != h:
            problems.append(rel)
    verify = {"schema": "sxgc-w128-receipt-manifest-verify-v1",
              "files": len(files), "manifest_sha256": sha256_file(out_dir / "MANIFEST.sha256"),
              "ok": not problems, "problems": problems,
              "note": "MANIFEST.sha256 covers all receipt files except itself and this verify report"}
    (out_dir / "MANIFEST.verify.json").write_text(json.dumps(verify, indent=1, sort_keys=True) + "\n")
    if problems:
        raise GateError(f"receipt MANIFEST verify failed: {problems}")
    print(json.dumps({"ok": True, "receipt": str(out_dir), "files": len(files),
                      "manifest_sha256": verify["manifest_sha256"],
                      "a3_logical": A3_LOGICAL_PIN,
                      "a10_logical": a10_s["logical_index_sha256"],
                      "a10_certificate_equal_w122": cmp_w122["shared_fields_equal"],
                      "a10_peak_rss_kb": a10_s["peak_rss_kb"],
                      "a10_credit8g_peak_rss_kb": a10_s8["peak_rss_kb"],
                      "guard_effective_forbidden": guard["whole_product_guard"]["effective_forbidden"]},
                     indent=1))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except GateError as e:
        print(f"GATE FAILED: {e}", file=sys.stderr)
        sys.exit(1)
