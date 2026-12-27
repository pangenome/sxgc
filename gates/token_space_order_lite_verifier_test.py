#!/usr/bin/env python3
"""Read-only tests for the W128 verifier order-lite / orbit / oracle-binding changes.

Gate-only test harness for `gates/xstk2_global_verify_streaming_w128.cpp`:

  * compiles the verifier with the accepted gate-only flags when no binary is
    supplied;
  * runs the synthetic `orbit-selftest` (O(1) LF orbit single-cycle checks and
    SEP-after-every-doc/TERM-last tiling + 17-bit token-stream digest) and the
    bounded `blockcache-selftest`;
  * runs the verifier read-only on the existing A3 product container and
    accepted read-only A3 Tier-1 stream/counts/oracle meta:
      - full scope + Tier-1 compare + oracle binding: every pre-existing
        certificate field/digest must equal the accepted W128 A3 receipt
        version, `sequence_matches_tier1_stream` true, oracle digest matched;
      - full scope + `--skip-tier1-compare` + oracle binding:
        `sequence_matches_tier1_stream` is null (never hardcoded true);
      - order-lite scope + oracle binding: retained deterministic fields equal
        the full run, `order_certificate` skipped, scratch drops by exactly
        `8N` (no rank-range bucket files), `rank_buckets == 0`;
      - full scope + `--cycle-check bitmap`: legacy N/8 bitmap accounting
        reproduced, same certificate;
      - fail-closed named refusals for invalid scope, missing/invalid oracle
        binding, digest mismatch, conflicting CLI digests, order-lite flag
        conflicts, `--dump-sa` in order-lite, and the full-mode FD-limit guard;
  * optionally validates an already-produced A10 order-lite JSON against the
    accepted W128 A10 receipt on retained fields (no A10 run inside this
    harness; the A10 run is separate and read-only).

No product source, Tier-1/Tier-2, raw, map, or historical receipt is modified;
all scratch lives under `--scratch-dir` (nvme, never /tmp).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import resource
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "gates"))
import token_space_xstk2_w119 as w119  # noqa: E402

VERIFIER_SRC = ROOT / "gates/xstk2_global_verify_streaming_w128.cpp"
W128_RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/bounded-verifier-w128"
ACCEPTED_A3_JSON = W128_RECEIPT / "a3_verifier_streaming.json"
ACCEPTED_A10_JSON = W128_RECEIPT / "a10_verifier_streaming_default_credit24g.json"
W127_RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/100gb-preflight-oracle-plan-w127"
A3_ORACLE_META = W127_RECEIPT / "oracle_calibration_a3_meta.json"
A10_ORACLE_META = W127_RECEIPT / "oracle_calibration_a10_meta.json"
DEFAULT_A3_CONTAINER = Path("/mnt/nvme2n1/erikg/w128/run/a3_gate_work/build_k0/a3.xstk2")
DEFAULT_A10_CONTAINER = Path("/mnt/nvme2n1/erikg/w126/a10/out/a10.xstk2")
A3_DOCS = 2209
A3_TOKENS = 833594
A10_DOCS = 1606585
A10_TOKENS = 2454373233
DEFAULT_CREDIT = 24 * (1 << 30)
COMPILE_CMD = ["g++", "-O3", "-std=c++20", "-Wno-deprecated-declarations"]


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def loadavg() -> list[str]:
    return Path("/proc/loadavg").read_text().split()[:3]


def run_cmd(cmd: list[str], timeout: int = 3600, preexec=None) -> dict:
    t0 = time.time()
    la0 = loadavg()
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, preexec_fn=preexec)
    return {
        "cmd": cmd,
        "rc": p.returncode,
        "wall_s": round(time.time() - t0, 3),
        "loadavg_start": la0,
        "loadavg_end": loadavg(),
        "stdout": p.stdout,
        "stderr": p.stderr,
    }


def old_fields(d: dict) -> dict:
    """Pre-existing deterministic W128 certificate fields (W119-compatible subset)."""
    return {
        "ok": d["ok"],
        "n": d["n"],
        "doc_count": d["doc_count"],
        "token_count": d["token_count"],
        "policy_id": d["policy_id"],
        "input_mode_id": d["input_mode_id"],
        "logical_index_sha256": d["logical_index_sha256"],
        "docs_tables": d["docs_tables"],
        "c_table": d["c_table"],
        "wavelet": d["wavelet"],
        "bwt_inversion_sequence_sha256": d["bwt_inversion"]["sequence_sha256"],
        "bwt_symbols_checked": d["bwt_inversion"]["symbols_checked"],
        "bwt_mismatches": d["bwt_inversion"]["mismatches"],
        "lf_single_cycle": d["lf"]["single_cycle"],
        "lf_steps": d["lf"]["steps"],
        "sa_samples": d["sa_samples"],
        "sample_order_certificate": {
            k: v for k, v in d["sample_order_certificate"].items() if k != "wall_s"
        },
        "order_certificate": {
            k: v for k, v in d["order_certificate"].items() if k != "wall_s"
        },
    }


def retained_fields(d: dict, include_reconstructed: bool = True) -> dict:
    """Fields order-lite must retain identically vs full scope."""
    out = {
        "ok": d["ok"],
        "n": d["n"],
        "doc_count": d["doc_count"],
        "token_count": d["token_count"],
        "policy_id": d["policy_id"],
        "input_mode_id": d["input_mode_id"],
        "logical_index_sha256": d["logical_index_sha256"],
        "docs_tables": d["docs_tables"],
        "c_table": d["c_table"],
        "wavelet": d["wavelet"],
        "bwt_sequence_sha256": d["bwt_inversion"]["sequence_sha256"],
        "bwt_symbols_checked": d["bwt_inversion"]["symbols_checked"],
        "lf_steps": d["lf"]["steps"],
        "lf_single_cycle": d["lf"]["single_cycle"],
        "sa_samples": d["sa_samples"],
        "sample_order_certificate": {
            k: v for k, v in d["sample_order_certificate"].items() if k != "wall_s"
        },
    }
    if include_reconstructed:
        out["reconstructed_s_digest"] = d["reconstructed_s_digest"]
    return out


def make_counts(path: Path, docs_file: Path) -> int:
    rows = json.loads(docs_file.read_text())
    path.write_bytes(b"".join(int(r["token_count"]).to_bytes(4, "little") for r in rows))
    return sum(int(r["token_count"]) for r in rows)


def compile_verifier(bin_path: Path) -> dict:
    bin_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = COMPILE_CMD + [str(VERIFIER_SRC), "-lcrypto", "-pthread", "-o", str(bin_path)]
    return run_cmd(cmd, timeout=300)


def verify_cmd(bin_path: Path, container: Path, stream: str, counts: Path, docs: int,
               tokens: int, scratch: Path, json_out: Path, extra: list[str]) -> list[str]:
    return [
        str(bin_path), "verify", str(container), stream, str(counts), str(docs), str(tokens),
        "--threads", "8", "--scratch-dir", str(scratch), "--json-out", str(json_out),
        "--credit-bytes", str(DEFAULT_CREDIT),
    ] + extra


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verifier-bin", type=Path, default=None,
                    help="existing compiled verifier; compiled from source when omitted")
    ap.add_argument("--a3-container", type=Path, default=DEFAULT_A3_CONTAINER)
    ap.add_argument("--a3-oracle-meta", type=Path, default=A3_ORACLE_META)
    ap.add_argument("--accepted-a3-json", type=Path, default=ACCEPTED_A3_JSON)
    ap.add_argument("--work-dir", type=Path, required=True)
    ap.add_argument("--out-json", type=Path, default=None)
    ap.add_argument("--a10-json", type=Path, default=None,
                    help="optional already-produced A10 order-lite JSON to validate")
    ap.add_argument("--a10-oracle-meta", type=Path, default=A10_ORACLE_META)
    ap.add_argument("--accepted-a10-json", type=Path, default=ACCEPTED_A10_JSON)
    args = ap.parse_args()

    work = args.work_dir
    work.mkdir(parents=True, exist_ok=True)
    scratch = work / "scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    logs = work / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    la_start = loadavg()
    t_start = time.time()
    checks: dict = {"ok": True}
    commands: list[dict] = []

    def fail(name: str, detail: dict) -> None:
        checks["ok"] = False
        checks[name] = {"ok": False, **detail}
        raise SystemExit(f"TEST FAILED: {name}: {json.dumps(detail)[:1200]}")

    def record(name: str, ok: bool, detail: dict) -> None:
        checks[name] = {"ok": bool(ok), **detail}
        if not ok:
            fail(name, detail)

    # ---- compile (unless supplied) + selftests ----
    if args.verifier_bin is None:
        bin_path = work / "bin/xstk2_global_verify_streaming_w128"
        cr = compile_verifier(bin_path)
        commands.append(cr)
        record("compile", cr["rc"] == 0 and bin_path.is_file(),
               {"cmd": cr["cmd"], "rc": cr["rc"], "stderr": cr["stderr"][-1000:]})
    else:
        bin_path = args.verifier_bin
    record("binary_present", bin_path.is_file(), {"path": str(bin_path)})

    r_orbit = run_cmd([str(bin_path), "orbit-selftest"], timeout=120)
    commands.append(r_orbit)
    try:
        orbit_out = json.loads(r_orbit["stdout"].strip().splitlines()[-1])
    except Exception as e:  # noqa: BLE001
        orbit_out = {"ok": False, "parse_error": str(e), "stdout": r_orbit["stdout"]}
    record("orbit_selftest", r_orbit["rc"] == 0 and orbit_out.get("ok") is True
           and orbit_out.get("orbit_cases", 0) >= 6
           and orbit_out.get("tiling_cases", 0) >= 6
           and orbit_out.get("token_stream_digest_matches_reference") is True,
           {"output": orbit_out, "wall_s": r_orbit["wall_s"]})

    selftest_dir = work / "selftest"
    selftest_dir.mkdir(parents=True, exist_ok=True)
    r_bc = run_cmd([str(bin_path), "blockcache-selftest", str(selftest_dir)], timeout=300)
    commands.append(r_bc)
    bc_out = json.loads(r_bc["stdout"].strip().splitlines()[-1]) if r_bc["rc"] == 0 else {}
    record("blockcache_selftest", r_bc["rc"] == 0 and bc_out.get("ok") is True,
           {"output": bc_out, "wall_s": r_bc["wall_s"]})

    # ---- A3 assets (read-only) ----
    a3_container = args.a3_container
    if not a3_container.is_file():
        fail("a3_container_present", {"path": str(a3_container)})
    a3m = json.loads(w119.A3_MANIFEST.read_text())
    a3_docs_rows = json.loads(Path(a3m["per_document"]["file"]).read_text())
    a3_counts = work / "a3_counts.u32"
    a3_tokens = make_counts(a3_counts, Path(a3m["per_document"]["file"]))
    a3_stream = Path(a3m["token_id_stream"]["path"])
    oracle_meta = json.loads(args.a3_oracle_meta.read_text())
    accepted_a3 = json.loads(args.accepted_a3_json.read_text())
    counts_sha = sha256_file(a3_counts)
    record("a3_assets", True, {
        "container": str(a3_container), "container_sha256": sha256_file(a3_container),
        "counts": str(a3_counts), "counts_sha256": counts_sha,
        "tier1_stream": str(a3_stream), "tier1_stream_bytes": a3_stream.stat().st_size,
        "oracle_meta": str(args.a3_oracle_meta),
        "oracle_token_id_stream_sha256": oracle_meta["token_id_stream_sha256"],
        "oracle_token_counts_sha256": oracle_meta["token_counts_sha256"],
        "docs": A3_DOCS, "tokens": a3_tokens,
        "counts_sha_matches_oracle": counts_sha == oracle_meta["token_counts_sha256"],
    })
    record("a3_oracle_counts_sha", counts_sha == oracle_meta["token_counts_sha256"],
           {"counts_sha": counts_sha, "oracle": oracle_meta["token_counts_sha256"]})

    # ---- A3 run 1: full scope + Tier-1 stream compare + oracle binding ----
    full_stream_json = work / "a3_full_stream_oracle.json"
    r = run_cmd(verify_cmd(bin_path, a3_container, str(a3_stream), a3_counts, A3_DOCS,
                           a3_tokens, scratch, full_stream_json,
                           ["--order", "full", "--sample-order", "all",
                            "--oracle-meta", str(args.a3_oracle_meta)]), timeout=1800)
    commands.append(r)
    (logs / "a3_full_stream_oracle.stderr.log").write_text(r["stderr"])
    if r["rc"] != 0:
        fail("a3_full_stream_run", {"rc": r["rc"], "stderr": r["stderr"][-1500:]})
    full_stream = json.loads(full_stream_json.read_text())
    acc_old = old_fields(accepted_a3)
    new_old = old_fields(full_stream)
    diffs = [k for k in acc_old if acc_old[k] != new_old[k]]
    record("a3_full_old_fields_equal_accepted",
           not diffs
           and full_stream["bwt_inversion"] == accepted_a3["bwt_inversion"]
           and full_stream["lf"] == accepted_a3["lf"],
           {"diffs": diffs, "fields_compared": sorted(acc_old.keys()),
            "bwt_inversion_exact_equal": full_stream["bwt_inversion"] == accepted_a3["bwt_inversion"],
            "lf_exact_equal": full_stream["lf"] == accepted_a3["lf"],
            "accepted_sha256": sha256_file(args.accepted_a3_json)})
    record("a3_full_tier1_and_oracle_binding",
           full_stream["bwt_inversion"]["sequence_matches_tier1_stream"] is True
           and full_stream["tier1_stream_comparison"]["status"] == "matched"
           and full_stream["tier1_stream_comparison"]["mismatches"] == 0
           and full_stream["matches_oracle_token_stream"] is True
           and full_stream["reconstructed_s_digest"] == oracle_meta["token_id_stream_sha256"]
           and full_stream["reconstructed_s_binding"]["token_counts_match_oracle"] is True
           and full_stream["reconstructed_s_binding"]["sep_after_every_doc"] is True
           and full_stream["reconstructed_s_binding"]["term_last"] is True
           and full_stream["reconstructed_s_binding"]["tiling_status"] == "ok",
           {"tier1_status": full_stream["tier1_stream_comparison"]["status"],
            "reconstructed_s_digest": full_stream["reconstructed_s_digest"],
            "oracle_token_id_stream_sha256": oracle_meta["token_id_stream_sha256"],
            "matches_oracle_token_stream": full_stream["matches_oracle_token_stream"]})
    record("a3_full_lf_orbit_check",
           full_stream["lf"]["single_cycle"] is True
           and full_stream["lf"]["steps"] == full_stream["n"]
           and full_stream["lf_cycle_check"]["mode"] == "orbit"
           and full_stream["lf_cycle_check"]["visited_steps"] == full_stream["n"]
           and full_stream["lf_cycle_check"]["closed_at_step_n"] is True
           and full_stream["lf_cycle_check"]["early_return"] is False
           and full_stream["lf_cycle_check"]["permutation_bitmap_bytes"] == 0
           and full_stream["streaming"]["cycle_check"] == "orbit"
           and full_stream["streaming"]["permutation_bitmap_bytes"] == 0,
           {"lf": full_stream["lf"], "lf_cycle_check": full_stream["lf_cycle_check"],
            "permutation_bitmap_bytes": full_stream["streaming"]["permutation_bitmap_bytes"]})
    record("a3_full_scope_metadata",
           full_stream.get("certificate_version") == 2
           and full_stream["certificate_scope"]["scope"] == "full"
           and full_stream["certificate_scope"]["full_w128_equivalent"] is True
           and full_stream["streaming"]["schema"] == "sxgc-w128-streaming-verifier-v2",
           {"certificate_version": full_stream.get("certificate_version"),
            "certificate_scope": full_stream["certificate_scope"],
            "streaming_schema": full_stream["streaming"]["schema"]})

    # ---- A3 run 2: full scope + --skip-tier1-compare + oracle binding ----
    full_skip_json = work / "a3_full_skip_oracle.json"
    r2 = run_cmd(verify_cmd(bin_path, a3_container, "-", a3_counts, A3_DOCS, a3_tokens,
                            scratch, full_skip_json,
                            ["--order", "full", "--sample-order", "all",
                             "--skip-tier1-compare",
                             "--oracle-meta", str(args.a3_oracle_meta)]), timeout=1800)
    commands.append(r2)
    (logs / "a3_full_skip_oracle.stderr.log").write_text(r2["stderr"])
    if r2["rc"] != 0:
        fail("a3_full_skip_run", {"rc": r2["rc"], "stderr": r2["stderr"][-1500:]})
    full_skip = json.loads(full_skip_json.read_text())
    record("skip_tier1_not_hardcoded_true",
           full_skip["bwt_inversion"]["sequence_matches_tier1_stream"] is None
           and full_skip["tier1_stream_comparison"]["status"] == "skipped"
           and full_skip["matches_oracle_token_stream"] is True,
           {"sequence_matches_tier1_stream":
            full_skip["bwt_inversion"]["sequence_matches_tier1_stream"],
            "tier1_stream_comparison": full_skip["tier1_stream_comparison"],
            "matches_oracle_token_stream": full_skip["matches_oracle_token_stream"]})

    # ---- A3 run 3: order-lite + oracle binding ----
    lit_json = work / "a3_order_lite_oracle.json"
    r3 = run_cmd(verify_cmd(bin_path, a3_container, "-", a3_counts, A3_DOCS, a3_tokens,
                            scratch, lit_json,
                            ["--certificate-scope", "order-lite", "--sample-order", "all",
                             "--skip-tier1-compare",
                             "--oracle-meta", str(args.a3_oracle_meta)]), timeout=1800)
    commands.append(r3)
    (logs / "a3_order_lite_oracle.stderr.log").write_text(r3["stderr"])
    if r3["rc"] != 0:
        fail("a3_order_lite_run", {"rc": r3["rc"], "stderr": r3["stderr"][-1500:]})
    lit = json.loads(lit_json.read_text())
    ret_full = retained_fields(full_stream)
    ret_lit = retained_fields(lit)
    lit_diffs = [k for k in ret_full if ret_full[k] != ret_lit[k]]
    record("a3_order_lite_retained_field_parity", not lit_diffs,
           {"diffs": lit_diffs, "fields_compared": sorted(ret_full.keys())})
    n = lit["n"]
    expected_order_lite_scratch = full_stream["streaming"]["scratch_peak_bytes"] - 8 * n
    record("a3_order_lite_skips_8n_buckets_and_full_order",
           lit["order_certificate"]["mode"] == "skipped"
           and lit["order_certificate"]["skipped"] is True
           and lit["order_certificate"]["strictly_ordered"] is None
           and lit["certificate_scope"]["scope"] == "order-lite"
           and lit["certificate_scope"]["full_w128_equivalent"] is False
           and "full_adjacent_order_certificate" in lit["certificate_scope"]["skipped_checks"]
           and lit["streaming"]["rank_buckets"] == 0
           and lit["streaming"]["rank_bucket_entry_bytes"] == 0
           and lit["streaming"]["certificate_scope"] == "order-lite"
           and lit["streaming"]["scratch_peak_bytes"] == expected_order_lite_scratch
           and lit["streaming"]["accounted_le_credit"] is True
           and lit["matches_oracle_token_stream"] is True
           and lit["sample_order_certificate"]["strictly_ordered"] is True,
           {"order_certificate": lit["order_certificate"],
            "full_scratch_peak_bytes": full_stream["streaming"]["scratch_peak_bytes"],
            "order_lite_scratch_peak_bytes": lit["streaming"]["scratch_peak_bytes"],
            "expected_delta_8n": 8 * n,
            "scratch_delta": full_stream["streaming"]["scratch_peak_bytes"]
                              - lit["streaming"]["scratch_peak_bytes"],
            "rank_buckets": lit["streaming"]["rank_buckets"],
            "accounted_peak_bytes": lit["streaming"]["accounted_peak_bytes"]})

    # ---- A3 run 4: legacy bitmap cycle-check compatibility (full scope) ----
    bitmap_json = work / "a3_full_bitmap.json"
    r4 = run_cmd(verify_cmd(bin_path, a3_container, "-", a3_counts, A3_DOCS, a3_tokens,
                            scratch, bitmap_json,
                            ["--order", "full", "--sample-order", "all",
                             "--skip-tier1-compare", "--cycle-check", "bitmap",
                             "--oracle-meta", str(args.a3_oracle_meta)]), timeout=1800)
    commands.append(r4)
    (logs / "a3_full_bitmap.stderr.log").write_text(r4["stderr"])
    if r4["rc"] != 0:
        fail("a3_full_bitmap_run", {"rc": r4["rc"], "stderr": r4["stderr"][-1500:]})
    bitmap = json.loads(bitmap_json.read_text())
    bitmap_diffs = [k for k in acc_old if acc_old[k] != old_fields(bitmap)[k]]
    record("legacy_bitmap_cycle_check_compat",
           not bitmap_diffs
           and bitmap["streaming"]["cycle_check"] == "bitmap"
           and bitmap["streaming"]["permutation_bitmap_bytes"] == (n + 7) // 8
           and bitmap["lf"]["single_cycle"] is True
           and bitmap["matches_oracle_token_stream"] is True,
           {"old_field_diffs": bitmap_diffs,
            "permutation_bitmap_bytes": bitmap["streaming"]["permutation_bitmap_bytes"],
            "expected_bitmap_bytes": (n + 7) // 8})

    # ---- fail-closed refusals ----
    refusal_dir = work / "refusals"
    refusal_dir.mkdir(parents=True, exist_ok=True)
    meta = json.loads(args.a3_oracle_meta.read_text())
    bad_digest = refusal_dir / "bad_digest.json"
    bad_digest.write_text(json.dumps({**meta, "token_id_stream_sha256": "0" * 64}))
    bad_counts = refusal_dir / "bad_counts.json"
    bad_counts.write_text(json.dumps({**meta, "token_counts_sha256": "1" * 64}))
    bad_tokens = refusal_dir / "bad_tokens.json"
    bad_tokens.write_text(json.dumps({**meta, "token_count": 999}))
    base = ["verify", str(a3_container), "-", str(a3_counts), str(A3_DOCS), str(a3_tokens),
            "--threads", "8", "--scratch-dir", str(scratch), "--skip-tier1-compare"]
    cases = [
        ("invalid_scope", ["--certificate-scope", "bogus"], "W128_VERIFIER_SCOPE_REFUSED"),
        ("order_lite_missing_binding", ["--certificate-scope", "order-lite"],
         "W128_VERIFIER_ORACLE_BINDING_REFUSED"),
        ("order_lite_order_flag_conflict",
         ["--certificate-scope", "order-lite", "--order", "full",
          "--oracle-meta", str(args.a3_oracle_meta)], "W128_VERIFIER_SCOPE_REFUSED"),
        ("order_lite_bitmap_refused",
         ["--certificate-scope", "order-lite", "--cycle-check", "bitmap",
          "--oracle-meta", str(args.a3_oracle_meta)], "W128_VERIFIER_SCOPE_REFUSED"),
        ("order_lite_dump_sa_refused",
         ["--certificate-scope", "order-lite", "--dump-sa", str(refusal_dir / "sa.u32"),
          "--oracle-meta", str(args.a3_oracle_meta)], "W128_VERIFIER_SCOPE_REFUSED"),
        ("oracle_digest_mismatch",
         ["--certificate-scope", "order-lite", "--oracle-meta", str(bad_digest)],
         "W128_VERIFIER_ORACLE_DIGEST_MISMATCH"),
        ("oracle_counts_mismatch",
         ["--certificate-scope", "order-lite", "--oracle-meta", str(bad_counts)],
         "W128_VERIFIER_ORACLE_BINDING_REFUSED"),
        ("oracle_token_count_mismatch",
         ["--certificate-scope", "order-lite", "--oracle-meta", str(bad_tokens)],
         "W128_VERIFIER_ORACLE_BINDING_REFUSED"),
        ("oracle_meta_missing",
         ["--certificate-scope", "order-lite", "--oracle-meta", str(refusal_dir / "nope.json")],
         "W128_VERIFIER_ORACLE_BINDING_REFUSED"),
        ("order_lite_stream_only_missing_counts",
         ["--certificate-scope", "order-lite",
          "--oracle-token-stream-sha256", meta["token_id_stream_sha256"]],
         "W128_VERIFIER_ORACLE_BINDING_REFUSED"),
        ("oracle_digest_conflict",
         ["--certificate-scope", "order-lite", "--oracle-meta", str(args.a3_oracle_meta),
          "--oracle-token-stream-sha256", "2" * 64], "W128_VERIFIER_ORACLE_BINDING_REFUSED"),
        ("invalid_cli_digest",
         ["--certificate-scope", "order-lite", "--oracle-token-stream-sha256", "zzz"],
         "W128_VERIFIER_ORACLE_BINDING_REFUSED"),
        ("full_scope_digest_mismatch",
         ["--oracle-meta", str(bad_digest)], "W128_VERIFIER_ORACLE_DIGEST_MISMATCH"),
    ]
    refusal_results = {}
    for name, extra, expect in cases:
        rr = run_cmd([str(bin_path)] + base + extra, timeout=300)
        commands.append(rr)
        ok = rr["rc"] != 0 and expect in rr["stderr"] and "VERIFY FAILED" in rr["stderr"]
        refusal_results[name] = {
            "ok": ok, "rc": rr["rc"], "expected": expect,
            "stderr_tail": rr["stderr"].strip().splitlines()[-1] if rr["stderr"].strip() else "",
        }
    record("fail_closed_named_refusals",
           all(v["ok"] for v in refusal_results.values()),
           {"cases": refusal_results})

    # full-mode FD-limit guard (n_buckets=1 at A3 -> required=65 > soft limit 64)
    def set_nofile_64() -> None:
        resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))

    rfd = run_cmd([str(bin_path)] + base + ["--order", "full"],
                  timeout=300, preexec=set_nofile_64)
    commands.append(rfd)
    record("full_mode_fd_limit_refusal",
           rfd["rc"] != 0 and "W128_VERIFIER_FD_LIMIT_REFUSED" in rfd["stderr"],
           {"rc": rfd["rc"],
            "stderr_tail": rfd["stderr"].strip().splitlines()[-1] if rfd["stderr"].strip() else ""})

    # ---- optional A10 already-produced order-lite JSON validation (read-only) ----
    if args.a10_json is not None:
        if not args.a10_json.is_file():
            fail("a10_json_present", {"path": str(args.a10_json)})
        a10 = json.loads(args.a10_json.read_text())
        acc_a10 = json.loads(args.accepted_a10_json.read_text())
        a10_meta = json.loads(args.a10_oracle_meta.read_text())
        ret_a = retained_fields(acc_a10, include_reconstructed=False)
        ret_b = retained_fields(a10, include_reconstructed=False)
        a10_diffs = [k for k in ret_a if ret_a[k] != ret_b[k]]
        record("a10_order_lite_retained_field_parity", not a10_diffs,
               {"diffs": a10_diffs, "fields_compared": sorted(ret_a.keys()),
                "a10_json": str(args.a10_json),
                "a10_json_sha256": sha256_file(args.a10_json)})
        record("a10_order_lite_scope_and_binding",
               a10["ok"] is True
               and a10["order_certificate"]["mode"] == "skipped"
               and a10["certificate_scope"]["scope"] == "order-lite"
               and a10["streaming"]["rank_buckets"] == 0
               and a10["streaming"]["certificate_scope"] == "order-lite"
               and a10["streaming"]["cycle_check"] == "orbit"
               and a10["streaming"]["permutation_bitmap_bytes"] == 0
               and a10["streaming"]["scratch_peak_bytes"]
                   == acc_a10["streaming"]["scratch_peak_bytes"] - 8 * a10["n"]
               and a10["bwt_inversion"]["sequence_matches_tier1_stream"] is None
               and a10["tier1_stream_comparison"]["status"] == "skipped"
               and a10["matches_oracle_token_stream"] is True
               and a10["reconstructed_s_digest"] == a10_meta["token_id_stream_sha256"]
               and a10["sa_samples"]["checked_against_lf_cycle"] == a10["sa_samples"]["count"]
               and a10["lf"]["single_cycle"] is True
               and a10["lf"]["steps"] == a10["n"]
               and a10["lf_cycle_check"]["mode"] == "orbit"
               and a10["lf_cycle_check"]["visited_steps"] == a10["n"]
               and a10["lf_cycle_check"]["closed_at_step_n"] is True,
               {"a10": {
                   "n": a10["n"], "order_certificate": a10["order_certificate"],
                   "streaming_scratch_peak_bytes": a10["streaming"]["scratch_peak_bytes"],
                   "accepted_a10_full_scratch_peak_bytes": acc_a10["streaming"]["scratch_peak_bytes"],
                   "expected_scratch_delta_8n": 8 * a10["n"],
                   "streaming_accounted_peak_bytes": a10["streaming"]["accounted_peak_bytes"],
                   "streaming_rank_buckets": a10["streaming"]["rank_buckets"],
                   "reconstructed_s_digest": a10["reconstructed_s_digest"],
                   "matches_oracle_token_stream": a10["matches_oracle_token_stream"],
                   "sequence_sha256": a10["bwt_inversion"]["sequence_sha256"],
                   "peak_rss_kb": a10["peak_rss_kb"],
                   "timings_s": a10["timings_s"],
                   "lf_cycle_check": a10["lf_cycle_check"],
                   "sample_order_certificate": {
                       k: v for k, v in a10["sample_order_certificate"].items() if k != "wall_s"},
                   "sa_samples": a10["sa_samples"], "lf": a10["lf"],
               }})

    checks["wall_s"] = round(time.time() - t_start, 3)
    checks["loadavg_start"] = la_start
    checks["loadavg_end"] = loadavg()
    checks["verifier_src_sha256"] = sha256_file(VERIFIER_SRC)
    checks["verifier_bin_sha256"] = sha256_file(bin_path)
    if isinstance(orbit_out, dict):
        checks["orbit_selftest_output"] = orbit_out
    result = {
        "schema": "sxgc-1tb-verifier-order-lite-tests-v1",
        "ok": checks["ok"],
        "checks": checks,
        "commands": [{k: v for k, v in c.items() if k not in ("stdout", "stderr")} for c in commands],
    }
    if args.out_json is not None:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"ok": result["ok"], "checks": {
        k: (v if not isinstance(v, dict) else v.get("ok")) for k, v in checks.items()
        if isinstance(v, dict)
    }, "wall_s": checks["wall_s"]}, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
