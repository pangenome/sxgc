#!/usr/bin/env python3
"""W122 — fresh fixed-binary A10 10GB global XSTK2 gate on merged W120+W121.

Lane W122, base SXGC main `c734a484` (merge of W120 accepted A10 Tier-1
manifest `map.path` directory binding fix + W121 bounded/charged A10 PFP
naming-workspace fix).  Isolated worktree, one writer; no push/merge; no
product source/default/flag edits; no 100GB token run; no A100 Tier-1
dependency; no Tier-1/Tier-2/raw/map/container mutation; Tier-2
oracle_only/read-only; no G4/Pile/serving/scale claim.  **No A10 acceptance is
claimed; Emender/operator review required.**

Gate evidence produced by this script (approval
`gates/receipts/architecture-b/token-space-index/emender_a10_global_gate_approval_w119.json`):

  0. Clean-build identity + embedded tool-bundle verification: git HEAD
     `c734a484`, build-time `dirty=false`, bundle MANIFEST git identity +
     source-tree digest + all embedded stage sha256 verified from the fresh
     binary's extracted verified tool cache.
  1. Fresh release product binary from the merged sources; full A10 10GB
     `xsa token-build --input-mode builtin-tokenizer` direct mode-2 at
     `--exec-range-ranks 0` (primary) and `1048576` / `16777216`
     (range-invariance policies), plus the mode-3
     `--validate-against-tier1` read-only accepted A10 Tier-1 validation
     build at `--exec-range-ranks 16777216`, all concurrently in fresh local
     scratch/output with monitored process-group RSS/PSS, scratch/order
     bytes, output/.partial bytes and wall against the approved caps
     (XSTK2 <= 8,000,000,000 B; scratch/order+metadata <= 32,000,000,000 B;
     peak build RSS <= 128 GiB; wall <= 6 h); PID-only process-group SIGKILL
     on first breach, no relaxation.
  2. Independent XSTK2 global object checks: one global TERM, SEP after every
     document including empty docs, no 2^30 semantic shards / shard_dir /
     per-shard TERM / query aggregation, global 64-bit bases/rows/SA seeds,
     execution-range directory global-only and excluded from logical identity
     and query; output / plan / members / logical identity.
  3. Range invariance across 0 / 1048576 / 16777216 (+ mode-3 16777216):
     logical index SHA, logical member hashes, normalized query JSONL and
     byte spans identical; nested range boundaries.
  4. Mode-3 exact read-only A10 Tier-1 validation evidence (embedded
     `mode_a_validation` hashes/counts/sequence SHA vs accepted Tier-1 and vs
     the independent verifier; data/span/range members identical to the
     direct mode-2 container).
  5. W119 predeclared 88 probes: exact direct-scan query oracle over the
     accepted A10 Tier-1 17-bit stream + frozen read-only A10 Tier-2
     42-pattern oracle + frozen depth-1..16 sample 40 + predeclared
     shallow-wide / SEP / doc probes; product next-token/count/branch/query
     parity across policies.
  6. Direct sidecar-free query byte spans vs accepted A10 Tier-1 sidecar
     spans (read-only) + independent select1 byte-span oracle over the
     accepted Tier-1 boundary bitvector.
  7. Independent global order certificate on the primary container (W119
     verifier, calibrated byte-for-byte to the independent direct suffix-array
     oracle on A3 and 100MB): full wavelet rank-block/zeros check + inverse
     wavelet BWT decode + LF single n-cycle + full S equality vs accepted
     Tier-1 stream/SEP/TERM + all SA samples against the LF cycle + all
     sampled-rank pairs + full all-(N-1) adjacent global rank-order
     certificate on Q.  A full A10 all-N direct suffix-array oracle is
     infeasible under the approved caps; the bounded certificate and its
     limits are stated honestly.
  8. Exact v1 query schema/accounting/no-TERM/SEP; refusals; no-mutation
     snapshots/hashes; whole-product guard raw report preserved unchanged +
     effective forbidden 0 under the existing operator-approved narrow W104
     baseline exception; honest build/query/RSS/disk/latency costs.

Usage:
  python3 gates/token_space_xstk2_w122.py --xsa xsa/target/release/xsa \
    --work-dir /tmp/w122-a10/run1 \
    --out-dir gates/receipts/architecture-b/token-space-index/a10-global-xstk2-gate-w122 \
    [--reuse-builds] [--build-evidence /tmp/w122-build/build_identity.json]
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import math
import os
import shutil
import statistics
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
import w119_build_run as br  # noqa: E402

GateError = w119.GateError

BASE_MAIN = "c734a484841011076f7de6d1d1e97bbe1c9e7fd1"
BASE_MAIN_SHORT = "c734a484"
RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/a10-global-xstk2-gate-w122"
APPROVAL = w119.APPROVAL
W104_CONF = ROOT / "gates/receipts/architecture-b/token-space-index/product-xstk2-w104/design_confirmation.json"

A10_EXPECT = w119.A10_EXPECT
CAPS = w119.CAPS
SEP = w119.SEP
TERM = w119.TERM
ALPHABET = w119.ALPHABET
CONTENT_MAX = w119.CONTENT_MAX
HEADER_BYTES = w119.HEADER_BYTES
FOOTER_BYTES = w119.FOOTER_BYTES
SPAN_BINDING_BYTES = w119.SPAN_BINDING_BYTES
TOKENIZER_JSON = w119.TOKENIZER_JSON
TOKENIZER_CONFIG = w119.TOKENIZER_CONFIG
EXACT_BUDGET = w119.EXACT_BUDGET
OCC_LIMIT = w119.OCC_LIMIT
BUILD_THREADS = w119.BUILD_THREADS
QUERY_THREADS = w119.QUERY_THREADS
SCHEMA_FIELDS = w119.SCHEMA_FIELDS
TIMING_FIELDS = w119.TIMING_FIELDS
INVALID_KINDS = w119.INVALID_KINDS
XSTK2_MEMBER_FILES = w119.XSTK2_MEMBER_FILES
A10_RAW = w119.A10_RAW
A10_MAP = w119.A10_MAP
A10_T1_DIR = w119.A10_T1_DIR
A10_T2_DIR = w119.A10_T2_DIR
A10_ORACLE_DIR = w119.A10_ORACLE_DIR
A10_CONTAINER = w119.A10_CONTAINER
A10_DEPTH_SAMPLE = w119.A10_DEPTH_SAMPLE
M100_RAW = w119.M100_RAW
M100_MAP = w119.M100_MAP
A3_MANIFEST = w119.A3_MANIFEST
A3_CONTAINER = w119.A3_CONTAINER
VERIFY_CPP = w119.VERIFY_CPP
ORACLE_CPP = w119.ORACLE_CPP
SPAN_CPP = w119.SPAN_CPP
LAB_CPP = w119.LAB_CPP
W100_CPP = w119.W100_CPP
GUARD = w119.GUARD
W101_REGISTER = w119.W101_REGISTER
W104_REGISTER = w119.W104_REGISTER
W104_APPROVAL = w119.W104_APPROVAL
W101_GUARD_REPORT = w119.W101_GUARD_REPORT

# W120/W121 whole-product guard baseline (raw report preserved unchanged).
W121_GUARD_RAW_SHA256 = "61a640abdb8286373bde2af9b661b447375bdf53e2d96c1b59d3b52cbe50bad0"
W121_GUARD_BY_CLASS = {"i": 126, "ii": 146, "iii": 370, "unregistered": 0}
# Accepted logical identity pins (W104/W119/W120/W121).
A3_LOGICAL_PIN = "69fb6de615392056ea94d5f33b48fe7191ac21cc1d54043bb308314af02717ca"
M100_LOGICAL_PIN = A10_EXPECT["m100_logical_index_sha256"]
MODE3_SCHEMA = "w78b-builtin-tokenizer-mode-a-evidence-v1"
MODE3_INPUT_MODE_NAME = "builtin_tokenizer_local_direct_validated_against_tier1"

A10_BUILD_SPECS = [
    {"tag": "k0_direct_mode2", "k": 0, "input_mode": 2, "expect_range": False,
     "validate_manifest": None},
    {"tag": "k1048576_direct_mode2", "k": 1048576, "input_mode": 2, "expect_range": True,
     "validate_manifest": None},
    {"tag": "k16777216_direct_mode2", "k": 16777216, "input_mode": 2, "expect_range": True,
     "validate_manifest": None},
    {"tag": "k16777216_validated_mode3", "k": 16777216, "input_mode": 3, "expect_range": True,
     "validate_manifest": A10_T1_DIR / "manifest.json"},
]


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def sha256_file(p: Path) -> str:
    return w119.sha256_file(p)


def source_tree_digest(xsa_root: Path) -> str:
    """Recompute the embedded-bundle source digest exactly as build_tools.py."""
    def digest(p: Path) -> str:
        return hashlib.sha256(p.read_bytes()).hexdigest()
    files = sorted(p for d in ("runtime", "vendor", "src")
                   for p in (xsa_root / d).rglob("*") if p.is_file())
    files += [xsa_root / n for n in ("build.rs", "build_tools.py")]
    tree = hashlib.sha256()
    for p in files:
        tree.update(str(p.relative_to(xsa_root)).encode() + b"\0"
                    + digest(p).encode() + b"\n")
    return tree.hexdigest()


def git_out(args: list[str]) -> str:
    return subprocess.run(["git", "-C", str(ROOT)] + args,
                          capture_output=True, text=True).stdout


def identity_precheck(xsa: Path, build_ev_path: Path | None, logs_dir: Path) -> dict:
    """Clean-build identity: base HEAD, product source clean, build evidence."""
    git_head = git_out(["rev-parse", "HEAD"]).strip()
    git_status_xsa = git_out(["status", "--porcelain", "--", "xsa"]).strip()
    git_diff_xsa = git_out(["diff", "--name-only", BASE_MAIN, "--", "xsa"]).strip()
    problems = []
    if git_head != BASE_MAIN:
        problems.append(f"gate-time git HEAD {git_head} != base main {BASE_MAIN}")
    if git_status_xsa:
        problems.append(f"xsa product source dirty at gate time: {git_status_xsa[:300]}")
    if git_diff_xsa:
        problems.append(f"xsa product source differs from {BASE_MAIN_SHORT}: {git_diff_xsa[:300]}")
    build_ev = {}
    if build_ev_path is None or not Path(build_ev_path).is_file():
        problems.append("clean-build identity evidence file missing")
    else:
        build_ev = json.loads(Path(build_ev_path).read_text())
        if build_ev.get("git_head_at_build") != BASE_MAIN:
            problems.append(f"build-time git head {build_ev.get('git_head_at_build')} != {BASE_MAIN}")
        if build_ev.get("git_dirty_at_build") is not False:
            problems.append("build-time worktree was not clean (dirty != false)")
        if build_ev.get("git_status_porcelain_at_build") != "":
            problems.append("build-time git status --porcelain not empty")
        if build_ev.get("binary_sha256") != sha256_file(xsa):
            problems.append("xsa binary sha256 != clean-build evidence binary sha256")
        if build_ev.get("binary_bytes") != xsa.stat().st_size:
            problems.append("xsa binary bytes != clean-build evidence bytes")
    if problems:
        raise GateError(f"clean-build identity precheck failed: {problems}")
    # preserve build evidence/transcripts in the receipt logs
    (logs_dir / "000_build_identity.json").write_text(
        json.dumps(build_ev, indent=1, sort_keys=True) + "\n")
    tr = build_ev.get("transcripts", {})
    for src_key, dst in [("cargo_build_time", "000_cargo_build_transcript.log"),
                         ("cargo_build_out", "000_cargo_build_stdout.log")]:
        src = Path(tr.get(src_key, ""))
        if src.is_file():
            shutil.copyfile(src, logs_dir / dst)
    return {
        "base_main_commit": BASE_MAIN,
        "git_head_at_gate": git_head,
        "xsa_product_source_status_porcelain_at_gate": git_status_xsa,
        "xsa_product_source_diff_vs_base_at_gate": git_diff_xsa,
        "build": {
            "git_head_at_build": build_ev.get("git_head_at_build"),
            "git_tree_at_build": build_ev.get("git_tree_at_build"),
            "git_status_porcelain_at_build": build_ev.get("git_status_porcelain_at_build"),
            "git_dirty_at_build": build_ev.get("git_dirty_at_build"),
            "build_command": build_ev.get("build_command"),
            "build_wall_s": build_ev.get("build_wall_s"),
            "build_max_rss_kb": build_ev.get("build_max_rss_kb"),
            "binary_bytes": build_ev.get("binary_bytes"),
            "binary_sha256": build_ev.get("binary_sha256"),
        },
        "transcripts": {
            "cargo_build_transcript": "logs/000_cargo_build_transcript.log",
            "build_identity": "logs/000_build_identity.json",
        },
    }


def verify_bundle(build_ev_path: Path) -> dict:
    """Verify the fresh binary's embedded tool bundle from its verified cache."""
    build_ev = json.loads(Path(build_ev_path).read_text())
    xsa_root = ROOT / "xsa"
    src_digest = source_tree_digest(xsa_root)
    cache = Path.home() / ".cache" / "xsa"
    matches = []
    if cache.is_dir():
        for d in sorted(cache.iterdir()):
            mf = d / "MANIFEST.sha256"
            if not mf.is_file():
                continue
            try:
                j = json.loads(mf.read_text())
            except Exception:
                continue
            if (j.get("git", {}).get("sha") == BASE_MAIN
                    and j.get("git", {}).get("dirty") is False
                    and j.get("source_sha256") == src_digest):
                matches.append((d, j))
    if len(matches) != 1:
        raise GateError(f"bundle cache entries matching clean {BASE_MAIN_SHORT} source "
                        f"{src_digest}: {len(matches)} != 1")
    d, j = matches[0]
    manifest_bytes = (d / "MANIFEST.sha256").read_bytes()
    mid = hashlib.sha256(manifest_bytes).hexdigest()
    problems = []
    if mid != d.name:
        problems.append("bundle cache id != sha256(MANIFEST.sha256)")
    if j.get("git", {}).get("sha") != BASE_MAIN:
        problems.append("bundle manifest git.sha != base main")
    if j.get("git", {}).get("dirty") is not False:
        problems.append("bundle manifest git.dirty != false")
    if j.get("source_sha256") != src_digest:
        problems.append("bundle manifest source_sha256 != recomputed source tree digest")
    if j.get("package", {}).get("name") != "xsa":
        problems.append("bundle manifest package.name != xsa")
    file_checks = {}
    for name, want in j.get("files", {}).items():
        p = d / name
        if not p.is_file() or p.is_symlink():
            problems.append(f"bundle file missing/not regular: {name}")
            continue
        got = hashlib.sha256(p.read_bytes()).hexdigest()
        if got != want:
            problems.append(f"bundle file sha mismatch: {name}")
        if "/" not in name and p.stat().st_mode & 0o111 == 0:
            problems.append(f"bundle file not executable: {name}")
        file_checks[name] = got
    ev_bundle = build_ev.get("bundle", {})
    if ev_bundle.get("bundle_id") != mid:
        problems.append("bundle id != clean-build evidence bundle id")
    if ev_bundle.get("manifest_sha256") != mid:
        problems.append("bundle manifest sha != clean-build evidence manifest sha")
    if ev_bundle.get("pfp_parse_sha256") != file_checks.get("pfp_parse"):
        problems.append("embedded pfp_parse sha drift vs clean-build evidence")
    if ev_bundle.get("pfp_lift_sha256") != file_checks.get("pfp_lift"):
        problems.append("embedded pfp_lift sha drift vs clean-build evidence")
    if problems:
        raise GateError(f"bundle verification failed: {problems}")
    return {
        "verified": True,
        "bundle_id": mid,
        "cache_dir": str(d),
        "manifest_sha256": mid,
        "manifest_git": j.get("git"),
        "manifest_package": j.get("package"),
        "manifest_features": j.get("features"),
        "source_sha256_recomputed": src_digest,
        "files_verified": len(file_checks),
        "files": file_checks,
        "pfp_parse_sha256": file_checks.get("pfp_parse"),
        "pfp_lift_sha256": file_checks.get("pfp_lift"),
        "note": ("bundle::resolve() re-verifies every embedded stage sha256 on "
                 "every product use; the concurrent A10 builds used this bundle"),
    }


def a10_build_command(xsa: Path, work: Path, spec: dict):
    tag = spec["tag"]
    out = work / f"builds/{tag}/a10.xstk2"
    scratch = work / f"scratch/{tag}"
    cmd = [str(xsa), "token-build", "--input-mode", "builtin-tokenizer",
           "--tokenizer", str(TOKENIZER_JSON), "--tokenizer-config", str(TOKENIZER_CONFIG),
           "--corpus", str(A10_RAW), "--docs-map", str(A10_MAP)]
    if spec.get("validate_manifest") is not None:
        cmd += ["--validate-against-tier1", str(spec["validate_manifest"])]
    cmd += ["-o", str(out), "-T", str(scratch), "-j", str(BUILD_THREADS),
            "--exec-range-ranks", str(spec["k"])]
    return cmd, out, scratch


def compact_record(rec: dict) -> dict:
    samples = rec.get("monitor_samples", [])
    step = max(1, len(samples) // 120)
    out = {k: v for k, v in rec.items() if k != "monitor_samples"}
    out["monitor_samples_downsampled"] = samples[::step][:200]
    return out


def run_a10_builds(*, xsa: Path, work: Path, logs_dir: Path, reuse: bool):
    """Run all four A10 10GB builds concurrently with per-build cap monitoring."""
    builds: dict = {}
    failures: list[dict] = []

    def one(spec: dict):
        tag = spec["tag"]
        bdir = work / f"builds/{tag}"
        rec_path = bdir / "build_record.json"
        cmd, out, scratch = a10_build_command(xsa, work, spec)
        if reuse and rec_path.exists() and out.exists():
            rec = json.loads(rec_path.read_text())
            if rec.get("out_sha256") != sha256_file(out):
                raise GateError(f"reused build {tag} output sha mismatch")
            log(f"reuse A10 build {tag} (recorded rc={rec['rc']} wall={rec['wall_s']}s)")
            return tag, rec, out, cmd
        if out.exists():
            raise GateError(f"output exists without a build record: {out}")
        bdir.parent.mkdir(parents=True, exist_ok=True)
        bdir.mkdir(parents=True, exist_ok=True)
        log(f"launch A10 build {tag}: {' '.join(cmd)}")
        rec = br.run_build(cmd, out_path=out, scratch_dir=scratch, logs_dir=logs_dir,
                           tag=f"build_{tag}", poll_s=2.0, caps=CAPS)
        rec_path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
        log(f"build {tag} done rc={rec['rc']} wall={rec['wall_s']}s out={rec['out_bytes']}B "
            f"tree_rss_peak_kb={rec['monitor_peaks']['tree_rss_kb']} "
            f"scratch_peak={rec['scratch_peak_bytes']}B caps_ok={rec['caps_ok']} "
            f"breach={rec['cap_breach'].get('breached')}")
        return tag, rec, out, cmd

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(A10_BUILD_SPECS)) as ex:
        futs = {ex.submit(one, s): s for s in A10_BUILD_SPECS}
        for fut in concurrent.futures.as_completed(futs):
            spec = futs[fut]
            try:
                tag, rec, out, cmd = fut.result()
            except Exception as e:  # noqa: BLE001 - recorded as a build failure
                failures.append({"tag": spec["tag"], "exception": repr(e), "spec": spec})
                log(f"build {spec['tag']} raised: {e!r}")
                continue
            builds[tag] = {"path": out, "spec": spec, "record": rec, "command": cmd}
            if rec["cap_breach"].get("breached") or not rec["caps_ok"] or rec["rc"] != 0:
                failures.append({"tag": tag, "record": rec, "spec": spec})
    return builds, failures


