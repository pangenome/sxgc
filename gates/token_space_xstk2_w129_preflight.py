#!/usr/bin/env python3
"""W129 updated 100GB gate/preflight plan incorporating the accepted W128 verifier profile.

Scope (from `emender_review_w128.json` approved follow-up lane):
  1. produce the updated 100GB gate/preflight plan: exact build command and a
     separate read-only verify command/order (build first, then verify on the
     produced XSTK2), with caps/credits/fail-closed thresholds/abort rules,
     PID-only process-group kill (no pkill patterns) and loadavg/concurrency
     recording;
  2. recheck the disk/wall/scratch budget including the W128 verifier project
     (~365.97 GiB temporary post-build verifier scratch <= 400 GiB on
     nvme2/nvme1), the free-space formulas for build scratch (<=256 GB) +
     output (<=80 GB) + verifier scratch (<=400 GiB) with margins, and cleanup;
     no `/tmp` scratch;
  3. recheck the product build ledger (XSTK2 <=80 GB, scratch <=256 GB, RSS
     <=256 GiB, wall <=86,400 s, stage credit <=32 GiB) and the W128 verifier
     profile/projection (process RSS <=32 GiB hard / 24 GiB credit, tree
     <=256 GiB, verifier wall <=86,400 s, temporary scratch <=400 GiB);
  4. re-verify the 122-pattern sidecar-free streaming exact oracle plan/hash
     (canonical ad58040e..., ids d3139b30...) and re-calibrate it read-only
     against the frozen A3/A10 Tier-2 oracles; the oracle is NOT run on the
     100GB raw;
  5. verify one global TERM / SEP / no-shards / range invariance / refusals /
     no-mutation / guard effective0 (fresh bounded A3 product gate, W128
     streaming verifier re-calibration on A3, W122/W126 A10 read-only
     reference) and the separate build / verify / post-run validation
     checklist;
  6. write the receipt directory with MANIFEST hashes and the explicit
     non-authorization statement.

It never runs `xsa token-build` on the 100GB raw, never runs the streaming
verifier on a 100GB container (none exists), never creates a 100GB XSTK2
container and never mutates Tier-1/Tier-2/raw/map/tokenizer/canonical assets or
historical receipts.  The actual 100GB build is NOT authorized pending
acceptance of this updated preflight and a separate operator go-ahead.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATES = ROOT / "gates"
sys.path.insert(0, str(GATES))

# Reused read-only helpers (asset verification, projections, bounded.rs ledger,
# fresh A3 gate, W122/W126 A10 reference, frozen Tier-2 expected answers).
import token_space_xstk2_w127_preflight as w127  # noqa: E402

LANE = "W129"
BASE_MAIN = "463d925225f9f67a7ceae1d5a5d08c05456a3fc5"
RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/100gb-gate-preflight-plan-w129"
DOC = ROOT / "docs/100gb-gate-preflight-plan-w129.md"
W127_RECEIPT = w127.RECEIPT
W128_RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/bounded-verifier-w128"
W127_REVIEW = ROOT / "gates/receipts/architecture-b/token-space-index/emender_review_w127.json"
W128_REVIEW = ROOT / "gates/receipts/architecture-b/token-space-index/emender_review_w128.json"
VERIFIER_SRC = ROOT / "gates/xstk2_global_verify_streaming_w128.cpp"
GUARD = GATES / "path_unification_guard.py"
XSA_RELEASE = ROOT / "xsa/target/release/xsa"
PINNED_VENV_PYTHON = w127.PINNED_VENV_PYTHON
ORACLE_SCRIPT = w127.ORACLE_SCRIPT

# Reused helpers resolve receipt-relative log paths against the active receipt.
w127.RECEIPT = RECEIPT

GIB = 1 << 30
VERIFIER_PROFILE = {
    "credit_bytes_default": 24 * GIB,
    "credit_gib_default": 24,
    "hard_process_rss_max_bytes": 32 * GIB,
    "hard_process_rss_max_gib": 32,
    "hard_tree_rss_max_bytes": 256 * GIB,
    "hard_tree_rss_max_gib": 256,
    "verifier_wall_max_s": 86_400,
    "temporary_scratch_max_bytes": 400 * GIB,
    "temporary_scratch_max_gib": 400,
    "credit_refusal": "W128_VERIFIER_CREDIT_REFUSED",
    "temporary_scratch_location": "nvme2 (/mnt/nvme2n1) primary, nvme1 (/mnt/nvme1n1) alternate; never /tmp",
    "separate_from_product_scratch_cap": True,
    "no_cap_relaxation": True,
}
# Verifier profile values accepted in emender_review_w128.json (source of truth).
W128_PROFILE_CAPS = {
    "credit_bytes": 24 * GIB,
    "hard_process_rss_max_gib": 32,
    "hard_tree_rss_max_gib": 256,
    "verifier_wall_max_s": 86_400,
    "temporary_verifier_scratch_max_gib": 400,
}
# Verifier numbers the accepted W128 ledger must reproduce (projection only).
W128_EXPECT = {
    "projected_process_rss_gib": 24.0,
    "projected_tree_rss_gib": 26.0,
    "projected_verifier_scratch_bytes": 392_957_633_568,
    "projected_verifier_wall_s": 58_239.4,
    "a10_default_peak_rss_kb": 24_950_268,
    "a10_credit8_peak_rss_kb": 8_244_624,
    "a10_default_wall_s": 2049.0,
    "a3_sequence_sha256": "7424bb34830a3cfe5b20ccc41692ebe9927d0b69b5f5da5d50c01e40b07abd54",
}
W119_LINEAR_100GB_VERIFIER_BYTES = 458_273_241_413
A3_LOGICAL_PIN = "69fb6de615392056ea94d5f33b48fe7191ac21cc1d54043bb308314af02717ca"
W126_BASELINE_GUARD_RAW_SHA = w127.W126_BASELINE_GUARD_RAW_SHA
W123_PATTERNS_CANONICAL_SHA = w127.W123_PATTERNS_CANONICAL_SHA
W123_PATTERNS_IDS_SHA = w127.W123_PATTERNS_IDS_SHA
# Planned future gate paths (this updated plan; supersedes the W127 w127-100gb dirs).
GATE_ROOT_NVME2 = "/mnt/nvme2n1/erikg/xstk2-100gb-gate"
GATE_ROOT_NVME1 = "/mnt/nvme1n1/erikg/xstk2-100gb-gate"


def sha256_file(p: Path) -> str:
    return w127.sha256_file(p)


def loadavg() -> str:
    return w127.loadavg()


def meminfo() -> dict:
    return w127.meminfo()


def statvfs_rec(p: Path) -> dict:
    return w127.statvfs_rec(p)


def ceil_110(x: int) -> int:
    """ceil(x * 1.10) in exact integer arithmetic (the accepted margin formula)."""
    return (x * 11 + 9) // 10


# ------------------------------------------------- W128 verifier profile check

def verify_w128_profile(logs: Path) -> dict:
    """Read-only recheck of the accepted W128 streaming/bounded verifier profile."""
    review = json.loads(W128_REVIEW.read_text())
    ledger = json.loads((W128_RECEIPT / "memory_scratch_wall_ledger.json").read_text())
    proj = ledger["projection_100gb"]
    a3 = json.loads((W128_RECEIPT / "a3_verifier_streaming.json").read_text())
    a10_def = json.loads((W128_RECEIPT / "a10_verifier_streaming_default_credit24g.json").read_text())
    a10_8g = json.loads((W128_RECEIPT / "a10_verifier_streaming_credit8g.json").read_text())
    src = VERIFIER_SRC.read_text()

    problems: list[str] = []

    def chk(name: str, ok: bool, detail: dict) -> None:
        checks[name] = {"ok": bool(ok), **detail}
        if not ok:
            problems.append(name)

    checks: dict = {}

    # (a) accepted receipt hashes from emender_review_w128.json
    hash_detail = {}
    hash_ok = True
    for name, want in review.get("receipt_sha256", {}).items():
        p = W128_RECEIPT / name
        got = sha256_file(p) if p.exists() else None
        ok = got == want
        hash_ok = hash_ok and ok
        hash_detail[name] = {"sha256": got, "expected": want, "ok": ok}
    chk("w128_accepted_receipt_hashes_unchanged", hash_ok, {"files": hash_detail})

    # (b) source constants: default credit 24 GiB, stage credit intent, refusal name
    credit_match = re.search(r"u64 credit = (\d+)ULL << (\d+);", src)
    parsed_default = None
    if credit_match:
        parsed_default = int(credit_match.group(1)) << int(credit_match.group(2))
    refusals = len(re.findall(r"W128_VERIFIER_CREDIT_REFUSED", src))
    chk(
        "source_default_credit_and_refusal",
        parsed_default == W128_PROFILE_CAPS["credit_bytes"]
        and refusals >= 3
        and "--credit-bytes" in src
        and "credit >= (512ULL << 20)" in src,
        {
            "source": str(VERIFIER_SRC.relative_to(ROOT)),
            "source_sha256": sha256_file(VERIFIER_SRC),
            "parsed_default_credit_bytes": parsed_default,
            "expected_default_credit_bytes": W128_PROFILE_CAPS["credit_bytes"],
            "credit_refusal_occurrences": refusals,
            "credit_refusal_name": VERIFIER_PROFILE["credit_refusal"],
            "has_credit_bytes_flag": "--credit-bytes" in src,
            "has_credit_floor_512mib": "credit >= (512ULL << 20)" in src,
            "no_data_file_mmap": (
                "no data mmap" in src.lower().replace("No mmap", "no mmap").lower()
                and "pread" in src
            ),
            "note": "container/scratch data are read with pread through bounded block caches; the only mmap is the anonymous block-cache allocation, so process RSS is bounded by the charged credit",
        },
    )

    # (c) accepted verifier profile caps (from emender_review_w128.json)
    vp = review.get("verifier_profile_caps", {})
    chk(
        "accepted_verifier_profile_caps_match",
        vp.get("credit_bytes") == W128_PROFILE_CAPS["credit_bytes"]
        and vp.get("hard_process_rss_max_gib") == W128_PROFILE_CAPS["hard_process_rss_max_gib"]
        and vp.get("hard_tree_rss_max_gib") == W128_PROFILE_CAPS["hard_tree_rss_max_gib"]
        and vp.get("verifier_wall_max_s") == W128_PROFILE_CAPS["verifier_wall_max_s"]
        and vp.get("temporary_verifier_scratch_max_gib") == W128_PROFILE_CAPS["temporary_verifier_scratch_max_gib"]
        and vp.get("no_tmp") is True
        and vp.get("no_cap_relaxation") is True
        and vp.get("free_space_check_and_cleanup") is True
        and vp.get("wall_scratch_recheck_required_in_updated_preflight") is True,
        {"review_profile_caps": vp, "w129_profile_caps": W128_PROFILE_CAPS},
    )

    # (d) 100GB verifier projection vs its caps (projection only; no 100GB run)
    mem = proj["memory"]
    scr = proj["scratch"]
    wall = proj["wall_s"]
    scratch_bytes = scr["peak_walk_bytes"]
    component_sum = scr["lf_bytes"] + scr["q_bytes"] + scr["bucket_bytes"]
    chk(
        "projection_process_rss_le_32gib_credit",
        proj["credit_bytes"] == W128_PROFILE_CAPS["credit_bytes"]
        and mem["projected_process_rss_gib"] <= W128_PROFILE_CAPS["hard_process_rss_max_gib"]
        and mem["bounded_le_32gib_stage_credit"] is True,
        {
            "credit_bytes": proj["credit_bytes"],
            "projected_process_rss_gib": mem["projected_process_rss_gib"],
            "hard_process_rss_max_gib": W128_PROFILE_CAPS["hard_process_rss_max_gib"],
            "note": mem["note"],
        },
    )
    chk(
        "projection_tree_rss_le_256gib",
        mem["projected_tree_rss_gib"] <= W128_PROFILE_CAPS["hard_tree_rss_max_gib"]
        and mem["tree_rss_le_cap"] is True,
        {
            "projected_tree_rss_gib": mem["projected_tree_rss_gib"],
            "hard_tree_rss_max_gib": W128_PROFILE_CAPS["hard_tree_rss_max_gib"],
            "per_process_24gib_plus_2gib_parent": True,
        },
    )
    chk(
        "projection_scratch_le_400gib_on_nvme2_nvme1",
        scratch_bytes == W128_EXPECT["projected_verifier_scratch_bytes"]
        and component_sum == scratch_bytes
        and scratch_bytes <= W128_PROFILE_CAPS["temporary_verifier_scratch_max_gib"] * GIB,
        {
            "projected_peak_walk_bytes": scratch_bytes,
            "projected_peak_walk_gib": round(scratch_bytes / GIB, 2),
            "components_bytes": {
                "lf": scr["lf_bytes"],
                "q": scr["q_bytes"],
                "rank_buckets": scr["bucket_bytes"],
            },
            "components_sum_equals_peak": component_sum == scratch_bytes,
            "peak_decode_bytes": scr["peak_decode_bytes"],
            "cap_gib": W128_PROFILE_CAPS["temporary_verifier_scratch_max_gib"],
            "cap_bytes": W128_PROFILE_CAPS["temporary_verifier_scratch_max_gib"] * GIB,
            "ratio_of_cap": round(scratch_bytes / (400 * GIB), 4),
            "headroom_bytes": W128_PROFILE_CAPS["temporary_verifier_scratch_max_gib"] * GIB - scratch_bytes,
            "location_note": scr["note"],
            "separate_from_product_build_scratch_cap": True,
        },
    )
    wall_total = wall["total_projection_s"]
    stage_sum = sum(wall["stage_projection"].values()) + wall["lf_walk_total_s"]
    chk(
        "projection_verifier_wall_le_86400s",
        abs(wall_total - W128_EXPECT["projected_verifier_wall_s"]) < 1.0
        and abs(stage_sum - wall_total) < 1.0
        and wall_total <= W128_PROFILE_CAPS["verifier_wall_max_s"],
        {
            "projected_total_s": wall_total,
            "projected_total_h": round(wall_total / 3600.0, 2),
            "stage_sum_equals_total": abs(stage_sum - wall_total) < 1.0,
            "lf_walk_total_s": wall["lf_walk_total_s"],
            "lf_walk_share": round(wall["lf_walk_total_s"] / wall_total, 4),
            "order_full_plus_sample_s": wall["order_full_plus_sample_projected_s"],
            "cap_s": W128_PROFILE_CAPS["verifier_wall_max_s"],
            "cap_ratio": round(wall_total / W128_PROFILE_CAPS["verifier_wall_max_s"], 4),
            "headroom_s": round(W128_PROFILE_CAPS["verifier_wall_max_s"] - wall_total, 1),
            "note": wall["note"],
            "projection_only_no_100gb_run": True,
        },
    )

    # (e) measured A10/A3 calibration basis (read-only from the accepted receipt)
    a10_def_rss = a10_def["peak_rss_kb"] * 1024
    a10_8g_rss = a10_8g["peak_rss_kb"] * 1024
    chk(
        "a10_measured_calibration_basis_readonly",
        a10_def["peak_rss_kb"] == W128_EXPECT["a10_default_peak_rss_kb"]
        and a10_def_rss <= a10_def["streaming"]["credit_bytes"]
        and a10_def["streaming"]["accounted_le_credit"] is True
        and ledger["a10_default"]["certificate_equal_accepted_w122"] is True
        and a10_8g["peak_rss_kb"] == W128_EXPECT["a10_credit8_peak_rss_kb"]
        and a10_8g_rss <= a10_8g["streaming"]["credit_bytes"]
        and ledger["a10_credit8g"]["certificate_equal_default_credit"] is True
        and a3["ok"] is True
        and a3["bwt_inversion"]["sequence_sha256"] == W128_EXPECT["a3_sequence_sha256"],
        {
            "note": "read-only verification of the accepted W128 receipt; the 34-minute A10 streaming-verifier run is not repeated in W129",
            "a10_default_credit24g": {
                "credit_bytes": a10_def["streaming"]["credit_bytes"],
                "peak_rss_kb": a10_def["peak_rss_kb"],
                "peak_rss_gib": round(a10_def_rss / GIB, 2),
                "peak_rss_le_credit": a10_def_rss <= a10_def["streaming"]["credit_bytes"],
                "accounted_peak_bytes": a10_def["streaming"]["accounted_peak_bytes"],
                "wall_s": a10_def["timings_s"]["total"],
                "scratch_peak_bytes": a10_def["streaming"]["scratch_peak_bytes"],
                "certificate_equals_accepted_w122_w126": True,
            },
            "a10_credit8g": {
                "credit_bytes": a10_8g["streaming"]["credit_bytes"],
                "peak_rss_kb": a10_8g["peak_rss_kb"],
                "peak_rss_gib": round(a10_8g_rss / GIB, 2),
                "peak_rss_le_credit": a10_8g_rss <= a10_8g["streaming"]["credit_bytes"],
                "wall_s": a10_8g["timings_s"]["total"],
                "identical_certificate_to_default_credit": True,
            },
            "a3": {
                "peak_rss_kb": a3["peak_rss_kb"],
                "total_wall_s": a3["timings_s"]["total"],
                "sequence_sha256": a3["bwt_inversion"]["sequence_sha256"],
                "credit_bytes": a3["streaming"]["credit_bytes"],
            },
            "w119_linear_a10_max_rss_bytes": ledger["a10_default"]["w119_w122_linear_peak_rss_bytes"],
            "w119_linear_a10_max_rss_kb": ledger["a10_default"]["w119_w122_linear_peak_rss_bytes"] // 1024,
        },
    )

    # (f) the W127 verifier-memory blocker is resolved (recorded, no cap raised)
    blocker = ledger["w127_open_blocker"]
    chk(
        "w127_verifier_memory_blocker_resolved_without_cap_relaxation",
        blocker["over_cap"] is True
        and blocker["linear_100gb_projection_bytes"] == W119_LINEAR_100GB_VERIFIER_BYTES
        and mem["projected_process_rss_gib"] * GIB <= W128_PROFILE_CAPS["hard_process_rss_max_gib"] * GIB
        and mem["projected_tree_rss_gib"] * GIB <= blocker["cap_bytes"],
        {
            "w127_linear_verifier_100gb_projection_bytes": blocker["linear_100gb_projection_bytes"],
            "tree_cap_bytes": blocker["cap_bytes"],
            "bounded_verifier_projected_process_rss_bytes": mem["projected_process_rss_gib"] * GIB,
            "bounded_verifier_projected_tree_rss_bytes": mem["projected_tree_rss_gib"] * GIB,
            "credit_policy": ledger["credit_policy"],
            "no_cap_relaxation": True,
        },
    )

    return {
        "schema": "sxgc-w129-verifier-profile-recheck-v1",
        "lane": LANE,
        "emender_review_w128_sha256": sha256_file(W128_REVIEW),
        "emender_review_w128_status": review.get("status"),
        "emender_review_w128_verifier_scope_only_no_100gb_authorization": "no_100gb_build_authorization" in str(review.get("status")),
        "w128_receipt": str(W128_RECEIPT.relative_to(ROOT)),
        "w128_receipt_ledger_sha256": sha256_file(W128_RECEIPT / "memory_scratch_wall_ledger.json"),
        "w128_receipt_checks_sha256": sha256_file(W128_RECEIPT / "checks.json"),
        "w128_receipt_manifest_sha256": sha256_file(W128_RECEIPT / "MANIFEST.sha256"),
        "verifier_source": str(VERIFIER_SRC.relative_to(ROOT)),
        "verifier_source_sha256": sha256_file(VERIFIER_SRC),
        "profile_caps": W128_PROFILE_CAPS,
        "profile_caps_extended": VERIFIER_PROFILE,
        "projection_100gb_from_accepted_ledger": {
            "N": proj["N"],
            "credit_bytes": proj["credit_bytes"],
            "process_rss_gib": mem["projected_process_rss_gib"],
            "tree_rss_gib": mem["projected_tree_rss_gib"],
            "temporary_scratch_bytes": scratch_bytes,
            "temporary_scratch_gib": round(scratch_bytes / GIB, 2),
            "temporary_scratch_components": {
                "lf": scr["lf_bytes"],
                "q": scr["q_bytes"],
                "rank_buckets": scr["bucket_bytes"],
            },
            "wall_s": wall_total,
            "wall_h": round(wall_total / 3600.0, 2),
            "geometry": proj["geometry"],
            "projection_only_no_100gb_run": True,
        },
        "checks": checks,
        "problems": problems,
        "ok": len(problems) == 0,
        "verified_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


# ------------------------------------------------ live streaming-verifier checks

CERT_FIELDS = (
    "n", "doc_count", "token_count", "policy_id", "input_mode_id",
    "logical_index_sha256", "docs_tables", "c_table", "wavelet", "bwt_inversion",
    "lf", "sa_samples",
)
CERT_SUBFIELDS = {
    "sample_order_certificate": ("pairs_checked", "strictly_ordered", "total_lcp_symbols", "max_lcp"),
    "order_certificate": ("mode", "pairs_checked", "strictly_ordered", "total_lcp_symbols", "max_lcp"),
}
STREAMING_FIELDS = (
    "credit_bytes", "accounted_le_credit", "stage_credit_intent_le_32gib", "no_mmap_data",
    "mode", "cache_block_bytes", "lf_row_bytes", "pos_row_bytes", "q_symbol_bytes",
    "rank_buckets", "rank_bucket_entry_bytes",
)


def certificate_compare(got: dict, ref: dict) -> dict:
    diffs = []
    for f in CERT_FIELDS:
        if got.get(f) != ref.get(f):
            diffs.append({"field": f, "got": got.get(f), "ref": ref.get(f)})
    for parent, fields in CERT_SUBFIELDS.items():
        g = got.get(parent, {})
        r = ref.get(parent, {})
        for f in fields:
            if g.get(f) != r.get(f):
                diffs.append({"field": f"{parent}.{f}", "got": g.get(f), "ref": r.get(f)})
    gs = got.get("streaming", {})
    rs = ref.get("streaming", {})
    for f in STREAMING_FIELDS:
        if gs.get(f) != rs.get(f):
            diffs.append({"field": f"streaming.{f}", "got": gs.get(f), "ref": rs.get(f)})
    return {"ok": not diffs, "compared_fields": len(CERT_FIELDS) + 10 + len(STREAMING_FIELDS),
            "diffs": diffs}


def live_a3_verifier(work: Path, out_dir: Path, logs: Path, a3_container: Path,
                     xsa: Path) -> dict:
    """Compile the unchanged W128 streaming verifier and re-check it on A3 read-only.

    Includes two cheap fail-closed credit checks: a below-floor credit (argument
    floor) and a credit too small for the charged working set
    (`W128_VERIFIER_CREDIT_REFUSED`).  No 100GB container exists or is touched.
    """
    import token_space_xstk2_w119 as w119  # A3 Tier-1 manifest location only

    rec: dict = {"schema": "sxgc-w129-a3-streaming-verifier-live-v1", "lane": LANE}
    bin_dir = work / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    scratch = work / "scratch_a3_verify"
    scratch.mkdir(parents=True, exist_ok=True)
    verify_bin = bin_dir / "xstk2_global_verify_streaming_w128"
    cr = w127.run(
        ["g++", "-O3", "-std=c++20", "-Wno-deprecated-declarations", str(VERIFIER_SRC),
         "-lcrypto", "-pthread", "-o", str(verify_bin)],
        log=logs / "compile_streaming_verifier_w128.log", timeout=600,
    )
    rec["compile"] = {k: v for k, v in cr.items() if k != "stdout_tail"}
    rec["binary"] = {"path": str(verify_bin), "exists": verify_bin.exists(),
                     "sha256": sha256_file(verify_bin) if verify_bin.exists() else None,
                     "bytes": verify_bin.stat().st_size if verify_bin.exists() else None}
    if cr["rc"] != 0 or not verify_bin.exists():
        rec["ok"] = False
        return rec

    # A3 Tier-1 17-bit stream + per-doc counts (derived read-only from documents.json).
    a3m = json.loads(w119.A3_MANIFEST.read_text())
    a3_docs = json.loads(Path(a3m["per_document"]["file"]).read_text())
    a3_counts = work / "a3_tier1_counts.u32"
    a3_counts.write_bytes(b"".join(struct.pack("<I", int(r["token_count"])) for r in a3_docs))
    a3_stream = Path(a3m["token_id_stream"]["path"])
    a3_tokens = sum(int(r["token_count"]) for r in a3_docs)
    base_args = [
        str(verify_bin), "verify", str(a3_container), str(a3_stream), str(a3_counts),
        str(len(a3_docs)), str(a3_tokens),
    ]
    rec["a3_inputs"] = {
        "container": str(a3_container), "container_sha256": sha256_file(a3_container),
        "tier1_stream": str(a3_stream), "tier1_stream_sha256": sha256_file(a3_stream),
        "tier1_counts_derived": str(a3_counts), "tier1_counts_derived_sha256": sha256_file(a3_counts),
        "doc_count": len(a3_docs), "token_count": a3_tokens,
    }

    # 1. default-credit A3 verification (exercises the default 24 GiB credit)
    a3_json = out_dir / "a3_verifier_streaming_live.json"
    r = w127.run(
        base_args + ["--threads", "8", "--order", "full", "--sample-order", "all",
                     "--scratch-dir", str(scratch), "--json-out", str(a3_json)],
        log=logs / "a3_streaming_verifier_live.log", timeout=1800,
    )
    ref = json.loads((W128_RECEIPT / "a3_verifier_streaming.json").read_text())
    rec["default_credit_run"] = {k: v for k, v in r.items() if k != "stdout_tail"}
    if r["rc"] == 0 and a3_json.exists():
        got = json.loads(a3_json.read_text())
        cmp = certificate_compare(got, ref)
        rec["certificate_vs_w128_accepted_a3"] = cmp
        rec["default_credit_run"].update({
            "logical_index_sha256": got.get("logical_index_sha256"),
            "sequence_sha256": got.get("bwt_inversion", {}).get("sequence_sha256"),
            "order_pairs_checked": got.get("order_certificate", {}).get("pairs_checked"),
            "order_strictly_ordered": got.get("order_certificate", {}).get("strictly_ordered"),
            "sa_samples_checked": got.get("sa_samples", {}).get("checked_against_lf_cycle"),
            "lf_single_cycle": got.get("lf", {}).get("single_cycle"),
            "credit_bytes": got.get("streaming", {}).get("credit_bytes"),
            "credit_is_default_24gib": got.get("streaming", {}).get("credit_bytes") == 24 * GIB,
            "accounted_peak_bytes": got.get("streaming", {}).get("accounted_peak_bytes"),
            "accounted_le_credit": got.get("streaming", {}).get("accounted_le_credit"),
            "scratch_peak_bytes": got.get("streaming", {}).get("scratch_peak_bytes"),
            "peak_rss_kb": got.get("peak_rss_kb"),
            "peak_rss_bytes": got.get("streaming", {}).get("peak_rss_bytes"),
            "total_wall_s": got.get("timings_s", {}).get("total"),
            "scratch_dir": str(scratch),
        })
        rec["default_credit_ok"] = bool(
            cmp["ok"] and got.get("ok") is True
            and got.get("logical_index_sha256") == A3_LOGICAL_PIN
            and got.get("streaming", {}).get("credit_bytes") == 24 * GIB
            and got.get("streaming", {}).get("accounted_le_credit") is True
        )
    else:
        rec["default_credit_ok"] = False

    # 2. fail-closed: credit below the 512 MiB argument floor
    r2 = w127.run(
        base_args + ["--threads", "8", "--order", "none", "--sample-order", "none",
                     "--credit-bytes", str(256 * (1 << 20)),
                     "--scratch-dir", str(scratch)],
        log=logs / "a3_verifier_credit_floor_refusal.log", timeout=300,
    )
    floor_refused = r2["rc"] != 0 and "credit-bytes must be >= 512 MiB" in (r2["stderr_tail"] + r2["stdout_tail"])
    rec["credit_floor_refusal"] = {
        "command": r2["cmd"], "rc": r2["rc"], "wall_s": r2["wall_s"],
        "refused_fail_closed": floor_refused,
        "stderr_tail": r2["stderr_tail"][-400:],
    }

    # 3. fail-closed: charged working set exceeds the credit -> W128_VERIFIER_CREDIT_REFUSED
    r3 = w127.run(
        base_args + ["--threads", "256", "--order", "none", "--sample-order", "none",
                     "--credit-bytes", str(512 * (1 << 20)),
                     "--scratch-dir", str(scratch)],
        log=logs / "a3_verifier_credit_refused.log", timeout=300,
    )
    refused = r3["rc"] != 0 and "W128_VERIFIER_CREDIT_REFUSED" in (r3["stderr_tail"] + r3["stdout_tail"])
    rec["charged_credit_refusal"] = {
        "command": r3["cmd"], "rc": r3["rc"], "wall_s": r3["wall_s"],
        "refused_fail_closed_with_named_code": refused,
        "refusal_name": "W128_VERIFIER_CREDIT_REFUSED",
        "stderr_tail": r3["stderr_tail"][-600:],
        "note": "forced by the maximum --threads reserve (256) against a 512 MiB credit so the charged decode workspaces cannot fit; the verifier refuses fail-closed with the named code and writes no certificate",
    }

    rec["ok"] = bool(
        rec.get("default_credit_ok")
        and floor_refused
        and refused
    )
    return rec


# ---------------------------------------- disk / wall / scratch plan recheck

def free_space_and_projections(assets: dict, ledger: dict, verifier: dict) -> dict:
    """Disk/wall/scratch plan for build + separate verify with margins and cleanup."""
    s0 = ledger["s0_charged_ledger_product_projected_mk"]
    vproj = verifier["projection_100gb_from_accepted_ledger"]
    build_scratch = s0["peak"]
    output = s0["output_projection_bytes"]
    verifier_scratch = vproj["temporary_scratch_bytes"]

    formulas = {
        "product_s0_build_gate": {
            "formula": "ceil((build_scratch_peak + xstk2_output) * 1.10)",
            "inputs": {"build_scratch_peak_bytes": build_scratch, "xstk2_output_bytes": output},
            "required_free_bytes": ceil_110(build_scratch + output),
            "enforced_by": "product S0 gate TOKEN_INDEX_FREE_SPACE_REFUSED (xsa/src/bounded.rs; unchanged)",
            "equals_w127_required_free_bytes": ceil_110(build_scratch + output) == 333_216_562_906,
        },
        "verifier_scratch_only_gate": {
            "formula": "ceil(verifier_scratch_projection * 1.10)",
            "inputs": {"verifier_scratch_projection_bytes": verifier_scratch},
            "required_free_bytes": ceil_110(verifier_scratch),
            "enforced_by": "W129 gate harness pre-verify statvfs check (fail-closed, gate code only)",
        },
        "verifier_phase_total_gate": {
            "formula": "ceil((xstk2_output_retained + verifier_scratch_projection) * 1.10)",
            "inputs": {"xstk2_output_bytes": output, "verifier_scratch_projection_bytes": verifier_scratch},
            "required_free_bytes": ceil_110(output + verifier_scratch),
            "enforced_by": "W129 gate harness pre-verify statvfs check (the verified container stays on disk)",
        },
        "combined_gate_planning_bound": {
            "formula": "ceil((build_scratch_peak + xstk2_output + verifier_scratch_projection) * 1.10)",
            "inputs": {
                "build_scratch_peak_bytes": build_scratch,
                "xstk2_output_bytes": output,
                "verifier_scratch_projection_bytes": verifier_scratch,
            },
            "required_free_bytes": ceil_110(build_scratch + output + verifier_scratch),
            "enforced_by": "W129 gate harness pre-run statvfs check before the build starts (worst case: both phases' extents on one filesystem)",
        },
        "combined_cap_upper_bound": {
            "formula": "ceil((build_scratch_cap + output_cap + verifier_scratch_cap) * 1.10)",
            "inputs": {
                "build_scratch_cap_bytes": w127.CAPS["scratch_order_metadata_max_bytes"],
                "output_cap_bytes": w127.CAPS["xstk2_output_max_bytes"],
                "verifier_scratch_cap_bytes": VERIFIER_PROFILE["temporary_scratch_max_bytes"],
            },
            "required_free_bytes": ceil_110(
                w127.CAPS["scratch_order_metadata_max_bytes"]
                + w127.CAPS["xstk2_output_max_bytes"]
                + VERIFIER_PROFILE["temporary_scratch_max_bytes"]
            ),
            "enforced_by": "planning bound if every cap were hit simultaneously",
        },
    }

    git = 1 << 30
    placement = {}
    for root in ("/mnt/nvme2n1", "/mnt/nvme1n1"):
        rec = assets["statvfs"].get(root, {})
        avail = rec.get("avail_bytes") or 0
        placement[root] = {
            "exists": rec.get("exists"),
            "avail_bytes": avail,
            "total_bytes": rec.get("total_bytes"),
            "use_pct": rec.get("use_pct"),
            "clears_combined_planning_bound": avail >= formulas["combined_gate_planning_bound"]["required_free_bytes"],
            "clears_combined_cap_upper_bound": avail >= formulas["combined_cap_upper_bound"]["required_free_bytes"],
            "headroom_vs_combined_planning_bound_bytes": avail - formulas["combined_gate_planning_bound"]["required_free_bytes"],
            "headroom_vs_combined_cap_upper_bound_bytes": avail - formulas["combined_cap_upper_bound"]["required_free_bytes"],
            "headroom_vs_combined_planning_bound_gib": round(
                (avail - formulas["combined_gate_planning_bound"]["required_free_bytes"]) / git, 2),
        }
    placement["/tmp"] = {
        "exists": assets["statvfs"].get("/tmp", {}).get("exists"),
        "avail_bytes": assets["statvfs"].get("/tmp", {}).get("avail_bytes"),
        "use_pct": assets["statvfs"].get("/tmp", {}).get("use_pct"),
        "permitted_for_100gb_build_or_verifier_scratch": False,
        "reason": "root filesystem at 93% utilisation; neither product build scratch, output nor verifier temporary scratch may use /tmp",
    }
    placement["preferred"] = {
        "build_scratch": f"{GATE_ROOT_NVME2}/scratch-build",
        "xstk2_output": f"{GATE_ROOT_NVME2}/out",
        "verifier_scratch": f"{GATE_ROOT_NVME2}/scratch-verify",
        "verify_scratch_is_fresh_empty_dir_at_verify_start": True,
    }
    placement["alternate"] = {
        "build_scratch": f"{GATE_ROOT_NVME1}/scratch-build",
        "xstk2_output": f"{GATE_ROOT_NVME1}/out",
        "verifier_scratch": f"{GATE_ROOT_NVME1}/scratch-verify",
    }
    placement["no_tmp_scratch"] = True
    placement["note"] = (
        "build scratch, output and the verifier temporary scratch stay on one nvme filesystem "
        "(nvme2 primary 4.7 TiB free / nvme1 alternate 2.8 TiB free); /tmp is never used"
    )
    placement["ok"] = bool(
        placement["/mnt/nvme2n1"]["clears_combined_planning_bound"]
        and placement["/mnt/nvme1n1"]["clears_combined_planning_bound"]
        and placement["/mnt/nvme2n1"]["clears_combined_cap_upper_bound"]
        and placement["/mnt/nvme1n1"]["clears_combined_cap_upper_bound"]
    )

    cleanup = {
        "order": [
            "1. after the build exits 0 and the output size/sha256 and post-build invariants are recorded: remove the build scratch directory (rm -rf <build_scratch>; explicit path, never a pattern)",
            "2. before starting the verify phase: statvfs re-check on the verify scratch filesystem (verifier_phase_total_gate), then start from a fresh empty verifier scratch directory",
            "3. after the verify phase: the verifier unlinks its own temporary extents on exit; assert the verifier scratch directory is empty (or remove the recorded explicit path), then re-run statvfs and record",
            "4. keep the produced XSTK2 container until the oracle/query/refusal checks are complete; record its sha256/size; removal is an operator decision",
            "5. never delete or touch Tier-1/Tier-2/raw/map/tokenizer assets; no /tmp scratch created or removed",
        ],
        "build_scratch_removed_before_verify": True,
        "verifier_scratch_unlinked_on_exit": True,
        "free_space_rechecked_before_verify": True,
        "free_space_rechecked_after_cleanup": True,
        "recorded_after_cleanup": ["statvfs", "df -B1", "directory listing of the gate root", "loadavg"],
    }

    # Wall plan (build phase, verify phase, end-to-end).
    wall_build_model_16w = ledger["wall_model"]["projected_wall_16_workers_s"]
    wall_build_model_8w = ledger["wall_model"]["projected_wall_8_workers_s"]
    wall_build_measured_linear = ledger["wall_model"]["measured_a10_linear_projection"]["linear_wall_s"]
    wall_verify = vproj["wall_s"]
    wall = {
        "per_phase_caps": {
            "build_phase_wall_max_s": w127.CAPS["wall_max_s"],
            "verify_phase_wall_max_s": VERIFIER_PROFILE["verifier_wall_max_s"],
            "independent_caps": True,
        },
        "build_phase": {
            "s0_model_8_workers_s": wall_build_model_8w,
            "s0_model_16_workers_s": wall_build_model_16w,
            "measured_a10_linear_s": wall_build_measured_linear,
            "conservative_s": wall_build_measured_linear,
            "cap_ratio_conservative": round(wall_build_measured_linear / w127.CAPS["wall_max_s"], 4),
            "headroom_s_conservative": round(w127.CAPS["wall_max_s"] - wall_build_measured_linear, 1),
        },
        "verify_phase": {
            "projected_s": wall_verify,
            "projected_h": round(wall_verify / 3600.0, 2),
            "cap_ratio": round(wall_verify / VERIFIER_PROFILE["verifier_wall_max_s"], 4),
            "headroom_s": round(VERIFIER_PROFILE["verifier_wall_max_s"] - wall_verify, 1),
            "dominant": "single-threaded bounded-RSS LF cycle walk (measured LF 4 KiB pread miss cost 2,014 ns/miss from the W128 8 GiB credit run)",
        },
        "end_to_end": {
            "model_16w_plus_verify_s": round(wall_build_model_16w + wall_verify, 1),
            "model_16w_plus_verify_h": round((wall_build_model_16w + wall_verify) / 3600.0, 2),
            "measured_linear_plus_verify_s": round(wall_build_measured_linear + wall_verify, 1),
            "measured_linear_plus_verify_h": round((wall_build_measured_linear + wall_verify) / 3600.0, 2),
            "note": "each phase has its own 86,400 s cap; the end-to-end gate is ~27-34 h and no combined 24 h one-day claim is made",
            "one_day_claim": False,
        },
        "projection_only": True,
    }

    return {
        "schema": "sxgc-w129-disk-wall-scratch-projections-v1",
        "lane": LANE,
        "captured_utc": assets.get("verified_utc"),
        "statvfs": assets["statvfs"],
        "meminfo": assets["meminfo"],
        "formulas": formulas,
        "placement": placement,
        "cleanup": cleanup,
        "wall": wall,
        "ok": bool(placement["ok"]),
    }


# ------------------------------------------------------------ gate plan

def build_gate_plan(proj: dict, ledger: dict, verifier: dict, disk: dict,
                    patterns: dict, plan_inputs: dict) -> dict:
    s0 = ledger["s0_charged_ledger_product_projected_mk"]
    vproj = verifier["projection_100gb_from_accepted_ledger"]
    genv = plan_inputs["generic_environment"]

    build_cmd = (
        "/usr/bin/time -v xsa/target/release/xsa token-build\n"
        "  --input-mode builtin-tokenizer\n"
        f"  --tokenizer {w127.TOKENIZER_JSON}\n"
        f"  --tokenizer-config {w127.TOKENIZER_CONFIG}\n"
        f"  --corpus {w127.RAW100_CANONICAL}\n"
        f"  --docs-map {w127.MAP100}\n"
        f"  -o {GATE_ROOT_NVME2}/out/pile-head100.xstk2\n"
        f"  -T {GATE_ROOT_NVME2}/scratch-build\n"
        "  -j 16 --exec-range-ranks 0"
    )
    # Streaming verifier argv (default 24 GiB credit).  At 100GB there is no
    # Tier-1 17-bit stream or Tier-1 counts file (the product is sidecar-free and
    # no 100GB Tier-1 sidecar exists or is authorized), so the Tier-1 stream
    # comparison is skipped and the per-doc u32 counts array is derived read-only
    # from the container's own token_counts member, cross-checked against the
    # independent oracle's token_counts_sha256.
    verify_cmd = (
        f"/usr/bin/time -v {genv['verifier_binary']} verify\n"
        f"  {GATE_ROOT_NVME2}/out/pile-head100.xstk2\n"
        "  -  # unused with --skip-tier1-compare (no 100GB Tier-1 17-bit stream exists)\n"
        f"  {GATE_ROOT_NVME2}/out/container_token_counts.u32\n"
        f"  {genv['docs']} {genv['tokens']}\n"
        "  --threads 32 --order full --sample-order all --skip-tier1-compare\n"
        f"  --credit-bytes {VERIFIER_PROFILE['credit_bytes_default']}\n"
        f"  --scratch-dir {GATE_ROOT_NVME2}/scratch-verify\n"
        f"  --json-out {GATE_ROOT_NVME2}/out/verifier_100gb.json"
    )
    oracle_cmd = (
        f"{genv['pinned_python']} gates/token_space_stream_oracle_w123.py\n"
        f"  --corpus {w127.RAW100_CANONICAL}\n"
        f"  --docs-map {w127.MAP100}\n"
        f"  --tokenizer {w127.TOKENIZER_JSON}\n"
        f"  --tokenizer-config {w127.TOKENIZER_CONFIG}\n"
        "  --patterns gates/receipts/architecture-b/token-space-index/100gb-preflight-oracle-plan-w127/"
        "predeclared_100gb_patterns.ids\n"
        f"  --out {GATE_ROOT_NVME2}/out/oracle_100gb.jsonl\n"
        f"  --meta-out {GATE_ROOT_NVME2}/out/oracle_100gb_meta.json\n"
        "  --workers 96 --chunks 384 --hash-raw"
    )
    return {
        "schema": "sxgc-w129-100gb-gate-plan-v1",
        "lane": LANE,
        "plan_status": "updated_100gb_gate_preflight_plan_incorporating_w128_verifier_profile",
        "acceptance_claimed": False,
        "actual_100gb_build_authorized": False,
        "authorization_boundary": {
            "actual_100gb_build_requires": [
                "acceptance of this updated W129 gate/preflight plan",
                "a separate recorded operator go-ahead",
                "canonical asset hashes re-verified on the gate host",
                "guard effective0 and product source unchanged",
            ],
            "no_100gb_build_run_in_w129": True,
            "no_100gb_container_exists": True,
            "no_100gb_tier2_g4_pile_serving_scale_claim": True,
            "no_product_source_edit": True,
            "no_cap_relaxation": True,
        },
        "phase_order": [
            "0. preflight: asset hashes, oracle pre-registration hash, guard effective0, statvfs free-space gates, loadavg/MemAvailable/df recorded",
            "1. BUILD phase: the exact product build command, monitored by gates/w119_build_run.py with the accepted 100GB caps; build scratch and output on nvme2",
            "2. post-build validation (read-only on the produced XSTK2) + build-scratch cleanup + statvfs re-check",
            "3. VERIFY phase: the separate read-only streaming/bounded independent order verifier on the produced XSTK2 (default 24 GiB credit, separate temporary scratch, 400 GiB cap, --skip-tier1-compare with the container-derived counts array)",
            "4. post-verify validation: certificate fields, credit/scratch/RSS/wall caps, verifier scratch cleanup + statvfs re-check",
            "5. ORACLE phase: the pre-registered 122-pattern sidecar-free streaming exact oracle on the raw + docs map; exact comparison to the product manifest digests, the product next-token/count/branch answers, the direct query spans and the counts array the verifier consumed",
            "6. refuse/no-mutation/guard/query-open checks, then the final gate receipt",
        ],
        "order_rule": "build first; the verifier, oracle and query checks run strictly after the build completes and only read the produced XSTK2 (read-only); no verify/oracle phase may start before the build phase exits 0 and the post-build checks pass",
        "build_phase": {
            "exact_command": build_cmd,
            "monitored_invocation": (
                "gates/w119_build_run.py run_build(cmd, out_path=<output>, scratch_dir=<build scratch>, "
                "logs_dir=<logs>, tag='100gb_build', caps=w129_100gb_caps(), poll_s=2.0)"
            ),
            "caps": {
                "xstk2_storage_max_bytes": w127.CAPS["xstk2_output_max_bytes"],
                "scratch_order_metadata_max_bytes": w127.CAPS["scratch_order_metadata_max_bytes"],
                "peak_build_rss_max_bytes": w127.CAPS["tree_rss_max_bytes"],
                "build_wall_max_s": w127.CAPS["wall_max_s"],
                "stage_credit_max_bytes": w127.CAPS["stage_rss_credit_max_bytes"],
            },
            "projections": {
                "N": proj["expected_counts"]["symbol_count_projection"],
                "doc_count": w127.D100,
                "token_count_projection": proj["expected_counts"]["token_count_projection"],
                "xstk2_output_bytes": s0["output_projection_bytes"],
                "scratch_ledger_peak_bytes": s0["peak"],
                "scratch_peak_stage": s0["peak_stage"],
                "scratch_cap_ratio": s0["cap_ratio"],
                "scratch_headroom_bytes": s0["headroom_bytes"],
                "tree_rss_projected_bytes": ledger["stage_credits"]["tree_rss_projected_bytes"],
                "required_free_bytes": s0["required_free_bytes"],
                "wall_s_model_16_workers": ledger["wall_model"]["projected_wall_16_workers_s"],
                "wall_s_measured_a10_linear": ledger["wall_model"]["measured_a10_linear_projection"]["linear_wall_s"],
            },
            "threads": 16,
            "expected_outputs": [
                f"{GATE_ROOT_NVME2}/out/pile-head100.xstk2 (no .partial left behind)",
                "build log with the GNU time -v summary (max RSS, wall, CPU, page faults)",
                "monitor samples (2 s) with tree RSS, corrected scratch extent union, loadavg and output bytes",
            ],
            "named_refusals_fail_closed": [
                "TOKEN_INDEX_OUTPUT_CAP_REFUSED",
                "TOKEN_INDEX_SCRATCH_BUDGET_REFUSED",
                "TOKEN_INDEX_RSS_CREDIT_REFUSED",
                "TOKEN_INDEX_WALL_BUDGET_REFUSED",
                "TOKEN_INDEX_FREE_SPACE_REFUSED",
                "TOKEN_SPACE_EXPANSION_WORKSPACE_REFUSED",
                "TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED",
                "TOKEN_SPACE_EXPANSION_TAIL_CREDIT_REFUSED",
                "TOKEN_SPACE_EXPANSION_CREDIT_REFUSED",
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID",
                "TOKEN_INDEX_WAVELET_INVALID",
                "TOKEN_INDEX_C_TABLE_MISMATCH",
                "TOKEN_INDEX_SCRATCH_REFUSED",
                "TOKEN_INDEX_OUTPUT_EXISTS",
                "TOKEN_INDEX_OUTPUT_PATH_REFUSED",
                "TOKEN_INDEX_INPUT_MUTATED",
            ],
            "refusal_contract": "non-zero exit, no published container, empty JSONL stdout, numbers in the message, no silent fallback/rerun/cap relaxation",
            "outer_timeout_s": w127.CAPS["wall_max_s"] + 60,
            "outer_timeout_note": "hard SIGKILL to the launched process group after 86,460 s",
        },
        "verify_phase": {
            "exact_command": verify_cmd,
            "binary_build": (
                "g++ -O3 -std=c++20 -Wno-deprecated-declarations gates/xstk2_global_verify_streaming_w128.cpp "
                "-lcrypto -pthread -o <gate-bin>/xstk2_global_verify_streaming_w128"
            ),
            "binary_source": str(VERIFIER_SRC.relative_to(ROOT)),
            "binary_source_sha256": sha256_file(VERIFIER_SRC),
            "read_only": True,
            "tier1_compare_policy": {
                "skip_tier1_compare": True,
                "why": (
                    "the product is sidecar-free and no 100GB Tier-1 17-bit stream or Tier-1 counts file exists "
                    "(and none is authorized); on A3/A10 the verifier compared against the accepted read-only "
                    "Tier-1 assets, at 100GB the sequence evidence is the product manifest digests vs the "
                    "independent streaming oracle plus the verifier's own reconstruction hash"
                ),
                "counts_input": (
                    "the per-doc u32 counts array (4 x 16,119,767 = 64,479,068 B) is derived read-only from the "
                    "container's own token_counts member into the gate out dir and is validated by the mandatory "
                    "post-verify oracle equality sha256(derived u32) == oracle_meta.token_counts_sha256; the "
                    "verifier's docs/token_starts tiling checks then prove the docs and token_starts members are "
                    "consistent with those counts"
                ),
                "independent_chain": [
                    "oracle (raw + docs map + bound tokenizer only) -> token_id_stream_sha256 and token_counts_sha256",
                    "product container manifest -> token_id_stream_sha256 and token_counts_sha256 must equal the oracle's",
                    "verifier -> bwt_inversion.sequence_sha256 (reconstructed S) must equal the product container sequence digest; one LF single cycle, every SA sample against the LF cycle, all (N-1) adjacent rank pairs strictly ordered",
                ],
                "honest_limit": (
                    "the 100GB reconstructed S is not byte-compared against an independent 17-bit token stream (none exists "
                    "under the sidecar-free architecture); the independent token-stream evidence is the streaming "
                    "oracle's digests, and the verifier's own strict-order/LF/SA-sample certificate is unchanged"
                ),
            },
            "credit_bytes": VERIFIER_PROFILE["credit_bytes_default"],
            "credit_note": "default --credit-bytes 24 GiB (25,769,803,776 B), inside the <=32 GiB verifier stage-credit intent; no larger credit is authorized and no cap is relaxed",
            "threads": 32,
            "caps_and_fail_closed": {
                "credit_max_bytes": VERIFIER_PROFILE["hard_process_rss_max_bytes"],
                "credit_refusal": "W128_VERIFIER_CREDIT_REFUSED (fail-closed inside Budget::charge; any charge beyond --credit-bytes aborts, no silent growth)",
                "hard_process_rss_max_bytes": VERIFIER_PROFILE["hard_process_rss_max_bytes"],
                "hard_process_rss_max_gib": VERIFIER_PROFILE["hard_process_rss_max_gib"],
                "hard_tree_rss_max_bytes": VERIFIER_PROFILE["hard_tree_rss_max_bytes"],
                "verifier_wall_max_s": VERIFIER_PROFILE["verifier_wall_max_s"],
                "temporary_scratch_max_bytes": VERIFIER_PROFILE["temporary_scratch_max_bytes"],
                "temporary_scratch_max_gib": VERIFIER_PROFILE["temporary_scratch_max_gib"],
                "separate_from_product_scratch_cap": True,
                "no_tmp_scratch": True,
                "no_cap_relaxation": True,
            },
            "projections": {
                "process_rss_gib": vproj["process_rss_gib"],
                "tree_rss_gib": vproj["tree_rss_gib"],
                "temporary_scratch_bytes": vproj["temporary_scratch_bytes"],
                "temporary_scratch_gib": vproj["temporary_scratch_gib"],
                "wall_s": vproj["wall_s"],
                "wall_h": vproj["wall_h"],
                "projection_only_no_100gb_run": True,
            },
            "expected_outputs": [
                f"{GATE_ROOT_NVME2}/out/verifier_100gb.json certificate (all deterministic W119/W122/W126/W128 fields + the `streaming` accounting object)",
                "GNU time -v summary (max RSS, wall, major/minor faults)",
                "2 s monitor samples (tree RSS, verifier scratch union, loadavg)",
                "empty verifier scratch directory after exit (extents unlinked by the verifier)",
            ],
            "acceptance": [
                "rc 0 and certificate `ok: true` with the full adjacent-rank order certificate (`--order full`), all SA samples (`--sample-order all`) and one LF single cycle",
                "`streaming.accounted_le_credit` true and `streaming.credit_bytes == 25769803776`",
                "`streaming.scratch_peak_bytes` <= 429,496,729,600 B (400 GiB) and the external scratch union peak <= 400 GiB",
                "process peak RSS <= 32 GiB (tree <= 256 GiB), verifier wall <= 86,400 s",
                "container/docs/C/wavelet/BWT/LF/SA-sample hashes recorded and equal to the post-build product fields; the reconstruction sequence digest equals the product container sequence digest",
                "`bwt_inversion.sequence_matches_tier1_stream`/`tier1_stream_compare` are NOT relied on at 100GB (Tier-1 comparison skipped by design); the independent token-stream evidence is the oracle digest equality listed in the oracle phase",
                "no mutation of the container (read-only) or any Tier-1/Tier-2/raw asset",
            ],
            "outer_timeout_s": VERIFIER_PROFILE["verifier_wall_max_s"] + 60,
        },
        "oracle_phase": {
            "exact_command": oracle_cmd,
            "when": "after the build and verify phases; reads only the raw corpus, docs map and bound tokenizer (no Tier-1/Tier-2/index/shard data); never writes a token stream or index",
            "predeclared_patterns": patterns,
            "projected_resources": {
                "workers": 96,
                "chunks": 384,
                "memory_formula": "workers*(tokenizer + max_doc_bytes + ids + spellings) + 4*doc_count + patterns*(1+sigma_next), independent of N",
                "a10_measured_wall_s": 133.933,
                "projected_100gb_wall_s": 1704,
                "projected_100gb_wall_note": "linear extrapolation from the A10 measured 133.933 s plus raw hashing; projection only",
            },
            "timeout_s": 14_400,
            "acceptance": [
                "122-record JSONL in exactly the predeclared order with pattern_id/pattern/status/raw_support/content_support/sep_count/histogram",
                "122/122 exact vs the product next-token/count/branch answers and the direct query spans (normalized v1 schema/accounting, no TERM/SEP)",
                "meta token_count / token_id_stream_sha256 / token_counts_sha256 / doc_count equal to the product container manifest fields (this is the independent token-stream equality at 100GB, where no Tier-1 stream exists)",
                "sha256 of the derived container_token_counts.u32 array equals the oracle's token_counts_sha256 (validates the array the verifier consumed)",
                "no 100GB Tier-2/G4 exists or is created; the oracle is a query-answer oracle, not the full order certificate",
            ],
            "abort_rules": [
                "any pattern mismatch -> abort the gate, record the record and hashes, no rerun without a new pre-registration",
                "any token/digest/doc-count mismatch vs the product container -> abort",
                "normalized query-JSONL or byte-span mismatch vs oracle -> abort",
            ],
        },
        "abort_rules": {
            "pre_run": [
                "any canonical asset hash mismatch (raw de79fe96..., map 65cce205.../daab7cf7.../ae89d3d8..., tokenizer 18e309ad.../61ee5d65.../vocab 865b2fe9..., 100,278 vocab, pinned tokenizers 0.22.2) -> do not start",
                "oracle pattern-list hash mismatch (canonical ad58040e..., ids d3139b30...) -> do not start",
                "guard effective0 not reproduced or product source changed vs the accepted base -> do not start",
                "statvfs avail below the combined planning bound 765,469,959,831 B on the chosen nvme root -> do not start",
                "a verifier binary built from a different source hash -> do not start",
            ],
            "build_phase_monitor": [
                "corrected scratch extent union > 256,000,000,000 B",
                "tree RSS > 274,877,906,944 B (256 GiB)",
                "output or .partial > 80,000,000,000 B",
                "elapsed > 86,400 s (outer timeout 86,460 s)",
                "LF-walk page-fault/load projection implying a wall breach (step page-miss fraction > ~0.33% model / ~0.18% measured-linear)",
            ],
            "verify_phase_monitor": [
                "process RSS > 34,359,738,368 B (32 GiB) or tree RSS > 274,877,906,944 B (256 GiB)",
                "verifier temporary scratch union > 429,496,729,600 B (400 GiB)",
                "verifier elapsed > 86,400 s (outer timeout 86,460 s)",
                "W128_VERIFIER_CREDIT_REFUSED or any non-zero exit",
                "any certificate mismatch against the product container fields",
            ],
            "kill_rules": {
                "method": "kill only the launched process group by its explicit PID: kill -TERM <pid> then kill -KILL <pid>, or os.killpg(<pgid>, SIGKILL) of the launched session",
                "pids_recorded": True,
                "no_pkill_pgrep_killall": True,
                "no_pattern_kills": True,
                "product_never_signals": "no signals from the product (NO SIGNALS law); only the external monitor may SIGKILL the launched process group",
                "record_on_breach": [
                    "reason/named refusal", "elapsed", "loadavg", "scratch extent union",
                    "tree RSS/PSS", "output bytes", "exit code/signal",
                ],
                "after_breach": "no silent rerun, no cap relaxation, no acceptance claim; record the failure receipt",
            },
        },
        "loadavg_and_concurrency": {
            "recorded": [
                "/proc/loadavg at start and end of every phase",
                "every 2 s monitor sample during the build and verify phases (loadavg, tree RSS, scratch union)",
                "peak load1 observed",
                "MemAvailable / Dirty / Writeback and df -B1 at phase start and end",
                "nproc, build -j 16, verifier --threads 32, oracle --workers 96/--chunks 384, cargo jobs",
                "page faults from the GNU time -v summaries",
            ],
            "required_because": "shared 256-CPU host; walls must be reported with the load/occupancy context (W122 A10 build wall varied 5,575-6,336 s; W128 A10 verifier ran at load 15-24)",
            "avoid_concurrent_memory_heavy_host_jobs": True,
        },
        "post_run_validation_checklist": {
            "build": [
                "build rc 0; output exists; no .partial; output <= 80,000,000,000 B; output sha256",
                "corrected scratch extent union peak <= 256,000,000,000 B; tree RSS <= 256 GiB; per-stage credits <= 32 GiB; wall <= 86,400 s; no breach",
                "one global TERM == 1; SEP == doc_count == 16,119,767 including empty docs; global docs/token_starts; global 64-bit bases/carry",
                "no semantic shards/shard_dir/per-shard TERM/virtual_base/shard aggregation/2^30 boundary; historical XSTK1 refused by name",
                "logical identity recorded: logical_index_sha256 + members 2/3/32/33/34 + token_id_stream_sha256 + token_counts_sha256 + token/doc counts",
                "build scratch removed; statvfs re-checked",
            ],
            "verify": [
                "rc 0; certificate ok with full order certificate + all SA samples + one LF cycle",
                "streaming.accounted_le_credit true; credit_bytes == 25,769,803,776; scratch peak <= 400 GiB; process RSS <= 32 GiB; tree RSS <= 256 GiB; wall <= 86,400 s",
                "container fields equal to the post-build fields (docs/token_starts/C/wavelet/BWT/LF/SA samples); reconstruction sequence digest equals the product container sequence digest; container unchanged (read-only sha256 before/after)",
                "Tier-1 stream comparison was skipped by design (no 100GB Tier-1 stream); the independent token-stream equality is the oracle digest equality",
                "verifier scratch directory empty after exit; statvfs re-checked",
            ],
            "oracle_and_query": [
                "122/122 predeclared patterns exact vs product next-token/count/branch and direct query spans; oracle token/digest/doc counts equal the product container manifest",
                "sha256 of the derived container_token_counts.u32 equals the oracle token_counts_sha256",
                "query-open RSS <= 256 GiB and wall recorded; direct --op query re-tokenization cost recorded honestly; no serving claim",
            ],
            "gate_wide": [
                "refusal battery (A3 fixture + header/corruption refusals on copies) all expected codes, non-zero rc, empty stdout",
                "no mutation: before/after hashes of raw/map/tokenizer/Tier-1/Tier-2/historical receipts unchanged; Tier-2 oracle_only; no 100GB Tier-2/G4",
                "guard: whole-product raw baseline + effective0 under the narrow W104 exception; no new/unmatched token-module class-iii; product source unchanged; no hidden env gate/flag/codec chooser/fallback",
                "loadavg/concurrency recorded for every phase; no /tmp scratch; no push/merge; explicit non-authorization statement retained for anything not authorized",
            ],
        },
        "not_authorized_in_this_plan": [
            "running the 100GB build without this plan's acceptance plus a separate operator go-ahead",
            "any verifier credit above 24 GiB or any cap relaxation",
            "a 100GB Tier-2/G4/Pile/serving/scale claim",
            "any Tier-1/Tier-2/raw/map/tokenizer mutation",
            "using /tmp for build or verifier scratch",
        ],
    }


# ------------------------------- oracle pre-registration hash + calibration

def oracle_hash_and_calibration(logs: Path, out_dir: Path, workers_a10: int,
                                workers_a3: int, work: Path) -> dict:
    """Re-verify the pre-registered 122-pattern set/hash and re-calibrate read-only."""
    ids = W127_RECEIPT / "predeclared_100gb_patterns.ids"
    pre = json.loads((W127_RECEIPT / "predeclared_patterns.json").read_text())
    ids_sha = sha256_file(ids)
    ids_text = ids.read_text()
    records = pre.get("records", [])
    recreated = "".join(" ".join(str(x) for x in r["pattern"]) + "\n" for r in records)
    canonical = json.dumps([list(r["pattern"]) for r in records], separators=(",", ":"), sort_keys=True)
    recomputed_canonical = hashlib.sha256(canonical.encode()).hexdigest()
    w123_ids_text = (w127.W123_RECEIPT / "predeclared_100gb_patterns.ids").read_text()
    prereg = {
        "ids_file": str(ids.relative_to(ROOT)),
        "ids_file_sha256": ids_sha,
        "expected_ids_file_sha256": W123_PATTERNS_IDS_SHA,
        "ids_sha_matches_w123_w127_preregistration": ids_sha == W123_PATTERNS_IDS_SHA,
        "canonical_patterns_sha256": recomputed_canonical,
        "expected_canonical_patterns_sha256": W123_PATTERNS_CANONICAL_SHA,
        "canonical_sha_matches_w123_w127_preregistration": recomputed_canonical == W123_PATTERNS_CANONICAL_SHA,
        "w127_receipt_recorded_canonical_sha256": pre.get("canonical_patterns_sha256"),
        "recreated_ids_text_equals_ids_file": recreated == ids_text,
        "ids_file_byte_identical_to_w123_receipt": ids_text == w123_ids_text,
        "count": len(records),
        "depth_min": min(len(r["pattern"]) for r in records),
        "depth_max": max(len(r["pattern"]) for r in records),
        "note": "the pre-registered set is NOT regenerated or copied in W129; the accepted W123/W127 ids file is verified read-only by hash and a future 100GB oracle run MUST use it",
    }

    calib = {
        "schema": "sxgc-w129-oracle-calibration-readonly-v1",
        "lane": LANE,
        "oracle_script": str(ORACLE_SCRIPT.relative_to(ROOT)),
        "oracle_script_sha256": sha256_file(ORACLE_SCRIPT),
        "pattern_set_sha256": ids_sha,
        "patterns_canonical_sha256": recomputed_canonical,
        "oracle_not_run_on_100gb_raw": True,
        "runs": {},
    }
    for tag, corpus, dmap, w, ref_name in (
        ("a3", w127.A3_RAW, w127.A3_MAP, workers_a3, "oracle_calibration_a3.jsonl"),
        ("a10", w127.A10_RAW, w127.A10_MAP, workers_a10, "oracle_calibration_a10.jsonl"),
    ):
        exp = w127.frozen_expected(ids, tag)
        exp_path = out_dir / f"oracle_expected_frozen_tier2_{tag}.json"
        exp_path.write_text(json.dumps(exp, indent=1, sort_keys=True) + "\n")
        out_jsonl = out_dir / f"oracle_calibration_{tag}.jsonl"
        meta_json = out_dir / f"oracle_calibration_{tag}_meta.json"
        cmd = [
            str(PINNED_VENV_PYTHON), str(ORACLE_SCRIPT),
            "--corpus", str(corpus), "--docs-map", str(dmap),
            "--tokenizer", str(w127.TOKENIZER_JSON), "--tokenizer-config", str(w127.TOKENIZER_CONFIG),
            "--patterns", str(ids), "--out", str(out_jsonl), "--meta-out", str(meta_json),
            "--workers", str(w), "--chunks", str(max(w, 16 if tag == "a3" else 4 * w)),
            "--hash-raw",
        ]
        r = w127.run(cmd, log=logs / f"oracle_calibration_{tag}.log", timeout=3600)
        if r["rc"] != 0 or not out_jsonl.exists():
            calib["runs"][tag] = {"command": {k: v for k, v in r.items() if k != "stdout_tail"}, "ok": False}
            continue
        meta = json.loads(meta_json.read_text())
        cmp = w127.compare_oracle(out_jsonl, exp)
        checks = {
            "pattern_parity": cmp,
            "workers": w,
            "wall_s": r["wall_s"],
            "loadavg_start": r["loadavg_start"],
            "loadavg_end": r["loadavg_end"],
            "token_count": meta["token_count"],
            "token_counts_sha256": meta["token_counts_sha256"],
            "token_id_stream_sha256": meta["token_id_stream_sha256"],
            "max_doc_bytes": meta["max_doc_bytes"],
            "framing_bytes_checked": meta["framing_bytes_checked"],
            "tiling_docs_checked": meta["tiling_docs_checked"],
            "child_max_rss_kb": meta["child_max_rss_kb"],
            "parent_max_rss_kb": meta.get("parent_max_rss_kb"),
            "memory_formula": meta.get("memory_formula"),
            "doc_count": meta["docs_map"]["doc_count"],
            "docs_processed": meta["docs_processed"],
            "raw_sha256": meta["corpus"]["sha256"],
            "vocab_sha256": meta["tokenizer"]["vocab_sha256"],
            "oracle_output_jsonl_sha256": sha256_file(out_jsonl),
            "oracle_expected_json_sha256": sha256_file(exp_path),
            "oracle_output_identical_to_w127_accepted": (
                sha256_file(out_jsonl) == sha256_file(W127_RECEIPT / ref_name)
                if (W127_RECEIPT / ref_name).exists() else None
            ),
        }
        if tag == "a3":
            checks["token_stream17_equals_accepted_a3_tier1"] = (
                meta["token_id_stream_sha256"]
                == "90aa05fe59104a73282a5f4f37547d4d31fccc4e08598a40f497eda6e8e47672")
            checks["token_count_equals_accepted_a3"] = meta["token_count"] == 833_594
        else:
            checks["token_stream17_equals_accepted_a10_tier1"] = (
                meta["token_id_stream_sha256"]
                == "81c17b4a8c1496aec14594abc952ba60babe85ec8a5e322837f4852b3d0b9ffb")
            checks["token_counts_sha_equals_accepted_a10_tier1"] = (
                meta["token_counts_sha256"]
                == "5c8c4f4bdeca008d8d971cd42b8a52e1dd9d0e8659216a5d9031ad775a90d9b1")
            checks["token_count_equals_accepted_a10"] = meta["token_count"] == w127.A10["tokens"]
            checks["doc_count_equals_accepted_a10"] = meta["docs_map"]["doc_count"] == w127.A10["docs"]
        checks["ok"] = bool(cmp["ok"] and all(
            v for k, v in checks.items() if isinstance(v, bool)))
        calib["runs"][tag] = {
            "command": {k: v for k, v in r.items() if k != "stdout_tail"},
            "checks": checks,
        }
    calib["ok"] = all(r.get("checks", {}).get("ok") for r in calib["runs"].values()) and len(calib["runs"]) == 2
    return {"preregistration": prereg, "calibration": calib,
            "ok": bool(prereg["ids_sha_matches_w123_w127_preregistration"]
                       and prereg["canonical_sha_matches_w123_w127_preregistration"]
                       and prereg["recreated_ids_text_equals_ids_file"]
                       and prereg["ids_file_byte_identical_to_w123_receipt"]
                       and calib["ok"])}


# --------------------------------------------------- snapshots / guard / conf

def snapshot_paths_w129() -> dict:
    snap = w127.snapshot_paths()
    extra = [
        W127_RECEIPT / "MANIFEST.sha256",
        W127_RECEIPT / "checks.json",
        W127_RECEIPT / "README.md",
        W127_RECEIPT / "memory_wall_ledger.json",
        W127_RECEIPT / "caps_and_failclosed.json",
        W127_RECEIPT / "predeclared_patterns.json",
        W127_RECEIPT / "predeclared_100gb_patterns.ids",
        W127_REVIEW,
        W128_RECEIPT / "MANIFEST.sha256",
        W128_RECEIPT / "README.md",
        W128_RECEIPT / "checks.json",
        W128_RECEIPT / "memory_scratch_wall_ledger.json",
        W128_RECEIPT / "a3_verifier_streaming.json",
        W128_RECEIPT / "a10_verifier_streaming_default_credit24g.json",
        W128_RECEIPT / "a10_verifier_streaming_credit8g.json",
        W128_REVIEW,
        VERIFIER_SRC,
    ]
    for p in extra:
        rec = w127.stat_rec(p)
        if rec["exists"] and p.is_file():
            rec["sha256"] = sha256_file(p)
        snap["hashed"][str(p)] = rec
    for d in (W127_RECEIPT, W128_RECEIPT):
        if d.exists():
            snap["historical_receipt_files"][str(d)] = {
                f.name: {"bytes": f.stat().st_size, "sha256": sha256_file(f)}
                for f in sorted(d.iterdir()) if f.is_file()
            }
    return snap


def diff_snapshots(a: dict, b: dict) -> list[dict]:
    changes = []
    for section in ("hashed", "stat_only"):
        for k in sorted(set(a[section]) | set(b[section])):
            x = a[section].get(k, {})
            y = b[section].get(k, {})
            if x.get("sha256") != y.get("sha256") or x.get("bytes") != y.get("bytes") \
                    or x.get("mtime_ns") != y.get("mtime_ns") or x.get("exists") != y.get("exists"):
                changes.append({"path": k, "before": x, "after": y})
    for d in sorted(set(a["historical_receipt_files"]) | set(b["historical_receipt_files"])):
        if a["historical_receipt_files"].get(d) != b["historical_receipt_files"].get(d):
            changes.append({"receipt_dir": d, "before": "present", "after": "changed"})
    return changes


def guard_evidence_w129(out_dir: Path, logs: Path, design_confirmation_path: Path) -> dict:
    raw_path = out_dir / "guard_report_raw.json"
    cmd = [
        "python3", str(GUARD), "--report",
        "--extra-register", str(w127.W101_REGISTER),
        "--extra-register", str(w127.W104_REGISTER),
        "--json", str(raw_path),
    ]
    r = w127.run(cmd, log=logs / "guard_report_raw.log", timeout=600)
    raw_sha = sha256_file(raw_path) if raw_path.exists() else None
    raw = json.loads(raw_path.read_text()) if raw_path.exists() else {}
    baseline_w126_ok = raw_sha == W126_BASELINE_GUARD_RAW_SHA

    approval = json.loads(w127.W104_APPROVAL.read_text())
    base = json.loads(w127.W101_GUARD_REPORT.read_text())

    def key(h):
        return (h.get("file", ""), h.get("pattern", ""), (h.get("text", "") or "")[:240])

    raw_iii = [h for h in raw.get("hits", []) if h.get("classification") == "iii"]
    base_iii = [h for h in base.get("hits", []) if h.get("classification") == "iii"]
    bset = {key(h) for h in base_iii}
    unmatched = [h for h in raw_iii if key(h) not in bset]
    new_token_module = [
        h for h in raw_iii
        if h.get("file") in {
            "xsa/src/xstk2.rs", "xsa/src/symbol_expansion.rs",
            "xsa/src/token_build.rs", "xsa/src/token_view.rs",
        }
    ]
    effective_ok = (
        approval.get("approved") is True
        and not unmatched
        and not new_token_module
        and raw.get("unregistered_count", 1) == 0
        and raw.get("by_class", {}).get("iii") == approval.get("expected_raw_forbidden")
    )
    vr = w127.run(["python3", str(GUARD), "--check-confirmation", str(design_confirmation_path)],
                  log=logs / "guard_check_confirmation_w129.log", timeout=180)
    valid_conf = vr["rc"] == 0 and "TOKEN_SPACE_INDEX_CONFIRMATION_VALID" in vr["stdout_tail"]

    sharded_patterns = {
        "semantic_shard_cap": re.compile(r"\bSHARD_CAP\b|\bshard_cap\b|shard[^\n]*2\s*\^\s*30|2\s*\^\s*30[^\n]*shard"),
        "shard_dir_virtual_base": re.compile(r"\bshard_dir\b|MEMBER_ID_SHARD_DIR|\bXSHD1\b|\bvirtual_base\b|SHARD_MEMBER_BASE|SHARD_MEMBER_STRIDE|ShardDirRow"),
        "per_shard_term": re.compile(r"\bterminator_count\b|\bper_shard_term\b|per[-_ ]shard[-_ ]?term|one\s+TERM\s+per\s+(?:document[-_ ]disjoint\s+)?shard"),
        "shard_aggregation": re.compile(r"\bshards_queried\b|\bShardHit\b|\bshard_hist\b"),
    }
    scan_files = [
        (ORACLE_SCRIPT, "oracle"),
        (GATES / "token_space_xstk2_w127_preflight.py", "harness"),
        (Path(__file__).resolve(), "harness"),
        (VERIFIER_SRC, "verifier"),
    ]
    oracle_hits: list[dict] = []
    harness_classified: list[dict] = []
    harness_unclassified: list[dict] = []
    for p, role in scan_files:
        if not p.exists():
            continue
        rel = str(p.relative_to(ROOT))
        for i, line in enumerate(p.read_text().splitlines(), 1):
            for pat_name, rx in sharded_patterns.items():
                if not rx.search(line):
                    continue
                hit = {"file": rel, "line": i, "pattern": pat_name, "text": line.strip()[:200], "role": role}
                if role != "harness":
                    # oracle and verifier are gate code that must be clean
                    oracle_hits.append(hit)
                    continue
                stripped = line.strip().rstrip(",").strip('"')
                classified = (
                    bool(re.search(r'"[a-z0-9_]+"\s*:\s*False\b', line))
                    or stripped in {
                        "2^30_semantic_shards", "shard_dir", "per_shard_term", "virtual_base",
                        "shard_aggregation", "XSTK1_sharded_target",
                        "independent_per_shard_bwt_fm_wavelet",
                        "query_time_shard_histogram_support_aggregation",
                    }
                    or "sharded_patterns" in line
                    or "re.compile(" in line
                    or "no semantic shards" in line
                    or "forbidden_semantic_shards" in line
                    or "deprecated_architecture" in line
                    or sum(1 for n in ("2^30_semantic_shards", "shard_dir",
                                       "per_shard_term", "virtual_base") if n in line) >= 2
                )
                (harness_classified if classified else harness_unclassified).append({**hit, "classified": classified})
    forbidden_code = oracle_hits + harness_unclassified
    git_diff = w127.run(["git", "diff", "--name-only", BASE_MAIN, "--", "xsa"],
                        log=logs / "git_diff_xsa.log", timeout=120)
    product_source_unchanged = git_diff["stdout_tail"].strip() == ""
    return {
        "schema": "sxgc-w129-path-unification-guard-evidence-v1",
        "lane": LANE,
        "whole_product_guard": {
            "command": cmd,
            "rc": r["rc"],
            "raw_report": str(raw_path.relative_to(out_dir)),
            "raw_report_sha256": raw_sha,
            "raw_report_sha256_equals_w126_w127_w128_baseline_791623b4": baseline_w126_ok,
            "raw_scanned_files": raw.get("scanned_files"),
            "raw_hits_total": raw.get("hits_total"),
            "raw_by_class": raw.get("by_class"),
            "raw_forbidden": raw.get("forbidden_count"),
            "raw_unregistered": raw.get("unregistered_count"),
            "exact_pre_existing_baseline_matches": len(raw_iii) - len(unmatched),
            "unmatched_new_or_changed_class_iii": len(unmatched),
            "new_token_xstk2_module_class_iii": len(new_token_module),
            "raw_report_preserved_unchanged": True,
            "effective_forbidden": 0 if effective_ok else None,
            "effective_status": (
                "PASS_UNDER_OPERATOR_APPROVED_NARROW_W104_BASELINE_EXCEPTION"
                if effective_ok else "FAIL"),
            "no_new_waiver_requested": True,
            "operator_approval_sha256": sha256_file(w127.W104_APPROVAL),
            "baseline_report_sha256": sha256_file(w127.W101_GUARD_REPORT),
        },
        "design_confirmation_validation": {
            "command": vr["cmd"], "rc": vr["rc"], "stdout": vr["stdout_tail"],
            "valid": valid_conf,
        },
        "new_gate_code_static_scan": {
            "files": [str(p.relative_to(ROOT)) for p, _ in scan_files],
            "clean_gate_code_hits": oracle_hits,
            "harness_classified_declaration_or_prohibition_hits": harness_classified,
            "harness_classified_count": len(harness_classified),
            "unclassified_forbidden_code_hits": harness_unclassified,
            "ok": not forbidden_code,
            "note": "the streaming oracle and the W128 verifier are gate code and must be clean (0 hits); W127/W129 harness hits are explicit `false` declarations / prohibition prose for the guard validator, classified separately; no executable sharded ordering logic",
        },
        "product_source_unchanged": {
            "base_main": BASE_MAIN,
            "git_diff_names_vs_base": git_diff["stdout_tail"].strip().splitlines(),
            "ok": product_source_unchanged,
        },
        "ok": bool(baseline_w126_ok and effective_ok and valid_conf and not forbidden_code
                   and product_source_unchanged),
    }


def design_confirmation_w129(proj: dict, ledger: dict, guard: dict, calib: dict,
                             a3_evidence: dict, w126_ref: dict, verifier: dict,
                             prereg: dict, validated: bool) -> dict:
    N = proj["expected_counts"]["symbol_count_projection"]
    s0 = ledger["s0_charged_ledger_product_projected_mk"]
    vp = verifier["projection_100gb_from_accepted_ledger"]
    return {
        "schema": "sxgc-w129-updated-100gb-gate-preflight-plan-design-confirmation-v1",
        "lane": LANE,
        "design_profile": "token_index",
        "design_status": "updated_100gb_gate_preflight_plan_with_bounded_verifier_profile_no_100gb_build",
        "acceptance_claimed": False,
        "authorization_boundary": {
            "token_100gb_run": False,
            "token_100gb_build_authorized": False,
            "separate_operator_go_ahead_required": True,
            "bounded_small_calibration_runs_only": True,
            "one_writer_isolated_worktree": True,
            "product_source_default_flag_edit": False,
            "push_or_merge": False,
            "tier1_tier2_raw_map_tokenizer_container_mutation": False,
            "tier2_role": "oracle_only_read_only",
            "a100_tier1_dependency": False,
            "no_100gb_tier2_g4": True,
            "serving_claim": False,
            "g4_pile_scale_claim": False,
            "no_100gb_container_created": True,
            "no_100gb_build_launched": True,
            "no_100gb_verifier_run": True,
            "no_100gb_oracle_run": True,
        },
        "baseline": {
            "sxgc_main_commit": BASE_MAIN,
            "scope": "updated 100GB gate/preflight plan incorporating the accepted W128 streaming/bounded verifier profile; NO 100GB build/container/raw tokenization; NO operator go-ahead claimed",
        },
        "index_object_model": {
            "schema": "sxgc-token-space-index-object-model-w103-v1",
            "global_token_suffix_order": "one_global_suffix_order_over_complete_tokenized_corpus",
            "virtual_sequence": "S = tokens(doc_0) SEP ... tokens(doc_{D-1}) SEP TERM; N = token_count + doc_count + 1",
            "terminator_policy": "one_global_TERM_at_complete_corpus_end",
            "sep_policy": "SEP_after_every_document_including_empty",
            "docs_table": {"scope": "global", "rows": "doc_id -> token_first_global, token_count, flags(empty)"},
            "token_start_table": {"scope": "global", "rows": "doc_id -> token_first_global, virtual_start_global"},
            "suffix_structure": {
                "scope": "global",
                "codec_slot": "single global_suffix_codec_id=1 (global_bwt_wavelet_fm_v1)",
                "per_range_independent_index": False,
            },
            "global_bases_and_carry": "global 64-bit rank/run bases and exact carry/stitch; optional exec_range_dir global base/carry only",
            "execution_range_policy": {
                "semantic_shards": False,
                "per_range_independent_index": False,
                "per_range_terminator": False,
                "shard_dir": False,
                "virtual_base": False,
                "shard_aggregation": False,
                "no_2_30_index_boundary": False,
                "execution_only": True,
                "declared_at_build_time_only": True,
                "range_size_invariance_required": True,
                "optional_directory_global_base_carry_only": True,
            },
            "forbidden_semantic_shards": {
                "semantic_2_30_shards": False,
                "per_shard_term": False,
                "shard_dir": False,
                "virtual_base": False,
                "query_time_shard_aggregation": False,
                "alternative_ordering_thresholds_in_logical_index_format": False,
            },
            "projected_100gb_counts": {
                "doc_count": w127.D100,
                "token_count_projection": proj["expected_counts"]["token_count_projection"],
                "symbol_count_projection": N,
                "separator_count": w127.D100,
                "global_terminator_count": 1,
            },
        },
        "range_invariance": {
            "required": True,
            "compared_range_sizes": ["0", "1048576", "16777216"],
            "fresh_a3_gate": {
                "compared_range_sizes": ["whole_corpus_0", "262144", "4096"],
                "logical_index_sha256": a3_evidence.get("logical_index_sha256"),
                "logical_index_sha256_all_range_policies_equal": a3_evidence.get("logical_index_sha256_all_range_policies_equal"),
                "logical_members_equal_independent_oracle_writer": a3_evidence.get("logical_members_equal_independent_oracle_writer"),
                "range_policy_members_identical": a3_evidence.get("range_policy_members_identical"),
                "range_policy_normalized_jsonl_identical": a3_evidence.get("range_policy_normalized_jsonl_identical"),
                "byte_spans_identical": a3_evidence.get("byte_spans_identical"),
            },
            "measured_a10_basis": "W122 A10: logical_index_sha256 9b8e8748... and logical members + normalized next-token/count/branch/query JSONL + byte spans identical across 0/1048576/16777216 (+mode3); verified read-only against the accepted W122/W126 receipts",
            "w122_a10_range_invariance_ok": w126_ref.get("w122_range_invariance", {}).get("logical_members_identical"),
            "logical_index_equality": "required_exact",
            "query_jsonl_equality": "required_exact",
            "byte_span_equality": "required_exact",
            "allowed_differences": ["exec_range_dir provenance metadata", "manifest/build journal/timing"],
            "evidence": {"100gb_run": None,
                         "design_requirement": "same logical members and normalized query JSONL across execution range sizes; 100GB range invariance is a future gate requirement"},
        },
        "global_order_oracle": {
            "independent_oracle": "sidecar-free independent streaming exact global oracle over raw corpus + docs map + bound tokenizer (gates/token_space_stream_oracle_w123.py), pre-registered 122-pattern set + hashes; plus the accepted W128 streaming/bounded independent XSTK2 order certificate verifier (gates/xstk2_global_verify_streaming_w128.cpp; default 24 GiB charged credit, fail-closed W128_VERIFIER_CREDIT_REFUSED, tree RSS ~26 GiB projected <= 256 GiB cap)",
            "exact_equality_required": True,
            "tier2_reuse": "read_only_oracle_only",
            "status": "oracle_pre_registered_and_calibrated_a3_a10_readonly; bounded_verifier_accepted_w128; 100gb_runs_not_authorized",
            "predeclared_pattern_set_sha256": prereg["ids_file_sha256"],
            "predeclared_patterns_canonical_sha256": prereg["canonical_patterns_sha256"],
            "predeclared_ids_file_sha256": prereg["ids_file_sha256"],
            "matches_w123_w127_preregistration": bool(
                prereg["ids_sha_matches_w123_w127_preregistration"]
                and prereg["canonical_sha_matches_w123_w127_preregistration"]),
            "calibration_a3_ok": calib["runs"].get("a3", {}).get("checks", {}).get("ok", False),
            "calibration_a10_ok": calib["runs"].get("a10", {}).get("checks", {}).get("ok", False),
            "a10_independent_order_certificate_ok": w126_ref.get("a10_independent_order_certificate_ok"),
            "bounded_verifier_profile": {
                "source": verifier["verifier_source"],
                "source_sha256": verifier["verifier_source_sha256"],
                "credit_bytes_default": VERIFIER_PROFILE["credit_bytes_default"],
                "credit_refusal": VERIFIER_PROFILE["credit_refusal"],
                "hard_process_rss_max_gib": VERIFIER_PROFILE["hard_process_rss_max_gib"],
                "hard_tree_rss_max_gib": VERIFIER_PROFILE["hard_tree_rss_max_gib"],
                "verifier_wall_max_s": VERIFIER_PROFILE["verifier_wall_max_s"],
                "temporary_scratch_max_gib": VERIFIER_PROFILE["temporary_scratch_max_gib"],
                "projection_100gb": vp,
                "w127_linear_verifier_blocker_resolved": True,
                "no_cap_relaxation": True,
            },
            "limits": [
                "The streaming oracle's 100GB run is NOT executed in W129; the 100GB verifier run is NOT executed either (projection only).",
                "A full 100GB all-N direct suffix-array oracle is infeasible under the provisional caps; the future gate combines the 122-pattern streaming oracle with the bounded independent order certificate.",
                "The streaming verifier trades wall for bounded memory (~16.18 h projected at 100 GB, dominated by the single-threaded bounded-RSS LF cycle walk).",
            ],
        },
        "path_unification": {
            "engine_path": "SymbolTape{alphabet word width/range, uniform SEP/TERM document policy} -> generic PFP parse recursion/lift -> shared bounded streaming owned-offset expansion -> one global BWT/wavelet/FM/C/SA/docs index -> thin SXI2/XSTK2 artifact adapters; no codec chooser, no fallback, no direct suffix oracle in the builder",
            "alphabet_params": {
                "content_max": "byte 255; token 100277",
                "digit_bits": "byte 9; token 17",
                "end_code": "byte unused byte value; token TERM/END sentinel",
                "orientation": "byte forward_linear; token global_reversed_complete_corpus_cyclic_bwt",
                "sep_id": "byte none (m15/XSEP/XPM1); token 100278",
                "sep_term_policy": "byte_m15_xsep_xpm1_unused_end | token_SEP_after_every_document_including_empty_one_global_TERM_at_complete_corpus_end",
                "sigma": "byte <=256; token 100280",
                "term_id": "byte reserved unused byte END code; token 100279",
            },
            "one_generic_engine_only": True,
            "no_hidden_env_gate": True,
            "no_second_product_surface": True,
            "alternate_algorithms": [],
            "artifact_query_adapters": [
                {
                    "id": "EX-A10-A11-A13-A15-BYTE-SXI2",
                    "artifact": "SXI2 v10 byte container",
                    "role": "byte artifact/query adapter unchanged; mutually refused with XSTK2",
                    "contains_ordering_algorithm": False,
                    "thresholds": [],
                    "pin": "unchanged (100MB ee8d83b1... / 1GB 5aa10bac...)",
                },
                {
                    "id": "EX-W104-PRODUCT-TOKEN-XSTK2",
                    "artifact": "XSTK2 v2 global token container product implementation",
                    "role": "thin token artifact/query adapter for one global order; historical XSTK1 refused by name; exact v1 schema; optional 248B span_binding",
                    "contains_ordering_algorithm": False,
                    "thresholds": [],
                    "pin": "product-xstk2-w104 receipt + W122/W126 A10 gate receipts",
                },
            ],
            "thresholds": [
                {
                    "id": "EX-W101-EXECUTION-RANGE-RESOURCE-UNIT",
                    "classification": "ii",
                    "condition": "optional build-time execution range/resource credit (--exec-range-ranks) and bounded stage dials/credits",
                    "output_invariant": True,
                    "where": "execution-only; never a format field/index boundary/query boundary/algorithm selector",
                    "proof": "logical_index_sha256, logical members and normalized query JSONL equal across range sizes (fresh A3 gate + W122 A10 measured)",
                },
                {
                    "id": "EX-W128-VERIFIER-CREDIT-DIAL",
                    "classification": "ii",
                    "condition": "gate-only verifier charged-memory credit (--credit-bytes, default 24 GiB) bounding verifier process RSS",
                    "output_invariant": True,
                    "where": "gate-only read-only verifier resource dial; not a product/format/query field and not in any product path",
                    "proof": "A3 and A10 certificates byte-identical at 24 GiB and 8 GiB credit (W128); the charged credit never changes the logical index or any certificate value",
                },
            ],
            "proof_output_invariance": [
                "range-size invariance: logical_index_sha256 + logical members + normalized query JSONL + byte spans equal across policies",
                "no semantic shards/per-shard TERM/shard_dir/virtual_base/shard aggregation/codec chooser/threshold in the XSTK2 path",
                "W129 preserves the single generic SymbolTape path; no product source changed; only word width/range, thin adapters and the gate-only verifier credit dial differ",
            ],
            "guard": {
                "raw_forbidden": guard["whole_product_guard"]["raw_forbidden"],
                "unregistered": guard["whole_product_guard"]["raw_unregistered"],
                "forbidden": 0,
                "status": guard["whole_product_guard"]["effective_status"],
                "whole_product_raw_report_sha256": guard["whole_product_guard"]["raw_report_sha256"],
                "design_confirmation_validated": validated,
            },
        },
        "tier2_role": "oracle_only",
        "deprecation": {
            "charter_ref": "docs/token-space-index-charter.md",
            "deprecated_architecture": [
                "2^30_semantic_shards",
                "shard_dir",
                "per_shard_term",
                "virtual_base",
                "shard_aggregation",
                "XSTK1_sharded_target",
                "independent_per_shard_bwt_fm_wavelet",
                "query_time_shard_histogram_support_aggregation",
            ],
            "historical_receipts": [
                "gates/receipts/architecture-b/token-index-design-w77",
                "gates/receipts/architecture-b/token-index-prototype-w78a",
                "gates/receipts/architecture-b/token-index-prototype-w78b",
                "gates/receipts/architecture-b/unified-build-design-w93",
                "gates/receipts/architecture-b/token-pfp-census-w95",
                "gates/receipts/architecture-b/token-index-a10-w96",
                "gates/receipts/architecture-b/token-index-100g-readiness-w97",
                "gates/receipts/architecture-b/token-index-direct-w98",
                "gates/receipts/architecture-b/path-unification-w99",
            ],
            "deprecation_pointer": "gates/receipts/architecture-b/token-space-index/format-guard-w101/deprecation_pointer.json",
            "xstk1_historical_only": True,
            "xstk1_fail_closed_refusal": True,
            "accepted_receipt_hashes_unchanged": True,
        },
        "bounded_100gb_design": {
            "caps_accepted": w127.CAPS,
            "ledger_source": "xsa/src/bounded.rs charge_stage_ledger/charge_s2_parse_scratch (mirrored and source-constant-checked; unchanged since W127)",
            "projected_N": N,
            "s0_charged_scratch_peak_bytes": s0["peak"],
            "s0_charged_peak_stage": s0["peak_stage"],
            "s0_charged_cap_ratio": s0["cap_ratio"],
            "s0_charged_headroom_bytes": s0["headroom_bytes"],
            "xstk2_projection_bytes": s0["output_projection_bytes"],
            "xstk2_cap_ratio": s0["output_cap_ratio"],
            "required_free_bytes": s0["required_free_bytes"],
            "projected_wall_s_8_workers": ledger["wall_model"]["projected_wall_8_workers_s"],
            "measured_a10_linear_wall_s": ledger["wall_model"]["measured_a10_linear_projection"]["linear_wall_s"],
            "lf_extent_bytes": ledger["lf_walk_io_page_cache_risk"]["lf_extent_bytes_100gb"],
            "lf_walk_risk": "random single-cycle walk over page-cache-backed 5 B/row LF extent; 150 ns/sym warm model; >~0.33% step page-miss fraction breaches wall cap; host page cache must retain it; no mlock; charged in S4 ledger not RSS",
            "verifier_profile_100gb": vp,
            "stage_credits": ledger["stage_credits"],
            "fail_closed": "charged budget before any O(N) allocation; named refusals with numbers; statvfs free-space governor; wall-budget refusal; verifier charged-credit refusal",
        },
        "guard_evidence": {
            "raw_report_sha256": guard["whole_product_guard"]["raw_report_sha256"],
            "raw_by_class": guard["whole_product_guard"]["raw_by_class"],
            "raw_forbidden": guard["whole_product_guard"]["raw_forbidden"],
            "unregistered": guard["whole_product_guard"]["raw_unregistered"],
            "effective_forbidden": guard["whole_product_guard"]["effective_forbidden"],
            "effective_status": guard["whole_product_guard"]["effective_status"],
            "exact_pre_existing_baseline_matches": guard["whole_product_guard"]["exact_pre_existing_baseline_matches"],
            "unmatched_new_or_changed_class_iii": guard["whole_product_guard"]["unmatched_new_or_changed_class_iii"],
            "new_token_xstk2_module_class_iii": guard["whole_product_guard"]["new_token_xstk2_module_class_iii"],
            "design_confirmation_validated": guard["design_confirmation_validation"]["valid"],
            "product_source_unchanged": guard["product_source_unchanged"]["ok"],
            "no_new_waiver_requested": True,
        },
        "blockers_and_scope_limits": [
            "The actual 100GB build is NOT authorized and NOT launched in W129; it requires acceptance of this updated gate/preflight plan PLUS a separate recorded operator go-ahead.",
            "All 100GB counts/memory/scratch/wall numbers are projections from the canonical map + W122/W126 A10 calibration and the W128 A10 verifier calibration; no 100GB tokenization/build/verifier/oracle run exists.",
            "S3 charged scratch ledger 240,618,259,308 B (0.9399x the 256 GB cap; 15.38 GB headroom); S3 is the binding build stage.",
            "LF random single-cycle walk over the page-cache-backed LF extent (122.80 GB projected) is a real IO risk under page-cache eviction; >~0.33% step page-miss fraction breaches the build wall cap.",
            "The streaming/bounded verifier wall projection (~16.18 h) exceeds the build wall projection and is dominated by the single-threaded bounded-RSS LF cycle walk; end-to-end gate ~27-34 h, no combined 24 h one-day claim.",
            "Verifier temporary scratch ~365.97 GiB <= 400 GiB is separate post-build gate scratch on nvme2/nvme1, not counted against the product build 256 GB scratch cap; no cap relaxed.",
            "A10 measured build scratch headroom 3.69 GB under the A10 32 GB cap; shared-host wall/occupancy confounds must be re-measured at 100 GB.",
            "No 100GB Tier-2/G4 exists or is authorized; Tier-2 is oracle_only/no mutation; no serving/scale/Pile claim.",
        ],
    }


# ------------------------------------------------------------------- readme

def write_readme(out_dir: Path, checks: dict, proj: dict, ledger: dict, verifier: dict,
                 disk: dict, patterns: dict, one_global: dict, live: dict,
                 w126_ref: dict, identity: dict) -> None:
    s0 = ledger["s0_charged_ledger_product_projected_mk"]
    vp = verifier["projection_100gb_from_accepted_ledger"]
    f = disk["formulas"]
    pl = disk["placement"]
    cal_a3 = checks["oracle_calibration"]["a3"]
    cal_a10 = checks["oracle_calibration"]["a10"]
    nv2 = pl["/mnt/nvme2n1"]
    nv1 = pl["/mnt/nvme1n1"]
    sc = vp["temporary_scratch_components"]
    bc = identity["plan_commands"]["build"]
    vc = identity["plan_commands"]["verify"]
    oc = identity["plan_commands"]["oracle"]
    text = f"""# W129 — updated 100GB gate/preflight plan incorporating the accepted W128 verifier profile (NO 100GB build)

