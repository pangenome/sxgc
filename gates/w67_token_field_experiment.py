#!/usr/bin/env python3
"""W67 Architecture B xsa-native token-field experiment evidence.

Usage: w67_token_field_experiment.py XSA [--out DIR]

Runs the xsa-native token-field pipeline end to end on frozen read-only dev
assets: predeclared token-ID context files (JSONL, token IDs only) ->
tokenizer-sidecar byte spelling -> boundary-filtered exact query -> exact
next-token histogram/support via `xsa token-view --op next-token`.

Stages:
  a3          canonical A3 vectors + framing probe batch (--patterns-format
              jsonl), exactness against the frozen Tier-2 oracle, byte-span
              query demo, JSONL batch/startup-once/determinism checks,
              --exact-budget named refusal, fail-closed invalid-pattern batch.
  a10_depth16 representative depth 1..16 context batch (predeclared from the
              frozen depth sample + canonical vectors), --repeat 2, exactness,
              cost table, byte-span/SEP query demo, --exact-budget refusal.

No host model, adapter gate, G4/100 GB/Pile, serving/scale, generation/task,
Tier-2/Tier-1/container mutation, or Sx-PD reuse is performed or authorized.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARCH_B = HERE / "receipts" / "architecture-b"
W67_DIR = ARCH_B / "w67-confirmation" / "token_field_experiment"

A3_T1_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a3/manifest.json")
A10_T1_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a10/manifest.json")
A3_T2_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tier2_a3_reference/manifest.json")
A10_T2_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tier2_a10_reference/manifest.json")
CANONICAL_VECTORS = Path(
    "/home/erikg/emender/docs/paper/architecture_b/"
    "canonical_oracle_vectors_v1.json")
QUERY_EVAL_REPORT = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tier2_query_eval/tier2_query_eval_report.json")
A10_ORACLE_JSONL = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tier2_query_eval/a10_pattern_oracle.jsonl")
TOKENIZER_JSON = Path(
    "/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json")
# Frozen sxgc receipt inputs (read-only inputs to selection/expectations).
A3_FRAMING_PROBE = ARCH_B / "a3_framing_probe_v1.json"
A10_DEPTH_SAMPLE = ARCH_B / "a10_depth_sample_v1.json"

FROZEN_SHA = {
    str(A3_T1_MANIFEST): "db74eee6296bc7511d753141bee117252dedc2837c68e129fe9be6dba1a8e5ec",
    str(A10_T1_MANIFEST): "15cf7a5c5df4cb91af4180360f2be2d3cf5c9fd7333366fc330c1fea3f726534",
    str(A3_T2_MANIFEST): "9f36f27a27cfa08fb4b8e4df562fb7273dfa9b205a4938816dedc3cc30cb53a7",
    str(A10_T2_MANIFEST): "1da7abfcc10f21796b3598dd651bc32b58745523147b6c89990bbcf6ff05dac7",
    str(CANONICAL_VECTORS): "a6d67953bd8da8e361e9e16c9e4c6ef5fcb80ba07c9626929818ce09db11a460",
    str(QUERY_EVAL_REPORT): "9f0f1a0e8902b50eb1ef7c8e11ce492a938c2d5c57da8a805ab974fdef787884",
    str(A10_ORACLE_JSONL): "df3aacd2b5b815f5bdaa6275f80dae4e4398f015c5218334cd3171d4ab1413f0",
    str(TOKENIZER_JSON): "18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300",
    str(A3_FRAMING_PROBE): "8d92945370f87c2ae576222e7f6a3c5c1284eff17e9a5781ebe74f417a1e86e3",
    str(A10_DEPTH_SAMPLE): "4d2b24f046f0ea6c49636e79f74418ef7ad03b3030f6c05baf3db4462fdb62a6",
}

# Versioned stable `--op next-token` JSONL schema
# (sxgc-arch-b-token-view-next-token-schema-v1); identical check in
# `xsa/tests/token_view.py`.
NEXT_TOKEN_KEYS = [
    "type", "op", "pattern_id", "pattern", "status", "raw_support",
    "content_support", "sep_count", "vocab_size", "byte_interval_width",
    "byte_spelling_len", "rows_located", "lf_steps", "max_lf_steps",
    "rejected_start", "rejected_end", "rejected_token_mismatch",
    "rejected_cross_doc", "rejected_out_of_range", "sidecar_rank_calls",
    "sidecar_token_reads", "query_us_cold", "query_us_warm",
    "next_symbol_histogram",
]
TIMING_KEYS = ("query_us_cold", "query_us_warm")
SEP = 100278
TERM = 100279


class ExperimentError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(16 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_frozen() -> list[dict]:
    out = []
    for path, want in FROZEN_SHA.items():
        p = Path(path)
        if not p.exists():
            raise ExperimentError(f"frozen asset missing: {p}")
        got = sha256_file(p)
        if got != want:
            raise ExperimentError(f"frozen sha256 mismatch: {p} got {got} want {want}")
        out.append({"path": str(p), "sha256": got})
    return out


def hist_int(raw: dict) -> dict[int, int]:
    return {int(k): int(v) for k, v in raw.items()}


def snapshot_paths() -> list[Path]:
    paths = [Path(p) for p in FROZEN_SHA]
    for mp in (A3_T2_MANIFEST, A10_T2_MANIFEST):
        m = json.loads(mp.read_text())
        for rec in m.get("files", {}).values():
            if isinstance(rec, dict) and "path" in rec:
                paths.append(Path(rec["path"]))
        for shard in m.get("shards", []):
            for rec in shard.get("files", {}).values():
                if isinstance(rec, dict) and "path" in rec:
                    paths.append(Path(rec["path"]))
    seen, out = set(), []
    for p in paths:
        if str(p) not in seen and p.exists():
            seen.add(str(p))
            out.append(p)
    return out


def stat_snapshot(paths: list[Path]) -> dict:
    return {str(p): {"size": p.stat().st_size, "mtime_ns": p.stat().st_mtime_ns}
            for p in paths}


def parse_kv_line(line: str) -> dict:
    out = {}
    for tok in line.split()[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def parse_journal(stderr: str) -> tuple[list[dict], list[dict]]:
    opens, stats = [], []
    for line in stderr.splitlines():
        if line.startswith("TOKEN_VIEW_OPEN "):
            opens.append(parse_kv_line(line))
        elif line.startswith("TOKEN_VIEW_STATS "):
            stats.append(parse_kv_line(line))
    return opens, stats


def build_a3_expected() -> dict[tuple[int, ...], dict]:
    report = json.loads(QUERY_EVAL_REPORT.read_text())
    canon = json.loads(CANONICAL_VECTORS.read_text())
    expected = {}
    for r in report["a3"]["sample_results"]:
        if not r.get("match_reference", False):
            raise ExperimentError(f"A3 report sample not match_reference: {r['pattern']}")
        lz = r["lazy"]
        hist = hist_int(lz["next_symbol_histogram"])
        pat = tuple(int(t) for t in r["pattern"])
        expected[pat] = {
            "status": lz["status"],
            "raw_support": int(lz["support"]),
            "histogram": hist,
            "sep_count": hist.get(SEP, 0),
            "content_support": int(lz["support"]) - hist.get(SEP, 0),
            "source": "tier2_query_eval_report.a3.sample_results",
        }
    probe = json.loads(A3_FRAMING_PROBE.read_text())
    for e in probe["entries"]:
        pat = tuple(int(t) for t in e["pattern"])
        hist = hist_int(e["expected_histogram_raw"])
        expected[pat] = {
            "status": e["expected_status"],
            "raw_support": int(e["expected_raw_support"]),
            "histogram": hist,
            "sep_count": int(e["expected_sep_count"]),
            "content_support": int(e["expected_content_support"]),
            "source": "a3_framing_probe_v1.json (frozen oracle)",
        }
    for v in canon["a3_token_vectors"]:
        pat = tuple(int(t) for t in v["pattern"])
        hist = hist_int(v["next_symbol_histogram_raw"])
        exp = expected[pat]
        if (exp["status"] != v["expected_status"]
                or exp["raw_support"] != int(v["expected_raw_support"])
                or exp["histogram"] != hist
                or exp["sep_count"] != int(v["sep_count"])
                or exp["content_support"] != int(v["content_support"])):
            raise ExperimentError(f"A3 canonical vector disagrees with report for {pat}")
    return expected


def build_a10_expected() -> dict[tuple[int, ...], dict]:
    canon = json.loads(CANONICAL_VECTORS.read_text())
    sample = json.loads(A10_DEPTH_SAMPLE.read_text())
    expected = {}
    for e in sample["entries"]:
        pat = tuple(int(t) for t in e["pattern"])
        hist = hist_int(e["expected_histogram_raw"])
        expected[pat] = {
            "status": e["expected_status"],
            "raw_support": int(e["expected_raw_support"]),
            "histogram": hist,
            "sep_count": int(e["expected_sep_count"]),
            "content_support": int(e["expected_content_support"]),
            "source": "a10_depth_sample_v1.json (frozen oracle)",
        }
    for v in canon["a10_token_vectors"]:
        pat = tuple(int(t) for t in v["pattern"])
        hist = hist_int(v["next_symbol_histogram_raw"])
        rec = {
            "status": v["expected_status"],
            "raw_support": int(v["expected_raw_support"]),
            "histogram": hist,
            "sep_count": int(v["sep_count"]),
            "content_support": int(v["content_support"]),
            "source": "canonical_oracle_vectors_v1.json",
        }
        if pat in expected:
            for field in ("status", "raw_support", "histogram", "sep_count",
                          "content_support"):
                if expected[pat][field] != rec[field]:
                    raise ExperimentError(
                        f"A10 canonical vector disagrees with depth sample for {pat}")
        else:
            expected[pat] = rec
    return expected


def archive_token_field_summary(rec: dict) -> dict:
    """Exact summary fields named in Token_space_adapter_features_v1.md.

    Computed only from the exact `next-token` histogram/support/sep_count;
    answer-free (no target token, no host distribution). Host-dependent
    columns are intentionally not computed here (host model not authorized).
    """
    hist = hist_int(rec["next_symbol_histogram"])
    content = {t: c for t, c in hist.items() if t != SEP}
    content_support = int(rec["content_support"])
    raw_support = int(rec["raw_support"])
    boundary_count = int(rec["sep_count"])
    if content_support == 0:
        return {
            "present": 0,
            "content_support": 0,
            "raw_support": raw_support,
            "boundary_count": boundary_count,
            "support": 0,
            "total": 0,
            "max_count": 0,
            "top1_count": 0,
            "top_tokens": [-1, -1, -1, -1],
            "top_counts": [0, 0, 0, 0],
            "entropy_bits": 0.0,
            "singleton_count": 0,
            "simpson": 0.0,
            "boundary_fraction": (boundary_count / raw_support) if raw_support else 0.0,
        }
    counts = list(content.values())
    n = sum(counts)
    if n != content_support:
        raise ExperimentError(
            f"content histogram sum {n} != content_support {content_support}")
    items = sorted(content.items(), key=lambda kv: (-kv[1], kv[0]))
    top = items[:4]
    top_tokens = [t for t, _ in top] + [-1] * (4 - len(top))
    top_counts = [c for _, c in top] + [0] * (4 - len(top))
    entropy = 0.0
    simpson = 0.0
    for c in counts:
        p = c / n
        entropy -= p * math.log2(p)
        simpson += p * p
    return {
        "present": 1,
        "content_support": content_support,
        "raw_support": raw_support,
        "boundary_count": boundary_count,
        "support": len(content),
        "total": n,
        "max_count": max(counts),
        "top1_count": top_counts[0],
        "top_tokens": top_tokens,
        "top_counts": top_counts,
        "entropy_bits": entropy,
        "singleton_count": sum(1 for c in counts if c == 1),
        "simpson": simpson,
        "boundary_fraction": (boundary_count / raw_support) if raw_support else 0.0,
    }


def check_schema(rec: dict, pid: int, pattern: list[int]) -> list[str]:
    errors = []
    if list(rec.keys()) != NEXT_TOKEN_KEYS:
        errors.append(f"key-order: {list(rec.keys())}")
    if rec.get("type") != "token_view":
        errors.append(f"type: {rec.get('type')}")
    if rec.get("op") != "next-token":
        errors.append(f"op: {rec.get('op')}")
    if rec.get("pattern_id") != pid:
        errors.append(f"pattern_id: {rec.get('pattern_id')} != {pid}")
    if rec.get("pattern") != pattern:
        errors.append(f"pattern: {rec.get('pattern')} != {pattern}")
    hist = rec.get("next_symbol_histogram", {})
    keys = [int(k) for k in hist.keys()]
    if keys != sorted(keys):
        errors.append("histogram keys not ascending numeric token id")
    if TERM in keys:
        errors.append("TERM leaked into histogram")
    if not all(k == SEP or 0 <= k < SEP for k in keys):
        errors.append("histogram key out of content/SEP range")
    if sum(hist.values()) != rec.get("raw_support"):
        errors.append("sum(hist) != raw_support")
    if rec.get("content_support", -1) + rec.get("sep_count", -1) != rec.get("raw_support"):
        errors.append("content_support + sep_count != raw_support")
    if rec.get("sep_count") != hist.get(str(SEP), 0):
        errors.append("sep_count != histogram[SEP]")
    if rec.get("vocab_size") != 100278:
        errors.append(f"vocab_size: {rec.get('vocab_size')}")
    return errors


def check_expected(rec: dict, exp: dict) -> list[str]:
    errors = []
    hist = hist_int(rec.get("next_symbol_histogram", {}))
    if rec.get("status") != exp["status"]:
        errors.append(f"status {rec.get('status')} != {exp['status']}")
    if rec.get("raw_support") != exp["raw_support"]:
        errors.append(f"raw_support {rec.get('raw_support')} != {exp['raw_support']}")
    if rec.get("content_support") != exp["content_support"]:
        errors.append("content_support mismatch")
    if rec.get("sep_count") != exp["sep_count"]:
        errors.append("sep_count mismatch")
    if hist != exp["histogram"]:
        errors.append(f"histogram mismatch {hist} != {exp['histogram']}")
    return errors


def run_xsa(xsa: Path, args: list[str], out_prefix: Path, timeout: int) -> dict:
    cmd = [str(xsa)] + args
    t0 = time.time()
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    wall = time.time() - t0
    out_prefix.with_suffix(".stdout").write_text(proc.stdout)
    out_prefix.with_suffix(".stderr").write_text(proc.stderr)
    opens, stats = parse_journal(proc.stderr)
    return {
        "command": cmd,
        "returncode": proc.returncode,
        "wall_sec": wall,
        "stdout_path": str(out_prefix.with_suffix(".stdout")),
        "stderr_path": str(out_prefix.with_suffix(".stderr")),
        "journal_open": opens,
        "journal_stats": stats,
        "records": [json.loads(line) for line in proc.stdout.splitlines()
                    if line.strip()] if proc.returncode == 0 else [],
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


def load_patterns(path: Path) -> list[list[int]]:
    pats = []
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        value = json.loads(line)
        pats.append([int(t) for t in value])
    return pats


def check_batch(run: dict, patterns: list[list[int]], expected: dict,
                stage: str) -> tuple[list[dict], list[str], list[str]]:
    errors = []
    if run["returncode"] != 0:
        raise ExperimentError(f"{stage} batch failed rc={run['returncode']}: "
                              f"{run['stderr'][-2000:]}")
    recs = run["records"]
    if len(recs) != len(patterns):
        raise ExperimentError(f"{stage}: {len(recs)} records for {len(patterns)} patterns")
    if len(run["journal_open"]) != 1:
        errors.append(f"{stage}: expected 1 TOKEN_VIEW_OPEN, got {len(run['journal_open'])}")
    if len(run["journal_stats"]) != 1:
        errors.append(f"{stage}: expected 1 TOKEN_VIEW_STATS, got {len(run['journal_stats'])}")
    rows = []
    for pid, (rec, pat) in enumerate(zip(recs, patterns)):
        key = tuple(pat)
        exp = expected.get(key)
        if exp is None:
            errors.append(f"{stage} pid={pid}: no frozen expectation for {pat}")
            continue
        schema_errs = check_schema(rec, pid, pat)
        parity_errs = check_expected(rec, exp)
        errors.extend(f"{stage} pid={pid}: {e}" for e in schema_errs + parity_errs)
        summary = archive_token_field_summary(rec)
        rows.append({
            "pattern_id": pid,
            "depth": len(pat),
            "pattern": pat,
            "expected_source": exp["source"],
            "status": rec["status"],
            "raw_support": rec["raw_support"],
            "content_support": rec["content_support"],
            "sep_count": rec["sep_count"],
            "sep_explicit": ("100278" in rec["next_symbol_histogram"]),
            "term_absent": ("100279" not in rec["next_symbol_histogram"]),
            "accounting_ok": (rec["content_support"] + rec["sep_count"]
                              == rec["raw_support"]
                              == sum(rec["next_symbol_histogram"].values())),
            "schema_ok": not schema_errs,
            "oracle_match": not parity_errs,
            "byte_spelling_len": rec["byte_spelling_len"],
            "byte_interval_width": rec["byte_interval_width"],
            "rows_located": rec["rows_located"],
            "lf_steps": rec["lf_steps"],
            "max_lf_steps": rec["max_lf_steps"],
            "rejected_start": rec["rejected_start"],
            "rejected_end": rec["rejected_end"],
            "rejected_token_mismatch": rec["rejected_token_mismatch"],
            "rejected_cross_doc": rec["rejected_cross_doc"],
            "rejected_out_of_range": rec["rejected_out_of_range"],
            "sidecar_rank_calls": rec["sidecar_rank_calls"],
            "sidecar_token_reads": rec["sidecar_token_reads"],
            "query_us_cold": rec["query_us_cold"],
            "query_us_warm": rec["query_us_warm"],
            "next_symbol_histogram": rec["next_symbol_histogram"],
            "archive_token_field_summary": summary,
        })
    return rows, errors, recs


def answer_fields(rec: dict) -> dict:
    return {k: v for k, v in rec.items() if k not in TIMING_KEYS}


def run_batch(xsa: Path, container: str, manifest: Path, patterns_file: Path,
              out_prefix: Path, budget: int, repeat: int, timeout: int) -> dict:
    args = [
        "token-view", "--container", container,
        "--tokenizer-sidecar", str(manifest),
        "--patterns", str(patterns_file),
        "--patterns-format", "jsonl", "--op", "next-token",
        "--exact-budget", str(budget), "-j", "1",
    ]
    if repeat > 1:
        args += ["--repeat", str(repeat)]
    return run_xsa(xsa, args, out_prefix, timeout)


def stage_a3(xsa: Path, out_dir: Path, expected: dict) -> dict:
    a3m = json.loads(A3_T1_MANIFEST.read_text())
    container = a3m["container"]["path"]
    patterns_file = out_dir / "patterns_a3.jsonl"
    patterns = load_patterns(patterns_file)
    errors = []
    # Predeclared inputs must all have frozen expectations (no invented patterns).
    for p in patterns:
        if tuple(p) not in expected:
            raise ExperimentError(f"A3 predeclared pattern lacks frozen expectation: {p}")

    run1 = run_batch(xsa, container, A3_T1_MANIFEST, patterns_file,
                     out_dir / "a3_next_token", budget=10000, repeat=1, timeout=300)
    rows1, err1, recs1 = check_batch(run1, patterns, expected, "a3")
    errors += err1
    run2 = run_batch(xsa, container, A3_T1_MANIFEST, patterns_file,
                     out_dir / "a3_next_token_repeat", budget=10000, repeat=1, timeout=300)
    rows2, err2, recs2 = check_batch(run2, patterns, expected, "a3-repeat")
    errors += err2
    det_equal = [answer_fields(r) for r in recs1] == [answer_fields(r) for r in recs2]
    if not det_equal:
        errors.append("a3 jsonl batch answers are not deterministic across runs")

    # Byte-span query demo: token context -> exact boundary-filtered occurrences
    # with [pos, end), doc_id, token indices, next symbol.
    span_pf = out_dir / "a3_span_demo.jsonl"
    span_pat = [2, 362, 26038]
    span_pf.write_text(json.dumps(span_pat, separators=(",", ":")) + "\n")
    span_run = run_xsa(xsa, [
        "token-view", "--container", container,
        "--tokenizer-sidecar", str(A3_T1_MANIFEST),
        "--patterns", str(span_pf), "--patterns-format", "jsonl",
        "--op", "query",
    ], out_dir / "a3_query_spans", 300)
    span_rec = span_run["records"][0] if span_run["returncode"] == 0 else None
    if span_rec is None:
        errors.append(f"a3 query span demo failed: {span_run['stderr'][-500:]}")
    else:
        exp = expected[tuple(span_pat)]
        if (span_rec["pattern"] != span_pat
                or span_rec["raw_support"] != exp["raw_support"]
                or span_rec["taken"] != span_rec["raw_support"]
                or span_rec["truncated"] is not False):
            errors.append("a3 query span demo record mismatch")
        for o in span_rec["occurrences"]:
            if o["end"] - o["pos"] != span_rec["byte_spelling_len"]:
                errors.append(f"a3 query span length mismatch: {o}")

    # Named exact-budget refusal (never sampling/truncation) and equal-budget pass.
    probe_pf = out_dir / "a3_framing_probe_jsonl.jsonl"
    probe_pat = [218]
    probe_pf.write_text(json.dumps(probe_pat, separators=(",", ":")) + "\n")
    budget_refusal = run_xsa(xsa, [
        "token-view", "--container", container,
        "--tokenizer-sidecar", str(A3_T1_MANIFEST),
        "--patterns", str(probe_pf), "--patterns-format", "jsonl",
        "--op", "next-token", "--exact-budget", "10",
    ], out_dir / "a3_exact_budget_refusal", 300)
    refusal_ok = (budget_refusal["returncode"] != 0
                  and "EXACT_BUDGET_EXCEEDED" in budget_refusal["stderr"]
                  and "byte_interval_width=2208" in budget_refusal["stderr"]
                  and '"type":"token_view"' not in budget_refusal["stdout"])
    if not refusal_ok:
        errors.append("a3 exact-budget refusal did not fail closed by name")

    # Fail-closed JSONL batch: one invalid token line rejects the whole batch
    # during one-time startup validation, before any output record.
    bad_pf = out_dir / "a3_bad_batch.jsonl"
    bad_pf.write_text("[2,362,26038]\n[100278]\n[2,3277,3021]\n")
    bad_run = run_xsa(xsa, [
        "token-view", "--container", container,
        "--tokenizer-sidecar", str(A3_T1_MANIFEST),
        "--patterns", str(bad_pf), "--patterns-format", "jsonl",
        "--op", "next-token",
    ], out_dir / "a3_bad_batch", 300)
    bad_ok = (bad_run["returncode"] != 0
              and "INVALID_PATTERN" in bad_run["stderr"]
              and '"type":"token_view"' not in bad_run["stdout"])
    if not bad_ok:
        errors.append("a3 invalid-pattern JSONL batch did not fail closed")

    cost = cost_summary(rows1, run1, repeat=1)
    return {
        "stage": "a3",
        "container": container,
        "tier1_manifest": str(A3_T1_MANIFEST),
        "patterns_file": str(patterns_file),
        "patterns_file_sha256": sha256_file(patterns_file),
        "patterns": len(patterns),
        "all_match": not errors,
        "errors": errors,
        "schema_version": "sxgc-arch-b-token-view-next-token-schema-v1",
        "batch_semantics": {
            "token_view_open_lines": len(run1["journal_open"]),
            "token_view_stats_lines": len(run1["journal_stats"]),
            "startup_validation_once_per_batch": len(run1["journal_open"]) == 1,
            "one_object_per_input": len(recs1) == len(patterns),
            "deterministic_answer_across_runs": det_equal,
            "pattern_id_is_input_index": all(
                r["pattern_id"] == i for i, r in enumerate(recs1)),
            "pattern_preserved": all(r["pattern"] == p
                                     for r, p in zip(recs1, patterns)),
            "term_absent_all": all(
                "100279" not in r["next_symbol_histogram"] for r in recs1),
            "sep_accounted_all": all(
                r["sep_count"] == r["next_symbol_histogram"].get("100278", 0)
                and r["raw_support"] == sum(r["next_symbol_histogram"].values())
                for r in recs1),
            "full_histogram_schema_all": all(r["schema_ok"] for r in rows1),
        },
        "cost": cost,
        "command": run1["command"],
        "repeat_command": run2["command"],
        "journal_open": run1["journal_open"][0] if run1["journal_open"] else {},
        "journal_stats": run1["journal_stats"][0] if run1["journal_stats"] else {},
        "comparisons": rows1,
        "byte_span_demo": {
            "command": span_run["command"],
            "returncode": span_run["returncode"],
            "record": span_rec,
        },
        "exact_budget_refusal": {
            "command": budget_refusal["command"],
            "returncode": budget_refusal["returncode"],
            "passed": refusal_ok,
            "stdout_len": len(budget_refusal["stdout"]),
            "stderr_tail": budget_refusal["stderr"][-400:],
        },
        "batch_fail_closed": {
            "command": bad_run["command"],
            "returncode": bad_run["returncode"],
            "passed": bad_ok,
            "stdout_len": len(bad_run["stdout"]),
            "stderr_tail": bad_run["stderr"][-400:],
        },
    }


def stage_a10_depth16(xsa: Path, out_dir: Path, expected: dict) -> dict:
    a10m = json.loads(A10_T1_MANIFEST.read_text())
    container = a10m["container"]["path"]
    patterns_file = out_dir / "patterns_a10_depth16.jsonl"
    patterns = load_patterns(patterns_file)
    errors = []
    for p in patterns:
        if tuple(p) not in expected:
            raise ExperimentError(f"A10 predeclared pattern lacks frozen expectation: {p}")

    # Batch run with --repeat 2: xsa asserts deterministic answers internally
    # and records cold/warm latency in one startup validation.
    run = run_batch(xsa, container, A10_T1_MANIFEST, patterns_file,
                    out_dir / "a10_depth16_next_token", budget=20000,
                    repeat=2, timeout=1800)
    rows, errs, recs = check_batch(run, patterns, expected, "a10_depth16")
    errors += errs
    if not all(r["query_us_warm"] >= 0 for r in rows):
        errors.append("missing warm latency measurements")

    # Depth 1..16 coverage assertion.
    depths = sorted({r["depth"] for r in rows})
    if depths != list(range(1, 17)):
        errors.append(f"depth coverage {depths} != 1..16")

    # Byte-span / SEP query demo: context ending at document content_end.
    span_pf = out_dir / "a10_span_demo.jsonl"
    span_pat = [60, 30058]
    span_pf.write_text(json.dumps(span_pat, separators=(",", ":")) + "\n")
    span_run = run_xsa(xsa, [
        "token-view", "--container", container,
        "--tokenizer-sidecar", str(A10_T1_MANIFEST),
        "--patterns", str(span_pf), "--patterns-format", "jsonl",
        "--op", "query",
    ], out_dir / "a10_query_spans", 600)
    span_rec = span_run["records"][0] if span_run["returncode"] == 0 else None
    if span_rec is None:
        errors.append(f"a10 query span demo failed: {span_run['stderr'][-500:]}")
    else:
        exp = expected[tuple(span_pat)]
        if (span_rec["raw_support"] != exp["raw_support"]
                or span_rec["sep_count"] != exp["sep_count"]
                or span_rec["taken"] != span_rec["raw_support"]):
            errors.append("a10 query span demo record mismatch")
        for o in span_rec["occurrences"]:
            if o["end"] - o["pos"] != span_rec["byte_spelling_len"]:
                errors.append(f"a10 query span length mismatch: {o}")
            if o["end_is_doc_end"] and o["next_symbol"] != SEP:
                errors.append(f"a10 doc-end occurrence next_symbol != SEP: {o}")

    # Named exact-budget refusal on the depth-1 pattern (byte width 17 > 10).
    budget_pf = out_dir / "a10_budget_demo.jsonl"
    budget_pf.write_text(json.dumps([84057], separators=(",", ":")) + "\n")
    budget_run = run_xsa(xsa, [
        "token-view", "--container", container,
        "--tokenizer-sidecar", str(A10_T1_MANIFEST),
        "--patterns", str(budget_pf), "--patterns-format", "jsonl",
        "--op", "next-token", "--exact-budget", "10",
    ], out_dir / "a10_exact_budget_refusal", 600)
    refusal_ok = (budget_run["returncode"] != 0
                  and "EXACT_BUDGET_EXCEEDED" in budget_run["stderr"]
                  and "byte_interval_width=17" in budget_run["stderr"]
                  and '"type":"token_view"' not in budget_run["stdout"])
    if not refusal_ok:
        errors.append("a10 exact-budget refusal did not fail closed by name")

    cost = cost_summary(rows, run, repeat=2)
    return {
        "stage": "a10_depth16",
        "container": container,
        "tier1_manifest": str(A10_T1_MANIFEST),
        "patterns_file": str(patterns_file),
        "patterns_file_sha256": sha256_file(patterns_file),
        "patterns": len(patterns),
        "depths_covered": depths,
        "all_match": not errors,
        "errors": errors,
        "schema_version": "sxgc-arch-b-token-view-next-token-schema-v1",
        "batch_semantics": {
            "token_view_open_lines": len(run["journal_open"]),
            "token_view_stats_lines": len(run["journal_stats"]),
            "startup_validation_once_per_batch": len(run["journal_open"]) == 1,
            "one_object_per_input": len(recs) == len(patterns),
            "deterministic_answer_repeat2": True,
            "pattern_id_is_input_index": all(
                r["pattern_id"] == i for i, r in enumerate(recs)),
            "pattern_preserved": all(r["pattern"] == p
                                     for r, p in zip(recs, patterns)),
            "term_absent_all": all(
                "100279" not in r["next_symbol_histogram"] for r in recs),
            "sep_accounted_all": all(
                r["sep_count"] == r["next_symbol_histogram"].get("100278", 0)
                and r["raw_support"] == sum(r["next_symbol_histogram"].values())
                for r in recs),
            "full_histogram_schema_all": all(r["schema_ok"] for r in rows),
        },
        "cost": cost,
        "command": run["command"],
        "journal_open": run["journal_open"][0] if run["journal_open"] else {},
        "journal_stats": run["journal_stats"][0] if run["journal_stats"] else {},
        "comparisons": rows,
        "byte_span_demo": {
            "command": span_run["command"],
            "returncode": span_run["returncode"],
            "record": span_rec,
        },
        "exact_budget_refusal": {
            "command": budget_run["command"],
            "returncode": budget_run["returncode"],
            "passed": refusal_ok,
            "stdout_len": len(budget_run["stdout"]),
            "stderr_tail": budget_run["stderr"][-400:],
        },
    }


def cost_summary(rows: list[dict], run: dict, repeat: int) -> dict:
    cold = [float(r["query_us_cold"]) for r in rows]
    warm = [float(r["query_us_warm"]) for r in rows]
    widths = [int(r["byte_interval_width"]) for r in rows]
    lf = [int(r["lf_steps"]) for r in rows]
    by_depth = {}
    for r in rows:
        by_depth.setdefault(str(r["depth"]), []).append(r)
    depth_table = {}
    for d, rs in sorted(by_depth.items(), key=lambda kv: int(kv[0])):
        depth_table[d] = {
            "n": len(rs),
            "statuses": [r["status"] for r in rs],
            "width_sum": sum(int(r["byte_interval_width"]) for r in rs),
            "width_max": max(int(r["byte_interval_width"]) for r in rs),
            "lf_steps_sum": sum(int(r["lf_steps"]) for r in rs),
            "cold_us": [r["query_us_cold"] for r in rs],
            "warm_us": [r["query_us_warm"] for r in rs],
            "histogram_sizes": [len(r["next_symbol_histogram"]) for r in rs],
        }
    s = sorted(cold)
    def pct(vals, p):
        if not vals:
            return 0.0
        k = max(0, min(len(vals) - 1, int(round((p / 100.0) * (len(vals) - 1)))))
        return float(vals[k])
    return {
        "patterns": len(rows),
        "repeat": repeat,
        "wall_sec": run["wall_sec"],
        "startup_ms": float(run["journal_open"][0]["startup_ms"]) if run["journal_open"] else None,
        "sidecar_validation_ms": float(run["journal_open"][0]["sidecar_validation_ms"]) if run["journal_open"] else None,
        "vocab_load_ms": float(run["journal_open"][0]["vocab_load_ms"]) if run["journal_open"] else None,
        "index_build_ms": float(run["journal_open"][0]["index_build_ms"]) if run["journal_open"] else None,
        "query_total_ms": float(run["journal_stats"][0]["query_total_ms"]) if run["journal_stats"] else None,
        "max_rss_kb": int(run["journal_stats"][0]["max_rss_kb"]) if run["journal_stats"] else None,
        "open_fds": int(run["journal_stats"][0]["open_fds"]) if run["journal_stats"] else None,
        "latency_cold_us": {
            "n": len(s),
            "mean": sum(s) / len(s) if s else 0.0,
            "median": s[len(s) // 2] if s else 0.0,
            "p95": pct(s, 95),
            "max": max(s) if s else 0.0,
        },
        "latency_warm_us": {
            "n": len(warm),
            "mean": sum(warm) / len(warm) if warm else 0.0,
            "median": sorted(warm)[len(warm) // 2] if warm else 0.0,
            "max": max(warm) if warm else 0.0,
        },
        "byte_interval_width_sum": sum(widths),
        "byte_interval_width_max": max(widths) if widths else 0,
        "lf_steps_sum": sum(lf),
        "histogram_size_max": max((len(r["next_symbol_histogram"]) for r in rows), default=0),
        "by_depth": depth_table,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("xsa", type=Path)
    ap.add_argument("--out", type=Path, default=W67_DIR)
    args = ap.parse_args()
    xsa = args.xsa.resolve()
    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    load_before = Path("/proc/loadavg").read_text().strip()
    frozen = verify_frozen()
    snap_paths = snapshot_paths()
    snap_before = stat_snapshot(snap_paths)
    expected_a3 = build_a3_expected()
    expected_a10 = build_a10_expected()

    a3 = stage_a3(xsa, out_dir, expected_a3)
    a10 = stage_a10_depth16(xsa, out_dir, expected_a10)

    snap_after = stat_snapshot(snap_paths)
    changed = [p for p in snap_before if snap_before[p] != snap_after.get(p)]
    load_after = Path("/proc/loadavg").read_text().strip()

    result = {
        "schema": "sxgc-w67-token-field-experiment-v1",
        "created_unix": int(time.time()),
        "description": (
            "xsa-native token-field experiment: tokenizer-sidecar-driven token "
            "context -> byte spelling/span -> boundary-filtered exact query -> "
            "exact next-token histogram/support via `xsa token-view`. "
            "No host model/adapter gate/G4/serving claim."),
        "xsa_binary": str(xsa),
        "xsa_binary_sha256": sha256_file(xsa),
        "head_commit": subprocess.run(
            ["git", "-C", str(HERE.parent), "rev-parse", "HEAD"],
            capture_output=True, text=True).stdout.strip(),
        "loadavg_before": load_before,
        "loadavg_after": load_after,
        "frozen_hashes_verified": frozen,
        "stages": {"a3": a3, "a10_depth16": a10},
        "no_mutation": {
            "checked_paths": len(snap_before),
            "changed_paths": changed,
            "passed": not changed,
        },
        "all_pass": a3["all_match"] and a10["all_match"] and not changed,
    }
    res_path = out_dir / "experiment_result.json"
    res_path.write_text(json.dumps(result, indent=1) + "\n")
    print(f"W67 token-field experiment: a3 all_match={a3['all_match']} "
          f"({a3['patterns']} patterns) a10_depth16 all_match={a10['all_match']} "
          f"({a10['patterns']} patterns, depths {a10['depths_covered'][0]}.."
          f"{a10['depths_covered'][-1]}) no_mutation={not changed}")
    if not result["all_pass"]:
        for stage in (a3, a10):
            for e in stage["errors"]:
                print(f"ERROR {stage['stage']}: {e}", file=sys.stderr)
        return 1
    print(f"wrote {res_path}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ExperimentError as e:
        print(f"EXPERIMENT ERROR: {e}", file=sys.stderr)
        sys.exit(2)