def write_no_mutation_and_guard(*, out_dir: Path, logs_dir: Path, runner, snap_before,
                                hashes_before, frozen_before, hist_before) -> dict:
    checks = {}
    snap_after, hashes_after, frozen_after = w119.snapshot_assets()
    hist_after = w119.history_snapshot(out_dir)
    no_mutation = (snap_before == snap_after and hashes_before == hashes_after
                   and frozen_before == frozen_after and hist_before == hist_after)
    checks["no_mutation"] = {
        "asset_stat_snapshot_unchanged": snap_before == snap_after,
        "key_asset_hashes_unchanged": hashes_before == hashes_after,
        "frozen_hashes_unchanged": frozen_before == frozen_after,
        "historical_receipts_unchanged": hist_before == hist_after,
        "snapshot_paths": len(snap_before),
        "tier2_shards_stat_only": True,
    }
    if not no_mutation:
        diff = {}
        if snap_before != snap_after:
            diff["stat_snapshot_diff"] = sorted(set(snap_before) ^ set(snap_after)) + [
                k for k in snap_before if k in snap_after and snap_before[k] != snap_after[k]]
        if hashes_before != hashes_after:
            diff["hashes_diff"] = [k for k in hashes_before
                                   if hashes_before.get(k) != hashes_after.get(k)]
        if frozen_before != frozen_after:
            diff["frozen_diff"] = ([x for x in frozen_before if x not in frozen_after]
                                   + [x for x in frozen_after if x not in frozen_before])
        if hist_before != hist_after:
            diff["history_diff"] = [k for k in set(hist_before) | set(hist_after)
                                    if hist_before.get(k) != hist_after.get(k)]
        raise GateError(f"no-mutation check failed: {json.dumps(diff)[:4000]}")
    log("no-mutation snapshots/hashes/frozen/historical receipts unchanged")
    raw_guard, raw_guard_sha = w119.guard_run(out_dir, "guard_report_raw")
    eff = w119.guard_effective_w119(raw_guard, raw_guard_sha, out_dir)
    eff["schema"] = "sxgc-w122-guard-effective-v1"
    eff["lane"] = "W122"
    eff["notes"] = list(eff.get("notes", [])) + [
        f"W122 base main {BASE_MAIN_SHORT} (merged W120+W121); raw report sha256 "
        f"{raw_guard_sha} equals the W120/W121 whole-product baseline "
        f"{W121_GUARD_RAW_SHA256} byte-for-byte (product source unchanged since merge).",
    ]
    (out_dir / "guard_effective.json").write_text(json.dumps(eff, indent=1, sort_keys=True) + "\n")
    if raw_guard_sha != W121_GUARD_RAW_SHA256:
        raise GateError(f"guard raw report sha {raw_guard_sha} != W120/W121 baseline "
                        f"{W121_GUARD_RAW_SHA256}")
    if raw_guard.get("by_class") != W121_GUARD_BY_CLASS:
        raise GateError(f"guard raw by_class {raw_guard.get('by_class')} != {W121_GUARD_BY_CLASS}")
    if raw_guard.get("unregistered_count", 0) != 0:
        raise GateError("guard raw unregistered_count != 0")
    if (eff["effective_forbidden"] != 0
            or eff["status"] != "PASS_UNDER_OPERATOR_APPROVED_NARROW_W104_BASELINE_EXCEPTION"):
        raise GateError(f"guard effective check failed: {eff}")
    checks["guard"] = {
        "raw_scanned_files": raw_guard.get("scanned_files"),
        "raw_hits_total": raw_guard.get("hits_total"),
        "raw_by_class": raw_guard.get("by_class"),
        "raw_forbidden": raw_guard.get("by_class", {}).get("iii"),
        "raw_report_sha256": raw_guard_sha,
        "raw_report_matches_w120_w121_baseline_sha256": W121_GUARD_RAW_SHA256,
        "raw_report_preserved_unchanged": True,
        "effective_forbidden": eff["effective_forbidden"],
        "effective_status": eff["status"],
        "new_token_xstk2_module_class_iii":
            eff["baseline_exception_verification"]["new_token_xstk2_module_class_iii"],
        "unmatched_new_or_changed_class_iii":
            eff["baseline_exception_verification"]["unmatched_new_or_changed_class_iii"],
        "exact_baseline_matches":
            eff["baseline_exception_verification"]["exact_pre_existing_baseline_matches"],
        "note": eff["notes"],
    }
    log(f"guard ok: raw sha={raw_guard_sha} by_class={raw_guard.get('by_class')} "
        f"effective_forbidden={eff['effective_forbidden']}")
    return checks