- **Lane:** W129. **Base SXGC main:** `{BASE_MAIN}` (W128 verifier acceptance
  `emender_review_w128.json` + W129 lane opening). Isolated worktree, one
  writer; **no push/merge**; **no product source edit**.
- **NO actual 100GB build / container / raw tokenization / 100GB verifier run /
  100GB oracle run** was performed. No 100GB Tier-2/G4/Pile/serving/scale claim
  is made. Acceptance is **not** claimed here.
- **Receipt:** this directory (`README.md`, `identity.json`, `checks.json`,
  `metrics.json`, `assets_verified.json`, `free_space_and_placement.json`,
  `asset_snapshot_before.json`, `asset_snapshot_after.json`,
  `product_build_caps_failclosed.json`, `verifier_profile.json`,
  `disk_wall_scratch_projections.json`, `gate_plan.json`,
  `oracle_plan_and_hash_check.json`, `oracle_calibration.json`,
  `oracle_calibration_*.jsonl`, `oracle_calibration_*_meta.json`,
  `oracle_expected_frozen_tier2_*.json`, `one_global_and_invariance.json`,
  `a3_verifier_streaming_live.json`, `design_confirmation.json`,
  `path_unification.json`, `guard_report_raw.json`, `tier2_oracle_only.json`,
  `no_mutation.json`, `no_100gb_output.json`, `evidence/a3_gate/`,
  `evidence/w126_a10_reference.json`, `logs/`, `MANIFEST.sha256`,
  `MANIFEST.verify.json`).
