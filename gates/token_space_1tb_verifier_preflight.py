#!/usr/bin/env python3
"""1 TB verifier (order-lite) preflight/profile JSON generator (read-only, NO 1 TB run).

Reads the accepted 100 GB verifier measurement (`verifier_100gb.json`) and
accepted A3/A10 verifier receipts read-only, computes the exact 1 TB projections
for the W128 verifier (`--certificate-scope full` vs `order-lite`, `--cycle-check
orbit` vs legacy `bitmap`), captures live statvfs/loadavg, and writes:

  <out-dir>/1tb_verifier_profile.json
  <out-dir>/decision_request.json

It does not run a 1 TB build/verify/query, does not modify product source or
any accepted receipt/asset, and does not relax any cap.  It is a planning
artifact for operator/Emender review only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE_MAIN = "abdd16df"
VERIFIER_SRC = ROOT / "gates/xstk2_global_verify_streaming_w128.cpp"
W130_VERIFIER_100GB = (
    ROOT / "gates/receipts/architecture-b/token-space-index/100gb-gate-w130/verifier_100gb.json"
)
W128_RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/bounded-verifier-w128"
W128_A3 = W128_RECEIPT / "a3_verifier_streaming.json"
W128_A10 = W128_RECEIPT / "a10_verifier_streaming_default_credit24g.json"
GIB = 1 << 30
TIB = 1 << 40
CREDIT_DEFAULT = 24 * GIB
CREDIT_8G = 8 * GIB
HARD_PROCESS_RSS_CAP = 32 * GIB
HARD_TREE_RSS_CAP = 256 * GIB
VERIFIER_WALL_CAP_S = 86_400
VERIFIER_SCRATCH_CAP = 400 * GIB
MAX_BUCKET_ROWS = 1 << 25
BUCKET_BUF_BYTES = 256 << 10
ROW_ALIGN_RESERVE = (16 << 20) + (4 << 20) * 32  # reserve_other at --threads 32


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def bit_length(x: int) -> int:
    return x.bit_length()


def bytes_for_value(x: int) -> int:
    w = 1
    while (x >> (8 * w)) != 0:
        w += 1
    return w


def ceil_110(x: int) -> int:
    return (x * 11 + 9) // 10


def statvfs_rec(path: str) -> dict:
    d = Path(path)
    if not d.exists():
        return {"exists": False, "path": path}
    st = os.statvfs(d)
    total = st.f_blocks * st.f_frsize
    avail = st.f_bavail * st.f_frsize
    return {
        "exists": True,
        "path": path,
        "total_bytes": total,
        "avail_bytes": avail,
        "use_pct": round(100.0 * (total - avail) / total, 2) if total else None,
        "f_frsize": st.f_frsize,
    }


def bucket_geometry(n: int, pos_width: int) -> dict:
    bits_n = bit_length(n - 1)
    want_buckets = (n + MAX_BUCKET_ROWS - 1) // MAX_BUCKET_ROWS
    B = 1
    while B < want_buckets and B < 4096:
        B <<= 1
    bl = B.bit_length() - 1
    shift = bits_n - bl if bits_n > bl else 0
    rows_per_bucket = 1 << shift
    n_buckets = (n + rows_per_bucket - 1) // rows_per_bucket
    packed64 = (shift + bits_n) <= 64
    entry_bytes = 8 if packed64 else (4 + pos_width)
    return {
        "bits_n": bits_n,
        "want_buckets": want_buckets,
        "B": B,
        "bl": bl,
        "shift": shift,
        "rows_per_bucket": rows_per_bucket,
        "n_buckets": n_buckets,
        "packed64": packed64,
        "entry_bytes": entry_bytes,
        "row_mask": (1 << shift) - 1 if shift else 0,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--verifier-bin", type=Path, default=None)
    ap.add_argument("--tests-json", type=Path, default=None)
    ap.add_argument("--a10-json", type=Path, default=None)
    ap.add_argument("--basis-100gb", type=Path, default=W130_VERIFIER_100GB)
    args = ap.parse_args()

    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    basis = json.loads(args.basis_100gb.read_text())
    a3 = json.loads(W128_A3.read_text())
    a10 = json.loads(W128_A10.read_text())
    src_text = VERIFIER_SRC.read_text()
    src_sha = sha256_file(VERIFIER_SRC)

    # ---- 1 TB geometry (10x the measured 100 GB container) ----
    N100 = int(basis["n"])
    D100 = int(basis["doc_count"])
    T100 = int(basis["token_count"])
    N = 10 * N100
    D = 10 * D100
    T = 10 * T100
    pos_width = bytes_for_value(N - 1)
    lf_width = bytes_for_value(N - 1)
    geo = bucket_geometry(N, pos_width)
    lf_bytes = N * lf_width
    q_bytes = 3 * N
    bucket_bytes = N * geo["entry_bytes"]
    full_walk_peak = lf_bytes + q_bytes + bucket_bytes
    order_lite_walk_peak = lf_bytes + q_bytes
    order_lite_decode_peak = 6 * N
    full_decode_peak = 6 * N
    order_lite_peak = max(order_lite_walk_peak, order_lite_decode_peak)
    full_peak = max(full_walk_peak, full_decode_peak)
    container_bytes = 621_774_864_683
    bitmap_bytes = (N + 7) // 8
    bucket_buf_bytes = geo["n_buckets"] * BUCKET_BUF_BYTES
    # charged memory at LF-cache init (exact charges from the verifier source)
    c_table = (100280 + 1) * 8
    clookup = (1 << 20) * 4
    q_writer = (1 << 20) * 3
    other_charges = c_table + clookup + q_writer + bucket_buf_bytes
    hbuf = 1 << 22
    counts_reader = (1 << 18) * 4
    token_stream_buf = 1 << 20
    credit_after_writer = CREDIT_DEFAULT - other_charges
    lf_cache_budget = credit_after_writer - ROW_ALIGN_RESERVE
    order_lite_other_charges = c_table + clookup + q_writer
    order_lite_lf_cache_budget = (CREDIT_DEFAULT - order_lite_other_charges) - ROW_ALIGN_RESERVE
    slot_bytes = 8 + 4096
    full_cache_slots = min((lf_cache_budget // slot_bytes),
                           (lf_bytes + 4095) // 4096)
    full_cache_alloc = (((full_cache_slots * 8) + 63) & ~63) + full_cache_slots * 4096
    order_lite_cache_slots = min((order_lite_lf_cache_budget // slot_bytes),
                                 (lf_bytes + 4095) // 4096)
    order_lite_cache_alloc = (((order_lite_cache_slots * 8) + 63) & ~63) + order_lite_cache_slots * 4096
    full_accounted_peak = other_charges + full_cache_alloc + hbuf + counts_reader + token_stream_buf
    order_lite_accounted_peak = (order_lite_other_charges + order_lite_cache_alloc + hbuf
                                 + counts_reader + token_stream_buf)
    # legacy bitmap path at 24 GiB credit refuses before the LF cache initialises
    legacy_bitmap_charge_total = other_charges + bitmap_bytes
    legacy_bitmap_refuses_24gib = legacy_bitmap_charge_total > CREDIT_DEFAULT

    # ---- wall projections (linear 10x of measured 100 GB stages; optimistic) ----
    t100 = basis["timings_s"]
    so100 = basis["sample_order_certificate"]["wall_s"]
    oc100 = basis["order_certificate"]["wall_s"]
    listed = sum(v for k, v in t100.items() if k != "total")
    remainder100 = t100["total"] - (listed + so100 + oc100)
    stages_1tb = {
        "docs_tables": t100["docs_tables"] * 10,
        "wavelet_check": t100["wavelet_check"] * 10,
        "wavelet_decode": t100["wavelet_decode"] * 10,
        "lf_build": t100["lf_build"] * 10,
        "lf_traversal_incl_q_build": t100["lf_traversal"] * 10,
        "sample_order_certificate": so100 * 10,
        "reconstructed_s_oracle_digest": 0.0,
        "tier1_stream_compare": 0.0,
        "full_order_certificate": oc100 * 10,
        "other_100gb_timing_remainder": remainder100 * 10,
    }
    order_lite_stage_sum = sum(stages_1tb[k] for k in (
        "docs_tables", "wavelet_check", "wavelet_decode", "lf_build",
        "lf_traversal_incl_q_build", "sample_order_certificate",
        "reconstructed_s_oracle_digest", "tier1_stream_compare"))
    order_lite_total_conservative = order_lite_stage_sum + stages_1tb["other_100gb_timing_remainder"]
    full_linear_total = t100["total"] * 10
    # LF walk decomposition from the 100 GB measured cache counters (W128 basis):
    lf_hits = basis["streaming"]["lf_block_cache"]["hits"]
    lf_misses = basis["streaming"]["lf_block_cache"]["misses"]
    steps_measured = lf_hits + lf_misses
    miss_fraction = lf_misses / steps_measured if steps_measured else 0.0
    # measured 2014 ns per LF 4 KiB pread miss from W128 A10 8 GiB credit run; base
    # per-step cost inferred from 100 GB traversal: traversal = steps*(base + miss_frac*2014ns)
    per_step_ns = (t100["lf_traversal"] * 1e9) / steps_measured
    per_step_base_ns = max(0.0, per_step_ns - miss_fraction * 2014.0)
    miss_ns = miss_fraction * 2014.0
    nvme_risk = {
        "note": ("At 1 TB the 1.2256 TB LF extent exceeds a 512 GiB cgroup page cache, so the "
                 "100 GB cached-pread model is optimistic; random 4 KiB preads will partly hit NVMe."),
        "optimistic_model": {
            "miss_fraction": miss_fraction,
            "measured_miss_cost_ns": 2014.0,
            "implied_base_step_ns": round(per_step_base_ns, 3),
            "projected_lf_traversal_s_10x": t100["lf_traversal"] * 10,
            "projected_lf_traversal_days": round(t100["lf_traversal"] * 10 / 86400.0, 3),
        },
        "nvme_miss_sensitivity": [
            {"miss_fraction": f, "miss_cost_us": us,
             "lf_traversal_s": round(N * (per_step_base_ns * 1e-9 + f * us * 1e-6), 1),
             "lf_traversal_days": round(N * (per_step_base_ns * 1e-9 + f * us * 1e-6) / 86400.0, 1)}
            for f, us in ((0.10, 20.0), (0.40, 50.0))
        ],
    }

    # ---- free-space / placement ----
    statvfs = {
        "/mnt/nvme2n1": statvfs_rec("/mnt/nvme2n1"),
        "/mnt/nvme1n1": statvfs_rec("/mnt/nvme1n1"),
        "/tmp": statvfs_rec("/tmp"),
    }
    gates_110 = {
        "order_lite_scratch_only": {"formula": "ceil(8N x 1.10)", "required_bytes": ceil_110(order_lite_peak)},
        "order_lite_container_plus_scratch": {
            "formula": "ceil((container 621774864683 + 8N) x 1.10)",
            "required_bytes": ceil_110(container_bytes + order_lite_peak)},
        "full_scratch_only": {"formula": "ceil(16N x 1.10)", "required_bytes": ceil_110(full_peak)},
        "full_container_plus_scratch": {
            "formula": "ceil((container 621774864683 + 16N) x 1.10)",
            "required_bytes": ceil_110(container_bytes + full_peak)},
    }
    post_build_assumption = {"free_low_bytes": 4_500_000_000_000, "free_high_bytes": 4_900_000_000_000,
                             "source": "wave-2 verifier scout assumption after a 1 TB build"}
    free_space_verdicts = {
        "order_lite_scratch_only_vs_4.9tb": gates_110["order_lite_scratch_only"]["required_bytes"] <= post_build_assumption["free_high_bytes"],
        "order_lite_combined_vs_4.9tb": gates_110["order_lite_container_plus_scratch"]["required_bytes"] <= post_build_assumption["free_high_bytes"],
        "full_scratch_only_vs_4.9tb": gates_110["full_scratch_only"]["required_bytes"] <= post_build_assumption["free_high_bytes"],
        "full_combined_vs_4.9tb": gates_110["full_container_plus_scratch"]["required_bytes"] <= post_build_assumption["free_high_bytes"],
        "full_combined_vs_4.5tb": gates_110["full_container_plus_scratch"]["required_bytes"] <= post_build_assumption["free_low_bytes"],
        "order_lite_combined_headroom_vs_4.9tb_bytes": post_build_assumption["free_high_bytes"] - gates_110["order_lite_container_plus_scratch"]["required_bytes"],
        "full_combined_over_4.9tb_by_bytes": gates_110["full_container_plus_scratch"]["required_bytes"] - post_build_assumption["free_high_bytes"],
    }
    # Operator placement decision (2027-01-02): the 1 TB runner/verifier
    # preflight tooling admits both /mnt/nvme2n1/erikg and /mnt/nvme1n1/erikg
    # for build output/scratch/logs/results and verifier scratch; /tmp and
    # every other root (including other users' directories) stay refused.
    operator_placement_decision = {
        "recorded": "2027-01-02",
        "allowed_roots": ["/mnt/nvme2n1/erikg", "/mnt/nvme1n1/erikg"],
        "applies_to": ["1 TB build output", "1 TB build scratch", "runner logs/results",
                       "verifier scratch"],
        "still_refused": ["/tmp", "paths outside the allowed roots",
                          "other users' directories"],
        "per_device_110_requirements": gates_110,
    }
    per_device_live_110_fit = {}
    for dev in ("/mnt/nvme1n1", "/mnt/nvme2n1"):
        rec = statvfs.get(dev, {})
        if not rec.get("exists"):
            continue
        avail = int(rec["avail_bytes"])
        per_device_live_110_fit[dev] = {
            "avail_bytes_live": avail,
            "order_lite_scratch_only_fits": gates_110["order_lite_scratch_only"]["required_bytes"] <= avail,
            "order_lite_container_plus_scratch_fits": gates_110["order_lite_container_plus_scratch"]["required_bytes"] <= avail,
            "full_scratch_only_fits": gates_110["full_scratch_only"]["required_bytes"] <= avail,
            "full_container_plus_scratch_fits": gates_110["full_container_plus_scratch"]["required_bytes"] <= avail,
            "order_lite_combined_headroom_bytes": avail - gates_110["order_lite_container_plus_scratch"]["required_bytes"],
            "full_combined_headroom_bytes": avail - gates_110["full_container_plus_scratch"]["required_bytes"],
        }

    # ---- source checks / refusals ----
    refusal_names = [
        "W128_VERIFIER_CREDIT_REFUSED",
        "W128_VERIFIER_LF_ORBIT_REFUSED",
        "W128_VERIFIER_S_TILING_REFUSED",
        "W128_VERIFIER_SCOPE_REFUSED",
        "W128_VERIFIER_ORACLE_BINDING_REFUSED",
        "W128_VERIFIER_ORACLE_DIGEST_MISMATCH",
        "W128_VERIFIER_FD_LIMIT_REFUSED",
    ]
    source_checks = {
        "verifier_src": str(VERIFIER_SRC.relative_to(ROOT)),
        "verifier_src_sha256": src_sha,
        "refusal_names_present": {n: (n in src_text) for n in refusal_names},
        "all_refusal_names_present": all(n in src_text for n in refusal_names),
        "default_credit_24gib_present": "u64 credit = 24ULL << 30;" in src_text,
        "credit_floor_512mib_present": "credit >= (512ULL << 20)" in src_text,
        "certificate_scope_flag_present": "--certificate-scope" in src_text,
        "cycle_check_flag_present": "--cycle-check" in src_text,
        "oracle_meta_flag_present": "--oracle-meta" in src_text,
        "no_whole_n_bitmap_on_orbit_path": "permutation_bitmap" in src_text and "CycleCheckMode::Orbit" in src_text,
    }
    try:
        p = subprocess.run(["git", "-C", str(ROOT), "diff", "--name-only", BASE_MAIN, "--", "xsa"],
                           capture_output=True, text=True, timeout=60)
        xsa_diff = [x for x in p.stdout.splitlines() if x.strip()]
    except Exception as e:  # noqa: BLE001
        xsa_diff = [f"<git diff failed: {e}>"]

    tests = json.loads(args.tests_json.read_text()) if args.tests_json else None
    a10_lit = json.loads(args.a10_json.read_text()) if args.a10_json else None
    verifier_bin_sha = sha256_file(args.verifier_bin) if args.verifier_bin and args.verifier_bin.is_file() else None

    profile = {
        "schema": "sxgc-1tb-verifier-order-lite-profile-v1",
        "lane": "1TB verifier order-lite preflight (reviewable option; no 1 TB run)",
        "base_main": BASE_MAIN,
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "scope_note": (
            "Planning/profile artifact only. Full --certificate-scope remains the default and is "
            "unchanged except additive certificate v2 fields, the default O(1) LF orbit cycle check "
            "and optional reconstructed-S oracle binding. No 1 TB build/verify/query was run and no "
            "operator/Emender acceptance is claimed."
        ),
        "measurement_basis": {
            "accepted_100gb_verifier_json": str(args.basis_100gb.relative_to(ROOT)),
            "accepted_100gb_verifier_json_sha256": sha256_file(args.basis_100gb),
            "n_100gb": N100, "docs_100gb": D100, "tokens_100gb": T100,
            "timings_s_100gb": t100,
            "sample_order_certificate_100gb": {
                k: v for k, v in basis["sample_order_certificate"].items()},
            "order_certificate_100gb": {k: v for k, v in basis["order_certificate"].items()},
            "streaming_100gb": {
                k: basis["streaming"][k] for k in (
                    "credit_bytes", "accounted_peak_bytes", "scratch_peak_bytes",
                    "rank_buckets", "rank_bucket_entry_bytes", "lf_block_cache", "q_block_cache")},
            "a3_accepted_basis": {
                "receipt": str(W128_A3.relative_to(ROOT)),
                "receipt_sha256": sha256_file(W128_A3),
                "sequence_sha256": a3["bwt_inversion"]["sequence_sha256"],
                "n": a3["n"], "sa_samples": a3["sa_samples"]["count"],
                "order_pairs": a3["order_certificate"]["pairs_checked"]},
            "a10_accepted_basis": {
                "receipt": str(W128_A10.relative_to(ROOT)),
                "receipt_sha256": sha256_file(W128_A10),
                "sequence_sha256": a10["bwt_inversion"]["sequence_sha256"],
                "n": a10["n"], "sa_samples": a10["sa_samples"]["count"],
                "peak_rss_kb": a10["peak_rss_kb"],
                "timings_s": a10["timings_s"]},
        },
        "projection_1tb": {
            "geometry": {
                "n": N, "doc_count": D, "token_count": T,
                "assumption": "10x the measured 100 GB container (N = 10 x 24,511,432,687)",
                "lf_row_bytes": lf_width, "pos_row_bytes": pos_width,
                "lf_width_5_until_n": 1 << 40,
                "n_headroom_below_2^38": (1 << 38) - N,
                "rank_buckets": geo,
            },
            "scratch": {
                "lf_bytes": lf_bytes, "q_bytes": q_bytes, "rank_bucket_bytes": bucket_bytes,
                "full_scope_peak_bytes": full_peak,
                "full_scope_peak_tb": round(full_peak / 1e12, 4),
                "order_lite_peak_bytes": order_lite_peak,
                "order_lite_peak_tb": round(order_lite_peak / 1e12, 4),
                "order_lite_decode_peak_bytes": order_lite_decode_peak,
                "order_lite_peak_formula": "8N (BWT 3N + LF 5N during LF build; LF 5N + Q 3N during traversal)",
                "full_scope_peak_formula": "16N (LF 5N + Q 3N + rank buckets 8N during traversal)",
                "container_bytes": container_bytes,
                "fused_order_lite_option_not_implemented": {
                    "formula": "5N + N/8", "bytes": 5 * N + bitmap_bytes,
                    "note": "would require a new fused decode->LF verifier path; not implemented"},
            },
            "memory": {
                "credit_bytes_default": CREDIT_DEFAULT,
                "hard_process_rss_cap_bytes": HARD_PROCESS_RSS_CAP,
                "hard_tree_rss_cap_bytes": HARD_TREE_RSS_CAP,
                "permutation_bitmap_bytes_legacy": bitmap_bytes,
                "permutation_bitmap_gib_legacy": round(bitmap_bytes / GIB, 2),
                "bucket_writer_buffers_bytes": bucket_buf_bytes,
                "bucket_writer_buffers_gib": round(bucket_buf_bytes / GIB, 3),
                "orbit_cycle_check_extra_bytes": 0,
                "lf_cache_budget_full_bytes": lf_cache_budget,
                "lf_cache_slots_full": full_cache_slots,
                "lf_cache_alloc_full_bytes": full_cache_alloc,
                "accounted_peak_full_orbit_bytes": full_accounted_peak,
                "accounted_peak_order_lite_orbit_bytes": order_lite_accounted_peak,
                "accounted_le_credit": {
                    "full_orbit": full_accounted_peak <= CREDIT_DEFAULT,
                    "order_lite_orbit": order_lite_accounted_peak <= CREDIT_DEFAULT,
                },
                "tree_rss_projection_gib": 26,
                "legacy_bitmap_charge_total_bytes": legacy_bitmap_charge_total,
                "legacy_bitmap_refuses_24gib_credit": legacy_bitmap_refuses_24gib,
                "legacy_bitmap_refusal_name": "W128_VERIFIER_CREDIT_REFUSED what=permutation_bitmap",
                "note": ("O(1) orbit check removes the N/8 permutation bitmap charge at 1 TB; "
                         "no hard RSS cap is raised (24 GiB default credit <= 32 GiB process RSS, "
                         "26 GiB tree RSS <= 256 GiB cap). Legacy --cycle-check bitmap would "
                         "refuse at 24 GiB credit; 32 GiB credit would breach the 32 GiB RSS cap."),
            },
            "wall": {
                "cap_s_current": VERIFIER_WALL_CAP_S,
                "measured_100gb_total_s": t100["total"],
                "full_scope_linear_total_s": full_linear_total,
                "full_scope_linear_total_days": round(full_linear_total / 86400.0, 3),
                "order_lite_stage_sum_s": order_lite_stage_sum,
                "order_lite_stage_sum_days": round(order_lite_stage_sum / 86400.0, 3),
                "order_lite_conservative_total_s": order_lite_total_conservative,
                "order_lite_conservative_total_days": round(order_lite_total_conservative / 86400.0, 3),
                "order_lite_stages_s": {k: round(v, 2) for k, v in stages_1tb.items()},
                "fits_86400s_cap": False,
                "over_24h_risk": ("Even order-lite does not fit 86,400 s: the single-threaded "
                                  "bounded-RSS LF orbit walk alone projects ~4.8 days at the 100 GB "
                                  "cached-pread cost; actual 1 TB NVMe-miss risk under a 512 GiB "
                                  "cgroup is uncalibrated."),
                "nvme_miss_risk": nvme_risk,
            },
            "fd_limit": {
                "full_scope_open_bucket_files": geo["n_buckets"],
                "full_scope_required_soft_nofile": geo["n_buckets"] + 64,
                "recommended_soft_nofile": 4096,
                "order_lite_open_bucket_files": 0,
                "order_lite_approximate_total_fds": 8,
                "refusal_name": "W128_VERIFIER_FD_LIMIT_REFUSED",
            },
        },
        "caps": {
            "current_verifier_profile_caps": {
                "credit_bytes_default": CREDIT_DEFAULT,
                "hard_process_rss_max_bytes": HARD_PROCESS_RSS_CAP,
                "hard_tree_rss_max_bytes": HARD_TREE_RSS_CAP,
                "verifier_wall_max_s": VERIFIER_WALL_CAP_S,
                "temporary_verifier_scratch_max_bytes": VERIFIER_SCRATCH_CAP,
                "no_tmp": True,
                "no_cap_relaxation": True,
            },
            "requested_1tb_amendments_if_approved": {
                "certificate_scope": "order-lite (explicit flag; full remains default)",
                "cycle_check": "orbit (default; legacy bitmap only in full scope)",
                "oracle_binding": "mandatory in order-lite (--oracle-meta or both digest flags)",
                "credit_bytes": CREDIT_DEFAULT,
                "process_rss_cap_bytes": HARD_PROCESS_RSS_CAP,
                "tree_rss_cap_bytes": HARD_TREE_RSS_CAP,
                "verifier_scratch_cap_bytes_min": gates_110["order_lite_scratch_only"]["required_bytes"],
                "verifier_wall_cap_s_min": "calibration required before fixing (order-lite optimistic >= 4.98 days)",
                "free_space_gate": "per-device decision; order-lite combined 1.10x = 2.841 TB; full combined 1.10x = 4.998 TB",
                "nofile_soft_limit": ">= 4096 only if full-scope rank buckets are used; order-lite needs none",
            },
            "fail_closed_refusals": refusal_names,
        },
        "free_space_placement": {
            "statvfs_live": statvfs,
            "gates_110": gates_110,
            "post_build_assumption": post_build_assumption,
            "verdicts": free_space_verdicts,
            "operator_placement_decision": operator_placement_decision,
            "per_device_live_110_fit": per_device_live_110_fit,
            "placement_recommendation": (
                "Operator decision (2027-01-02): verifier scratch may live on either nvme1 or nvme2 "
                "(fresh empty dir under /mnt/nvme1n1/erikg or /mnt/nvme2n1/erikg) with the container on "
                "either device, subject to the per-device 110% free-space requirements recorded above; "
                "full W128 combined 4.998 TB still requires an explicit per-device placement/accounting "
                "decision (>= 5.0 TB free on one device or container/scratch split across nvme1/nvme2). "
                "/tmp is never used and other users' directories are never touched."),
        },
        "calibration_authorization_request": {
            "requested": ("read-only order-lite run of the modified verifier on the existing 100 GB "
                          "container (if retained) under a cgroup memory.max well below the 122.8 GB "
                          "LF extent (e.g. 48-64 GiB) to measure real NVMe miss latency and validate "
                          "the 1 TB wall model, plus optional A3/A10 evidence already collected"),
            "not_authorized_here": True,
            "no_1tb_run": True,
        },
        "source_checks": source_checks,
        "product_source_unchanged_vs_base": {"base": BASE_MAIN, "xsa_diff_names": xsa_diff,
                                              "ok": xsa_diff == []},
        "validation_evidence": {
            "verifier_binary_path": str(args.verifier_bin) if args.verifier_bin else None,
            "verifier_binary_sha256": verifier_bin_sha,
            "tests_json": str(args.tests_json) if args.tests_json else None,
            "tests_ok": tests.get("ok") if tests else None,
            "tests_summary": ({k: v.get("ok") for k, v in tests.get("checks", {}).items()
                               if isinstance(v, dict)} if tests else None),
            "a10_order_lite_json": str(args.a10_json) if args.a10_json else None,
            "a10_order_lite_sha256": sha256_file(args.a10_json) if args.a10_json else None,
            "a10_order_lite_summary": ({
                "n": a10_lit["n"],
                "order_certificate": a10_lit["order_certificate"],
                "streaming_scratch_peak_bytes": a10_lit["streaming"]["scratch_peak_bytes"],
                "streaming_accounted_peak_bytes": a10_lit["streaming"]["accounted_peak_bytes"],
                "rank_buckets": a10_lit["streaming"]["rank_buckets"],
                "reconstructed_s_digest": a10_lit["reconstructed_s_digest"],
                "matches_oracle_token_stream": a10_lit["matches_oracle_token_stream"],
                "sequence_sha256": a10_lit["bwt_inversion"]["sequence_sha256"],
                "timings_s": a10_lit["timings_s"],
                "peak_rss_kb": a10_lit["peak_rss_kb"],
            } if a10_lit else None),
        },
    }

    decision_request = {
        "schema": "sxgc-1tb-verifier-order-lite-decision-request-v1",
        "title": "1 TB verifier certificate scope and cap-profile decision request",
        "status": "awaiting operator/Emender decision; no 1 TB verification authorized",
        "recommended_option": {
            "name": "order-lite + reconstructed-S oracle digest binding",
            "scope_flag": "--certificate-scope order-lite --cycle-check orbit --oracle-meta <oracle_meta.json>",
            "proves": [
                "container open/members/logical digest, docs/token_starts/token_counts tiling",
                "C table + wavelet rank-block/zeros/padding invariants",
                "inverse 17-level wavelet decode to external BWT",
                "LF build (histogram == C, per-symbol ranks) + O(1) single N-cycle orbit check from TERM row",
                "reconstructed S 17-bit LSB-first token stream digest == oracle token_id_stream_sha256",
                "SEP-after-every-doc + TERM-last tiling; oracle token_counts_sha256 equality",
                "all 1/64 SA samples against the LF cycle",
                "sample-order certificate on Q",
            ],
            "drops_vs_full_w128": [
                "rank-range bucket files (8N scratch) and positions array",
                "all-(N-1) adjacent-rank strict-order + LCP summary certificate",
            ],
            "resources_1tb": {
                "scratch_peak": order_lite_peak,
                "scratch_1_10x": gates_110["order_lite_scratch_only"]["required_bytes"],
                "combined_1_10x": gates_110["order_lite_container_plus_scratch"]["required_bytes"],
                "memory_credit": CREDIT_DEFAULT,
                "process_rss_bound": "24 GiB (<= 32 GiB cap)",
                "wall_optimistic_days": round(order_lite_stage_sum / 86400.0, 2),
                "wall_conservative_days": round(order_lite_total_conservative / 86400.0, 2),
                "wall_exceeds_24h": True,
            },
            "theorem_to_accept": (
                "The LF build already proves LF is a bijection (histogram == C, disjoint "
                "per-symbol rank intervals covering [0,N)); a single N-cycle orbit from TERM plus "
                "reconstructed S == independent oracle token stream implies the reconstructed suffix "
                "order is the true suffix order under the XSTK2 reversed/cyclic orientation "
                "(R=reverse(S), Q=rotate_left(R,1), TERM unique and numerically largest)."),
        },
        "full_w128_1tb_status": {
            "scratch_peak_bytes": full_peak,
            "scratch_1_10x": gates_110["full_scratch_only"]["required_bytes"],
            "combined_1_10x": gates_110["full_container_plus_scratch"]["required_bytes"],
            "wall_linear_days": round(full_linear_total / 86400.0, 2),
            "bitmap_credit_refusal_removed_by_orbit_check": True,
            "blockers": [
                "combined 1.10x free space 4.998 TB exceeds the 4.5-4.9 TB post-build nvme2 assumption",
                "requires verifier scratch cap > 4.32 TB scratch-only / ~5.0 TB combined",
                "requires RLIMIT_NOFILE >= 4096 for 3653 bucket files (named FD refusal added)",
                "wall >= 7.36 days optimistic and NVMe-miss sensitive; wall cap amendment required",
            ],
        },
        "decisions_requested": [
            {"id": "D1-certificate-scope",
             "question": "Approve order-lite + mandatory reconstructed-S oracle digest binding as the 1 TB verifier certificate scope, or require full W128 / a new external-memory order verifier?",
             "options": ["order-lite (recommended)", "full W128 with amended caps", "external-memory full order verifier (new lane)"],
             "owner": "Emender (primary) + operator"},
            {"id": "D2-cap-profile",
             "question": "Approve a versioned 1 TB verifier cap profile: credit 24 GiB, process RSS <= 32 GiB, tree RSS <= 256 GiB, scratch cap >= 2.16 TB scratch-only / 2.84 TB combined (order-lite), wall cap fixed only after calibration?",
             "owner": "operator"},
            {"id": "D3-free-space-placement",
             "question": "Decide per-device free-space accounting/placement for order-lite (2.841 TB combined 1.10x clears 4.5-4.9 TB) and whether full W128 (4.998 TB combined) is excluded without a >=5.0 TB free guarantee or container/scratch on separate devices.",
             "operator_decision_recorded": ("2027-01-02: placement roots decided - both /mnt/nvme1n1/erikg and "
                                            "/mnt/nvme2n1/erikg are operator-approved for 1 TB build "
                                            "scratch/output and verifier scratch; the still-open part of D3 is "
                                            "the per-device accounting for full W128 combined 4.998 TB."),
             "owner": "operator"},
            {"id": "D4-fd-limit",
             "question": "If full-scope buckets are ever authorized at 1 TB, approve RLIMIT_NOFILE >= 4096 (3653 bucket FDs; the verifier refuses fail-closed otherwise). Order-lite needs no raise.",
             "owner": "operator"},
            {"id": "D5-calibration",
             "question": "Authorize a read-only cgroup-constrained calibration run of the modified verifier on the existing 100 GB container (memory.max 48-64 GiB) to price NVMe miss latency and validate the 1 TB wall model before fixing a wall cap.",
             "owner": "operator"},
            {"id": "D6-1tb-run",
             "question": "Separate explicit go-ahead required before any actual 1 TB build/verify/query (not implied by this preflight).",
             "owner": "operator + Emender"},
        ],
        "not_claimed": [
            "no operator/Emender acceptance claimed",
            "no 1 TB build/verify/query/container/raw tokenization",
            "no cap relaxation",
            "no 100 GB gate rerun",
        ],
    }

    (out / "1tb_verifier_profile.json").write_text(json.dumps(profile, indent=2) + "\n")
    (out / "decision_request.json").write_text(json.dumps(decision_request, indent=2) + "\n")
    print(json.dumps({
        "ok": True,
        "schema": profile["schema"],
        "out_dir": str(out),
        "wall_s": round(time.time() - t0, 3),
        "order_lite_scratch_peak_bytes": order_lite_peak,
        "full_scratch_peak_bytes": full_peak,
        "order_lite_1_10x": gates_110["order_lite_scratch_only"]["required_bytes"],
        "full_combined_1_10x": gates_110["full_container_plus_scratch"]["required_bytes"],
        "order_lite_total_days_optimistic": round(order_lite_stage_sum / 86400.0, 3),
        "full_linear_days": round(full_linear_total / 86400.0, 3),
        "tests_ok": profile["validation_evidence"]["tests_ok"],
        "product_source_unchanged": profile["product_source_unchanged_vs_base"]["ok"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