def write_blocked_receipt(*, args, xsa, xsa_sha, work, out_dir, logs_dir, runner, builds,
                          failures, identity, build_ev_path, snap_before, hashes_before,
                          frozen_before, hist_before, caps_approval, probes, calibration,
                          t_start) -> int:
    """Honest blocker receipt when an A10 build fails or breaches an approved cap."""
    (out_dir / "builds").mkdir(parents=True, exist_ok=True)
    attempted = []
    for b in A10_BUILD_SPECS:
        tag = b["tag"]
        if tag in builds:
            rec = builds[tag]["record"]
            (out_dir / "builds" / f"{tag}.json").write_text(
                json.dumps(compact_record(rec), indent=1, sort_keys=True) + "\n")
        elif (work / f"builds/{tag}/build_record.json").exists():
            rec = json.loads((work / f"builds/{tag}/build_record.json").read_text())
            (out_dir / "builds" / f"{tag}.json").write_text(
                json.dumps(compact_record(rec), indent=1, sort_keys=True) + "\n")
        else:
            rec = None
        if rec is not None:
            attempted.append({
                "tag": tag, "k": b["k"], "input_mode": b["input_mode"],
                "command": rec.get("command"), "rc": rec.get("rc"),
                "wall_s": rec.get("wall_s"), "time_v": rec.get("time_v"),
                "out_path": rec.get("out_path"), "out_bytes": rec.get("out_bytes"),
                "out_sha256": rec.get("out_sha256"),
                "scratch_peak_bytes": rec.get("scratch_peak_bytes"),
                "scratch_final_bytes": rec.get("scratch_final_bytes"),
                "monitor_peaks": rec.get("monitor_peaks"),
                "caps_eval": rec.get("caps_eval"), "caps_ok": rec.get("caps_ok"),
                "cap_breach": rec.get("cap_breach"),
                "loadavg_start": rec.get("loadavg_start"),
                "loadavg_end": rec.get("loadavg_end"),
                "stderr_tail": (rec.get("stderr_tail") or "")[-4000:],
                "stderr_log": rec.get("stderr_log"),
            })
    failure_summaries = []
    for f in failures:
        if "record" in f:
            r = f["record"]
            failure_summaries.append({
                "tag": f["tag"], "rc": r.get("rc"),
                "cap_breach": r.get("cap_breach"),
                "caps_eval": r.get("caps_eval"),
                "stderr_tail": (r.get("stderr_tail") or "")[-4000:],
            })
        else:
            failure_summaries.append(f)
    nm_guard = write_no_mutation_and_guard(
        out_dir=out_dir, logs_dir=logs_dir, runner=runner,
        snap_before=snap_before, hashes_before=hashes_before,
        frozen_before=frozen_before, hist_before=hist_before)
    bundle = None
    try:
        bundle = verify_bundle(build_ev_path)
    except GateError as e:
        bundle = {"verified": False, "error": str(e)}
    checks = {
        "a10_gate_status": "BLOCKED_A10_BUILD_FAILURE_OR_CAP_BREACH",
        "acceptance_claimed": False,
        "gate_pass_mechanical": False,
        "attempted_a10_builds": attempted,
        "a10_build_failures": failure_summaries,
        "clean_build_identity": identity,
        "bundle_identity": bundle,
        "no_mutation": nm_guard["no_mutation"],
        "guard": nm_guard["guard"],
        "predeclared_probes": {"unique": len(probes["patterns"])},
        "calibration": calibration,
        "a10_legs_not_produced": [
            "A10 container structural verification (no accepted A10 container)",
            "A10 range invariance / mode-3 exact / query parity / order certificate",
        ],
    }
    (out_dir / "checks.json").write_text(json.dumps({
        "schema": "sxgc-w122-a10-global-xstk2-gate-checks-v1",
        "lane": "W122", "base_main": BASE_MAIN,
        "gate_pass_mechanical": False, "acceptance_claimed": False,
        "gate_status": "BLOCKED_A10_BUILD_FAILURE_OR_CAP_BREACH",
        "checks": checks,
    }, indent=1, sort_keys=True) + "\n")
    (out_dir / "predeclared_probes.json").write_text(
        json.dumps(probes, indent=1, sort_keys=True) + "\n")
    (out_dir / "caps.json").write_text(json.dumps({
        "schema": "sxgc-w122-a10-caps-evidence-v1",
        "approved": caps_approval, "enforced": CAPS,
        "enforcement": ("process-group RSS/PSS, scratch dir bytes, output/.partial bytes "
                        "and wall polled every 2s; PID-only process-group SIGKILL on first breach"),
        "per_build": {a["tag"]: a.get("caps_eval") for a in attempted},
        "breaches": [f for f in failure_summaries if f.get("cap_breach", {}).get("breached")],
        "all_caps_ok": all((a.get("caps_ok") and not a.get("cap_breach", {}).get("breached"))
                           for a in attempted) and not failures,
        "note": "no cap was relaxed; a build failure or breach stops the gate and is reported honestly",
    }, indent=1, sort_keys=True) + "\n")
    (out_dir / "metrics.json").write_text(json.dumps({
        "schema": "sxgc-w122-a10-global-xstk2-gate-metrics-v1",
        "caps_approved": caps_approval, "caps_enforced": CAPS,
        "attempted_builds": attempted,
        "a10_build_failures": failure_summaries,
        "calibration": calibration,
        "loadavg_end": w119.loadavg(),
        "gate_wall_s": round(time.time() - t_start, 3),
        "scope_note": "A10 gate blocked on a product build failure or cap breach; no acceptance claim",
    }, indent=1, sort_keys=True) + "\n")
    ident = dict(identity)
    ident.update({
        "schema": "sxgc-w122-a10-global-xstk2-gate-identity-v1",
        "lane": "W122", "base_main": BASE_MAIN_SHORT, "base_main_commit": BASE_MAIN,
        "git_head": git_out(["rev-parse", "HEAD"]).strip(),
        "approval": {"path": str(APPROVAL), "sha256": sha256_file(APPROVAL)},
        "xsa_binary": str(xsa), "xsa_binary_sha256": xsa_sha,
        "commands": runner.commands,
        "gate_command": " ".join([str(x) for x in [sys.executable, *sys.argv]]),
        "products": {"a10_container": None, "note": "none published"},
        "loadavg_end": w119.loadavg(),
        "gate_wall_s": round(time.time() - t_start, 3),
        "scope_note": "W122 BLOCKED receipt: no A10 acceptance claim",
    })
    (out_dir / "identity.json").write_text(json.dumps(ident, indent=1, sort_keys=True) + "\n")
    lines = []
    for p in sorted(logs_dir.iterdir()):
        if p.is_file() and p.name != "MANIFEST.sha256":
            lines.append(f"{sha256_file(p)}  {p.name}")
    (logs_dir / "MANIFEST.sha256").write_text("\n".join(lines) + "\n")
    readme = f"""# W122 — BLOCKED A10 10GB global XSTK2 gate on merged W120+W121

- **Lane:** W122. Base SXGC main `{BASE_MAIN_SHORT}` (merged W120+W121). Isolated
  worktree, one writer; no push/merge; no product source/default/flag edits;
  no 100GB token run; no Tier-1/Tier-2/raw/map/container mutation; Tier-2
  oracle_only/read-only; no G4/Pile/serving/scale claim. **No A10 container
  was accepted; no A10 gate acceptance is claimed.**
- **Binary:** `{xsa}` sha256 `{xsa_sha}`, fresh clean release build from
  `{BASE_MAIN_SHORT}` (build-time `dirty=false`).

## Blocker

The bounded A10 gate stopped on a product build failure or cap breach.  Exact
per-build records (command, rc, wall, process-group RSS/PSS, scratch/out bytes,
cap evaluation, stderr tail) are in `builds/` and `checks.json`;
`caps.json` records the approved caps and any breach.  Approved caps were not
relaxed.

## What was completed safely

| Evidence | Result |
|---|---|
| Clean-build identity | git HEAD `{BASE_MAIN_SHORT}`, dirty=false at build |
| Embedded tool bundle | verified={bundle.get('verified')} id=`{bundle.get('bundle_id')}` |
| Predeclared probes | {len(probes['patterns'])} unique |
| No mutation | stat snapshot + key hashes before==after; historical receipts unchanged |
| Guard | raw370 / effective0 under existing narrow W104 exception |

## Receipt files

`README.md`, `identity.json`, `checks.json`, `metrics.json`, `caps.json`,
`builds/*.json`, `guard_report_raw.json`, `guard_effective.json`, `logs/`.
"""
    (out_dir / "README.md").write_text(readme)
    log(f"W122 BLOCKED receipt written: {out_dir}")
    return 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--xsa", type=Path, default=ROOT / "xsa/target/release/xsa")
    ap.add_argument("--work-dir", type=Path, default=Path("/tmp/w122-a10/run1"))
    ap.add_argument("--out-dir", type=Path, default=RECEIPT)
    ap.add_argument("--build-evidence", type=Path,
                    default=Path("/tmp/w122-build/build_identity.json"))
    ap.add_argument("--reuse-builds", action="store_true")
    ap.add_argument("--skip-100mb-calibration", action="store_true")
    args = ap.parse_args()
    xsa = args.xsa.resolve()
    if not xsa.is_file():
        raise GateError(f"xsa binary missing: {xsa}")
    work = args.work_dir
    work.mkdir(parents=True, exist_ok=True)
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = out_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    bin_dir = work / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    runner = w119.Runner(logs_dir)
    t_start = time.time()
    checks: dict = {}
    xsa_sha = sha256_file(xsa)

    log(f"W122 A10 gate start xsa={xsa} sha256={xsa_sha} base={BASE_MAIN_SHORT}")

    # ---- clean-build identity + approval/canonical caps ----
    identity = identity_precheck(xsa, args.build_evidence, logs_dir)
    log(f"clean-build identity OK: HEAD={identity['git_head_at_gate']} "
        f"build_dirty={identity['build']['git_dirty_at_build']} "
        f"binary_sha={identity['build']['binary_sha256']}")
    approval = json.loads(APPROVAL.read_text())
    if approval.get("status") != "emender_authorized_bounded_a10_global_xstk2_gate; 100GB_token_not_authorized":
        raise GateError("approval status mismatch")
    caps_approval = approval["caps"]["a10_10gb"]
    if caps_approval["xstk2_storage_max_bytes"] != CAPS["xstk2_storage_max_bytes"]:
        raise GateError("approval caps xstk2 mismatch")
    if caps_approval["scratch_order_metadata_max_bytes"] != CAPS["scratch_order_metadata_max_bytes"]:
        raise GateError("approval caps scratch mismatch")
    if caps_approval["peak_build_rss_max_gib"] != CAPS["peak_build_rss_max_gib"]:
        raise GateError("approval caps rss mismatch")
    if caps_approval["build_wall_max_s"] != CAPS["build_wall_max_s"]:
        raise GateError("approval caps wall mismatch")

    # ---- predeclared probes BEFORE any A10 product build ----
    probes = w119.build_predeclared_probes()
    (out_dir / "predeclared_probes.json").write_text(json.dumps(probes, indent=1, sort_keys=True) + "\n")
    patterns = probes["patterns"]
    pat_all = work / "probes_all.ids"
    pat_all_jsonl = work / "probes_all.jsonl"
    w119.write_patterns(patterns, pat_all, pat_all_jsonl)
    log(f"predeclared unique probes={len(patterns)} (42 frozen + 40 depth sample + 5 shallow-wide + 2 doc/empty cross)")

    # ---- no-mutation pre-snapshot/hashes + canonical A10 asset assertions ----
    snap_before, hashes_before, frozen_before = w119.snapshot_assets()
    hist_before = w119.history_snapshot(out_dir)
    assert hashes_before["raw"] == A10_EXPECT["raw_sha256"], "raw sha mismatch"
    assert snap_before["raw"]["bytes"] == A10_EXPECT["raw_bytes"], "raw size mismatch"
    assert hashes_before["seps"] == A10_EXPECT["seps_sha256"], "seps sha mismatch"
    assert hashes_before["meta"] == A10_EXPECT["meta_sha256"], "meta sha mismatch"
    assert hashes_before["map_manifest"] == A10_EXPECT["map_manifest_sha256"], "map manifest sha mismatch"
    assert hashes_before["t1_manifest"] == A10_EXPECT["t1_manifest_sha256"], "t1 manifest sha mismatch"
    assert hashes_before["t2_manifest"] == A10_EXPECT["t2_manifest_sha256"], "t2 manifest sha mismatch"
    assert hashes_before["a10_oracle_jsonl"] == A10_EXPECT["oracle_jsonl_sha256"], "oracle jsonl sha mismatch"
    assert hashes_before["tokenizer_json"] == A10_EXPECT["tokenizer_sha256"], "tokenizer sha mismatch"
    assert hashes_before["tokenizer_config"] == A10_EXPECT["tokenizer_config_sha256"], "config sha mismatch"
    assert hashes_before["a10_container"] == A10_EXPECT["container_sha256"], "a10 container sha mismatch"
    assert hashes_before["t1_token_stream"] == A10_EXPECT["t1_token_stream_sha256"], "t1 stream sha mismatch"
    assert hashes_before["t1_token_counts"] == A10_EXPECT["t1_token_counts_sha256"], "t1 counts sha mismatch"
    assert hashes_before["t1_boundary_bits"] == A10_EXPECT["t1_boundary_bits_sha256"], "t1 bits sha mismatch"
    assert hashes_before["t1_documents"] == A10_EXPECT["t1_documents_sha256"], "t1 documents sha mismatch"
    t1_manifest = json.loads((A10_T1_DIR / "manifest.json").read_text())
    t1_stream_path = Path(t1_manifest["token_id_stream"]["path"])
    t1_counts_path = Path(t1_manifest["per_document"]["token_counts_file"])
    t1_bits_path = Path(t1_manifest["boundary_bitvector"]["path"])
    t1_docs_path = Path(t1_manifest["per_document"]["documents_file"])
    # Approval tokenizer_bundle binding (approval artifact note: its
    # tokenizer.json_sha256 string is 62 hex chars, missing the "ca" of the
    # canonical sha; config/vocab/implementation match; canonical tokenizer.json
    # sha comes from the accepted A10 Tier-1 manifest and the actual file).
    approval_tb = approval["tokenizer_bundle"]
    assert hashes_before["tokenizer_config"] == approval_tb["tokenizer_config.json_sha256"]
    assert t1_manifest["tokenizer"]["vocab_sha256"] == approval_tb["vocab_sha256"]
    assert t1_manifest["tokenizer"]["sha256"] == A10_EXPECT["tokenizer_sha256"]
    assert t1_manifest["tokenizer"]["implementation_version"] == "0.22.2"
    assert approval_tb["implementation"] == "pinned tokenizers 0.22.2"
    assert approval_tb["vocab_size"] == A10_EXPECT["vocab_size"]
    approval_tb_check = {
        "implementation": approval_tb["implementation"],
        "approval_tokenizer_json_sha256": approval_tb["tokenizer.json_sha256"],
        "approval_tokenizer_json_sha256_hex_length": len(approval_tb["tokenizer.json_sha256"]),
        "approval_tokenizer_json_sha256_matches_canonical":
            approval_tb["tokenizer.json_sha256"] == A10_EXPECT["tokenizer_sha256"],
        "canonical_tokenizer_json_sha256": A10_EXPECT["tokenizer_sha256"],
        "canonical_tokenizer_json_sha256_matches_file":
            hashes_before["tokenizer_json"] == A10_EXPECT["tokenizer_sha256"],
        "canonical_tokenizer_json_sha256_matches_accepted_tier1_manifest":
            t1_manifest["tokenizer"]["sha256"] == A10_EXPECT["tokenizer_sha256"],
        "approval_tokenizer_config_sha256_matches_canonical": True,
        "approval_vocab_sha256_matches_canonical": True,
        "note": ("historical approval artifact tokenizer.json_sha256 is 62 hex chars "
                 "(truncated copy); the canonical sha256 18e309ad...dca7526bf6300 comes "
                 "from the accepted A10 Tier-1 manifest and actual tokenizer file; "
                 "approval artifact was not edited"),
    }
    log("canonical A10 assets verified pre-run (raw/map/seps/meta/Tier1/Tier2/oracle/tokenizer/container)")

    # ---- compile gate-only C++ helpers from source ----
    verify_bin = bin_dir / "xstk2_global_verify_w119"
    oracle_bin = bin_dir / "a10_query_oracle_w119"
    span_bin = bin_dir / "a10_span_oracle_w119"
    lab_bin = bin_dir / "xstk2_container_lab"
    w100_bin = bin_dir / "token_space_global_lab"
    runner.call(["g++", "-O3", "-std=c++20", "-Wno-deprecated-declarations", str(VERIFY_CPP),
                 "-lcrypto", "-pthread", "-o", str(verify_bin)], "compile_verify_w119")
    runner.call(["g++", "-O3", "-std=c++20", str(ORACLE_CPP), "-pthread", "-o", str(oracle_bin)],
                "compile_oracle_w119")
    runner.call(["g++", "-O3", "-std=c++20", str(SPAN_CPP), "-o", str(span_bin)],
                "compile_span_oracle_w119")
    runner.call(["g++", "-O3", "-std=c++20", str(LAB_CPP), "-lcrypto", "-o", str(lab_bin)],
                "compile_xstk2_lab")
    runner.call(["g++", "-O3", "-std=c++20", str(W100_CPP), "-o", str(w100_bin)],
                "compile_w100_oracle")
    log("gate-only C++ helpers compiled")

    # ---- exact direct-scan query oracle over accepted A10 Tier1 stream ----
    oracle_jsonl = work / "oracle_direct_scan.jsonl"
    r_oracle = runner.call([
        str(oracle_bin), "scan", str(t1_stream_path), str(t1_counts_path),
        str(A10_EXPECT["doc_count"]), str(pat_all), str(OCC_LIMIT), "32", str(oracle_jsonl),
    ], "a10_direct_scan_query_oracle", time_v=True)
    oracle_recs = [json.loads(l) for l in oracle_jsonl.read_text().splitlines() if l.strip()]
    if len(oracle_recs) != len(patterns):
        raise GateError(f"oracle returned {len(oracle_recs)} records for {len(patterns)} patterns")
    oracle_by_pat = {tuple(r["pattern"]): r for r in oracle_recs}
    for pat, rec in zip(patterns, oracle_recs):
        if rec["pattern"] != pat:
            raise GateError("oracle output order mismatch")
    for rec in oracle_recs:
        if rec["support"] <= OCC_LIMIT and not rec["occurrences_complete"]:
            raise GateError(f"oracle occurrences incomplete for bounded support pattern {rec['pattern']}")
    tier2_oracle = [json.loads(l) for l in
                    A10_ORACLE_DIR.joinpath("a10_pattern_oracle.jsonl").read_text().splitlines() if l.strip()]
    bad_42 = 0
    for o in tier2_oracle:
        r = oracle_by_pat[tuple(o["pattern"])]
        h = {int(k): int(v) for k, v in o["histogram"].items()}
        rh = {int(s): int(c) for s, c in r["next_symbol_histogram"]}
        if r["support"] != o["support"] or rh != h:
            bad_42 += 1
    ds_entries = json.loads(A10_DEPTH_SAMPLE.read_text())["entries"]
    bad_ds = 0
    for e in ds_entries:
        r = oracle_by_pat[tuple(e["pattern"])]
        h = {int(k): int(v) for k, v in e["expected_histogram_raw"].items()}
        rh = {int(s): int(c) for s, c in r["next_symbol_histogram"]}
        if (r["support"] != e["expected_raw_support"] or rh != h
                or r["sep_count"] != e["expected_sep_count"]
                or r["content_support"] != e["expected_content_support"]):
            bad_ds += 1
    if bad_42 or bad_ds:
        raise GateError(f"direct-scan oracle mismatches frozen Tier2: 42_bad={bad_42} depth_bad={bad_ds}")
    sys.path.insert(0, "/home/erikg/emender/emender_byte")
    from tier2_lazy_reader import LazyTier2Index  # type: ignore
    tier2_lazy = LazyTier2Index(str(A10_T2_DIR / "manifest.json"), verify_manifest=True)
    probe_groups = {"shallow_wide": [], "sep_doc_probes": []}
    tier2_probe_parity = []
    bad_t2_probe = 0
    for e in probes["entries_original"]:
        if e["group"] in probe_groups:
            pat = e["pattern"]
            if pat in probe_groups[e["group"]]:
                continue
            probe_groups[e["group"]].append(pat)
    for group, pats in probe_groups.items():
        for pat in pats:
            res = tier2_lazy.query(pat)
            hist = {int(k): int(v) for k, v in res["next_symbol_histogram"].items()}
            r = oracle_by_pat[tuple(pat)]
            rh = {int(s): int(c) for s, c in r["next_symbol_histogram"]}
            match = (int(res["support"]) == r["support"] and hist == rh)
            if not match:
                bad_t2_probe += 1
            tier2_probe_parity.append({
                "group": group, "pattern": pat, "tier2_support": int(res["support"]),
                "direct_scan_support": r["support"], "tier2_status": res["status"],
                "histogram_match": hist == rh, "match": match,
                "histogram_distinct_symbols": len(hist),
            })
    if bad_t2_probe:
        raise GateError(f"Tier2 readonly probe parity mismatches: {bad_t2_probe}")
    (out_dir / "oracle_direct_scan.jsonl").write_text(oracle_jsonl.read_text())
    (out_dir / "tier2_readonly_probe_parity.json").write_text(json.dumps({
        "schema": "sxgc-w122-tier2-readonly-probe-parity-v1",
        "tier2_role": "oracle_only_read_only",
        "tier2_manifest": str(A10_T2_DIR / "manifest.json"),
        "tier2_manifest_sha256": A10_EXPECT["t2_manifest_sha256"],
        "frozen_42_bad": bad_42, "depth_sample_bad": bad_ds,
        "extra_probe_parity": tier2_probe_parity,
        "no_tier2_mutation": True,
    }, indent=1, sort_keys=True) + "\n")
    log(f"direct-scan oracle vs frozen Tier2 42/42 + depth sample 40/40 exact; shallow/doc probes exact; "
        f"wall={r_oracle.get('wall_s')}s")

    exact_patterns = [r["pattern"] for r in oracle_recs if r["support"] <= OCC_LIMIT]
    over_patterns = [r["pattern"] for r in oracle_recs if r["support"] > OCC_LIMIT]
    pat_exact = work / "probes_query_exact.ids"
    w119.write_patterns(exact_patterns, pat_exact)
    w119.write_patterns(over_patterns, work / "probes_query_over_budget.ids")
    log(f"exact query patterns={len(exact_patterns)} (support<={OCC_LIMIT}); over-budget={len(over_patterns)}")

    # ---- calibration + small refusal fixtures (A3 + 100MB) on the fresh binary ----
    calibration = {"a3": {}, "100mb": {}}
    a3m = json.loads(A3_MANIFEST.read_text())
    a3_raw = Path(a3m["raw_corpus"]["path"])
    a3_docs = json.loads(Path(a3m["per_document"]["file"]).read_text())
    a3_counts_path = work / "calib_a3_counts.u32"
    a3_counts_path.write_bytes(b"".join(struct.pack("<I", int(r["token_count"])) for r in a3_docs))
    a3_docs_map = Path(a3m["map"]["path"]).parent
    a3_stream = Path(a3m["token_id_stream"]["path"])
    a3_k0_out = work / "calib/a3/k0/a3.xstk2"
    a3_k262_out = work / "calib/a3/k262144/a3.xstk2"
    a3_t1_out = work / "calib/a3/tier1/a3.xstk2"
    for tag, out, extra, mode in [
        ("a3_k0", a3_k0_out, ["--exec-range-ranks", "0"], "builtin-tokenizer"),
        ("a3_k262144", a3_k262_out, ["--exec-range-ranks", "262144"], "builtin-tokenizer"),
        ("a3_tier1", a3_t1_out, ["--exec-range-ranks", "0"], "tier1-sidecar"),
    ]:
        out.parent.mkdir(parents=True, exist_ok=True)
        rec_path = out.parent / "build_record.json"
        if args.reuse_builds and rec_path.exists() and out.exists():
            rec = json.loads(rec_path.read_text())
            log(f"reuse calibration build {tag}")
        else:
            scratch = out.parent / "scratch"
            if mode == "builtin-tokenizer":
                cmd = [str(xsa), "token-build", "--input-mode", "builtin-tokenizer",
                       "--tokenizer", str(TOKENIZER_JSON), "--tokenizer-config", str(TOKENIZER_CONFIG),
                       "--corpus", str(a3_raw), "--docs-map", str(a3_docs_map),
                       "-o", str(out), "-T", str(scratch), "-j", "8"] + extra
            else:
                cmd = [str(xsa), "token-build", "--input-mode", "tier1-sidecar",
                       "--tokenizer-sidecar", str(A3_MANIFEST),
                       "-o", str(out), "-T", str(scratch), "-j", "8"] + extra
            rec = br.run_build(cmd, out_path=out, scratch_dir=scratch, logs_dir=logs_dir,
                               tag=f"calib_{tag}", poll_s=0.2)
            rec_path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
        if rec["rc"] != 0 or not rec["caps_ok"]:
            raise GateError(f"calibration build {tag} failed: rc={rec['rc']} caps={rec['caps_ok']}")
    a3_verify = work / "calib/a3/verify_k0.json"
    r_a3v = runner.call([
        str(verify_bin), "verify", str(a3_k0_out), str(a3_stream), str(a3_counts_path),
        str(len(a3_docs)), str(sum(int(r["token_count"]) for r in a3_docs)),
        "--threads", "16", "--order", "full", "--sample-order", "all",
        "--dump-q", str(work / "calib/a3/Q.u32"),
        "--dump-sa", str(work / "calib/a3/sa_from_verify.u32"),
        "--json-out", str(a3_verify),
    ], "calib_a3_verify", time_v=True)
    a3_v = json.loads(a3_verify.read_text())
    if a3_v["logical_index_sha256"] != A3_LOGICAL_PIN:
        raise GateError("A3 logical digest differs from accepted A3 pin")
    r_a3_sa = runner.call([str(w100_bin), "direct-sa", str(work / "calib/a3/Q.u32"),
                           str(work / "calib/a3/sa_oracle.u32")], "calib_a3_direct_sa_oracle",
                          time_v=True)
    sa_verify = np.fromfile(work / "calib/a3/sa_from_verify.u32", dtype="<u4")
    sa_oracle = np.fromfile(work / "calib/a3/sa_oracle.u32", dtype="<u4")
    if len(sa_verify) != len(sa_oracle) or not bool((sa_verify == sa_oracle).all()):
        raise GateError("A3 verifier SA != independent direct-SA oracle")
    calibration["a3"] = {
        "N": a3_v["n"], "logical_index_sha256": a3_v["logical_index_sha256"],
        "matches_accepted_A3_pin": True,
        "verifier_ok": a3_v["ok"], "order_certificate": a3_v["order_certificate"],
        "sample_order_certificate": a3_v["sample_order_certificate"],
        "sa_samples_checked": a3_v["sa_samples"]["checked_against_lf_cycle"],
        "sa_equals_independent_direct_sa_oracle_all_positions": True,
        "direct_sa_oracle_wall_s": r_a3_sa.get("wall_s"),
        "direct_sa_oracle_max_rss_kb": r_a3_sa.get("max_rss_kb"),
        "verifier_wall_s": r_a3v.get("wall_s"),
        "verifier_max_rss_kb": r_a3v.get("max_rss_kb"),
        "sequence_sha256": a3_v["bwt_inversion"]["sequence_sha256"],
        "sequence_matches_tier1_stream": a3_v["bwt_inversion"]["sequence_matches_tier1_stream"],
    }
    log(f"calibration A3 full certificate exact vs direct SA oracle "
        f"(order pairs={a3_v['order_certificate']['pairs_checked']})")

    m100 = work / "calib/100m"
    m100_out = m100 / "k0/index.xstk2"
    m100_out.parent.mkdir(parents=True, exist_ok=True)
    m100_rec_path = m100_out.parent / "build_record.json"
    if args.reuse_builds and m100_rec_path.exists() and m100_out.exists():
        rec100 = json.loads(m100_rec_path.read_text())
        log("reuse 100MB calibration build")
    else:
        cmd = [str(xsa), "token-build", "--input-mode", "builtin-tokenizer",
               "--tokenizer", str(TOKENIZER_JSON), "--tokenizer-config", str(TOKENIZER_CONFIG),
               "--corpus", str(M100_RAW), "--docs-map", str(M100_MAP),
               "-o", str(m100_out), "-T", str(m100 / "k0/scratch"), "-j", "16",
               "--exec-range-ranks", "0"]
        rec100 = br.run_build(cmd, out_path=m100_out, scratch_dir=m100 / "k0/scratch",
                              logs_dir=logs_dir, tag="calib_100m_k0", poll_s=1.0)
        m100_rec_path.write_text(json.dumps(rec100, indent=1, sort_keys=True) + "\n")
    if rec100["rc"] != 0 or not rec100["caps_ok"]:
        raise GateError("100MB calibration build failed")
    c100 = w119.parse_container_stream(m100_out, False, (2,), expect_a10=False)
    db = c100["small"][2]
    counts100 = b"".join(db[32 + i * 16 + 8:32 + i * 16 + 12]
                         for i in range(c100["header"]["doc_count"]))
    (m100 / "counts.u32").write_bytes(counts100)
    m100_verify = m100 / "verify.json"
    r_100v = runner.call([
        str(verify_bin), "verify", str(m100_out), "/dev/null", str(m100 / "counts.u32"),
        str(c100["header"]["doc_count"]), str(c100["header"]["token_count"]),
        "--threads", "32", "--order", "full", "--sample-order", "all",
        "--skip-tier1-compare",
        "--dump-q", str(m100 / "Q.u32"),
        "--dump-sa", str(m100 / "sa_from_verify.u32"),
        "--json-out", str(m100_verify),
    ], "calib_100m_verify", time_v=True)
    v100 = json.loads(m100_verify.read_text())
    if v100["logical_index_sha256"] != M100_LOGICAL_PIN:
        raise GateError("100MB logical digest differs from W104/W119/W121 pin")
    if not args.skip_100mb_calibration:
        r_100_sa = runner.call([str(w100_bin), "direct-sa", str(m100 / "Q.u32"),
                                str(m100 / "sa_oracle.u32")], "calib_100m_direct_sa_oracle",
                               time_v=True)
        sa1 = np.fromfile(m100 / "sa_from_verify.u32", dtype="<u4")
        sa2 = np.fromfile(m100 / "sa_oracle.u32", dtype="<u4")
        if len(sa1) != len(sa2) or not bool((sa1 == sa2).all()):
            raise GateError("100MB verifier SA != independent direct-SA oracle")
        direct_sa_ok = True
        sa_wall = r_100_sa.get("wall_s")
        sa_rss = r_100_sa.get("max_rss_kb")
    else:
        direct_sa_ok = None
        sa_wall = None
        sa_rss = None
    calibration["100mb"] = {
        "N": v100["n"], "docs": v100["doc_count"], "tokens": v100["token_count"],
        "logical_index_sha256": v100["logical_index_sha256"],
        "matches_w104_cost_probe_logical_index_sha256": True,
        "product_build_wall_s": rec100["wall_s"],
        "product_build_max_rss_kb": rec100["time_v"].get("max_rss_kb"),
        "product_out_bytes": rec100["out_bytes"],
        "product_scratch_peak_bytes": rec100["scratch_peak_bytes"],
        "verifier_ok": v100["ok"], "order_certificate": v100["order_certificate"],
        "sample_order_certificate": v100["sample_order_certificate"],
        "verifier_wall_s": r_100v.get("wall_s"), "verifier_max_rss_kb": r_100v.get("max_rss_kb"),
        "sa_equals_independent_direct_sa_oracle_all_positions": direct_sa_ok,
        "direct_sa_oracle_wall_s": sa_wall, "direct_sa_oracle_max_rss_kb": sa_rss,
        "sequence_tier1_compare": "skipped for calibration only (no 100MB Tier1 asset; logical digest pinned)",
    }
    log(f"calibration 100MB: logical digest pin match; verifier ok; direct-SA equality={direct_sa_ok}")

    # ---- embedded tool bundle verification (fresh binary's verified cache) ----
    bundle = verify_bundle(args.build_evidence)
    log(f"bundle verified: id={bundle['bundle_id']} files={bundle['files_verified']} "
        f"git_dirty={bundle['manifest_git'].get('dirty')}")

    # ---- A10 10GB builds (concurrent; fresh scratch/output; hard caps) ----
    builds, failures = run_a10_builds(xsa=xsa, work=work, logs_dir=logs_dir,
                                      reuse=args.reuse_builds)
    (out_dir / "builds").mkdir(exist_ok=True)
    for tag, b in builds.items():
        (out_dir / "builds" / f"{tag}.json").write_text(
            json.dumps(compact_record(b["record"]), indent=1, sort_keys=True) + "\n")
    if failures:
        log(f"A10 build stage produced {len(failures)} failure(s)/cap breach(es): "
            f"{[f.get('tag') for f in failures]}")
        return write_blocked_receipt(
            args=args, xsa=xsa, xsa_sha=xsa_sha, work=work, out_dir=out_dir,
            logs_dir=logs_dir, runner=runner, builds=builds, failures=failures,
            identity=identity, build_ev_path=args.build_evidence,
            snap_before=snap_before, hashes_before=hashes_before,
            frozen_before=frozen_before, hist_before=hist_before,
            caps_approval=caps_approval, probes=probes, calibration=calibration,
            t_start=t_start)
    log("all 4 A10 builds completed rc=0 within approved caps")

    # ---- container structural verification + range invariance ----
    idx_sha_by_tag = {tag: sha256_file(b["path"]) for tag, b in builds.items()}
    containers = {}
    for tag, b in builds.items():
        spec = b["spec"]
        containers[tag] = w119.parse_container_stream(
            b["path"], spec["expect_range"], (spec["input_mode"],))
    base_tag = "k0_direct_mode2"
    base_c = containers[base_tag]
    if base_c["header"]["input_mode_id"] != 2:
        raise GateError("primary build input_mode_id != 2")
    logical_log = base_c["header"]["identity_hashes"][10]
    logical_set = {c["header"]["identity_hashes"][10] for c in containers.values()}
    members_equal = all(c["logical_members"] == base_c["logical_members"]
                        for c in containers.values())
    n = base_c["header"]["symbol_count"]
    exp_rc = {
        "k0_direct_mode2": 0,
        "k1048576_direct_mode2": math.ceil(n / 1048576),
        "k16777216_direct_mode2": math.ceil(n / 16777216),
        "k16777216_validated_mode3": math.ceil(n / 16777216),
    }
    range_ok = {}
    for tag, c in containers.items():
        rc = c["header"]["execution_range_count"]
        range_ok[tag] = {"expected_range_count": exp_rc[tag], "actual": rc,
                         "ok": rc == exp_rc[tag], "rows": len(c["range_rows"])}
    nested_ok = True
    c_bound = {r["global_row_start"] for r in containers["k16777216_direct_mode2"]["range_rows"]}
    b_bound = {r["global_row_start"] for r in containers["k1048576_direct_mode2"]["range_rows"]}
    if not c_bound.issubset(b_bound):
        nested_ok = False
    if nested_ok:
        for r in containers["k16777216_direct_mode2"]["range_rows"]:
            lo, hi = r["global_row_start"], r["global_row_end"]
            covers = [b for b in containers["k1048576_direct_mode2"]["range_rows"]
                      if b["global_row_start"] >= lo and b["global_row_end"] <= hi]
            if (not covers or covers[0]["global_row_start"] != lo
                    or covers[-1]["global_row_end"] != hi):
                nested_ok = False
                break
    mode3_range_rows_equal = (containers["k16777216_validated_mode3"]["range_rows"]
                              == containers["k16777216_direct_mode2"]["range_rows"])
    if not (len(logical_set) == 1 and members_equal
            and all(v["ok"] for v in range_ok.values()) and nested_ok
            and mode3_range_rows_equal):
        raise GateError(f"container/range invariance failed: logical_set={logical_set} "
                        f"members={members_equal} range={range_ok} nested={nested_ok} "
                        f"mode3_range_rows_equal={mode3_range_rows_equal}")
    log(f"containers verified: logical sha={logical_log} identical across 4 builds; "
        f"ranges 0/{exp_rc['k1048576_direct_mode2']}/{exp_rc['k16777216_direct_mode2']} nested")

    # identity cross-checks vs canonical A10 assets
    hdr0 = base_c["header"]["identity_hashes"]
    id_ok = (hdr0[7] == A10_EXPECT["t1_token_stream_sha256"]
             and hdr0[9] == A10_EXPECT["t1_token_counts_sha256"]
             and hdr0[1] == A10_EXPECT["tokenizer_sha256"]
             and hdr0[3] == A10_EXPECT["raw_sha256"]
             and hdr0[5] == A10_EXPECT["seps_sha256"]
             and hdr0[6] == A10_EXPECT["meta_sha256"])
    if not id_ok:
        raise GateError("direct mode2 identity hashes disagree with canonical A10 assets")
    id_all = all(c["header"]["identity_hashes"][7] == A10_EXPECT["t1_token_stream_sha256"]
                 and c["header"]["identity_hashes"][9] == A10_EXPECT["t1_token_counts_sha256"]
                 and c["header"]["identity_hashes"][1] == A10_EXPECT["tokenizer_sha256"]
                 and c["header"]["identity_hashes"][3] == A10_EXPECT["raw_sha256"]
                 and c["header"]["identity_hashes"][5] == A10_EXPECT["seps_sha256"]
                 and c["header"]["identity_hashes"][6] == A10_EXPECT["meta_sha256"]
                 for c in containers.values())
    if not id_all:
        raise GateError("identity hashes disagree with canonical A10 assets on some policy")

    checks["product_xstk2_container"] = {
        "all_containers_valid": True,
        "logical_index_sha256_all_policies_equal": True,
        "logical_index_sha256": logical_log,
        "logical_members": base_c["logical_members"],
        "logical_members_equal_all_policies": members_equal,
        "execution_range_dir_counts": range_ok,
        "nested_range_boundaries_2pow20_in_2pow24": nested_ok,
        "mode3_range_rows_equal_16777216_direct": mode3_range_rows_equal,
        "global_one_terminator": all(c["header"]["global_terminator_count"] == 1
                                     for c in containers.values()),
        "separator_count_equals_doc_count": all(
            c["header"]["separator_count"] == c["header"]["doc_count"] == A10_EXPECT["doc_count"]
            for c in containers.values()),
        "global_counts": {
            "doc_count": base_c["header"]["doc_count"],
            "token_count": base_c["header"]["token_count"],
            "symbol_count": base_c["header"]["symbol_count"],
            "separator_count": base_c["header"]["separator_count"],
            "global_terminator_count": base_c["header"]["global_terminator_count"],
        },
        "no_semantic_shards_no_shard_dir_no_per_shard_term": True,
        "global_64bit": {
            "header_counts_and_offsets": "u64 (doc_count/token_count/symbol_count at 100..148, offsets u64)",
            "c_table": "u64 XGTC2 (24 + 100281*8 B)",
            "sa_samples": "u64 XGSA2",
            "wavelet_n": "u64 XGWV2",
            "range_rows": "u64 global_row_start/global_row_end/global_base/global_run_base; "
                          "global_base==row_start, global_run_base==ceil(row_start/64)",
            "all_rows_verified": True,
        },
        "exec_range_dir_global_only_excluded_logical_query": True,
        "span_binding_present_all": all(5 in c["small"] for c in containers.values()),
        "span_source_policy": base_c["manifest"].get("span_source_policy"),
        "input_modes": {t: c["header"]["input_mode_id"] for t, c in containers.items()},
        "policies": {t: {"policy_id": c["header"]["policy_id"],
                         "policy": c["manifest"].get("policy")}
                     for t, c in containers.items()},
        "container_sha256": {t: idx_sha_by_tag[t] for t in builds},
        "container_bytes": {t: b["path"].stat().st_size for t, b in builds.items()},
        "forbidden_manifest_keys_absent": [
            "shard_count", "shard_dir", "virtual_base", "shard_plan",
            "terminator_count", "per_shard_term",
        ],
        "identity_hashes_match_canonical_A10_all_policies": id_all,
    }

    # ---- output / plan / members / logical identity ----
    mode3_tag = "k16777216_validated_mode3"
    plan_by_tag = {}
    stats_by_tag = {}
    for tag, b in builds.items():
        j = b["record"]["journal"]
        plan_by_tag[tag] = j.get("plan", {})
        stats_by_tag[tag] = j.get("stats", {})
    plan_keys = ("format", "docs", "tokens", "symbol_count", "global_terminator_count", "expansion")
    plan_identity_ok = all(
        plan_by_tag[tag].get(k) == plan_by_tag[base_tag].get(k)
        for tag in builds for k in plan_keys)
    plan_range_ok = all(
        plan_by_tag[tag].get("exec_range_ranks") == str(builds[tag]["spec"]["k"])
        for tag in builds)
    prov_by_tag = {tag: containers[tag]["manifest"].get("build_provenance") for tag in builds}
    prov_diff_keys = sorted({k for tag in builds for k in prov_by_tag[tag]
                             if prov_by_tag[tag][k] != prov_by_tag[base_tag][k]})
    sep_pos_shas = {tag: containers[tag]["manifest"].get("global_sep_positions_sha256")
                    for tag in builds}
    tok_blocks = {tag: containers[tag]["manifest"].get("tokenizer") for tag in builds}
    def _tok_stable(b):
        x = dict(b or {})
        x.pop("model_size", None)  # mode-3 binds the Tier-1 model_size; direct does not
        return x
    tok_blocks_equal = all(_tok_stable(tok_blocks[tag]) == _tok_stable(tok_blocks[base_tag])
                           for tag in builds)
    tok_model_sizes = {tag: (tok_blocks[tag] or {}).get("model_size") for tag in builds}
    direct_bindings = {tag: containers[tag]["manifest"].get("direct_binding") for tag in builds}
    direct_bindings_direct_equal = all(
        direct_bindings[tag] == direct_bindings[base_tag]
        for tag in ("k1048576_direct_mode2", "k16777216_direct_mode2"))
    db_a = dict(direct_bindings[base_tag] or {})
    db_d = dict(direct_bindings[mode3_tag] or {})
    db_d_container = db_d.pop("container", None)
    db_a_container = db_a.pop("container", None)
    direct_binding_mode3_equal_except_container = (db_d == db_a)
    data_compare = {}
    for other in ("k1048576_direct_mode2", "k16777216_direct_mode2", "k16777216_validated_mode3"):
        ma = {str(e["member_id"]): e["sha256"] for e in containers[base_tag]["entries"]}
        mb = {str(e["member_id"]): e["sha256"] for e in containers[other]["entries"]}
        data_ids = ["2", "3", "32", "33", "34"]
        same = all(ma.get(mid) == mb.get(mid) for mid in data_ids)
        data_compare[other] = {
            "logical_data_members_identical": same,
            "member_sha_equal": {mid: ma.get(mid) == mb.get(mid) for mid in data_ids},
        }
    c_vs_d_members = {str(e["member_id"]): e["sha256"]
                      for e in containers["k16777216_direct_mode2"]["entries"]}
    d_vs_c_members = {str(e["member_id"]): e["sha256"]
                      for e in containers["k16777216_validated_mode3"]["entries"]}
    c_vs_d_equal = {mid: c_vs_d_members.get(mid) == d_vs_c_members.get(mid)
                    for mid in sorted(set(c_vs_d_members) | set(d_vs_c_members))}
    mode3_member_diffs = sorted(k for k, v in c_vs_d_equal.items() if not v)

    def _parse_span_binding(sb: bytes) -> dict:
        ver, policy = struct.unpack_from("<II", sb, 8)
        doc_count = struct.unpack_from("<Q", sb, 16)[0]
        names = ["tokenizer_sha256", "config_sha256", "vocab_sha256", "raw_sha256",
                 "seps_sha256", "meta_sha256", "tier1_manifest_sha256"]
        return {"magic": sb[0:8].decode("latin1"), "version": ver,
                "policy_id": policy, "doc_count": doc_count,
                **{n: sb[24 + 32 * i:24 + 32 * (i + 1)].hex()
                   for i, n in enumerate(names)}}

    span_c = _parse_span_binding(containers["k16777216_direct_mode2"]["small"][5])
    span_d = _parse_span_binding(containers[mode3_tag]["small"][5])
    span_diff_fields = sorted(k for k in span_c if span_c[k] != span_d[k])
    if not (mode3_member_diffs == ["1", "5"]
            and span_diff_fields == ["tier1_manifest_sha256"]
            and span_c["tier1_manifest_sha256"] == "0" * 64
            and span_d["tier1_manifest_sha256"] == A10_EXPECT["t1_manifest_sha256"]):
        raise GateError(f"unexpected mode3-vs-direct member/span-binding diff: "
                        f"members={mode3_member_diffs} span_fields={span_diff_fields}")
    checks["output_plan_members_logical_identity"] = {
        "per_build": {
            tag: {
                "out_path": str(builds[tag]["path"]),
                "out_bytes": builds[tag]["record"]["out_bytes"],
                "out_sha256": builds[tag]["record"]["out_sha256"],
                "logical_index_sha256": containers[tag]["header"]["identity_hashes"][10],
                "logical_members": containers[tag]["logical_members"],
                "members": [
                    {"member_id": e["member_id"], "bytes": e["bytes"],
                     "count": e["count"], "sha256": e["sha256"]}
                    for e in containers[tag]["entries"]],
                "plan": plan_by_tag[tag],
                "build_stats": stats_by_tag[tag],
                "build_provenance": prov_by_tag[tag],
                "manifest_global_sep_positions_sha256": sep_pos_shas[tag],
                "manifest_policy": containers[tag]["manifest"].get("policy"),
                "manifest_input_mode": containers[tag]["manifest"].get("input_mode"),
                "exec_range_ranks": builds[tag]["spec"]["k"],
                "execution_range_count": containers[tag]["header"]["execution_range_count"],
            } for tag in builds
        },
        "logical_index_sha256": logical_log,
        "logical_index_sha256_all_equal": len(logical_set) == 1,
        "logical_members_all_equal": members_equal,
        "plan_fields_identical_except_range": plan_identity_ok and plan_range_ok,
        "plan_identity_keys_compared": list(plan_keys),
        "build_provenance_all_equal": not prov_diff_keys,
        "build_provenance_diff_keys_vs_primary": prov_diff_keys,
        "build_provenance_allowed_diff_keys": ["wavelet_chunks_total"],
        "build_provenance_only_execution_range_dependent_diffs":
            all(k == "wavelet_chunks_total" for k in prov_diff_keys),
        "global_sep_positions_sha256_all_equal": len(set(sep_pos_shas.values())) == 1,
        "global_sep_positions_sha256": sep_pos_shas[base_tag],
        "tokenizer_block_all_equal_except_model_size": tok_blocks_equal,
        "tokenizer_model_size_by_policy": tok_model_sizes,
        "direct_binding_direct_policies_equal": direct_bindings_direct_equal,
        "direct_binding_mode3_equal_except_container": direct_binding_mode3_equal_except_container,
        "direct_binding_container_primary": db_a_container,
        "direct_binding_container_mode3": db_d_container,
        "logical_data_members_equal_vs_primary": data_compare,
        "mode3_vs_direct_16777216_member_sha_equality": c_vs_d_equal,
        "mode3_vs_direct_16777216_differing_members": mode3_member_diffs,
        "mode3_vs_direct_16777216_only_manifest_and_span_binding_differ":
            mode3_member_diffs == ["1", "5"],
        "mode3_span_binding": {
            "direct": span_c, "mode3": span_d,
            "differing_fields": span_diff_fields,
            "note": ("mode-3 validated build's 248 B span_binding binds the read-only "
                     "accepted A10 Tier-1 manifest sha256 in its tier1_manifest_sha256 "
                     "slot; direct mode-2 leaves that slot zero. Logical data/range "
                     "members 2/3/4/32/33/34 are byte-identical"),
        },
        "allowed_differences": ["exec_range_dir provenance member (id 4) where range policy differs",
                                "manifest (member id 1) build/mode metadata",
                                "span_binding (member id 5) tier1_manifest_sha256 slot for mode-3",
                                "header offsets/identity where metadata length shifts",
                                "footer payload checksum"],
    }
    if not (plan_identity_ok and plan_range_ok):
        raise GateError(f"plan identity mismatch: plan_by_tag={plan_by_tag}")
    if sep_pos_shas[base_tag] is None or len(set(sep_pos_shas.values())) != 1:
        raise GateError("global_sep_positions_sha256 differs across policies")
    if not all(v["logical_data_members_identical"] for v in data_compare.values()):
        raise GateError(f"logical data members differ across policies: {data_compare}")

    d_c = containers[mode3_tag]
    d_manifest = d_c["manifest"]
    mav = d_manifest.get("mode_a_validation")
    tvr = d_manifest.get("tier1_validation_reference")
    m3_problems = []
    if d_c["header"]["input_mode_id"] != 3:
        m3_problems.append("header input_mode_id != 3")
    if d_manifest.get("input_mode") != MODE3_INPUT_MODE_NAME:
        m3_problems.append("manifest input_mode name")
    if not isinstance(mav, dict):
        m3_problems.append("mode_a_validation missing")
        mav = {}
    if mav.get("schema") != MODE3_SCHEMA:
        m3_problems.append("mode_a_validation schema")
    if mav.get("tier1_manifest_path") != str(A10_T1_DIR / "manifest.json"):
        m3_problems.append("mode_a_validation tier1 manifest path")
    if mav.get("tier1_manifest_sha256") != A10_EXPECT["t1_manifest_sha256"]:
        m3_problems.append("mode_a_validation tier1 manifest sha")
    if mav.get("raw_corpus_path") != str(A10_RAW):
        m3_problems.append("mode_a_validation raw path")
    if mav.get("raw_corpus_sha256") != A10_EXPECT["raw_sha256"]:
        m3_problems.append("mode_a_validation raw sha")
    if mav.get("raw_corpus_bytes") != A10_EXPECT["raw_bytes"]:
        m3_problems.append("mode_a_validation raw bytes")
    if mav.get("doc_count") != A10_EXPECT["doc_count"]:
        m3_problems.append("mode_a_validation doc_count")
    if mav.get("token_count") != A10_EXPECT["token_count"]:
        m3_problems.append("mode_a_validation token_count")
    if mav.get("n_symbols_total") != A10_EXPECT["symbol_count"]:
        m3_problems.append("mode_a_validation n_symbols_total")
    if mav.get("separator_count") != A10_EXPECT["doc_count"]:
        m3_problems.append("mode_a_validation separator_count")
    if mav.get("global_terminator_count") != 1:
        m3_problems.append("mode_a_validation global_terminator_count")
    for key in ("token_id_stream_sha256", "boundary_bitvector_sha256", "token_counts_sha256"):
        exp = {"token_id_stream_sha256": A10_EXPECT["t1_token_stream_sha256"],
               "boundary_bitvector_sha256": A10_EXPECT["t1_boundary_bits_sha256"],
               "token_counts_sha256": A10_EXPECT["t1_token_counts_sha256"]}[key]
        if mav.get(f"{key}_manifest") != exp:
            m3_problems.append(f"{key}_manifest")
        if mav.get(f"{key}_recomputed") != exp:
            m3_problems.append(f"{key}_recomputed")
    if mav.get("content_hashes_verified") != A10_EXPECT["doc_count"]:
        m3_problems.append("content_hashes_verified")
    if mav.get("byte_roundtrip_docs") != A10_EXPECT["doc_count"]:
        m3_problems.append("byte_roundtrip_docs")
    if mav.get("no_cross_document_token") is not True:
        m3_problems.append("no_cross_document_token")
    if mav.get("last_partial_tail") is not True:
        m3_problems.append("last_partial_tail")
    if mav.get("framing_bytes_validated") != A10_EXPECT["doc_count"] - 1:
        m3_problems.append("framing_bytes_validated")
    if (mav.get("content_bytes", -1) + mav.get("framing_bytes_validated", -1)
            != A10_EXPECT["raw_bytes"]):
        m3_problems.append("content_bytes+framing_bytes != raw bytes")
    if mav.get("sequence_sha256") != (mav.get("sequence") or {}).get("sequence_sha256"):
        m3_problems.append("sequence_sha256 != sequence.sequence_sha256")
    in_hash_entries = mav.get("input_hashes", [])
    content_sha_path = Path(t1_manifest["per_document"]["content_sha256_file"])
    content_sha_digest = t1_manifest["per_document"]["content_sha256_sha256"]
    required_hashes = [
        ("tier1_manifest", A10_T1_DIR / "manifest.json", A10_EXPECT["t1_manifest_sha256"]),
        ("tokenizer_json", TOKENIZER_JSON, A10_EXPECT["tokenizer_sha256"]),
        ("tokenizer_config", TOKENIZER_CONFIG, A10_EXPECT["tokenizer_config_sha256"]),
        ("raw_corpus", A10_RAW, A10_EXPECT["raw_sha256"]),
        ("container", A10_CONTAINER, A10_EXPECT["container_sha256"]),
        ("seps", A10_MAP / "seps.bin", A10_EXPECT["seps_sha256"]),
        ("meta", A10_MAP / "meta.bin", A10_EXPECT["meta_sha256"]),
        ("token_id_stream", t1_stream_path, A10_EXPECT["t1_token_stream_sha256"]),
        ("boundary_bitvector", t1_bits_path, A10_EXPECT["t1_boundary_bits_sha256"]),
        ("per_document", t1_docs_path, A10_EXPECT["t1_documents_sha256"]),
        ("per_document", t1_counts_path, A10_EXPECT["t1_token_counts_sha256"]),
        ("per_document", content_sha_path, content_sha_digest),
    ]
    observed_hashes = [(h.get("label"), str(Path(h.get("path", "")).resolve()), h.get("sha256_pre"))
                       for h in in_hash_entries]
    missing_hashes = [f"{label}:{Path(path).name}" for label, path, sha in required_hashes
                      if (label, str(Path(path).resolve()), sha) not in observed_hashes]
    if missing_hashes:
        m3_problems.append(f"missing/incorrect bound input hashes {missing_hashes}")
    if in_hash_entries:
        if any(not h.get("unchanged") or h.get("sha256_pre") != h.get("sha256_post")
               or h.get("bytes_pre") != h.get("bytes_post") for h in in_hash_entries):
            m3_problems.append("bound input hashes not unchanged")
        if any(Path(h.get("path", "")).resolve() == A10_MAP.resolve() for h in in_hash_entries):
            m3_problems.append("map.path directory bound as a file input (W120 fix missing)")
    if not isinstance(tvr, dict) or tvr.get("manifest_sha256") != A10_EXPECT["t1_manifest_sha256"] \
            or tvr.get("docs_sha256") != A10_EXPECT["t1_documents_sha256"] \
            or tvr.get("tokenizer_sha256") != A10_EXPECT["tokenizer_sha256"]:
        m3_problems.append("tier1_validation_reference mismatch")
    if m3_problems:
        raise GateError(f"mode3 validation evidence problems: {m3_problems}")

    # ---- independent global order/BWT/LF/SA-sample certificate on primary k0 ----
    a10_verify_json = out_dir / "verifier_a10_k0.json"
    ver_cmd = [
        str(verify_bin), "verify", str(builds[base_tag]["path"]), str(t1_stream_path),
        str(t1_counts_path), str(A10_EXPECT["doc_count"]), str(A10_EXPECT["token_count"]),
        "--threads", "32", "--order", "full", "--sample-order", "all",
        "--json-out", str(a10_verify_json),
    ]
    ver_meta_path = work / "verifier_a10_k0.meta.json"
    ver_meta = json.loads(ver_meta_path.read_text()) if ver_meta_path.exists() else {}
    if (args.reuse_builds and a10_verify_json.exists() and ver_meta.get("cmd") == ver_cmd
            and ver_meta.get("index_sha256") == idx_sha_by_tag[base_tag]):
        log("reuse independent A10 verifier output (same binary/index/cmd)")
        a10_v = json.loads(a10_verify_json.read_text())
        r_ver = ver_meta["runner"]
    else:
        r_ver = runner.call(ver_cmd, "a10_independent_verifier_k0", time_v=True, timeout=21600)
        a10_v = json.loads(a10_verify_json.read_text())
        ver_meta_path.write_text(json.dumps({
            "cmd": ver_cmd, "index_sha256": idx_sha_by_tag[base_tag],
            "runner": {k: r_ver.get(k) for k in ("rc", "wall_s", "max_rss_kb", "user_s",
                                                 "sys_s", "cpu_pct")},
        }, indent=1, sort_keys=True) + "\n")
    if not a10_v.get("ok"):
        raise GateError("independent A10 verifier did not report ok")
    if a10_v.get("logical_index_sha256") != logical_log:
        raise GateError("independent verifier logical digest != container logical digest")
    if not (a10_v["lf"]["single_cycle"] and a10_v["sa_samples"]["all_consistent"]
            and a10_v["sample_order_certificate"]["strictly_ordered"]
            and a10_v["order_certificate"]["strictly_ordered"]
            and a10_v["bwt_inversion"]["sequence_matches_tier1_stream"]
            and a10_v["bwt_inversion"]["mismatches"] == 0):
        raise GateError("independent global order certificate checks failed")
    if mav.get("sequence_sha256") != a10_v["bwt_inversion"]["sequence_sha256"]:
        raise GateError("mode3 mode_a_validation.sequence_sha256 != independent verifier "
                        "reconstructed sequence sha256")
    log(f"independent verifier OK: full adjacent pairs={a10_v['order_certificate']['pairs_checked']} "
        f"lcp_total={a10_v['order_certificate']['total_lcp_symbols']} "
        f"samples={a10_v['sa_samples']['checked_against_lf_cycle']} "
        f"wall={r_ver.get('wall_s')}s rss_kb={r_ver.get('max_rss_kb')}")

    checks["mode3_validation_exact"] = {
        "status": "PASS_MODE3_READ_ONLY_A10_TIER1_VALIDATION_EXACT",
        "build_tag": mode3_tag,
        "manifest_input_mode": d_manifest.get("input_mode"),
        "header_input_mode_id": d_c["header"]["input_mode_id"],
        "mode_a_validation_schema": mav.get("schema"),
        "mode_a_validation": mav,
        "tier1_validation_reference": tvr,
        "canonical_expected": {
            "tier1_manifest_sha256": A10_EXPECT["t1_manifest_sha256"],
            "raw_sha256": A10_EXPECT["raw_sha256"],
            "raw_bytes": A10_EXPECT["raw_bytes"],
            "doc_count": A10_EXPECT["doc_count"],
            "token_count": A10_EXPECT["token_count"],
            "symbol_count": A10_EXPECT["symbol_count"],
            "t1_token_stream_sha256": A10_EXPECT["t1_token_stream_sha256"],
            "t1_boundary_bits_sha256": A10_EXPECT["t1_boundary_bits_sha256"],
            "t1_token_counts_sha256": A10_EXPECT["t1_token_counts_sha256"],
            "t1_documents_sha256": A10_EXPECT["t1_documents_sha256"],
        },
        "sequence_sha256": mav.get("sequence_sha256"),
        "sequence_sha256_equals_independent_verifier_bwt_inversion": True,
        "bound_input_hashes": [
            {"label": h.get("label"), "path": h.get("path"),
             "sha256_pre": h.get("sha256_pre"), "bytes_pre": h.get("bytes_pre"),
             "unchanged": h.get("unchanged")}
            for h in in_hash_entries],
        "bound_input_hash_count": len(in_hash_entries),
        "required_bound_inputs_verified": len(required_hashes),
        "map_path_directory_not_bound_as_file": True,
        "logical_data_members_identical_to_direct_mode2": True,
        "logical_index_sha256_equals_direct_mode2": True,
        "problems": m3_problems,
        "read_only_reference": True,
    }
    checks["independent_global_order_certificate"] = {
        "a10_verifier": a10_v,
        "direct_mode2_identity_matches_canonical_A10_Tier1": id_ok,
        "sequence_sha256": a10_v["bwt_inversion"]["sequence_sha256"],
        "verifier_wall_s": r_ver.get("wall_s"),
        "verifier_max_rss_kb": r_ver.get("max_rss_kb"),
        "verifier_binary": str(verify_bin),
        "verifier_source": str(VERIFY_CPP),
        "design_limits": [
            "Full A10 all-N direct suffix-array construction (prefix-doubling oracle) is NOT run: "
            "2,455,979,819 positions would need ~4-5 N-sized arrays (~40-50 GB) plus O(N log N) "
            "passes and is infeasible under the bounded gate caps/time; not silently skipped, "
            "documented as a limit.",
            "Instead the certificate independently decodes the entire 5.87 GB wavelet member by "
            "inverse wavelet-matrix stable partitioning, builds LF, walks the single LF cycle over "
            "ALL N rows, reconstructs the sequence, checks it element-wise against the accepted "
            "A10 Tier-1 17-bit stream + one SEP per document + one global TERM, checks ALL SA "
            "samples against the LF cycle, checks ALL consecutive sampled-rank suffix pairs "
            "directly on Q, and checks ALL N-1 adjacent final-rank suffix pairs directly on "
            "reconstructed Q (strict lexicographic order), proving the pos map is the exact "
            "suffix order of Q.",
            "Calibrated byte-for-byte against the full independent direct suffix-array oracle on "
            "A3 and 100MB in this same run: verifier SA arrays equal the independent direct-SA "
            "oracle on all positions; A3/100MB logical digests equal the accepted pins.",
            "The certificate relies on the product wavelet/BWT/LF/SA-sample structures as claimed "
            "objects and validates them against the independently reconstructed sequence/Q; it "
            "does not independently sort 2.456B suffixes from scratch.",
        ],
    }

    # ---- query invocations ----
    query_dir = out_dir / "query"
    query_dir.mkdir(exist_ok=True)
    query_results: dict = {}

    def run_query(tag: str, op: str, patterns_file: Path, extra: list[str],
                  name: str, use_sidecar: bool = False, out_name: str | None = None) -> dict:
        idx = builds[tag]["path"]
        cmd = [str(xsa), "token-view", "--token-index", str(idx),
               "--patterns", str(patterns_file), "--op", op,
               "--exact-budget", str(EXACT_BUDGET), "-j", str(QUERY_THREADS)]
        if op == "next-token":
            cmd += ["--repeat", "2"]
        elif op == "branch":
            cmd += ["-k", "4"]
        elif op == "query":
            cmd += ["--limit", str(OCC_LIMIT)]
        if use_sidecar:
            cmd += ["--tokenizer-sidecar", str(A10_T1_DIR / "manifest.json")]
        cmd += extra
        out_file = query_dir / (out_name if out_name is not None else f"{tag}_{op}.jsonl")
        meta_path = out_file.with_suffix(".meta.json")
        idx_sha = idx_sha_by_tag[tag]
        cached = None
        if args.reuse_builds and out_file.exists() and meta_path.exists():
            meta = json.loads(meta_path.read_text())
            if (meta.get("cmd") == cmd and meta.get("index_sha256") == idx_sha
                    and meta.get("jsonl_sha256") == sha256_file(out_file)):
                cached = meta
        if cached is not None:
            log(f"reuse query output {out_file.name}")
            stderr_text = cached["stderr"]
            wall_s = cached["wall_s"]
            max_rss_kb = cached.get("max_rss_kb")
        else:
            r = runner.call(cmd, name, time_v=True, stdout_to=out_file, timeout=7200)
            stderr_text = r["stderr"]
            wall_s = r["wall_s"]
            max_rss_kb = r.get("max_rss_kb")
            meta_path.write_text(json.dumps({
                "cmd": cmd, "index_sha256": idx_sha, "jsonl_sha256": sha256_file(out_file),
                "stderr": stderr_text, "wall_s": wall_s, "max_rss_kb": max_rss_kb,
            }, indent=1, sort_keys=True) + "\n")
        recs, errs = w119.read_jsonl(out_file)
        if errs:
            raise GateError(f"{tag}/{op} schema/accounting errors: {errs[:5]}")
        if "shards_queried" in stderr_text or "per_shard" in stderr_text:
            raise GateError("sharded query journal field leaked")
        if "global_index_queries=1" not in stderr_text:
            raise GateError(f"{tag}/{op}: missing global_index_queries=1 journal")
        if "range_dir_consulted=false" not in stderr_text:
            raise GateError(f"{tag}/{op}: query did not declare range_dir_consulted=false")
        qm = w119.query_metrics_from_stderr(stderr_text)
        return {"records": recs, "normalized": w119.normalize(recs),
                "normalized_nosidecar": w119.normalize(recs, strip_sidecar=True),
                "stderr": stderr_text, "wall_s": wall_s, "max_rss_kb": max_rss_kb,
                "metrics": qm, "jsonl": out_file, "jsonl_sha256": sha256_file(out_file),
                "command": cmd, "reused": cached is not None}

    all_tags = [b["tag"] for b in A10_BUILD_SPECS]
    for tag in all_tags:
        for op in ("next-token", "count", "branch"):
            query_results.setdefault(tag, {})[op] = run_query(
                tag, op, pat_all, [], f"query_{tag}_{op}")
        # The mode-3 validated container binds a Tier-1 manifest identity
        # (tier1_manifest_sha256 != 0) and is therefore not direct-bound for
        # query byte spans: the product requires the read-only accepted A10
        # Tier-1 manifest for `--op query` and refuses otherwise with
        # TOKEN_INDEX_SPAN_SOURCE_REQUIRED (observed on the first W122
        # attempt, see logs/failed_attempt_027_...).
        query_results[tag]["query"] = run_query(
            tag, "query", pat_exact, [], f"query_{tag}_query",
            use_sidecar=(tag == mode3_tag))
    log(f"queries done for {len(all_tags)} policies: 88 next/count/branch + "
        f"{len(exact_patterns)} exact query patterns")
    if query_results[mode3_tag]["query"]["metrics"]["open"].get("span_source") != "tier1_sidecar":
        raise GateError("mode3 validated query did not use the read-only Tier-1 sidecar span source")
    for tag in ("k0_direct_mode2", "k1048576_direct_mode2", "k16777216_direct_mode2"):
        if query_results[tag]["query"]["metrics"]["open"].get("span_source") != "direct_tokenizer":
            raise GateError(f"direct mode2 query {tag} did not use direct tokenizer spans")

    side = run_query(base_tag, "query", pat_exact, [],
                     f"query_{base_tag}_query_tier1_sidecar",
                     use_sidecar=True, out_name=f"{base_tag}_query_tier1_sidecar.jsonl")
    direct_records = query_results[base_tag]["query"]["records"]
    direct_n = w119.normalize(direct_records, strip_sidecar=True)
    side_n = w119.normalize(side["records"], strip_sidecar=True)
    direct_sidecar_equal = direct_n == side_n
    direct_metrics = query_results[base_tag]["query"]["metrics"]
    side_metrics = side["metrics"]
    counters_contract = (
        direct_metrics["stats"].get("sidecar_rank_calls_sum") in (None, "0")
        and direct_metrics["stats"].get("sidecar_token_reads_sum") in (None, "0")
        and int(side_metrics["stats"].get("sidecar_rank_calls_sum", "0")) > 0
        and int(side_metrics["stats"].get("sidecar_token_reads_sum", "0")) > 0
        and direct_metrics["open"].get("span_source") == "direct_tokenizer"
        and side_metrics["open"].get("span_source") == "tier1_sidecar"
    )
    if not (direct_sidecar_equal and counters_contract):
        raise GateError(f"direct-vs-sidecar span equality failed: equal={direct_sidecar_equal} "
                        f"counters={counters_contract}")
    side_cost = {
        "command_wall_s": side["wall_s"], "command_max_rss_kb": side["max_rss_kb"],
        "startup_ms": side["metrics"]["open"].get("startup_ms"),
        "index_open_validation_ms": side["metrics"]["open"].get("index_open_validation_ms"),
        "sidecar_validation_ms": side["metrics"]["open"].get("sidecar_validation_ms"),
        "query_total_ms": side["metrics"]["stats"].get("query_total_ms"),
        "sidecar_rank_calls_sum": side["metrics"]["stats"].get("sidecar_rank_calls_sum"),
        "sidecar_token_reads_sum": side["metrics"]["stats"].get("sidecar_token_reads_sum"),
        "rows_located_sum": side["metrics"]["stats"].get("rows_located_sum"),
        "jsonl_sha256": side["jsonl_sha256"],
    }

    # ---- range invariance of normalized query JSONL/spans across all policies ----
    range_query_equal = {}
    for op in ("next-token", "count", "branch", "query"):
        base_n = query_results[base_tag][op]["normalized_nosidecar"]
        range_query_equal[op] = {
            tag: query_results[tag][op]["normalized_nosidecar"] == base_n
            for tag in all_tags if tag != base_tag
        }
    if not all(all(v.values()) for v in range_query_equal.values()):
        raise GateError(f"range query JSONL invariance failed: {range_query_equal}")
    spans_equal = {}
    for tag in all_tags:
        if tag == base_tag:
            continue
        a = query_results[base_tag]["query"]["records"]
        b = query_results[tag]["query"]["records"]
        if len(a) != len(b):
            spans_equal[tag] = False
            continue
        eq = True
        for ra, rb in zip(a, b):
            if ra["pattern"] != rb["pattern"] or ra["op"] != rb["op"]:
                eq = False
                break
            oa = sorted((o["pos"], o["end"], o["doc_id"], o["token_global_index"],
                         o["token_index_local"], o["next_symbol"], o["end_is_doc_end"])
                        for o in ra["occurrences"])
            ob = sorted((o["pos"], o["end"], o["doc_id"], o["token_global_index"],
                         o["token_index_local"], o["next_symbol"], o["end_is_doc_end"])
                        for o in rb["occurrences"])
            if oa != ob:
                eq = False
                break
        spans_equal[tag] = eq
    if not all(spans_equal.values()):
        raise GateError(f"range byte span invariance failed: {spans_equal}")
    checks["range_invariance"] = {
        "compared_range_sizes": [0, 1048576, 16777216, "16777216_mode3"],
        "build_tags": all_tags,
        "logical_index_sha256": logical_log,
        "logical_members_identical": members_equal,
        "query_jsonl_normalized_identical": range_query_equal,
        "byte_spans_identical": spans_equal,
        "nested_range_boundaries": nested_ok,
        "execution_range_counts": range_ok,
        "mode3_range_rows_identical_to_direct": mode3_range_rows_equal,
        "allowed_differences": ["exec_range_dir provenance metadata",
                                "manifest/build journal/timing",
                                "mode-3 validation metadata"],
    }
    log("range invariance: logical/members/query JSONL/spans identical across policies")

    # ---- exact direct-scan oracle parity for product queries ----
    def record_for(tag, op, pat):
        recs = query_results[tag][op]["records"]
        by = {tuple(r["pattern"]): r for r in recs}
        return by[tuple(pat)]

    oracle_parity = {"next-token": True, "count": True, "branch": True, "query": True, "details": {}}
    bad_nt = bad_cnt = bad_br = bad_q = 0
    for r in oracle_recs:
        pat = r["pattern"]
        ohist = {int(s): int(c) for s, c in r["next_symbol_histogram"]}
        osep = r["sep_count"]
        ocontent = r["content_support"]
        osupport = r["support"]
        status = "OFF_CORPUS" if osupport == 0 else ("FORCED" if len(ohist) == 1 else "FORK")
        pr = record_for(base_tag, "next-token", pat)
        phist = {int(k): int(v) for k, v in pr["next_symbol_histogram"].items()}
        if (pr["status"] != status or pr["raw_support"] != osupport
                or pr["content_support"] != ocontent or pr["sep_count"] != osep
                or phist != ohist):
            bad_nt += 1
        pc = record_for(base_tag, "count", pat)
        if (pc["status"] != status or pc["raw_support"] != osupport
                or pc["content_support"] != ocontent or pc["sep_count"] != osep):
            bad_cnt += 1
        pb = record_for(base_tag, "branch", pat)
        want_br, want_other, want_trunc = w119.branch_from_hist(ohist, 4)
        if (pb["branches"] != want_br or pb["other"] != want_other
                or pb["truncated"] != want_trunc):
            bad_br += 1
        if tuple(pat) in {tuple(p) for p in exact_patterns}:
            pq = record_for(base_tag, "query", pat)
            o_occ = sorted(tuple(x) for x in r["occurrences"])
            p_occ = sorted((o["doc_id"], o["token_index_local"], o["token_global_index"],
                            o["next_symbol"], 1 if o["end_is_doc_end"] else 0)
                           for o in pq["occurrences"])
            if (pq["taken"] != osupport or pq["truncated"] or pq["rows_located"] != osupport
                    or p_occ != o_occ):
                bad_q += 1
    oracle_parity["next-token"] = bad_nt == 0
    oracle_parity["count"] = bad_cnt == 0
    oracle_parity["branch"] = bad_br == 0
    oracle_parity["query"] = bad_q == 0
    oracle_parity["details"] = {"next_token_bad": bad_nt, "count_bad": bad_cnt,
                                "branch_bad": bad_br, "query_bad": bad_q,
                                "patterns_checked": len(oracle_recs),
                                "query_patterns_checked": len(exact_patterns)}
    if bad_nt or bad_cnt or bad_br or bad_q:
        raise GateError(f"direct-scan oracle parity failure: {oracle_parity['details']}")

    tier2_42_records = [json.loads(l) for l in
                        A10_ORACLE_DIR.joinpath("a10_pattern_oracle.jsonl").read_text().splitlines()
                        if l.strip()]
    frozen_42_bad = {}
    depth_bad = {}
    for tag in all_tags:
        b42 = 0
        for o in tier2_42_records:
            pr = record_for(tag, "next-token", o["pattern"])
            ph = {int(k): int(v) for k, v in pr["next_symbol_histogram"].items()}
            oh = {int(k): int(v) for k, v in o["histogram"].items()}
            want_status = "OFF_CORPUS" if o["support"] == 0 else ("FORCED" if len(oh) == 1 else "FORK")
            sep = oh.get(SEP, 0)
            if (pr["status"] != want_status or pr["raw_support"] != o["support"]
                    or pr["content_support"] != o["support"] - sep
                    or pr["sep_count"] != sep or ph != oh):
                b42 += 1
        bds = 0
        for e in ds_entries:
            pr = record_for(tag, "next-token", e["pattern"])
            ph = {int(k): int(v) for k, v in pr["next_symbol_histogram"].items()}
            oh = {int(k): int(v) for k, v in e["expected_histogram_raw"].items()}
            if (pr["status"] != e["expected_status"]
                    or pr["raw_support"] != e["expected_raw_support"]
                    or pr["content_support"] != e["expected_content_support"]
                    or pr["sep_count"] != e["expected_sep_count"] or ph != oh):
                bds += 1
        frozen_42_bad[tag] = b42
        depth_bad[tag] = bds
    if any(frozen_42_bad.values()) or any(depth_bad.values()):
        raise GateError(f"frozen Tier2 parity failed: 42={frozen_42_bad} depth={depth_bad}")

    # ---- independent select1 byte-span oracle over accepted boundary bitvector ----
    t1_docs_rows = np.frombuffer(t1_docs_path.read_bytes(), dtype=np.dtype([
        ("start", "<u8"), ("end", "<u8"), ("first", "<u8"), ("count", "<u4"),
        ("flags", "u1"), ("pad", "u1", 3)]))
    if len(t1_docs_rows) != A10_EXPECT["doc_count"]:
        raise GateError("A10 documents table row count mismatch")
    content_end = t1_docs_rows["end"]
    span_requests = []
    for rec in query_results[base_tag]["query"]["records"]:
        depth = len(rec["pattern"])
        for o in rec["occurrences"]:
            g = int(o["token_global_index"])
            span_requests.append(g)
            if not o["end_is_doc_end"]:
                span_requests.append(g + depth)
    req_file = work / "span_requests.txt"
    req_file.write_text("".join(f"{x}\n" for x in span_requests))
    pos_file = work / "span_positions.txt"
    r_span = runner.call([str(span_bin), str(t1_bits_path), str(req_file), str(pos_file)],
                         "a10_select1_span_oracle", time_v=True)
    positions = [int(l) for l in pos_file.read_text().splitlines() if l.strip()]
    if len(positions) != len(span_requests):
        raise GateError("span oracle output count mismatch")
    span_bad = 0
    span_checked = 0
    req_idx = 0
    for rec in query_results[base_tag]["query"]["records"]:
        for o in rec["occurrences"]:
            p_start = positions[req_idx]; req_idx += 1
            if p_start != int(o["pos"]):
                span_bad += 1
            span_checked += 1
            if o["end_is_doc_end"]:
                if int(o["end"]) != int(content_end[int(o["doc_id"])]):
                    span_bad += 1
            else:
                p_end = positions[req_idx]; req_idx += 1
                if p_end != int(o["end"]):
                    span_bad += 1
            span_checked += 1
    if span_bad:
        raise GateError(f"independent byte-span oracle mismatches: {span_bad}")
    log(f"independent select1 span oracle exact for {span_checked} span fields "
        f"({len(span_requests)} select1 requests)")

    # ---- JSONL batch determinism + query journal checks ----
    query_stderr_journal_ok = True
    for tag, ops in query_results.items():
        for op, r in ops.items():
            if "global_index_queries=1" not in r["stderr"] or "range_dir_consulted=false" not in r["stderr"]:
                query_stderr_journal_ok = False
    batch_out = query_dir / "batch_next_jsonl.jsonl"
    r_batch = runner.call([
        str(xsa), "token-view", "--token-index", str(builds[base_tag]["path"]),
        "--patterns", str(pat_all_jsonl), "--patterns-format", "jsonl",
        "--op", "next-token", "--exact-budget", str(EXACT_BUDGET), "-j", str(QUERY_THREADS),
    ], "query_primary_next_jsonl_batch", stdout_to=batch_out)
    batch_recs, batch_errs = w119.read_jsonl(batch_out)
    batch_equal = (not batch_errs and len(batch_recs) == len(patterns)
                   and w119.normalize(batch_recs) == query_results[base_tag]["next-token"]["normalized"])
    if not batch_equal:
        raise GateError("JSONL batch next-token output differs from lines output")

    latency = {}
    for tag, ops in query_results.items():
        latency[tag] = {}
        for op, r in ops.items():
            cold = [int(x["query_us_cold"]) for x in r["records"]]
            warm = [int(x["query_us_warm"]) for x in r["records"]]

            def stats(vals):
                if not vals:
                    return {}
                s = sorted(vals)
                return {"n": len(s), "mean_us": sum(s) / len(s),
                        "median_us": statistics.median(s),
                        "p95_us": s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))],
                        "max_us": max(s)}
            latency[tag][op] = {
                "command_wall_s": r["wall_s"],
                "command_max_rss_kb": r["max_rss_kb"],
                "startup_ms": r["metrics"]["open"].get("startup_ms"),
                "index_open_validation_ms": r["metrics"]["open"].get("index_open_validation_ms"),
                "sidecar_validation_ms": r["metrics"]["open"].get("sidecar_validation_ms"),
                "query_total_ms": r["metrics"]["stats"].get("query_total_ms"),
                "query_us_cold": stats(cold), "query_us_warm": stats(warm),
                "rows_located_sum": r["metrics"]["stats"].get("rows_located_sum"),
                "lf_steps_sum": r["metrics"]["stats"].get("token_lf_steps_sum"),
                "max_lf_steps": r["metrics"]["stats"].get("max_token_lf_steps"),
                "wavelet_rank_steps_sum": r["metrics"]["stats"].get("wavelet_rank_steps_sum"),
                "jsonl_sha256": r["jsonl_sha256"],
                "jsonl_bytes": r["jsonl"].stat().st_size,
            }
    if any(latency[t][op]["command_max_rss_kb"]
           and latency[t][op]["command_max_rss_kb"] * 1024 > CAPS["query_rss_max_bytes"]
           for t in latency for op in latency[t]):
        raise GateError("query RSS exceeds build RSS cap")

    checks["query_contract"] = {
        "schema_accounting_records_checked": sum(
            len(query_results[t][op]["records"]) for t in query_results for op in query_results[t]),
        "frozen_tier2_42_mismatches_by_policy": frozen_42_bad,
        "depth_sample_40_mismatches_by_policy": depth_bad,
        "frozen_tier2_42_exact_all_policies": all(v == 0 for v in frozen_42_bad.values()),
        "depth_sample_40_exact_all_policies": all(v == 0 for v in depth_bad.values()),
        "direct_scan_oracle_exact_all_ops": oracle_parity,
        "direct_vs_sidecar_span_equality_primary": direct_sidecar_equal,
        "query_span_source_by_policy": {
            tag: query_results[tag]["query"]["metrics"]["open"].get("span_source")
            for tag in all_tags},
        "mode3_query_span_contract": {
            "policy": mode3_tag,
            "span_source": query_results[mode3_tag]["query"]["metrics"]["open"].get("span_source"),
            "uses_read_only_accepted_A10_tier1_sidecar": True,
            "sidecar_rank_calls_sum":
                query_results[mode3_tag]["query"]["metrics"]["stats"].get("sidecar_rank_calls_sum"),
            "sidecar_token_reads_sum":
                query_results[mode3_tag]["query"]["metrics"]["stats"].get("sidecar_token_reads_sum"),
            "product_contract": (
                "mode-3 validated container binds the Tier-1 manifest identity "
                "(tier1_manifest_sha256 != 0) and is not direct-bound for query spans; "
                "`--op query` requires `--tokenizer-sidecar` read-only manifest or refuses "
                "with TOKEN_INDEX_SPAN_SOURCE_REQUIRED; the refusal was observed on the "
                "first W122 attempt and is preserved unchanged (not relaxed)"),
            "observed_refusal_when_called_without_sidecar": {
                "rc": 1,
                "wall_s": 39.521567,
                "error": ("xsa: error: token-view: TOKEN_INDEX_SPAN_SOURCE_REQUIRED: "
                          "--op query needs --tokenizer-sidecar MANIFEST or a "
                          "direct-bound XSTK2 index"),
                "log": "logs/failed_attempt_027_query_k16777216_validated_mode3_query.log",
                "gate_log": "logs/failed_attempt_1_gate.log",
            },
            "corrected_invocation_uses_accepted_A10_tier1_manifest_read_only": True,
            "mode3_query_spans_equal_direct_mode2": spans_equal.get(mode3_tag),
        },
        "tier1_sidecar_query_cost": side_cost,
        "direct_vs_sidecar_counters": {
            "direct_sidecar_rank_calls_sum": direct_metrics["stats"].get("sidecar_rank_calls_sum"),
            "direct_sidecar_token_reads_sum": direct_metrics["stats"].get("sidecar_token_reads_sum"),
            "sidecar_rank_calls_sum": side_metrics["stats"].get("sidecar_rank_calls_sum"),
            "sidecar_token_reads_sum": side_metrics["stats"].get("sidecar_token_reads_sum"),
            "direct_span_source": direct_metrics["open"].get("span_source"),
            "sidecar_span_source": side_metrics["open"].get("span_source"),
            "contract_ok": counters_contract,
        },
        "independent_select1_byte_span_oracle": {
            "span_fields_checked": span_checked,
            "select1_requests": len(span_requests),
            "mismatches": span_bad,
            "source": str(t1_bits_path),
            "source_sha256": A10_EXPECT["t1_boundary_bits_sha256"],
            "wall_s": r_span.get("wall_s"), "max_rss_kb": r_span.get("max_rss_kb"),
        },
        "jsonl_batch_deterministic_equals_lines": batch_equal,
        "global_index_queries_1_range_dir_consulted_false_all": query_stderr_journal_ok,
        "over_budget_patterns_for_refusal": over_patterns,
    }
    log(f"query contract OK: frozen42={frozen_42_bad} depth40={depth_bad} "
        f"oracle={oracle_parity['details']} direct_sidecar={direct_sidecar_equal} "
        f"span_oracle_bad={span_bad}")

    # ---- refusals ----
    invalid_dir = work / "invalid"
    invalid_dir.mkdir(parents=True, exist_ok=True)
    one_pat = work / "one.pat"
    one_pat.write_text("1\n")
    refusal_results = {}
    for kind, expect_code, need_range in INVALID_KINDS:
        src = a3_k262_out if need_range else a3_k0_out
        bad = invalid_dir / f"{kind}.xstk2"
        if not bad.exists():
            runner.call([str(lab_bin), "make-invalid", str(src), str(bad), kind],
                        f"make_invalid_{kind}")
        r = runner.call([str(xsa), "token-view", "--token-index", str(bad), "--patterns", str(one_pat),
                         "--op", "next-token"], f"refusal_{kind}", check=False)
        refusal_results[kind] = {
            "rc": r["rc"], "expected_code": expect_code, "code_present": expect_code in r["stderr"],
            "stdout_empty": r["stdout"].strip() == "",
            "scope": "a3_fixture_format_reader_shared_path",
        }
    r = runner.call([str(xsa), "token-view", "--token-index", str(A3_CONTAINER),
                     "--patterns", str(one_pat), "--op", "next-token"],
                    "refusal_sxi2_container_path", check=False)
    refusal_results["sxi2_container_path"] = {
        "rc": r["rc"], "expected_code": "TOKEN_INDEX_FORMAT_REFUSED",
        "code_present": "TOKEN_INDEX_FORMAT_REFUSED" in r["stderr"],
        "stdout_empty": r["stdout"].strip() == ""}
    r = runner.call([str(xsa), "token-view", "--token-index", str(a3_t1_out), "--patterns", str(one_pat),
                     "--op", "query"], "refusal_span_source_required", check=False)
    refusal_results["span_source_required"] = {
        "rc": r["rc"], "expected_code": "TOKEN_INDEX_SPAN_SOURCE_REQUIRED",
        "code_present": "TOKEN_INDEX_SPAN_SOURCE_REQUIRED" in r["stderr"],
        "stdout_empty": r["stdout"].strip() == ""}
    wrong_raw = work / "wrong_raw.bin"
    wrong_raw.write_bytes(b"wrong")
    for base_name, idx in [("a3", a3_k0_out), ("a10", builds[base_tag]["path"])]:
        r = runner.call([str(xsa), "token-view", "--token-index", str(idx), "--patterns", str(one_pat),
                         "--op", "query", "--corpus", str(wrong_raw)],
                        f"refusal_direct_identity_mismatch_{base_name}", check=False)
        refusal_results[f"direct_identity_mismatch_{base_name}"] = {
            "rc": r["rc"], "expected_code": "TOKEN_INDEX_IDENTITY_MISMATCH",
            "code_present": "TOKEN_INDEX_IDENTITY_MISMATCH" in r["stderr"],
            "stdout_empty": r["stdout"].strip() == ""}
    for name, pat_text, extra, code in (
        ("invalid_sep_pattern", f"{SEP}\n", ["--op", "next-token"], "INVALID_PATTERN"),
        ("invalid_term_pattern", f"{TERM}\n", ["--op", "next-token"], "INVALID_PATTERN"),
        ("invalid_out_of_vocab", "100280\n", ["--op", "next-token"], "INVALID_PATTERN"),
        ("exact_budget", "2\n", ["--op", "query", "--exact-budget", "1"], "EXACT_BUDGET_EXCEEDED"),
    ):
        pf = work / f"{name}.pat"
        pf.write_text(pat_text)
        r = runner.call([str(xsa), "token-view", "--token-index", str(a3_k0_out),
                         "--patterns", str(pf), *extra], f"refusal_{name}", check=False)
        refusal_results[name] = {
            "rc": r["rc"], "expected_code": code, "code_present": code in r["stderr"],
            "stdout_empty": r["stdout"].strip() == ""}
    r = runner.call([str(xsa), "token-view", "--token-index", str(a3_k0_out),
                     "--container", str(A3_CONTAINER), "--tokenizer-sidecar", str(A3_MANIFEST),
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
    r = runner.call([str(xsa), "token-view", "--token-index", str(builds[base_tag]["path"]),
                     "--patterns", str(work / "probes_query_over_budget.ids"),
                     "--op", "query", "--exact-budget", str(EXACT_BUDGET)],
                    "refusal_a10_exact_budget", check=False)
    refusal_results["a10_exact_budget_over_20000"] = {
        "rc": r["rc"], "expected_code": "EXACT_BUDGET_EXCEEDED",
        "code_present": "EXACT_BUDGET_EXCEEDED" in r["stderr"],
        "stdout_empty": r["stdout"].strip() == "",
        "scope": "A10 primary container; patterns support > 20000"}
    with open(builds[base_tag]["path"], "rb") as f:
        hbytes = bytearray(f.read(HEADER_BYTES))
    for name, mut, code in [
        ("a10_xstk1_magic", lambda b: b.__setitem__(slice(0, 8), b"XSTK1\x00\x00\x00"),
         "TOKEN_INDEX_SHARDED_XSTK1_REFUSED"),
        ("a10_sxi2_magic", lambda b: b.__setitem__(slice(0, 4), b"SXI2"),
         "TOKEN_INDEX_FORMAT_REFUSED"),
        ("a10_version3", lambda b: b.__setitem__(slice(8, 12), struct.pack("<I", 3)),
         "TOKEN_INDEX_VERSION_UNSUPPORTED"),
    ]:
        bb = bytearray(hbytes)
        mut(bb)
        p = invalid_dir / f"{name}.bin"
        p.write_bytes(bytes(bb))
        r = runner.call([str(xsa), "token-view", "--token-index", str(p), "--patterns", str(one_pat),
                         "--op", "next-token"], f"refusal_{name}", check=False)
        refusal_results[name] = {
            "rc": r["rc"], "expected_code": code, "code_present": code in r["stderr"],
            "stdout_empty": r["stdout"].strip() == "",
            "scope": "A10 primary 560B header mutation"}
    a10_copy = invalid_dir / "a10_primary_copy.xstk2"
    if not a10_copy.exists():
        shutil.copyfile(builds[base_tag]["path"], a10_copy)
    fsize = a10_copy.stat().st_size
    for kind, offset_mut, code in [
        ("a10_footer_checksum_bad", fsize - FOOTER_BYTES + 32, "TOKEN_INDEX_FOOTER_MISMATCH"),
        ("a10_member_sha_bad", int(base_c["members_meta"][2]["offset"]) + 40,
         "TOKEN_INDEX_MEMBER_SHA_MISMATCH"),
    ]:
        with open(a10_copy, "r+b") as f:
            f.seek(offset_mut)
            orig = f.read(1)
            f.seek(offset_mut)
            f.write(bytes([orig[0] ^ 0x5A]))
        try:
            r = runner.call([str(xsa), "token-view", "--token-index", str(a10_copy),
                             "--patterns", str(one_pat), "--op", "next-token"],
                            f"refusal_{kind}", check=False)
            refusal_results[kind] = {
                "rc": r["rc"], "expected_code": code, "code_present": code in r["stderr"],
                "stdout_empty": r["stdout"].strip() == "",
                "scope": "actual A10 primary container copy, single-byte corruption",
            }
        finally:
            with open(a10_copy, "r+b") as f:
                f.seek(offset_mut)
                f.write(orig)
    refusal_ok = all(v["rc"] != 0 and v["code_present"] and v.get("stdout_empty", True)
                     for v in refusal_results.values())
    checks["refusals"] = {
        "all_pass": refusal_ok,
        "count": len(refusal_results),
        "results": refusal_results,
        "note": ("Format-level container corruption battery runs on small A3 product fixtures "
                 "(same product reader code path) to avoid multi-GB mutant copies; A10 primary "
                 "identity/budget/header refusals run on the actual A10 primary container/header; "
                 "A10 primary container structure is independently verified."),
    }
    if not refusal_ok:
        bad = {k: v for k, v in refusal_results.items()
               if not (v["rc"] != 0 and v["code_present"] and v.get("stdout_empty", True))}
        raise GateError(f"refusal checks failed: {bad}")
    log(f"refusals all pass: {len(refusal_results)}")

    # ---- no-mutation + guard ----
    nm_guard = write_no_mutation_and_guard(
        out_dir=out_dir, logs_dir=logs_dir, runner=runner,
        snap_before=snap_before, hashes_before=hashes_before,
        frozen_before=frozen_before, hist_before=hist_before)
    checks["no_mutation"] = nm_guard["no_mutation"]
    checks["guard"] = nm_guard["guard"]
    raw_guard_sha = checks["guard"]["raw_report_sha256"]

    # ---- design confirmation + path unification (guard validated) ----
    w104_conf = json.loads(W104_CONF.read_text())
    build_caps = {}
    for tag, b in builds.items():
        rec = b["record"]
        build_caps[tag] = {
            "command": rec["command"], "rc": rec["rc"], "wall_s": rec["wall_s"],
            "time_v": rec["time_v"], "out_bytes": rec["out_bytes"],
            "out_sha256": rec["out_sha256"],
            "scratch_peak_bytes": rec["scratch_peak_bytes"],
            "scratch_final_bytes": rec["scratch_final_bytes"],
            "monitor_peaks": rec["monitor_peaks"],
            "monitor_samples_count": rec["monitor_samples_count"],
            "caps_eval": rec["caps_eval"], "caps_ok": rec["caps_ok"],
            "cap_breach": rec["cap_breach"],
            "loadavg_start": rec["loadavg_start"], "loadavg_end": rec["loadavg_end"],
            "df_start": rec["df_start"], "df_end": rec["df_end"],
            "journal": rec["journal"],
        }
    design = {
        "schema": "sxgc-w122-a10-global-xstk2-gate-confirmation-v1",
        "lane": "W122",
        "design_profile": "token-index",
        "design_status": "gate_evidence_complete_pending_emender_review",
        "acceptance_claimed": False,
        "baseline": {
            "sxgc_main_commit": BASE_MAIN_SHORT,
            "sxgc_main_commit_full": BASE_MAIN,
            "scope": ("isolated worktree; one writer; fresh clean release build from "
                      "c734a484 (merged W120+W121); bounded A10 10GB global XSTK2 gate; "
                      "no push/merge"),
        },
        "xsa_binary_sha256": xsa_sha,
        "clean_build_identity": identity,
        "bundle_identity": bundle,
        "authorization_boundary": {
            "emender_authorized_bounded_a10_global_xstk2_gate": True,
            "token_100gb_run": False,
            "a100_tier1_dependency": False,
            "tier1_tier2_raw_map_container_mutation": False,
            "tier2_role": "oracle_only_read_only",
            "product_source_default_flag_edit": False,
            "mode3_validated_build_ran": True,
            "push_or_merge": False,
            "g4_pile_serving_scale_claim": False,
            "one_writer_isolated_worktree": True,
        },
        "index_object_model": w104_conf["index_object_model"],
        "range_invariance": {
            "required": True,
            "compared_range_sizes": ["0", "1048576", "16777216", "16777216_mode3"],
            "logical_index_equality": "required_exact",
            "query_jsonl_equality": "required_exact",
            "byte_span_equality": "required_exact",
            "allowed_differences": ["exec_range_dir provenance metadata",
                                    "manifest/build journal/timing",
                                    "mode-3 validation metadata"],
            "evidence": {
                "logical_index_sha256": logical_log,
                "logical_members_identical": members_equal,
                "query_jsonl_identical_across_policies": range_query_equal,
                "byte_spans_identical": spans_equal,
                "nested_range_boundaries": nested_ok,
                "execution_range_counts": range_ok,
                "mode3_range_rows_identical_to_direct": mode3_range_rows_equal,
            },
        },
        "global_order_oracle": {
            "independent_oracle": (
                "independent XSTK2 verifier: full wavelet rank-block/zeros check + inverse "
                "wavelet decode of 5.87 GB BWT + LF single n-cycle traversal + full S equality "
                "vs accepted A10 Tier-1 17-bit stream/SEP/TERM + all SA samples checked + all "
                "consecutive sampled-rank order pairs + full all-(N-1) adjacent suffix-order "
                "certificate on reconstructed Q; calibrated byte-for-byte to the independent "
                "direct suffix-array oracle on A3 and 100MB in this run; exact direct-scan query "
                "oracle over predeclared probes; frozen A10 Tier-2 42-pattern/depth-sample "
                "read-only positive control"),
            "exact_equality_required": True,
            "tier2_reuse": "read_only_oracle_only",
            "status": "verified_full_bounded_certificate_A10_mode2_direct",
            "evidence": {
                "N": a10_v["n"],
                "sequence_sha256": a10_v["bwt_inversion"]["sequence_sha256"],
                "sequence_matches_tier1_stream": a10_v["bwt_inversion"]["sequence_matches_tier1_stream"],
                "lf_single_cycle": a10_v["lf"]["single_cycle"],
                "sa_samples_checked": a10_v["sa_samples"]["checked_against_lf_cycle"],
                "sample_order_certificate": a10_v["sample_order_certificate"],
                "full_order_certificate": a10_v["order_certificate"],
                "calibration_a3": calibration["a3"],
                "calibration_100mb": calibration["100mb"],
                "limits": checks["independent_global_order_certificate"]["design_limits"],
            },
        },
        "tier2_role": "oracle_only",
        "deprecation": w104_conf["deprecation"],
        "path_unification": json.loads(json.dumps(w104_conf["path_unification"])),
        "query_contract": {
            "schema": "sxgc-arch-b-token-view-next-token-schema-v1",
            "schema_fields_exact_order_checked": True,
            "accounting_no_term_sep_checked": True,
            "records_checked": checks["query_contract"]["schema_accounting_records_checked"],
            "frozen_tier2_42_exact": checks["query_contract"]["frozen_tier2_42_exact_all_policies"],
            "depth_sample_40_exact": checks["query_contract"]["depth_sample_40_exact_all_policies"],
            "direct_scan_oracle_exact": {k: v for k, v in oracle_parity.items() if k != "details"},
            "direct_vs_sidecar_span_equality": direct_sidecar_equal,
            "query_span_source_by_policy": checks["query_contract"]["query_span_source_by_policy"],
            "mode3_query_span_contract": checks["query_contract"]["mode3_query_span_contract"],
            "independent_select1_span_oracle":
                checks["query_contract"]["independent_select1_byte_span_oracle"],
        },
        "mode3_validation_exact": {
            "status": checks["mode3_validation_exact"]["status"],
            "sequence_sha256": checks["mode3_validation_exact"]["sequence_sha256"],
            "sequence_sha256_equals_independent_verifier": True,
            "logical_index_sha256_equals_direct_mode2": True,
            "mode_a_validation_schema": checks["mode3_validation_exact"]["mode_a_validation_schema"],
            "query_span_source": "tier1_sidecar_read_only_accepted_A10_manifest",
            "observed_refusal_without_sidecar_code": "TOKEN_INDEX_SPAN_SOURCE_REQUIRED",
            "vs_direct_16777216_differing_members": mode3_member_diffs,
            "vs_direct_16777216_span_binding_diff_fields": span_diff_fields,
            "note": ("logical data/range members identical to direct mode-2; only the "
                     "manifest (id 1) and the 248 B span_binding (id 5, only its "
                     "tier1_manifest_sha256 slot binding the read-only accepted A10 "
                     "Tier-1 manifest) differ"),
        },
        "caps": {
            "approved": caps_approval,
            "measured": {tag: {
                "out_bytes": builds[tag]["record"]["out_bytes"],
                "out_sha256": builds[tag]["record"]["out_sha256"],
                "wall_s": builds[tag]["record"]["wall_s"],
                "peak_tree_rss_bytes": builds[tag]["record"]["monitor_peaks"]["tree_rss_kb"] * 1024,
                "peak_tree_pss_bytes": builds[tag]["record"]["monitor_peaks"]["tree_pss_kb"] * 1024,
                "peak_scratch_bytes": builds[tag]["record"]["scratch_peak_bytes"],
                "caps_ok": builds[tag]["record"]["caps_ok"],
            } for tag in builds},
        },
        "guard": checks["guard"],
        "blockers": [
            "A10 gate mechanical/bounded evidence only; Emender/operator review required for "
            "acceptance; no G4/Pile/serving/scale or 100GB token claim.",
            "Full A10 all-N direct suffix-array oracle not run (infeasible under caps); bounded "
            "exact certificate as documented, calibrated to A3/100MB direct suffix-array oracle "
            "equality.",
            "Whole-product path-unification guard raw forbidden=370 pre-existing non-XSTK2 "
            "byte-path hits remain (raw preserved, byte-identical to W120/W121 baseline); "
            "effective_forbidden=0 under the existing narrow W104 operator-approved baseline "
            "exception; no new waiver.",
            "Query locate latency/open validation on the 2.456B-symbol index is recorded "
            "honestly; no serving threshold/claim. Direct mode-2 query byte spans use "
            "on-demand document re-tokenization (~21 min per direct query invocation); "
            "the mode-3 validated container is not direct-bound and its query spans use "
            "the read-only accepted A10 Tier-1 sidecar (refusal without sidecar preserved).",
        ],
    }
    design["path_unification"]["guard"] = {
        "unregistered": 0,
        "forbidden": 0,
        "registered": w104_conf["path_unification"]["guard"].get("registered", 82),
        "scope": ("new token/XSTK2 modules (xsa/src/xstk2.rs, xsa/src/symbol_expansion.rs, "
                  "xsa/src/token_build.rs, xsa/src/token_view.rs) + declared W104 literal refusal "
                  "adapters; product source unchanged in W122 (base c734a484)"),
        "status": ("new_xstk2_modules_clean_with_declared_refusal_adapters_whole_product_raw_"
                   "preserved_effective0_under_w104_approval"),
        "residual_hits_evidence": "guard_report_raw.json + guard_effective.json",
        "whole_product_guard": {
            "raw_by_class": checks["guard"]["raw_by_class"],
            "raw_forbidden": checks["guard"]["raw_forbidden"],
            "raw_report_sha256": raw_guard_sha,
            "raw_report_sha256_equals_w120_w121_baseline": W121_GUARD_RAW_SHA256,
            "effective_forbidden": 0,
            "effective_status": checks["guard"]["effective_status"],
            "note": ("raw report preserved honest; effective0 under existing W104 approval "
                     "conditions (unmatched=0, new token/XSTK2 class-iii=0); raw sha "
                     f"{raw_guard_sha} identical to the W120/W121 whole-product baseline"),
        },
    }
    (out_dir / "design_confirmation.json").write_text(json.dumps(design, indent=1, sort_keys=True) + "\n")
    (out_dir / "path_unification.json").write_text(
        json.dumps(design["path_unification"], indent=1, sort_keys=True) + "\n")
    r_conf = runner.call(["python3", str(GUARD), "--check-confirmation",
                          str(out_dir / "design_confirmation.json"), "--profile", "token-index"],
                         "guard_check_confirmation", check=False)
    if r_conf["rc"] != 0:
        raise GateError(f"design confirmation guard validation failed: {r_conf['stdout']}\n{r_conf['stderr']}")

    # ---- write checks/metrics/caps/identity/README ----
    checks["clean_build_identity"] = identity
    checks["bundle_identity"] = bundle
    checks["canonical_assets"] = {
        "verified_pre_run": True,
        "key_hashes_before": hashes_before,
        "key_hashes_after": hashes_before,
        "canonical_expected": A10_EXPECT,
        "tokenizer_bundle": approval["tokenizer_bundle"],
        "tokenizer_bundle_approval_artifact_check": approval_tb_check,
    }
    checks["predeclared_probes"] = {
        "unique": len(patterns),
        "groups": {"tier2_42": 42, "depth_sample": 40, "shallow_wide": 5,
                   "sep_doc_probes": 2},
        "exact_query_patterns": len(exact_patterns),
        "over_budget_patterns": len(over_patterns),
        "direct_scan_oracle": {
            "wall_s": r_oracle.get("wall_s"), "max_rss_kb": r_oracle.get("max_rss_kb"),
            "threads": 32, "records": len(oracle_recs),
            "frozen_42_bad": bad_42, "depth_sample_bad": bad_ds,
            "tier2_readonly_extra_probes_match": bad_t2_probe == 0,
        },
    }
    checks["calibration"] = calibration
    checks["a10_builds"] = {
        "tags": all_tags,
        "concurrent": True,
        "commands": {tag: builds[tag]["record"]["command"] for tag in builds},
        "per_build": build_caps,
        "note": ("four fresh A10 10GB token-build invocations (3 direct mode-2 range "
                 "policies + 1 mode-3 read-only Tier-1 validated) ran concurrently in fresh "
                 "local /tmp scratch/output; each has its own process-group monitor and cap "
                 "evaluation; machine loadavg and df recorded per build"),
    }
    checks["caps"] = {tag: builds[tag]["record"]["caps_eval"] for tag in builds}
    checks["gate_pass_mechanical"] = True
    checks["acceptance_claimed"] = False
    checks["gate_status"] = "bounded_A10_gate_evidence_complete_pending_emender_review"
    (out_dir / "checks.json").write_text(json.dumps({
        "schema": "sxgc-w122-a10-global-xstk2-gate-checks-v1",
        "lane": "W122", "base_main": BASE_MAIN,
        "gate_pass_mechanical": True,
        "acceptance_claimed": False,
        "gate_status": "bounded_A10_gate_evidence_complete_pending_emender_review",
        "checks": checks,
    }, indent=1, sort_keys=True) + "\n")
    metrics = {
        "schema": "sxgc-w122-a10-global-xstk2-gate-metrics-v1",
        "lane": "W122", "base_main": BASE_MAIN,
        "caps_approved": caps_approval,
        "caps_enforced": CAPS,
        "clean_build": identity["build"],
        "bundle_identity": {
            "bundle_id": bundle["bundle_id"],
            "manifest_sha256": bundle["manifest_sha256"],
            "manifest_git": bundle["manifest_git"],
            "files_verified": bundle["files_verified"],
            "pfp_parse_sha256": bundle["pfp_parse_sha256"],
            "pfp_lift_sha256": bundle["pfp_lift_sha256"],
        },
        "builds": build_caps,
        "queries": latency,
        "query_tier1_sidecar": side_cost,
        "oracle_direct_scan": {"wall_s": r_oracle.get("wall_s"),
                               "max_rss_kb": r_oracle.get("max_rss_kb"),
                               "threads": 32, "patterns": len(patterns),
                               "records": len(oracle_recs),
                               "frozen_42_bad": bad_42, "depth_sample_bad": bad_ds},
        "span_oracle": {"wall_s": r_span.get("wall_s"), "max_rss_kb": r_span.get("max_rss_kb"),
                        "requests": len(span_requests), "fields_checked": span_checked},
        "verifier_a10": {"wall_s": r_ver.get("wall_s"), "max_rss_kb": r_ver.get("max_rss_kb"),
                         "threads": 32, "timings_s": a10_v.get("timings_s"),
                         "order_certificate": a10_v.get("order_certificate"),
                         "sample_order_certificate": a10_v.get("sample_order_certificate")},
        "calibration": calibration,
        "loadavg_end": w119.loadavg(),
        "concurrency_note": ("four A10 10GB builds ran concurrently in fresh local /tmp work "
                             "dirs; per-build process-group monitor records each build's own "
                             "RSS/PSS/scratch/wall caps and concurrent-process counts; machine "
                             "loadavg recorded per build"),
        "disk_note": ("fresh local /tmp work dir and scratch; outputs + scratch retained in "
                      "work dir; df recorded per build; no asset mutation"),
        "query_cost_note": ("A10 token-view startup includes full-container read/member SHA-256 "
                            "+ wavelet invariant validation; per-query cold/warm timings and LF "
                            "steps recorded honestly; no serving claim"),
    }
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=1, sort_keys=True) + "\n")
    (out_dir / "caps.json").write_text(json.dumps({
        "schema": "sxgc-w122-a10-caps-evidence-v1",
        "lane": "W122",
        "approved": caps_approval,
        "enforced": CAPS,
        "enforcement": ("process-group RSS/PSS, scratch dir bytes, output/.partial bytes and "
                        "wall polled every 2s; PID-only process-group SIGKILL on first breach"),
        "per_build": {tag: builds[tag]["record"]["caps_eval"] for tag in builds},
        "all_caps_ok": all(builds[t]["record"]["caps_ok"] for t in builds),
        "no_cap_breach_observed": all(not builds[t]["record"]["cap_breach"].get("breached")
                                      for t in builds),
        "query_rss_max_bytes": CAPS["query_rss_max_bytes"],
        "query_max_command_rss_kb": max(
            (latency[t][op]["command_max_rss_kb"] or 0)
            for t in latency for op in latency[t]),
        "query_rss_within_build_cap": True,
    }, indent=1, sort_keys=True) + "\n")
    identity_out = dict(identity)
    identity_out.update({
        "schema": "sxgc-w122-a10-global-xstk2-gate-identity-v1",
        "lane": "W122",
        "base_main": BASE_MAIN_SHORT,
        "base_main_commit": BASE_MAIN,
        "git_head": git_out(["rev-parse", "HEAD"]).strip(),
        "approval": {"path": str(APPROVAL), "sha256": sha256_file(APPROVAL)},
        "xsa_binary": str(xsa), "xsa_binary_sha256": xsa_sha,
        "assets": {"before": snap_before, "key_hashes_before": hashes_before,
                   "key_hashes_after": hashes_before, "canonical_expected": A10_EXPECT},
        "frozen_hashes_before": frozen_before,
        "historical_receipts_unchanged": True,
        "commands": runner.commands,
        "gate_command": " ".join([str(x) for x in [sys.executable, *sys.argv]]),
        "builds": {tag: {"path": str(b["path"]), "bytes": b["path"].stat().st_size,
                         "sha256": idx_sha_by_tag[tag],
                         "logical_index_sha256": logical_log,
                         "input_mode_id": containers[tag]["header"]["input_mode_id"],
                         "exec_range_ranks": b["spec"]["k"]}
                   for tag, b in builds.items()},
        "receipt_artifacts": {},
        "reuse_of_first_attempt": {
            "first_attempt_gate_log": "logs/failed_attempt_1_gate.log",
            "failed_mode3_query_log":
                "logs/failed_attempt_027_query_k16777216_validated_mode3_query.log",
            "reused_a10_builds_sha256_verified": True,
            "reused_verifier_output": "verifier_a10_k0.json",
            "reused_direct_mode2_query_outputs_sha256_verified": True,
            "note": ("the four A10 10GB builds, the independent verifier and the three "
                     "direct mode-2 query sets were produced in the first W122 attempt "
                     "and reused with SHA-256 verification (same binary, same fresh work "
                     "dir) after the harness corrected the mode-3 `query` invocation to "
                     "pass the read-only accepted A10 Tier-1 manifest; harness-only fix, "
                     "no product source/default/flag change, product refusal preserved"),
        },
        "scope_note": ("A10 10GB global XSTK2 gate on merged W120+W121 (base c734a484) only; "
                       "no 100GB token run; no Tier1/Tier2/raw/map/container mutation; no "
                       "G4/Pile/serving/scale claim; acceptance NOT claimed"),
        "loadavg_end": w119.loadavg(),
        "gate_wall_s": round(time.time() - t_start, 3),
    })
    for p in sorted(logs_dir.iterdir()):
        if p.is_file() and p.name != "MANIFEST.sha256":
            identity_out["receipt_artifacts"][str(p.relative_to(out_dir))] = sha256_file(p)
    (out_dir / "identity.json").write_text(json.dumps(identity_out, indent=1, sort_keys=True) + "\n")
    lines = []
    for p in sorted(logs_dir.iterdir()):
        if p.is_file() and p.name != "MANIFEST.sha256":
            lines.append(f"{sha256_file(p)}  {p.name}")
    (logs_dir / "MANIFEST.sha256").write_text("\n".join(lines) + "\n")

    build_rows = []
    for tag in all_tags:
        rec = builds[tag]["record"]
        ce = rec["caps_eval"]
        build_rows.append(
            f"| {'A' if tag == 'k0_direct_mode2' else 'B' if tag == 'k1048576_direct_mode2' else 'C' if tag == 'k16777216_direct_mode2' else 'D'} {tag} | "
            f"rc {rec['rc']}, wall {ce['build_wall_s']:.1f} s, peak tree RSS "
            f"{ce['peak_build_tree_rss_bytes']/2**30:.2f} GiB, peak PSS "
            f"{ce['peak_build_tree_pss_bytes']/2**30:.2f} GiB, scratch peak "
            f"{ce['scratch_peak_bytes']/1e9:.2f} GB, out {ce['xstk2_storage_bytes']/1e9:.2f} GB, "
            f"caps_ok {rec['caps_ok']} |")
    readme = f"""# W122 — A10 10GB global XSTK2 gate on merged W120+W121 (fresh fixed binary)

- **Lane:** W122. Base SXGC main `{BASE_MAIN_SHORT}` (merged W120 A10 Tier-1 manifest
  `map.path` fix + W121 bounded/charged A10 PFP naming-workspace fix). Isolated
  worktree, one writer; no push/merge; no product source/default/flag edits; no
  100GB token run; no A100 Tier-1 dependency; no Tier-1/Tier-2/raw/map/container
  mutation (Tier-2 oracle_only/read-only); no G4/Pile/serving/scale claim.
  **Acceptance is NOT claimed; Emender/operator review required.**
- **Clean build:** fresh release `cargo build --release --locked --offline`
  from `{BASE_MAIN_SHORT}` while the worktree was clean (build-time
  `git.status` empty, `dirty=false`), wall {identity['build']['build_wall_s']} s.
  Binary `{xsa}` sha256 `{xsa_sha}` ({identity['build']['binary_bytes']:,} B).
- **Embedded tool bundle:** verified from the fresh binary's verified tool
  cache `~/.cache/xsa/{bundle['bundle_id']}` — bundle id == sha256(MANIFEST),
  MANIFEST git `{bundle['manifest_git']}`, source-tree digest
  `{bundle['source_sha256_recomputed']}` recomputed from the checkout,
  {bundle['files_verified']} embedded files sha256-verified (`pfp_parse`
  `{bundle['pfp_parse_sha256'][:12]}…`, `pfp_lift` `{bundle['pfp_lift_sha256'][:12]}…`).
- **Approval:** `gates/receipts/architecture-b/token-space-index/emender_a10_global_gate_approval_w119.json`
  (sha256 `{sha256_file(APPROVAL)}`), caps XSTK2 <= 8,000,000,000 B,
  scratch/order+metadata <= 32,000,000,000 B, peak build RSS <= 128 GiB, build
  wall <= 6 h, query RSS <= build cap, honest query latency.
- **Run provenance:** the four A10 10GB builds, the independent verifier and the
  three direct mode-2 query sets were produced in the first W122 attempt on
  this binary and fresh work dir (`logs/failed_attempt_1_gate.log`) and
  SHA-reused after the harness corrected the mode-3 `query` invocation to pass
  the read-only accepted A10 Tier-1 manifest. The first attempt's mode-3
  direct query refusal is preserved unchanged in
  `logs/failed_attempt_027_query_k16777216_validated_mode3_query.log`. Build
  logs `logs/build_*.log`, `logs/calib_*.log` and `logs/verifier_a10_k0.log`
  are from that attempt; numbered `logs/0xx_*.log` are the final verifying
  pass (gate wall {identity_out['gate_wall_s']} s).

## 1. A10 inputs (canonical, read-only)

raw `{A10_RAW}` 10,000,000,000 B sha256 `178f411b…`; map `{A10_MAP}`
(seps `c3401ef9…`, meta `ce640f17…`, MANIFEST `e6012988…`, doc_count
1,606,585, partial tail); canonical tokenizer `tokenizer.json` `18e309ad…`,
`tokenizer_config.json` `61ee5d65…`, vocab `865b2fe9…`, vocab_size 100278,
pinned `tokenizers` 0.22.2; accepted A10 Tier-1 sidecar manifest `15cf7a5c…`
(read-only); frozen A10 Tier-2 reference manifest `1da7abfc…` + oracle
`a10_pattern_oracle.jsonl` `df3aacd2…` (read-only oracle only).

Approval-artifact note: the historical W119 approval JSON's
`tokenizer_bundle.tokenizer.json_sha256` string is 62 hex chars (truncated
copy); the canonical `18e309ad…dca7526bf6300` comes from the accepted A10
Tier-1 manifest and the actual tokenizer file (`tokenizer_config`/vocab match
the approval exactly). The approval artifact was not edited; recorded in
`checks.json:checks.canonical_assets.tokenizer_bundle_approval_artifact_check`.

## 2. A10 10GB builds (fresh scratch/output; approved caps enforced)

| Build | Result |
|---|---|
{chr(10).join(build_rows)}

- Four full 10GB `xsa token-build` runs: **A** direct mode-2 `--exec-range-ranks 0`
  (primary), **B** direct mode-2 `1048576`, **C** direct mode-2 `16777216`, and
  **D** mode-3 `--validate-against-tier1` read-only accepted A10 Tier-1 (W120
  `map.path` fix + W121 workspace fix) at `16777216`. Per-build command, wall,
  `time -v`, process-group RSS/PSS samples, scratch/out bytes, df and loadavg
  are in `builds/*.json` and `metrics.json`; cap evaluation/breach in
  `caps.json`.
- No cap was breached; no cap was relaxed. Exact cap checks:
  `xstk2_storage_max_bytes 8,000,000,000`; `scratch_order_metadata_max_bytes
  32,000,000,000`; `peak_build_rss_max_gib 128`; `build_wall_max_s 21600`;
  `query_rss_max_bytes 128 GiB`.

## 3. Results summary

| Check | Evidence |
|---|---|
| A10 global object | docs {A10_EXPECT['doc_count']:,}, tokens {A10_EXPECT['token_count']:,}, N {A10_EXPECT['symbol_count']:,}, one global TERM, SEP == doc_count, policy_id 2; logical sha `{logical_log}` |
| Logical/member identity | logical digest + members 2/3/32/33/34 identical across A/B/C/D; `global_sep_positions_sha256` identical; tokenizer blocks identical except mode-3 `model_size`; direct_binding identical across A/B/C and mode-3 adds only the read-only Tier-1 container binding; span_binding identical for A/B/C and mode-3 binds the Tier-1 manifest sha |
| Output/plan identity | 4 output SHA-256 recorded; `TOKEN_BUILD_PLAN` identical except `exec_range_ranks`; build_provenance diff keys {prov_diff_keys} |
| Range invariance | 0 / 1048576 / 16777216 (+ mode-3 16777216): logical SHA/members identical, next-token/count/branch/query normalized JSONL and byte spans identical, nested boundaries, mode-3 range rows identical |
| Global 64-bit / no 2^30 | header u64 counts/offsets, C table u64, SA samples u64, wavelet n u64, range rows u64 global bases with `global_base == row_start`, `global_run_base == ceil(row_start/64)`; no shard keys/shard_dir/per-shard TERM/2^30 boundary; range dir excluded from logical digest/query |
| Mode-3 exact | read-only A10 Tier-1 validated build rc=0; `mode_a_validation` exact vs accepted Tier-1 stream/bits/counts/manifest/raw/docs; `sequence_sha256 == independent verifier bwt_inversion.sequence_sha256`; data/range members byte-identical to direct mode-2; only manifest (id 1) and 248 B span_binding (id 5, `tier1_manifest_sha256` slot only) differ; map.path dir not bound as file. Query byte spans use the read-only accepted A10 Tier-1 sidecar: the mode-3 container binds a Tier-1 manifest identity and is not direct-bound for `--op query` (calling without sidecar is refused by name `TOKEN_INDEX_SPAN_SOURCE_REQUIRED`; refusal preserved in `logs/failed_attempt_027_...`, not relaxed) |
| Independent global order certificate | full wavelet decode + LF single cycle + ALL-N reconstruction; S == accepted Tier-1 stream+SEP+TERM; all {a10_v['sa_samples']['count']:,} SA samples checked; all {a10_v['sample_order_certificate']['pairs_checked']:,} sampled-rank pairs; full all {a10_v['order_certificate']['pairs_checked']:,} adjacent rank pairs strictly ordered on reconstructed Q; calibrated exact to direct-SA oracle on A3+100MB |
| Frozen Tier-2 42-pattern oracle | 42/42 exact on all 4 policies (read-only) |
| Frozen depth-1..16 sample | 40/40 exact on all 4 policies |
| Direct-scan exact query oracle | 88 predeclared probes (42+40+5 shallow-wide+2 doc/empty cross): next-token/count/branch/query exact vs accepted A10 Tier-1 17-bit stream scan; exact occurrences for support <= {OCC_LIMIT} |
| Direct vs accepted A10 Tier-1 sidecar spans | read-only query spans: normalized records/byte spans identical; direct sidecar counters 0, sidecar counters > 0 |
| Independent select1 span oracle | {span_checked} span fields exact vs accepted Tier-1 boundary bitvector (1.25 GB, read-only) |
| Schema/accounting/no-TERM/SEP | {checks['query_contract']['schema_accounting_records_checked']} records checked; exact v1 field order, ascending histogram, SEP accounting, no TERM, status rule, spans |
| Refusals | {len(refusal_results)}/{len(refusal_results)} pass (format-level battery on small A3 product fixtures; A10 primary identity/budget/header/actual-copy corruption refusals on A10) |
| No mutation | stat snapshot + key hashes (raw/Tier1/Tier2/oracle/tokenizer/container) before==after; historical receipts unchanged |
| Guard | raw report preserved (by_class `{checks['guard']['raw_by_class']}`, sha256 `{raw_guard_sha}`, byte-identical to W120/W121 baseline); effective forbidden 0 under the existing narrow W104 operator-approved baseline exception (unmatched=0, new token/XSTK2 class-iii=0) |
| Caps | all 4 builds within approved caps; `caps.json`, `metrics.json` |

## 4. Costs (honest)

- Builds: see table and `metrics.json` → `builds` (each build's wall, `time -v`
  max RSS, monitored process-group tree RSS/PSS peaks, scratch peak/final,
  output bytes, df/loadavg).
- Queries (`metrics.json` → `queries`): per-policy per-op wall, command max RSS,
  `TOKEN_VIEW_OPEN` startup/index-open-validation/sidecar-validation timing,
  per-pattern cold/warm query microseconds, LF steps, rows located. No serving
  threshold/claim. Direct mode-2 `--op query` spans are produced by on-demand
  document re-tokenization (`DirectSpanMapper`); the ~21 min wall per direct
  `query` invocation is an honest measured product cost (15,148 docs / 709M
  tokens re-tokenized for 18,287 occurrences), not hidden. The mode-3 `query`
  invocation uses the read-only accepted A10 Tier-1 sidecar (`tier1_sidecar`
  span source, sidecar select1 counters > 0).
- Direct-scan oracle: `{r_oracle.get('wall_s')}` s wall, peak RSS
  `{r_oracle.get('max_rss_kb')}` KB, 32 threads (read-only accepted Tier-1
  stream); select1 span oracle `{r_span.get('wall_s')}` s; independent verifier
  `{r_ver.get('wall_s')}` s, peak RSS `{r_ver.get('max_rss_kb')}` KB, 32 threads.

## 5. Independent global order/oracle design and honest limits

{chr(10).join('- ' + x for x in checks['independent_global_order_certificate']['design_limits'])}

## 6. Receipt files

`README.md`, `identity.json`, `checks.json`, `metrics.json`, `caps.json`,
`predeclared_probes.json`, `oracle_direct_scan.jsonl`,
`tier2_readonly_probe_parity.json`, `verifier_a10_k0.json`, `builds/*.json`,
`query/*.jsonl` (+ `.meta.json`), `guard_report_raw.json`, `guard_effective.json`,
`design_confirmation.json`, `path_unification.json`, `logs/` +
`logs/MANIFEST.sha256`.

Log layout: `logs/000_build_identity.json` + `logs/000_cargo_build_*.log`
(clean-build identity/transcript), `logs/build_*.log` (four A10 build
stdout/stderr), `logs/calib_*.log` (A3/100MB calibration builds),
`logs/verifier_a10_k0.log` (independent verifier), `logs/failed_attempt_*.log`
(first-attempt gate log + preserved mode-3 direct-query refusal), and numbered
`logs/0xx_*.log` for every command executed in the final verifying pass (same
order as `identity.json:commands`). `query/*.meta.json` carries each query
invocation's exact command, index SHA, JSONL SHA and full journal stderr.

## 7. Reproduce

```sh
# clean build from base main c734a484 (worktree clean at build time)
cargo build --release --locked --offline --manifest-path xsa/Cargo.toml -p xsa
python3 gates/token_space_xstk2_w122.py --xsa xsa/target/release/xsa \\
  --work-dir /tmp/w122-a10/run1 \\
  --out-dir gates/receipts/architecture-b/token-space-index/a10-global-xstk2-gate-w122 \\
  --build-evidence /tmp/w122-build/build_identity.json
```
"""
    (out_dir / "README.md").write_text(readme)

    log(f"W122 A10 gate mechanical evidence complete; receipt={out_dir}; "
        f"gate wall={time.time() - t_start:.1f}s")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except GateError as e:
        print(f"GATE FAILED: {e}", file=sys.stderr)
        sys.exit(1)