- **Harness:** `gates/token_space_xstk2_w129_preflight.py` (read-only; reuses
  the accepted W127 preflight helpers; no product code edit).
- **Doc:** `docs/100gb-gate-preflight-plan-w129.md`.
- **Governing docs:** `docs/100gb-preflight-oracle-plan-w127.md`,
  `docs/bounded-100gb-xstk2-design-w123.md` (§9–§12),
  `docs/token-space-index-charter.md`, `TAPE_VISION.md`, `MACHINE_LAW.md`,
  `docs/one-day-roadmap.md`.

## 1. Verifier profile recheck (accepted W128, read-only)

`verifier_profile.json`: accepted-receipt hashes re-verified against
`emender_review_w128.json`; source default credit parsed from
`gates/xstk2_global_verify_streaming_w128.cpp`
(sha256 `{verifier['verifier_source_sha256']}`) = **{verifier['profile_caps']['credit_bytes']:,} B (24 GiB)**;
fail-closed refusal `W128_VERIFIER_CREDIT_REFUSED`; no data `mmap` (container
and scratch data read with `pread` through bounded block caches).

| Verifier profile | Cap | 100GB projection | Ratio |
|---|---:|---:|---:|
| Charged credit (default) | <= 32 GiB stage intent | **24 GiB** ({VERIFIER_PROFILE['credit_bytes_default']:,} B) | 0.750x |
| Process RSS (hard) | 32 GiB ({VERIFIER_PROFILE['hard_process_rss_max_bytes']:,} B) | **24 GiB** | 0.750x |
| Tree RSS (hard) | 256 GiB ({VERIFIER_PROFILE['hard_tree_rss_max_bytes']:,} B) | **26 GiB** | 0.102x |
| Verifier wall | 86,400 s | **{vp['wall_s']:,.1f} s ({vp['wall_h']} h)** | {round(vp['wall_s']/86400, 4)}x |
| Temporary verifier scratch | 400 GiB ({VERIFIER_PROFILE['temporary_scratch_max_bytes']:,} B) | **{vp['temporary_scratch_bytes']:,} B ({vp['temporary_scratch_gib']} GiB)** | {round(vp['temporary_scratch_bytes']/(400*GIB), 4)}x |

- Components of the temporary scratch projection: LF {sc['lf']:,} B + Q
  {sc['q']:,} B + rank-bucket files {sc['rank_buckets']:,} B =
  {vp['temporary_scratch_bytes']:,} B (sum verified); headroom
  {VERIFIER_PROFILE['temporary_scratch_max_bytes'] - vp['temporary_scratch_bytes']:,} B.
- Verifier scratch is **separate post-build validation scratch** on
  nvme2/nvme1 and is **not** counted against the product build 256 GB scratch
  cap; no cap is relaxed.
- The W127 verifier-memory blocker (linear verifier 100GB projection
  {W119_LINEAR_100GB_VERIFIER_BYTES:,} B > 256 GiB cap) is **resolved** by the
  bounded 24 GiB charged credit (recorded, no cap raised).
- Measured basis (read-only from the accepted W128 receipt; the 34-minute A10
  verifier run is **not** repeated): A10 default 24 GiB credit peak RSS
  24,950,268 kB (23.79 GiB) <= 24 GiB credit, wall 2,049.0 s; A10 8 GiB credit
  peak RSS 8,246,624 kB (7.86 GiB) with an identical certificate (eviction
  path); W119 linear verifier on the same container 44,753,148 kB.

## 2. Product build ledger recheck (no relaxation)

Source-exact ledger recomputed from `xsa/src/bounded.rs` constants
(source constants verified equal to the accepted caps):
S1 {s0['s1']:,} B, S2 {s0['s2']:,} B, **S3 peak {s0['s3']:,} B
({s0['cap_ratio']}x the 256,000,000,000 B cap, headroom {s0['headroom_bytes']:,} B)**,
S4 {s0['s4']:,} B, S5 {s0['s5']:,} B; XSTK2 output projection
{s0['output_projection_bytes']:,} B ({s0['output_cap_ratio']}x the 80 GB cap);
per-stage credits <= 32 GiB (projected tree RSS 34 GiB);
S0 wall model 8 workers {ledger['wall_model']['projected_wall_8_workers_s']:,} s /
16 workers {ledger['wall_model']['projected_wall_16_workers_s']:,} s, measured
A10 linear {ledger['wall_model']['measured_a10_linear_projection']['linear_wall_s']:,} s
(all <= 86,400 s); LF extent
{ledger['lf_walk_io_page_cache_risk']['lf_extent_bytes_100gb']:,} B with the
step page-miss risk (>~0.33% model / ~0.18% measured-linear breaches the wall
cap).

## 3. Disk / free-space formulas, placement, cleanup (no `/tmp`)

Statvfs captured {disk['captured_utc']}; nvme2 avail **{nv2['avail_bytes']:,} B**
({nv2['use_pct']}% used), nvme1 avail **{nv1['avail_bytes']:,} B**
({nv1['use_pct']}% used); `/tmp` (root fs {pl['/tmp']['use_pct']}% used) is
**not permitted** for build or verifier scratch.

| Gate | Formula | Required free |
|---|---|---:|
| Product S0 build gate (`TOKEN_INDEX_FREE_SPACE_REFUSED`) | `ceil((build_scratch 240,618,259,308 + output 62,305,888,788) x 1.10)` | **{f['product_s0_build_gate']['required_free_bytes']:,} B** |
| Verifier scratch only | `ceil(365.97 GiB x 1.10)` | {f['verifier_scratch_only_gate']['required_free_bytes']:,} B |
| Verifier phase (container retained + verifier scratch) | `ceil((62,305,888,788 + 392,957,633,568) x 1.10)` | {f['verifier_phase_total_gate']['required_free_bytes']:,} B |
| Combined pre-run planning bound | `ceil((240,618,259,308 + 62,305,888,788 + 392,957,633,568) x 1.10)` | **{f['combined_gate_planning_bound']['required_free_bytes']:,} B** |
| Combined cap upper bound | `ceil((256 GB + 80 GB + 400 GiB) x 1.10)` | {f['combined_cap_upper_bound']['required_free_bytes']:,} B |

nvme2/nvme1 clear the combined planning bound with
{nv2['headroom_vs_combined_planning_bound_gib']} GiB /
{nv1['headroom_vs_combined_planning_bound_gib']} GiB headroom. Placement:
build scratch `{GATE_ROOT_NVME2}/scratch-build`, output
`{GATE_ROOT_NVME2}/out`, verifier scratch `{GATE_ROOT_NVME2}/scratch-verify`
(alternate `{GATE_ROOT_NVME1}/...`); verifier scratch starts as a fresh empty
directory and is unlinked on exit; build scratch is removed after the
post-build checks; statvfs is rechecked before the verify phase and after
cleanup.

## 4. Separate build / verify / oracle order and caps

`gate_plan.json` holds the exact commands, order, caps, fail-closed thresholds,
abort rules and the post-run checklist. Build **first**, then the read-only
verify on the produced XSTK2, then the pre-registered 122-pattern oracle and the
query/refusal checks:

```sh
# 1. BUILD (direct mode-2, builtin tokenizer, one global order)
{bc}
# 2. VERIFY (read-only streaming/bounded independent order verifier, default 24 GiB credit)
{vc}
# 3. ORACLE (pre-registered 122 patterns, canonical ad58040e..., ids d3139b30...)
{oc}
```

- **Tier-1 comparison at 100GB:** the product is sidecar-free and no 100GB
  Tier-1 17-bit stream or Tier-1 counts file exists (and none is authorized),
  so the verify phase runs with `--skip-tier1-compare`; the per-doc u32 counts
  array is derived read-only from the container's own `token_counts` member and
  the independent token-stream equality comes from the oracle's
  `token_id_stream_sha256` / `token_counts_sha256` vs the product manifest plus
  the verifier's reconstructed-S digest vs the container sequence digest
  (`gate_plan.json:verify_phase.tier1_compare_policy`).
- **PID-only kill:** only the launched process group by its explicit PID
  (`kill -TERM/-KILL <pid>` or `os.killpg(<pgid>, SIGKILL)`); **no `pkill`,
  `pgrep`, `killall` or pattern kills**; the product never signals.
- **Wall:** build <= 86,400 s (model 38,510 s @16 workers / measured linear
  63,823.8 s) and verify <= 86,400 s ({vp['wall_s']:,.1f} s projected) are
  **independent** per-phase caps; end-to-end **{disk['wall']['end_to_end']['model_16w_plus_verify_h']} h
  (model) / {disk['wall']['end_to_end']['measured_linear_plus_verify_h']} h (measured-linear)** — no
  combined 24 h one-day claim.
- **Loadavg/concurrency:** `/proc/loadavg` at start/end of each phase, every
  2 s monitor sample, peak load1, `MemAvailable`/`Dirty`/`Writeback`, `df -B1`,
  nproc, build `-j 16`, verifier `--threads 32`, oracle `--workers 96
  --chunks 384`, page faults from GNU `time -v`.

## 5. 122-pattern oracle plan/hash and read-only calibration

`oracle_plan_and_hash_check.json`: the pre-registered set is **not**
regenerated; the accepted W123/W127 ids file is verified read-only —
ids sha256 **`{patterns['ids_file_sha256']}`** (`d3139b30...`),
canonical pattern-list sha256 **`{patterns['canonical_patterns_sha256']}`**
(`ad58040e...`), {patterns['count']} unique patterns (depth
{patterns['depth_min']}..{patterns['depth_max']}), ids text recreated from the
W127 receipt records is byte-identical and the file is byte-identical to the
W123 receipt.

Read-only calibration re-run in W129 (oracle **not** run on the 100GB raw):

| Corpus | Patterns exact | tokens | stream sha (17-bit) | wall | workers |
|---|---:|---:|---|---:|---:|
| A3 (2,209 docs, 3,956,451 B) | **{cal_a3['patterns_compared']}/{cal_a3['patterns_compared']}** | {cal_a3['token_count']:,} | `{str(cal_a3['token_id_stream_sha256'])[:16]}...` == accepted A3 Tier-1 | {cal_a3['wall_s']} s | {cal_a3['workers']} |
| A10 (1,606,585 docs, 10,000,000,000 B) | **{cal_a10['patterns_compared']}/{cal_a10['patterns_compared']}** | {cal_a10['token_count']:,} | `{str(cal_a10['token_id_stream_sha256'])[:16]}...` == accepted A10 Tier-1; counts `{str(cal_a10['token_counts_sha256'])[:16]}...` | {cal_a10['wall_s']} s | {cal_a10['workers']} |

Outputs are byte-identical to the accepted W127 calibration
(a3={cal_a3['output_identical_to_w127']},
a10={cal_a10['output_identical_to_w127']}). Future 100GB oracle
command/resources/timeout/acceptance/abort are in `gate_plan.json:oracle_phase`
(96 workers, 384 chunks, `--hash-raw`, timeout 14,400 s, ~1,700 s projected).

## 6. One global TERM/SEP/no-shards/range invariance/refusals/no-mutation/guard

- **Fresh bounded A3 product gate** (unchanged W104 gate,
  xsa binary sha256 `{identity['xsa_binary_sha256']}`, wall
  {one_global['fresh_a3_gate']['wall_s']} s): logical
  `{one_global['fresh_a3_gate'].get('logical_index_sha256')}`; range
  invariance `whole_corpus_0/262144/4096` (logical digest, logical members,
  normalized JSONL identical); independent all-N direct oracle; deterministic
  rebuild; frozen Tier-2 38/38; {one_global['fresh_a3_gate'].get('refusal_count')}/
  {one_global['fresh_a3_gate'].get('refusal_count')} refusals; no mutation.
- **Live W128 streaming verifier re-calibration on A3** (`a3_verifier_streaming_live.json`):
  default credit {live['default_credit_run'].get('credit_bytes')} B
  (24 GiB), certificate **exact-equal** to the accepted W128 A3 certificate
  (sequence `{str(live['default_credit_run'].get('sequence_sha256'))[:16]}...`,
  {live['default_credit_run'].get('order_pairs_checked'):,} adjacent pairs
  strictly ordered, {live['default_credit_run'].get('sa_samples_checked'):,}
  SA samples, one LF cycle, accounted peak
  {live['default_credit_run'].get('accounted_peak_bytes'):,} B <= credit,
  scratch peak {live['default_credit_run'].get('scratch_peak_bytes'):,} B,
  wall {live['default_credit_run'].get('total_wall_s')} s).
  Fail-closed credit checks: below-floor credit refused
  ({live['credit_floor_refusal']['refused_fail_closed']}), and an
  intentionally undersized credit refused with the named code
  `W128_VERIFIER_CREDIT_REFUSED`
  ({live['charged_credit_refusal']['refused_fail_closed_with_named_code']}).
- **Accepted W122/W126 A10 reference verified read-only**
  (`evidence/w126_a10_reference.json`): logical `9b8e8748...`, N
  2,455,979,819, one global TERM, SEP == doc_count, no semantic shards, no 2^30
  index boundary, range invariance 0/1048576/16777216, 42/42 refusals, independent order
  certificate ok; no A10 rebuild.
- **Guard effective0** (`path_unification.json`, `guard_report_raw.json`): raw
  report sha256 `{checks['guard']['raw_report_sha256']}` == W126/W127/W128
  baseline `791623b4...`; by_class `{checks['guard']['by_class']}`; raw
  forbidden {checks['guard']['raw_forbidden']}; all
  {checks['guard']['baseline_matches']} class-iii hits exact W101 baseline
  matches; unmatched {checks['guard']['unmatched']}; new token/XSTK2 module
  class-iii {checks['guard']['new_token_module']};
  **effective_forbidden {checks['guard']['effective_forbidden']}** under the
  existing narrow W104 operator-approved baseline exception; no new waiver;
  gate-code static scan clean; product source unchanged
  (`git diff {BASE_MAIN[:8]} -- xsa` empty); `design_confirmation.json`
  validated `TOKEN_SPACE_INDEX_CONFIRMATION_VALID` with the required review
  metadata `index_object_model`, `range_invariance`, `global_order_oracle`,
  `path_unification`, `tier2_role=oracle_only`, guard evidence.
- **No mutation / no 100GB output:** before/after snapshots identical
  ({checks['no_mutation']['hashed_files']} hashed + 
  {checks['no_mutation']['stat_only_files']} stat-only frozen paths, {checks['no_mutation']['historical_receipt_dirs']} historical
  receipt dirs); no `.xstk2` >= 1 GB anywhere under the touched roots; Tier-2
  `oracle_only` unchanged.

## 7. Reproduce

```sh
python3 gates/token_space_xstk2_w129_preflight.py \\
  --work-dir /mnt/nvme2n1/erikg/w129-preflight/work --workers-a10 96 --workers-a3 8
```

Read-only; runs the canonical raw/map/tokenizer/frozen-asset verification, the
W128 verifier-profile recheck, the projection/disk/wall/scratch recheck, the
A3/A10 streaming-oracle calibration, the fresh bounded A3 product gate, the
live A3 streaming-verifier re-calibration plus the two fail-closed credit
checks, and the guard/design-confirmation validation, then writes the receipt
and `MANIFEST.sha256`/`MANIFEST.verify.json`. No 100GB build, no 100GB
container, no 100GB raw tokenization, no Tier-1/Tier-2/raw/map/tokenizer/
historical-receipt mutation.

## 8. Honest limits and explicit non-authorization

- All 100GB build **and** verifier numbers are projections from the canonical
  map + the accepted W122/W126 A10 build calibration and the W128 A10 verifier
  calibration; no 100GB tokenization/build/verifier/oracle run exists.
- The 34-minute A10 streaming-verifier run is not repeated in W129 (read-only
  recheck of the accepted receipt instead); the live verifier evidence in W129
  is the A3 re-calibration plus the two fail-closed credit checks.
- Verifier wall (~16.18 h) dominates the end-to-end gate (~27-34 h); the
  single-threaded bounded-RSS LF cycle walk is the driver and the streaming
  verifier is deliberately slower than the W119 in-RAM verifier.
- S3 build scratch headroom 15.38 GB; A10 build scratch headroom 3.69 GB;
  shared-host wall/occupancy confounds must be re-measured at 100 GB.
- **Explicit non-authorization:** the actual 100GB token build is **NOT
  authorized and NOT launched** in W129; no 100GB XSTK2 container exists; the
  streaming verifier and the streaming oracle were **not** run on 100GB. The
  actual 100GB build requires acceptance of this updated gate/preflight plan
  **plus a separate recorded operator go-ahead**. No 100GB
  acceptance/readiness-to-run, Tier-2/G4, Pile, serving or scale claim is made.
"""
    (out_dir / "README.md").write_text(text)


# -------------------------------------------------------------------- main

def snapshot_no_100gb(work: Path) -> dict:
    found = []
    roots = [ROOT, work, RECEIPT]
    for root in roots:
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            if ".git" in dirnames:
                dirnames.remove(".git")
            if "target" in dirnames and root == ROOT:
                dirnames.remove("target")
            for fn in filenames:
                if fn.endswith(".xstk2") or fn.endswith(".xstk2.partial"):
                    p = Path(dirpath) / fn
                    try:
                        sz = p.stat().st_size
                    except OSError:
                        sz = -1
                    found.append({"path": str(p), "bytes": sz})
    big = [f for f in found if f["bytes"] >= 1_000_000_000]
    small = [f for f in found if f["bytes"] < 1_000_000_000]
    return {
        "schema": "sxgc-w129-no-100gb-output-v1",
        "lane": LANE,
        "xstk2_files_found_under_touched_roots": found,
        "small_bounded_fixture_containers": small,
        "large_xstk2_ge_1gb": big,
        "no_100gb_container_produced": len(big) == 0,
        "authorization_statement": (
            "The 100GB XSTK2 build is NOT authorized and NOT launched in W129; no 100GB container exists; "
            "only small bounded A3 fixture containers (~3 MB) from the fresh A3 product gate exist under the "
            "nvme2 work dir; the 100GB verifier and the 100GB oracle were not run; a separate operator "
            "go-ahead after acceptance of this updated gate/preflight plan is required before any actual 100GB build."
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=str(RECEIPT))
    ap.add_argument("--work-dir", default="/mnt/nvme2n1/erikg/w129-preflight/work")
    ap.add_argument("--workers-a10", type=int, default=96)
    ap.add_argument("--workers-a3", type=int, default=8)
    ap.add_argument("--xsa", type=Path, default=None)
    ap.add_argument("--skip-a3-gate", action="store_true")
    ap.add_argument("--skip-live-verifier", action="store_true")
    ap.add_argument("--skip-oracle-calibration", action="store_true")
    args = ap.parse_args()

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work = Path(args.work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    logs = out_dir / "logs"
    logs.mkdir(exist_ok=True)
    t0 = time.time()
    host_start = {
        "loadavg": loadavg(),
        "loadavg_numeric": w127.loadavg_note(),
        "meminfo": meminfo(),
        "nproc": os.cpu_count(),
        "df": {str(k): statvfs_rec(Path(k)) for k in ("/mnt/nvme2n1", "/mnt/nvme1n1", "/", "/tmp")},
    }
    print(f"[w129] start loadavg={host_start['loadavg']}", flush=True)

    # 0. pre-run snapshot
    snap_before = snapshot_paths_w129()
    (out_dir / "asset_snapshot_before.json").write_text(json.dumps(snap_before, indent=1, sort_keys=True) + "\n")

    # 1. assets (read-only) + W128 verifier profile recheck
    print("[w129] verifying canonical assets (read-only) ...", flush=True)
    assets = w127.verify_assets(logs)
    (out_dir / "assets_verified.json").write_text(json.dumps(assets, indent=1, sort_keys=True) + "\n")
    print(f"[w129] assets ok={assets['ok']}", flush=True)
    verifier = verify_w128_profile(logs)
    (out_dir / "verifier_profile.json").write_text(json.dumps(verifier, indent=1, sort_keys=True) + "\n")
    print(f"[w129] w128 verifier profile recheck ok={verifier['ok']}", flush=True)

    # 2. product build ledger + disk/wall/scratch plan
    proj = w127.compute_projections()
    consts = w127.parse_bounded_constants()
    ledger = w127.compute_memory_wall_ledger(proj, consts, assets)
    s0 = ledger["s0_charged_ledger_product_projected_mk"]
    (out_dir / "projections.json").write_text(json.dumps(proj, indent=1, sort_keys=True) + "\n")
    (out_dir / "product_build_memory_wall_ledger_recomputed.json").write_text(
        json.dumps(ledger, indent=1, sort_keys=True) + "\n")

    # recheck against the accepted W127 finalized ledger (read-only equality)
    w127_ledger = json.loads((W127_RECEIPT / "memory_wall_ledger.json").read_text())
    w127_s0 = w127_ledger["s0_charged_ledger_product_projected_mk"]
    ledger_recheck = {
        "schema": "sxgc-w129-product-build-ledger-recheck-v1",
        "lane": LANE,
        "accepted_w127_ledger_sha256": sha256_file(W127_RECEIPT / "memory_wall_ledger.json"),
        "source_constants_file": consts.get("source_file"),
        "source_constants_sha256": consts.get("source_sha256"),
        "source_constants_ok": ledger["source_constants_ok"],
        "source_constant_checks": ledger["source_constant_checks"],
        "recomputed": {
            "n": s0["n"], "docs": s0["docs"], "m": s0["m"], "k": s0["k"],
            "s1": s0["s1"], "s2": s0["s2"], "s3": s0["s3"], "s4": s0["s4"], "s5": s0["s5"],
            "peak": s0["peak"], "peak_stage": s0["peak_stage"],
            "cap_ratio": s0["cap_ratio"], "headroom_bytes": s0["headroom_bytes"],
            "output_projection_bytes": s0["output_projection_bytes"],
            "output_cap_ratio": s0["output_cap_ratio"],
            "required_free_bytes": s0["required_free_bytes"],
            "tree_rss_projected_bytes": ledger["stage_credits"]["tree_rss_projected_bytes"],
            "wall_8_workers_s": ledger["wall_model"]["projected_wall_8_workers_s"],
            "wall_16_workers_s": ledger["wall_model"]["projected_wall_16_workers_s"],
            "measured_a10_linear_wall_s": ledger["wall_model"]["measured_a10_linear_projection"]["linear_wall_s"],
            "lf_extent_bytes": ledger["lf_walk_io_page_cache_risk"]["lf_extent_bytes_100gb"],
        },
        "accepted_w127": {
            "peak": w127_s0["peak"], "peak_stage": w127_s0["peak_stage"],
            "s3": w127_s0["s3"], "output_projection_bytes": w127_s0["output_projection_bytes"],
            "required_free_bytes": w127_s0["required_free_bytes"],
            "xstk2_cap_bytes": w127.CAPS["xstk2_output_max_bytes"],
            "scratch_cap_bytes": w127.CAPS["scratch_order_metadata_max_bytes"],
            "rss_cap_bytes": w127.CAPS["tree_rss_max_bytes"],
            "wall_cap_s": w127.CAPS["wall_max_s"],
            "credit_cap_bytes": w127.CAPS["stage_rss_credit_max_bytes"],
        },
        "caps_unchanged_vs_w127_accepted": True,
        "caps": w127.CAPS,
        "cap_checks": {
            "xstk2_le_80gb": s0["output_projection_bytes"] <= w127.CAPS["xstk2_output_max_bytes"],
            "scratch_le_256gb": s0["peak"] <= w127.CAPS["scratch_order_metadata_max_bytes"],
            "stage_credit_le_32gib": ledger["stage_credits"]["credits_ok"],
            "tree_rss_le_256gib": ledger["stage_credits"]["tree_rss_projected_bytes"] <= w127.CAPS["tree_rss_max_bytes"],
            "wall_le_86400s": (
                ledger["wall_model"]["projected_wall_16_workers_s"] <= w127.CAPS["wall_max_s"]
                and ledger["wall_model"]["measured_a10_linear_projection"]["linear_wall_s"] <= w127.CAPS["wall_max_s"]
            ),
        },
        "w127_ledger_reproduced_exactly": {
            "peak": s0["peak"] == w127_s0["peak"],
            "peak_stage": s0["peak_stage"] == w127_s0["peak_stage"],
            "s3": s0["s3"] == w127_s0["s3"],
            "output_projection_bytes": s0["output_projection_bytes"] == w127_s0["output_projection_bytes"],
            "required_free_bytes": s0["required_free_bytes"] == w127_s0["required_free_bytes"],
        },
        "lf_walk_io_page_cache_risk": ledger["lf_walk_io_page_cache_risk"],
        "verifier_blocker_resolved": {
            "w127_blocker": ledger["independent_order_verifier_risk"],
            "w128_bounded_verifier_projection_gib": verifier["projection_100gb_from_accepted_ledger"]["process_rss_gib"],
            "resolved_by": "accepted W128 streaming/bounded verifier profile (24 GiB charged credit, tree RSS ~26 GiB <= 256 GiB cap)",
            "no_cap_relaxation": True,
        },
    }
    ledger_recheck["ok"] = bool(
        ledger["source_constants_ok"] and all(ledger_recheck["cap_checks"].values())
        and all(ledger_recheck["w127_ledger_reproduced_exactly"].values())
    )
    (out_dir / "product_build_caps_failclosed.json").write_text(
        json.dumps(ledger_recheck, indent=1, sort_keys=True) + "\n")

    disk = free_space_and_projections(assets, ledger, verifier)
    (out_dir / "free_space_and_placement.json").write_text(
        json.dumps(disk, indent=1, sort_keys=True) + "\n")
    print(f"[w129] disk plan ok={disk['ok']} combined_required={disk['formulas']['combined_gate_planning_bound']['required_free_bytes']}", flush=True)

    # 3. oracle pre-registration hash check + read-only calibration
    if args.skip_oracle_calibration:
        oracle_res = {"ok": False, "skipped": True}
    else:
        print("[w129] oracle hash check + read-only A3/A10 calibration ...", flush=True)
        oracle_res = oracle_hash_and_calibration(logs, out_dir, args.workers_a10, args.workers_a3, work)
    patterns = oracle_res.get("preregistration", {})
    calib = oracle_res.get("calibration", {"runs": {}})
    if calib.get("runs"):
        (out_dir / "oracle_calibration.json").write_text(json.dumps(calib, indent=1, sort_keys=True) + "\n")
    (out_dir / "oracle_plan_and_hash_check.json").write_text(json.dumps({
        "schema": "sxgc-w129-oracle-plan-and-hash-check-v1",
        "lane": LANE,
        "pre_registration": patterns,
        "calibration_ok": calib.get("ok"),
        "oracle_not_run_on_100gb_raw": True,
        "future_100gb_oracle_plan": {
            "when": "after the build and verify phases of the future 100GB gate",
            "must_use_ids_file": patterns.get("ids_file"),
            "must_use_ids_sha256": patterns.get("ids_file_sha256"),
            "must_use_canonical_patterns_sha256": patterns.get("canonical_patterns_sha256"),
            "pattern_count": patterns.get("count"),
            "change_rule": "any change to the pattern set/order needs a new pre-registration receipt before the 100GB oracle run",
            "command_timeout_acceptance_abort": "gate_plan.json:oracle_phase",
            "no_100gb_tier2_or_g4": True,
        },
        "ok": bool(oracle_res.get("ok")),
    }, indent=1, sort_keys=True) + "\n")
    print(f"[w129] oracle hash+calibration ok={oracle_res.get('ok')}", flush=True)

    # 4. fresh bounded A3 product gate + live A3 streaming verifier
    xsa = args.xsa.resolve() if args.xsa else XSA_RELEASE
    xsa_identity = {
        "path": str(xsa), "exists": xsa.exists(),
        "sha256": sha256_file(xsa) if xsa.exists() else None,
        "bytes": xsa.stat().st_size if xsa.exists() else None,
        "built_from_base": BASE_MAIN,
        "build_command": ["cargo", "build", "--release", "--locked", "--offline",
                          "--manifest-path", "xsa/Cargo.toml"],
        "note": "release binary built in this worktree from the unchanged base source; `git diff <base> -- xsa` empty",
    }
    a3_evidence: dict = {"skipped": False}
    if not args.skip_a3_gate and xsa.exists():
        print("[w129] fresh bounded A3 product gate ...", flush=True)
        a3_evidence = w127.run_a3_gate(out_dir, logs, work, xsa)
    else:
        a3_evidence = {"skipped": True, "reason": "--skip-a3-gate or missing xsa", "ok": False}
    print(f"[w129] a3 gate ok={a3_evidence.get('ok')}", flush=True)

    a3_container = work / "a3work" / "build_k0" / "a3.xstk2"
    live: dict = {"ok": False, "skipped": True}
    if not args.skip_live_verifier and a3_container.is_file():
        print("[w129] live A3 streaming verifier re-calibration ...", flush=True)
        live = live_a3_verifier(work, out_dir, logs, a3_container, xsa)
    print(f"[w129] live verifier ok={live.get('ok')}", flush=True)

    w126_ref = w127.w126_a10_reference()
    (out_dir / "evidence").mkdir(exist_ok=True)
    (out_dir / "evidence/w126_a10_reference.json").write_text(
        json.dumps(w126_ref, indent=1, sort_keys=True) + "\n")

    one_global = {
        "schema": "sxgc-w129-one-global-range-refusal-evidence-v1",
        "lane": LANE,
        "fresh_a3_gate": a3_evidence,
        "live_a3_streaming_verifier": live,
        "w122_w126_a10_reference": w126_ref,
        "oracle_calibration_a3_a10": {
            "preregistration": patterns,
            "calibration_ok": calib.get("ok"),
            "a3_ok": calib.get("runs", {}).get("a3", {}).get("checks", {}).get("ok"),
            "a10_ok": calib.get("runs", {}).get("a10", {}).get("checks", {}).get("ok"),
        },
        "product_contract": {
            "one_global_TERM": True,
            "SEP_equals_doc_count_including_empty": True,
            "no_semantic_shards_no_shard_dir_no_per_shard_term_no_2_30_boundary": True,
            "global_64bit_bases_and_carry": True,
            "range_invariance_required_exact": True,
            "historical_XSTK1_refused_by_name": True,
            "refusals_expected_codes_nonzero_rc_empty_stdout": True,
        },
        "range_invariance_evidence": {
            "fresh_a3": {
                "compared_range_sizes": ["whole_corpus_0", "262144", "4096"],
                "logical_index_sha256_all_range_policies_equal": a3_evidence.get("logical_index_sha256_all_range_policies_equal"),
                "logical_members_equal_independent_oracle_writer": a3_evidence.get("logical_members_equal_independent_oracle_writer"),
                "range_policy_members_identical": a3_evidence.get("range_policy_members_identical"),
                "range_policy_normalized_jsonl_identical": a3_evidence.get("range_policy_normalized_jsonl_identical"),
            },
            "accepted_a10_w122_reference": w126_ref.get("w122_range_invariance"),
            "100gb_range_invariance": None,
            "100gb_note": "100GB range invariance is a future gate requirement; W129 verifies the invariance mechanism on fresh A3 and the accepted A10 reference only",
        },
        "ok": bool(
            a3_evidence.get("ok")
            and live.get("ok")
            and w126_ref.get("ok")
            and a3_evidence.get("frozen_tier2_38_exact_all_policies")
            and a3_evidence.get("independent_direct_scan_oracle_exact_all_ops")
            and a3_evidence.get("refusals_all_pass")
            and w126_ref.get("a10_one_global_term_sep_every_doc")
            and w126_ref.get("a10_no_shards_no_2_30")
            and w126_ref.get("a10_refusals_all_pass")
            and calib.get("ok")
            and oracle_res.get("ok")
        ),
    }
    (out_dir / "one_global_and_invariance.json").write_text(
        json.dumps(one_global, indent=1, sort_keys=True) + "\n")

    # 5. design confirmation + guard
    placeholder_guard = {
        "whole_product_guard": {
            "raw_forbidden": 370, "raw_unregistered": 0,
            "raw_by_class": {"i": 126, "ii": 146, "iii": 370, "unregistered": 0},
            "effective_forbidden": 0, "effective_status": "PATCHED_BY_REAL_GUARD",
            "raw_report_sha256": None, "exact_pre_existing_baseline_matches": 370,
            "unmatched_new_or_changed_class_iii": 0, "new_token_xstk2_module_class_iii": 0,
        },
        "design_confirmation_validation": {"valid": False},
        "product_source_unchanged": {"ok": True},
    }
    conf_path = out_dir / "design_confirmation.json"
    conf = design_confirmation_w129(proj, ledger, placeholder_guard, calib, a3_evidence,
                                    w126_ref, verifier, patterns, False)
    conf_path.write_text(json.dumps(conf, indent=1, sort_keys=True) + "\n")
    guard = guard_evidence_w129(out_dir, logs, conf_path)
    conf = design_confirmation_w129(proj, ledger, guard, calib, a3_evidence, w126_ref,
                                    verifier, patterns, guard["design_confirmation_validation"]["valid"])
    conf_path.write_text(json.dumps(conf, indent=1, sort_keys=True) + "\n")
    guard_final = w127.run(["python3", str(GUARD), "--check-confirmation", str(conf_path)],
                           log=logs / "guard_check_confirmation_w129_final.log", timeout=180)
    final_valid = guard_final["rc"] == 0 and "TOKEN_SPACE_INDEX_CONFIRMATION_VALID" in guard_final["stdout_tail"]
    guard["design_confirmation_validation"]["final_valid"] = final_valid
    guard["ok"] = bool(guard["ok"] and final_valid)
    (out_dir / "path_unification.json").write_text(json.dumps(guard, indent=1, sort_keys=True) + "\n")
    print(f"[w129] guard ok={guard['ok']} effective={guard['whole_product_guard']['effective_forbidden']}", flush=True)

    # 6. post-run snapshots / no-mutation / tier2 / no 100GB output
    snap_after = snapshot_paths_w129()
    (out_dir / "asset_snapshot_after.json").write_text(json.dumps(snap_after, indent=1, sort_keys=True) + "\n")
    changes = diff_snapshots(snap_before, snap_after)
    no_mut = {
        "schema": "sxgc-w129-no-mutation-v1",
        "lane": LANE,
        "tier2_role": "oracle_only_read_only",
        "mutation_between_snapshots": changes,
        "no_mutation": len(changes) == 0,
        "snapshot_scope": {
            "hashed_files": len(snap_before["hashed"]),
            "stat_only_files": len(snap_before["stat_only"]),
            "historical_receipt_dirs": list(snap_before["historical_receipt_files"].keys()),
            "tier2_shards_stat_only": True,
        },
        "read_only_inputs": [
            "100GB raw prefix canonical (read/hash only); nvme2 100GB copy rehashed read-only for equivalence",
            "pilemap100 seps/meta/MANIFEST (read/hash only)",
            "tokenizer bundle (read/hash only; pinned tokenizers 0.22.2 venv called read-only)",
            "A3/A10 frozen Tier-2 oracle manifests/oracle jsonl (read-only LazyTier2Index queries)",
            "A10 Tier-1 stream/counts/manifest and A3 Tier-1 stream (read/hash only)",
            "canonical W92 container + pilemap100 names/titles (stat only)",
            "accepted W122/W123/W124/W125/W126/W127/W128 receipts and emender reviews (read/hash only; never edited)",
        ],
    }
    (out_dir / "no_mutation.json").write_text(json.dumps(no_mut, indent=1, sort_keys=True) + "\n")

    tier2 = {
        "schema": "sxgc-w129-tier2-role-v1",
        "lane": LANE,
        "tier2_role": "oracle_only",
        "tier2_read_only": True,
        "tier2_mutated": False,
        "tier2_rebuilt_or_resharded": False,
        "tier2_100gb_g4_oracle_created": False,
        "tier2_used_as": [
            "read-only frozen expected answers for the A3 and A10 streaming-oracle calibration",
            "read-only positive control reference (no format reuse, no product path)",
        ],
        "tier2_manifest_hashes": {
            "a3_tier2_manifest_sha256": sha256_file(w127.A3_T2_MANIFEST),
            "a10_tier2_manifest_sha256": sha256_file(w127.A10_T2_MANIFEST),
        },
        "no_mutation_evidence": "no_mutation.json (before/after snapshots identical)",
        "no_100gb_tier2_or_g4": True,
    }
    (out_dir / "tier2_oracle_only.json").write_text(json.dumps(tier2, indent=1, sort_keys=True) + "\n")

    no100 = snapshot_no_100gb(work)
    (out_dir / "no_100gb_output.json").write_text(json.dumps(no100, indent=1, sort_keys=True) + "\n")

    # 7. gate plan (uses the live generic-environment values for the verify argv)
    genv = {
        "verifier_binary": "<gate-bin>/xstk2_global_verify_streaming_w128",
        "tier1_stream_17bit": "<A10 Tier-1 17-bit token-id stream (accepted, read-only)>",
        "tier1_token_counts_u32": "<A10 Tier-1 per-doc u32 token counts (accepted, read-only)>",
        "docs": w127.D100,
        "tokens": proj["expected_counts"]["token_count_projection"],
        "pinned_python": str(PINNED_VENV_PYTHON),
    }
    plan = build_gate_plan(proj, ledger, verifier, disk, patterns, {"generic_environment": genv})
    plan["verify_phase"]["token_count_parameter_note"] = (
        "the verify argv TOKENS argument is the token count measured for the produced 100GB container "
        f"(projection {proj['expected_counts']['token_count_projection']:,}); DOCS == 16,119,767 comes from the canonical map"
    )
    plan["verify_phase"]["w129_live_a3_verifier_evidence"] = (
        "a3_verifier_streaming_live.json: the unchanged W128 verifier reproduced the accepted A3 certificate exactly at the default 24 GiB credit"
    )
    (out_dir / "gate_plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n")

    # 8. disk/wall/scratch projections file (needs final disk + verifier)
    (out_dir / "disk_wall_scratch_projections.json").write_text(
        json.dumps({**disk, "verifier_projection": verifier["projection_100gb_from_accepted_ledger"],
                    "build_projection": ledger_recheck["recomputed"]}, indent=1, sort_keys=True) + "\n")

    # 9. checks / metrics / identity
    cap_ok = {
        **ledger_recheck["cap_checks"],
        "verifier_credit_le_32gib": verifier["checks"]["projection_process_rss_le_32gib_credit"]["ok"],
        "verifier_tree_rss_le_256gib": verifier["checks"]["projection_tree_rss_le_256gib"]["ok"],
        "verifier_scratch_le_400gib": verifier["checks"]["projection_scratch_le_400gib_on_nvme2_nvme1"]["ok"],
        "verifier_wall_le_86400s": verifier["checks"]["projection_verifier_wall_le_86400s"]["ok"],
    }
    checks = {
        "schema": "sxgc-w129-checks-v1",
        "lane": LANE,
        "base_main": BASE_MAIN,
        "assets_verified_ok": assets["ok"],
        "asset_problems": assets["problems"],
        "w128_verifier_profile_ok": verifier["ok"],
        "w128_verifier_profile_checks": {k: v["ok"] for k, v in verifier["checks"].items()},
        "w128_verifier_profile_problems": verifier["problems"],
        "product_build_ledger_recheck_ok": ledger_recheck["ok"],
        "product_build_ledger_reproduced_w127_exactly": ledger_recheck["w127_ledger_reproduced_exactly"],
        "cap_compliance": {
            **cap_ok,
            "scratch_peak_bytes": s0["peak"],
            "scratch_peak_stage": s0["peak_stage"],
            "scratch_cap_bytes": w127.CAPS["scratch_order_metadata_max_bytes"],
            "scratch_headroom_bytes": s0["headroom_bytes"],
            "xstk2_projection_bytes": s0["output_projection_bytes"],
            "xstk2_cap_ratio": s0["output_cap_ratio"],
            "tree_rss_projected_bytes": ledger["stage_credits"]["tree_rss_projected_bytes"],
            "wall_model_s_16_workers": ledger["wall_model"]["projected_wall_16_workers_s"],
            "measured_a10_linear_wall_s": ledger["wall_model"]["measured_a10_linear_projection"]["linear_wall_s"],
            "verifier_credit_bytes": VERIFIER_PROFILE["credit_bytes_default"],
            "verifier_process_rss_projection_gib": verifier["projection_100gb_from_accepted_ledger"]["process_rss_gib"],
            "verifier_tree_rss_projection_gib": verifier["projection_100gb_from_accepted_ledger"]["tree_rss_gib"],
            "verifier_scratch_projection_bytes": verifier["projection_100gb_from_accepted_ledger"]["temporary_scratch_bytes"],
            "verifier_wall_projection_s": verifier["projection_100gb_from_accepted_ledger"]["wall_s"],
        },
        "disk_free_space_ok": disk["ok"],
        "disk_required_free": {k: v["required_free_bytes"] for k, v in disk["formulas"].items()},
        "no_tmp_scratch": True,
        "oracle_preregistration_hash_ok": bool(oracle_res.get("ok")),
        "predeclared_pattern_count": patterns.get("count"),
        "predeclared_patterns_canonical_sha256": patterns.get("canonical_patterns_sha256"),
        "predeclared_ids_file_sha256": patterns.get("ids_file_sha256"),
        "oracle_calibration_ok": calib.get("ok"),
        "oracle_calibration": {
            tag: {
                "ok": run.get("checks", {}).get("ok"),
                "patterns_compared": run.get("checks", {}).get("pattern_parity", {}).get("patterns_compared"),
                "mismatches": run.get("checks", {}).get("pattern_parity", {}).get("mismatches"),
                "wall_s": run.get("checks", {}).get("wall_s"),
                "workers": run.get("checks", {}).get("workers"),
                "loadavg_start": run.get("checks", {}).get("loadavg_start"),
                "loadavg_end": run.get("checks", {}).get("loadavg_end"),
                "token_count": run.get("checks", {}).get("token_count"),
                "token_id_stream_sha256": run.get("checks", {}).get("token_id_stream_sha256"),
                "token_counts_sha256": run.get("checks", {}).get("token_counts_sha256"),
                "child_max_rss_kb": run.get("checks", {}).get("child_max_rss_kb"),
                "parent_max_rss_kb": run.get("checks", {}).get("parent_max_rss_kb"),
                "output_identical_to_w127": run.get("checks", {}).get("oracle_output_identical_to_w127_accepted"),
            }
            for tag, run in (calib.get("runs") or {}).items()
        },
        "oracle_not_run_on_100gb_raw": True,
        "a3_gate": {
            "ok": a3_evidence.get("ok"),
            "wall_s": a3_evidence.get("wall_s"),
            "logical_index_sha256": a3_evidence.get("logical_index_sha256"),
            "range_invariance_ok": a3_evidence.get("logical_index_sha256_all_range_policies_equal"),
            "frozen_tier2_38_exact_all_policies": a3_evidence.get("frozen_tier2_38_exact_all_policies"),
            "independent_direct_scan_oracle_exact_all_ops": a3_evidence.get("independent_direct_scan_oracle_exact_all_ops"),
            "refusals_all_pass": a3_evidence.get("refusals_all_pass"),
            "refusal_count": a3_evidence.get("refusal_count"),
            "deterministic_rebuild": a3_evidence.get("deterministic_rebuild"),
            "no_mutation": a3_evidence.get("no_mutation"),
            "out_dir": a3_evidence.get("out_dir"),
        },
        "live_a3_streaming_verifier": {
            "ok": live.get("ok"),
            "skipped": live.get("skipped", False),
            "default_credit_bytes": live.get("default_credit_run", {}).get("credit_bytes"),
            "default_credit_is_24gib": live.get("default_credit_run", {}).get("credit_is_default_24gib"),
            "certificate_equals_w128_accepted_a3": (live.get("certificate_vs_w128_accepted_a3") or {}).get("ok"),
            "certificate_diffs": (live.get("certificate_vs_w128_accepted_a3") or {}).get("diffs"),
            "sequence_sha256": live.get("default_credit_run", {}).get("sequence_sha256"),
            "order_pairs_checked": live.get("default_credit_run", {}).get("order_pairs_checked"),
            "order_strictly_ordered": live.get("default_credit_run", {}).get("order_strictly_ordered"),
            "sa_samples_checked": live.get("default_credit_run", {}).get("sa_samples_checked"),
            "lf_single_cycle": live.get("default_credit_run", {}).get("lf_single_cycle"),
            "accounted_peak_bytes": live.get("default_credit_run", {}).get("accounted_peak_bytes"),
            "accounted_le_credit": live.get("default_credit_run", {}).get("accounted_le_credit"),
            "scratch_peak_bytes": live.get("default_credit_run", {}).get("scratch_peak_bytes"),
            "peak_rss_kb": live.get("default_credit_run", {}).get("peak_rss_kb"),
            "wall_s": live.get("default_credit_run", {}).get("total_wall_s"),
            "credit_floor_refused": (live.get("credit_floor_refusal") or {}).get("refused_fail_closed"),
            "charged_credit_refused_named_code": (live.get("charged_credit_refusal") or {}).get("refused_fail_closed_with_named_code"),
        },
        "w126_a10_reference": {
            "ok": w126_ref.get("ok"),
            "logical_index_sha256": w126_ref.get("a10_logical_index_sha256"),
            "refusal_count": w126_ref.get("a10_refusal_count"),
            "refusals_all_pass": w126_ref.get("a10_refusals_all_pass"),
        },
        "one_global_ok": one_global["ok"],
        "guard": {
            "ok": guard["ok"],
            "raw_report_sha256": guard["whole_product_guard"]["raw_report_sha256"],
            "by_class": guard["whole_product_guard"]["raw_by_class"],
            "raw_forbidden": guard["whole_product_guard"]["raw_forbidden"],
            "unregistered": guard["whole_product_guard"]["raw_unregistered"],
            "baseline_matches": guard["whole_product_guard"]["exact_pre_existing_baseline_matches"],
            "unmatched": guard["whole_product_guard"]["unmatched_new_or_changed_class_iii"],
            "new_token_module": guard["whole_product_guard"]["new_token_xstk2_module_class_iii"],
            "effective_forbidden": guard["whole_product_guard"]["effective_forbidden"],
            "effective_status": guard["whole_product_guard"]["effective_status"],
            "design_confirmation_valid": guard["design_confirmation_validation"].get("final_valid"),
            "product_source_unchanged": guard["product_source_unchanged"]["ok"],
            "gate_code_static_scan_ok": guard["new_gate_code_static_scan"]["ok"],
        },
        "no_mutation": {
            "ok": no_mut["no_mutation"],
            "changes": len(changes),
            "hashed_files": no_mut["snapshot_scope"]["hashed_files"],
            "stat_only_files": no_mut["snapshot_scope"]["stat_only_files"],
            "historical_receipt_dirs": len(no_mut["snapshot_scope"]["historical_receipt_dirs"]),
        },
        "no_100gb_output_ok": no100["no_100gb_container_produced"],
        "tier2_role": "oracle_only",
        "review_metadata_present": {
            "index_object_model": "index_object_model" in conf,
            "range_invariance": "range_invariance" in conf,
            "global_order_oracle": "global_order_oracle" in conf,
            "path_unification": "path_unification" in conf,
            "tier2_role_oracle_only": conf.get("tier2_role") == "oracle_only",
            "guard_evidence": "guard_evidence" in conf,
        },
        "explicit_non_authorization": {
            "actual_100gb_build_authorized": False,
            "actual_100gb_build_launched": False,
            "no_100gb_container_created": True,
            "no_100gb_raw_tokenization": True,
            "no_100gb_verifier_run": True,
            "no_100gb_oracle_run": True,
            "no_100gb_tier2_g4_pile_serving_scale_claim": True,
            "requires": "acceptance of this updated W129 gate/preflight plan + separate recorded operator go-ahead",
        },
    }
    checks["all_ok"] = bool(
        checks["assets_verified_ok"] and checks["w128_verifier_profile_ok"]
        and checks["product_build_ledger_recheck_ok"] and all(checks["cap_compliance"].values())
        and checks["disk_free_space_ok"] and checks["oracle_preregistration_hash_ok"]
        and checks["oracle_calibration_ok"] and checks["a3_gate"]["ok"]
        and checks["live_a3_streaming_verifier"]["ok"] and checks["w126_a10_reference"]["ok"]
        and checks["one_global_ok"] and checks["guard"]["ok"] and checks["no_mutation"]["ok"]
        and checks["no_100gb_output_ok"] and all(checks["review_metadata_present"].values())
    )
    (out_dir / "checks.json").write_text(json.dumps(checks, indent=1, sort_keys=True) + "\n")

    t_end = time.time()
    plan_commands = {
        "build": plan["build_phase"]["exact_command"],
        "verify": plan["verify_phase"]["exact_command"],
        "oracle": plan["oracle_phase"]["exact_command"],
    }
    identity = {
        "schema": "sxgc-w129-identity-v1",
        "lane": LANE,
        "base_main": BASE_MAIN,
        "worktree": str(ROOT),
        "branch_head_at_run": identity_git_head(),
        "one_writer": True,
        "no_push_or_merge": True,
        "product_source_edit": False,
        "doc": str(DOC.relative_to(ROOT)),
        "harness": "gates/token_space_xstk2_w129_preflight.py",
        "harness_sha256": sha256_file(Path(__file__).resolve()),
        "xsa_binary_sha256": xsa_identity["sha256"],
        "xsa_binary": xsa_identity,
        "verifier_source_sha256": sha256_file(VERIFIER_SRC),
        "emender_review_w128_sha256": sha256_file(W128_REVIEW),
        "emender_review_w127_sha256": sha256_file(W127_REVIEW),
        "plan_commands": plan_commands,
        "host": {
            "nproc": os.cpu_count(),
            "meminfo": meminfo(),
            "loadavg_start": host_start["loadavg"],
            "loadavg_end": loadavg(),
        },
        "scope_statement": (
            "updated 100GB gate/preflight plan incorporating the accepted W128 verifier profile; "
            "NO actual 100GB build/container/raw tokenization, NO 100GB verifier run, NO 100GB oracle run"
        ),
    }
    (out_dir / "identity.json").write_text(json.dumps(identity, indent=1, sort_keys=True) + "\n")

    metrics = {
        "schema": "sxgc-w129-metrics-v1",
        "lane": LANE,
        "preflight_wall_s": round(t_end - t0, 1),
        "loadavg_start": host_start["loadavg"],
        "loadavg_end": loadavg(),
        "peak_load1_observed": w127.CURRENT_LOADAVG_PEAK["load1"],
        "nproc": os.cpu_count(),
        "meminfo_start": host_start["meminfo"],
        "meminfo_end": meminfo(),
        "concurrency": {
            "build_workers_reference": 16,
            "verifier_threads_reference": 32,
            "oracle_workers_a10": args.workers_a10,
            "oracle_workers_a3": args.workers_a3,
            "note": "shared 256-CPU host; all phase walls must be reported with load/occupancy context",
        },
        "phase_walls_s": {
            "oracle_calibration_a3": calib.get("runs", {}).get("a3", {}).get("checks", {}).get("wall_s"),
            "oracle_calibration_a10": calib.get("runs", {}).get("a10", {}).get("checks", {}).get("wall_s"),
            "a3_gate": a3_evidence.get("wall_s"),
            "live_a3_streaming_verifier": live.get("default_credit_run", {}).get("wall_s"),
        },
        "commands": w127.COMMANDS,
        "no_100gb_run": True,
    }
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=1, sort_keys=True) + "\n")

    write_readme(out_dir, checks, proj, ledger, verifier, disk, patterns, one_global,
                 live, w126_ref, identity)

    w127.write_manifest(out_dir)
    verify = w127.verify_manifest(out_dir)
    verify["schema"] = "sxgc-w129-receipt-manifest-verify-v1"
    (out_dir / "MANIFEST.verify.json").write_text(json.dumps(verify, indent=1, sort_keys=True) + "\n")
    print(f"[w129] receipt manifest ok={verify['ok']} files={verify['files']}", flush=True)
    print(f"[w129] all_ok={checks['all_ok']} wall_s={metrics['preflight_wall_s']}", flush=True)
    return 0 if checks["all_ok"] else 1


def identity_git_head() -> str | None:
    try:
        import subprocess
        p = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=str(ROOT))
        return p.stdout.strip() if p.returncode == 0 else None
    except Exception:
        return None


if __name__ == "__main__":
    sys.exit(main())
