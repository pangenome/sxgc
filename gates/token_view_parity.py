#!/usr/bin/env python3
"""Architecture B token-space view parity and cost gate (A3 first, then A10).

Usage:
  token_view_parity.py XSA --out DIR [--stage all|a3|a10] [--warm]

Compares `xsa token-view --op next-token` against the frozen Tier-2 oracle
outputs (read-only) on the accepted A3 and A10 assets, runs fail-closed refusal
checks, records cost metrics, and asserts no accepted Tier-2/Tier-1/container
file was modified (stat snapshot; Tier-2 shards are never re-hashed here).
Any mismatch or refusal failure exits nonzero and stops before the next stage.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RECEIPT_DIR = HERE / "receipts" / "architecture-b"

A3_T1_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a3/manifest.json")
A3_T2_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tier2_a3_reference/manifest.json")
A10_T1_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a10/manifest.json")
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
A3_FRAMING_PROBE = RECEIPT_DIR / "a3_framing_probe_v1.json"
A10_DEPTH_SAMPLE = RECEIPT_DIR / "a10_depth_sample_v1.json"

FROZEN_SHA = {
    str(A3_T1_MANIFEST): "db74eee6296bc7511d753141bee117252dedc2837c68e129fe9be6dba1a8e5ec",
    str(A10_T1_MANIFEST): "15cf7a5c5df4cb91af4180360f2be2d3cf5c9fd7333366fc330c1fea3f726534",
    str(A3_T2_MANIFEST): "9f36f27a27cfa08fb4b8e4df562fb7273dfa9b205a4938816dedc3cc30cb53a7",
    str(A10_T2_MANIFEST): "1da7abfcc10f21796b3598dd651bc32b58745523147b6c89990bbcf6ff05dac7",
    str(CANONICAL_VECTORS): "a6d67953bd8da8e361e9e16c9e4c6ef5fcb80ba07c9626929818ce09db11a460",
    str(QUERY_EVAL_REPORT): "9f0f1a0e8902b50eb1ef7c8e11ce492a938c2d5c57da8a805ab974fdef787884",
    str(A10_ORACLE_JSONL): "df3aacd2b5b815f5bdaa6275f80dae4e4398f015c5218334cd3171d4ab1413f0",
    str(TOKENIZER_JSON): "18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300",
}


class GateError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(16 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_frozen_hashes() -> list[dict]:
    out = []
    for path, want in FROZEN_SHA.items():
        p = Path(path)
        if not p.exists():
            raise GateError(f"frozen asset missing: {p}")
        got = sha256_file(p)
        if got != want:
            raise GateError(
                f"frozen asset sha256 mismatch: {p} got {got} expected {want}")
        out.append({"path": str(p), "sha256": got})
    return out


def hist_int(raw: dict) -> dict[int, int]:
    return {int(k): int(v) for k, v in raw.items()}


def snapshot_paths() -> list[Path]:
    paths = [
        A3_T1_MANIFEST, A10_T1_MANIFEST, A3_T2_MANIFEST, A10_T2_MANIFEST,
        CANONICAL_VECTORS, QUERY_EVAL_REPORT, A10_ORACLE_JSONL, TOKENIZER_JSON,
        A3_FRAMING_PROBE, A10_DEPTH_SAMPLE,
    ]
    for mp in (A3_T2_MANIFEST, A10_T2_MANIFEST):
        m = json.loads(mp.read_text())
        for rec in m.get("files", {}).values():
            if isinstance(rec, dict) and "path" in rec:
                paths.append(Path(rec["path"]))
        for shard in m.get("shards", []):
            for rec in shard.get("files", {}).values():
                if isinstance(rec, dict) and "path" in rec:
                    paths.append(Path(rec["path"]))
    # dedupe stable order
    seen, out = set(), []
    for p in paths:
        if str(p) not in seen and p.exists():
            seen.add(str(p))
            out.append(p)
    return out


def stat_snapshot(paths: list[Path]) -> dict:
    snap = {}
    for p in paths:
        st = p.stat()
        snap[str(p)] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns}
    return snap


def parse_kv_line(line: str) -> dict:
    out = {}
    for tok in line.split()[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def parse_journal(stderr: str) -> tuple[dict, dict]:
    open_rec, stats_rec = {}, {}
    for line in stderr.splitlines():
        if line.startswith("TOKEN_VIEW_OPEN "):
            open_rec = parse_kv_line(line)
        elif line.startswith("TOKEN_VIEW_STATS "):
            stats_rec = parse_kv_line(line)
    return open_rec, stats_rec


def run_token_view(xsa: Path, container: Path, manifest: Path, patterns: list[list[int]],
                   patterns_file: Path, budget: int, repeat: int, timeout: int) -> dict:
    patterns_file.write_text("".join(" ".join(map(str, p)) + "\n" for p in patterns))
    cmd = [
        str(xsa), "token-view",
        "--container", str(container),
        "--tokenizer-sidecar", str(manifest),
        "--patterns", str(patterns_file),
        "--op", "next-token",
        "--exact-budget", str(budget),
        "-j", "1",
    ]
    if repeat > 1:
        cmd += ["--repeat", str(repeat)]
    t0 = time.time()
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    wall = time.time() - t0
    if proc.returncode != 0:
        raise GateError(
            f"xsa token-view failed rc={proc.returncode} cmd={' '.join(cmd)}\n"
            f"stderr:\n{proc.stderr[-4000:]}")
    recs = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    if len(recs) != len(patterns):
        raise GateError(
            f"token-view returned {len(recs)} records for {len(patterns)} patterns")
    open_rec, stats_rec = parse_journal(proc.stderr)
    return {
        "command": cmd,
        "wall_sec": wall,
        "records": recs,
        "journal_open": open_rec,
        "journal_stats": stats_rec,
        "stderr_tail": "\n".join(proc.stderr.splitlines()[-4:]),
    }


def compare_records(recs: list[dict], expected: dict[tuple[int, ...], dict],
                    patterns: list[list[int]], stage: str):
    errors = []
    rows = []
    if len(recs) != len(patterns):
        raise GateError(f"{stage}: record count {len(recs)} != patterns {len(patterns)}")
    for pid, (rec, pat) in enumerate(zip(recs, patterns)):
        key = tuple(pat)
        exp = expected.get(key)
        if exp is None:
            errors.append(f"{stage} pid={pid} unexpected pattern {list(key)}")
            continue
        hist = hist_int(rec.get("next_symbol_histogram", {}))
        checks = {
            "pattern_match": rec.get("pattern") == pat,
            "status": rec.get("status") == exp["status"],
            "raw_support": rec.get("raw_support") == exp["raw_support"],
            "histogram": hist == exp["histogram"],
            "sep_count": rec.get("sep_count") == exp["sep_count"],
            "content_support": rec.get("content_support") == exp["content_support"],
            "vocab_size": rec.get("vocab_size") == 100278,
            "hist_sum": sum(hist.values()) == rec.get("raw_support"),
            "no_term": 100279 not in hist,
            "hist_range": all(k == 100278 or 0 <= k < 100278 for k in hist),
            "accounting": (rec.get("content_support", -1) + rec.get("sep_count", -1)
                           == rec.get("raw_support")),
        }
        bad = [name for name, ok in checks.items() if not ok]
        if bad:
            errors.append(
                f"{stage} pid={pid} pattern={list(key)} failed {bad}: "
                f"got status={rec.get('status')} support={rec.get('raw_support')} "
                f"sep={rec.get('sep_count')} hist={hist}; "
                f"expected status={exp['status']} support={exp['raw_support']} "
                f"sep={exp['sep_count']} hist={exp['histogram']} source={exp['source']}")
        row = {
            "pattern_id": pid,
            "pattern": list(key),
            "depth": len(key),
            "expected_source": exp["source"],
            "match": not bad,
            "status": rec.get("status"),
            "raw_support": rec.get("raw_support"),
            "content_support": rec.get("content_support"),
            "sep_count": rec.get("sep_count"),
            "histogram_size": len(hist),
            "byte_interval_width": rec.get("byte_interval_width"),
            "rows_located": rec.get("rows_located"),
            "lf_steps": rec.get("lf_steps"),
            "rejected_start": rec.get("rejected_start"),
            "rejected_end": rec.get("rejected_end"),
            "rejected_token_mismatch": rec.get("rejected_token_mismatch"),
            "rejected_cross_doc": rec.get("rejected_cross_doc"),
            "rejected_out_of_range": rec.get("rejected_out_of_range"),
            "sidecar_rank_calls": rec.get("sidecar_rank_calls"),
            "sidecar_token_reads": rec.get("sidecar_token_reads"),
            "query_us_cold": rec.get("query_us_cold"),
            "query_us_warm": rec.get("query_us_warm"),
        }
        rows.append(row)
    return rows, errors


def pct(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    k = int(round((p / 100.0) * (len(sorted_vals) - 1)))
    k = max(0, min(len(sorted_vals) - 1, k))
    return float(sorted_vals[k])


def latency_summary(vals: list[float]) -> dict:
    if not vals:
        return {"n": 0, "mean": 0.0, "median": 0.0, "p95": 0.0, "max": 0.0}
    s = sorted(vals)
    return {
        "n": len(s),
        "mean": sum(s) / len(s),
        "median": statistics.median(s),
        "p95": pct(s, 95),
        "max": max(s),
    }


def cost_summary(rows: list[dict]) -> dict:
    cold = [float(r["query_us_cold"] or 0) for r in rows]
    warm = [float(r["query_us_warm"] or 0) for r in rows]
    widths = [int(r["byte_interval_width"] or 0) for r in rows]
    lf = [int(r["lf_steps"] or 0) for r in rows]
    sizes = [int(r["histogram_size"] or 0) for r in rows]
    by_depth: dict[str, dict] = {}
    for r in rows:
        d = str(r["depth"])
        bucket = by_depth.setdefault(d, {
            "n": 0, "status_counts": {}, "width_sum": 0, "lf_steps_sum": 0,
            "cold_us": [], "histogram_sizes": [],
        })
        bucket["n"] += 1
        bucket["status_counts"][r["status"]] = bucket["status_counts"].get(r["status"], 0) + 1
        bucket["width_sum"] += int(r["byte_interval_width"] or 0)
        bucket["lf_steps_sum"] += int(r["lf_steps"] or 0)
        bucket["cold_us"].append(float(r["query_us_cold"] or 0))
        bucket["histogram_sizes"].append(int(r["histogram_size"] or 0))
    depth_out = {}
    for d, b in sorted(by_depth.items(), key=lambda kv: int(kv[0])):
        depth_out[d] = {
            "n": b["n"],
            "status_counts": b["status_counts"],
            "width_sum": b["width_sum"],
            "lf_steps_sum": b["lf_steps_sum"],
            "latency_cold_us": latency_summary(b["cold_us"]),
            "histogram_size_max": max(b["histogram_sizes"]) if b["histogram_sizes"] else 0,
        }
    return {
        "latency_cold_us": latency_summary(cold),
        "latency_warm_us": latency_summary(warm),
        "byte_interval_width_sum": sum(widths),
        "byte_interval_width_max": max(widths) if widths else 0,
        "lf_steps_sum": sum(lf),
        "lf_steps_max": max(lf) if lf else 0,
        "histogram_size_max": max(sizes) if sizes else 0,
        "histogram_size_mean": (sum(sizes) / len(sizes)) if sizes else 0.0,
        "by_depth": depth_out,
    }


def build_a3_expected() -> tuple[dict[tuple[int, ...], dict], list[str]]:
    report = json.loads(QUERY_EVAL_REPORT.read_text())
    canon = json.loads(CANONICAL_VECTORS.read_text())
    expected: dict[tuple[int, ...], dict] = {}
    notes = []
    for r in report["a3"]["sample_results"]:
        if not r.get("match_reference", False):
            raise GateError(f"A3 accepted report sample not match_reference: {r.get('pattern')}")
        pat = tuple(int(t) for t in r["pattern"])
        lz = r["lazy"]
        hist = hist_int(lz["next_symbol_histogram"])
        expected[pat] = {
            "status": lz["status"],
            "raw_support": int(lz["support"]),
            "histogram": hist,
            "sep_count": hist.get(100278, 0),
            "content_support": int(lz["support"]) - hist.get(100278, 0),
            "source": "tier2_query_eval_report.a3.sample_results",
        }
    # Extra frozen-oracle framing probe (0x1E token).
    probe = json.loads(A3_FRAMING_PROBE.read_text())
    for e in probe["entries"]:
        pat = tuple(int(t) for t in e["pattern"])
        hist = hist_int(e["expected_histogram_raw"])
        rec = {
            "status": e["expected_status"],
            "raw_support": int(e["expected_raw_support"]),
            "histogram": hist,
            "sep_count": int(e["expected_sep_count"]),
            "content_support": int(e["expected_content_support"]),
            "source": "a3_framing_probe_v1.json (frozen oracle)",
        }
        if pat in expected and expected[pat] != rec:
            raise GateError(f"A3 probe disagrees with report for {pat}")
        expected[pat] = rec
    # Canonical vectors must agree with the accepted report/oracle.
    for v in canon["a3_token_vectors"]:
        pat = tuple(int(t) for t in v["pattern"])
        hist = hist_int(v["next_symbol_histogram_raw"])
        if pat not in expected:
            expected[pat] = {
                "status": v["expected_status"],
                "raw_support": int(v["expected_raw_support"]),
                "histogram": hist,
                "sep_count": int(v["sep_count"]),
                "content_support": int(v["content_support"]),
                "source": "canonical_oracle_vectors_v1.json",
            }
        exp = expected[pat]
        if (exp["status"] != v["expected_status"]
                or exp["raw_support"] != int(v["expected_raw_support"])
                or exp["histogram"] != hist
                or exp["sep_count"] != int(v["sep_count"])
                or exp["content_support"] != int(v["content_support"])):
            raise GateError(f"A3 canonical vector disagrees with report for {pat}")
    notes.append(f"A3 expected patterns: {len(expected)}")
    return expected, notes


def build_a10_expected() -> tuple[dict[tuple[int, ...], dict], list[str]]:
    canon = json.loads(CANONICAL_VECTORS.read_text())
    report = json.loads(QUERY_EVAL_REPORT.read_text())
    sample = json.loads(A10_DEPTH_SAMPLE.read_text())
    expected: dict[tuple[int, ...], dict] = {}
    notes = []
    for line in A10_ORACLE_JSONL.read_text().splitlines():
        if not line.strip():
            continue
        o = json.loads(line)
        pat = tuple(int(t) for t in o["pattern"])
        hist = hist_int(o["histogram"])
        support = int(o["support"])
        status = "OFF_CORPUS" if support == 0 else ("FORCED" if len(hist) == 1 else "FORK")
        if sum(hist.values()) != support:
            raise GateError(f"A10 oracle histogram sum mismatch for {pat}")
        expected[pat] = {
            "status": status,
            "raw_support": support,
            "histogram": hist,
            "sep_count": hist.get(100278, 0),
            "content_support": support - hist.get(100278, 0),
            "source": "a10_pattern_oracle.jsonl (frozen C++ oracle)",
        }
    # Cross-check the accepted report status/support for the same 42 patterns.
    for r in report["a10"]["results"]:
        pat = tuple(int(t) for t in r["pattern"])
        exp = expected.get(pat)
        if exp is None:
            raise GateError(f"A10 report pattern not in oracle jsonl: {pat}")
        if r["status"] != exp["status"] or int(r["support"]) != exp["raw_support"]:
            raise GateError(
                f"A10 report/oracle disagreement for {pat}: report "
                f"{r['status']}/{r['support']} vs oracle {exp['status']}/{exp['raw_support']}")
    # Canonical vectors must agree with the oracle.
    for v in canon["a10_token_vectors"]:
        pat = tuple(int(t) for t in v["pattern"])
        hist = hist_int(v["next_symbol_histogram_raw"])
        exp = expected.get(pat)
        rec = {
            "status": v["expected_status"],
            "raw_support": int(v["expected_raw_support"]),
            "histogram": hist,
            "sep_count": int(v["sep_count"]),
            "content_support": int(v["content_support"]),
            "source": "canonical_oracle_vectors_v1.json",
        }
        if exp is None:
            expected[pat] = rec
        else:
            for field in ("status", "raw_support", "histogram", "sep_count", "content_support"):
                if exp[field] != rec[field]:
                    raise GateError(
                        f"A10 canonical vector disagrees with oracle for {pat} field {field}")
    # Pre-declared depth 1..16 stratified sample (frozen oracle expectations).
    for e in sample["entries"]:
        pat = tuple(int(t) for t in e["pattern"])
        hist = hist_int(e["expected_histogram_raw"])
        rec = {
            "status": e["expected_status"],
            "raw_support": int(e["expected_raw_support"]),
            "histogram": hist,
            "sep_count": int(e["expected_sep_count"]),
            "content_support": int(e["expected_content_support"]),
            "source": "a10_depth_sample_v1.json (frozen oracle)",
        }
        if rec["sep_count"] != hist.get(100278, 0) or \
                rec["content_support"] != rec["raw_support"] - rec["sep_count"]:
            raise GateError(f"A10 sample accounting mismatch for {pat}")
        if pat in expected:
            for field in ("status", "raw_support", "histogram", "sep_count", "content_support"):
                if expected[pat][field] != rec[field]:
                    raise GateError(f"A10 sample disagrees with oracle for {pat} field {field}")
        else:
            expected[pat] = rec
    notes.append(f"A10 expected patterns: {len(expected)} "
                 f"(42 accepted + depth sample union)")
    return expected, notes


def run_refusal(xsa: Path, args: list[str], must_contain: str, label: str,
                timeout: int = 120) -> dict:
    proc = subprocess.run([str(xsa)] + args, capture_output=True, text=True,
                          timeout=timeout)
    combined = (proc.stderr or "") + (proc.stdout or "")
    passed = (proc.returncode != 0
              and must_contain in combined
              and '"type":"token_view"' not in (proc.stdout or ""))
    return {
        "label": label,
        "command": [str(xsa)] + args,
        "returncode": proc.returncode,
        "must_contain": must_contain,
        "passed": passed,
        "stderr_tail": (proc.stderr or "")[-600:],
        "stdout_len": len(proc.stdout or ""),
    }


def refusal_checks(xsa: Path, tmpdir: Path, stage: str) -> list[dict]:
    out = []
    a3m = json.loads(A3_T1_MANIFEST.read_text())
    a3_container = Path(a3m["container"]["path"])
    a10m = json.loads(A10_T1_MANIFEST.read_text())
    a10_container = Path(a10m["container"]["path"])

    def pat_file(name: str, text: str) -> str:
        p = tmpdir / name
        p.write_text(text)
        return str(p)

    if stage == "a3":
        out.append(run_refusal(
            xsa,
            ["token-view", "--container", str(a3_container),
             "--tokenizer-sidecar", str(A3_T1_MANIFEST),
             "--patterns", pat_file("bad_token.ids", "100278\n"), "--op", "next-token"],
            "INVALID_PATTERN", "a3_invalid_pattern_sep_token"))
        out.append(run_refusal(
            xsa,
            ["token-view", "--container", str(a3_container),
             "--tokenizer-sidecar", str(A3_T1_MANIFEST),
             "--patterns", pat_file("empty_pattern.jsonl", "{\"pattern\":[]}\n"),
             "--patterns-format", "jsonl", "--op", "next-token"],
            "INVALID_PATTERN", "a3_invalid_pattern_empty"))
        out.append(run_refusal(
            xsa,
            ["token-view", "--container", str(a3_container),
             "--tokenizer-sidecar", str(A3_T1_MANIFEST),
             "--patterns", pat_file("oor_token.ids", "1000000\n"), "--op", "next-token"],
            "INVALID_PATTERN", "a3_invalid_pattern_out_of_vocab"))

        # Stale container sha256 in a temp copy of the manifest (accepted file
        # is never modified).
        stale = json.loads(A3_T1_MANIFEST.read_text())
        stale["container"]["sha256"] = "0" * 64
        stale_path = tmpdir / "a3_manifest_stale_container.json"
        stale_path.write_text(json.dumps(stale))
        out.append(run_refusal(
            xsa,
            ["token-view", "--container", str(a3_container),
             "--tokenizer-sidecar", str(stale_path),
             "--patterns", pat_file("ok.ids", "2 362 26038\n"), "--op", "next-token"],
            "sha256 mismatch", "a3_stale_container_sha"))

        # Wrong container pairing: A3 manifest with the A10 container.
        out.append(run_refusal(
            xsa,
            ["token-view", "--container", str(a10_container),
             "--tokenizer-sidecar", str(A3_T1_MANIFEST),
             "--patterns", pat_file("ok2.ids", "2 362 26038\n"), "--op", "next-token"],
            "container canonical path", "a3_manifest_wrong_container"))

    if stage == "a10":
        # Wrong policy name on the A10 manifest (temp copy; checksum covers
        # `files` only and is unchanged).
        wrong = json.loads(A10_T1_MANIFEST.read_text())
        wrong["framing_policy"]["name"] = "xsep_v1_flags1_last_partial_tail"
        wrong_path = tmpdir / "a10_manifest_wrong_policy.json"
        wrong_path.write_text(json.dumps(wrong))
        out.append(run_refusal(
            xsa,
            ["token-view", "--container", str(a10_container),
             "--tokenizer-sidecar", str(wrong_path),
             "--patterns", pat_file("ok_a10.ids", "220 3113 22627\n"), "--op", "next-token"],
            "A3 policy", "a10_wrong_policy_refused", timeout=180))

        # Missing XPM1 meta binding on A10.
        nometa = json.loads(A10_T1_MANIFEST.read_text())
        nometa["map"].pop("meta", None)
        nometa_path = tmpdir / "a10_manifest_no_meta.json"
        nometa_path.write_text(json.dumps(nometa))
        out.append(run_refusal(
            xsa,
            ["token-view", "--container", str(a10_container),
             "--tokenizer-sidecar", str(nometa_path),
             "--patterns", pat_file("ok_a10b.ids", "220 3113 22627\n"), "--op", "next-token"],
            "map.meta", "a10_missing_meta_refused", timeout=180))

        out.append(run_refusal(
            xsa,
            ["token-view", "--container", str(a10_container),
             "--tokenizer-sidecar", str(A10_T1_MANIFEST),
             "--patterns", pat_file("bad_a10.ids", "100278\n"), "--op", "next-token"],
            "INVALID_PATTERN", "a10_invalid_pattern_sep_token"))
    return out


def stage_a3(xsa: Path, out_dir: Path, frozen: list[dict], repeat: int = 1) -> dict:
    expected, notes = build_a3_expected()
    patterns = sorted(expected.keys(), key=lambda t: (len(t), t))
    a3m = json.loads(A3_T1_MANIFEST.read_text())
    container = Path(a3m["container"]["path"])
    run = run_token_view(
        xsa, container, A3_T1_MANIFEST, [list(p) for p in patterns],
        out_dir / "a3_patterns.ids", budget=10000, repeat=repeat, timeout=300)
    rows, errors = compare_records(run["records"], expected,
                                   [list(p) for p in patterns], "a3")
    tmpdir = out_dir / "refusal_inputs_a3"
    tmpdir.mkdir(parents=True, exist_ok=True)
    refusals = refusal_checks(xsa, tmpdir, "a3")
    refusal_failures = [r for r in refusals if not r["passed"]]
    result = {
        "schema": "sxgc-arch-b-token-view-parity-v1",
        "gate_id": "ARCH-B-TOKEN-VIEW-PARITY-A3",
        "stage": "a3",
        "created_unix": int(time.time()),
        "xsa_binary": str(xsa),
        "assets": {
            "tier1_manifest": str(A3_T1_MANIFEST),
            "tier1_manifest_sha256": FROZEN_SHA[str(A3_T1_MANIFEST)],
            "container": str(container),
            "container_sha256": a3m["container"]["sha256"],
            "frozen_sources_verified": frozen,
        },
        "comparisons": rows,
        "cost": {
            **cost_summary(rows),
            "wall_sec": run["wall_sec"],
            "journal_open": run["journal_open"],
            "journal_stats": run["journal_stats"],
            "threads": 1,
            "fanout_max_histogram_size": max(
                (r["histogram_size"] for r in rows), default=0),
            "baseline_reference": {
                "frozen_tier2_report_a3_latency": json.loads(
                    QUERY_EVAL_REPORT.read_text())["a3"]["latency"],
                "frozen_tier2_report_a3_lazy_load_sec": json.loads(
                    QUERY_EVAL_REPORT.read_text())["a3"]["lazy_load_sec"],
            },
        },
        "refusals": refusals,
        "notes": notes + [
            "Frozen Tier-2 oracle outputs compared read-only; no Tier-2 write/rebuild.",
            "Existing byte-space commands unchanged; token-view is additive.",
        ],
        "all_match": not errors and not refusal_failures,
        "errors": errors,
        "refusal_failures": refusal_failures,
    }
    return result


def stage_a10(xsa: Path, out_dir: Path, frozen: list[dict], repeat: int,
              warm: bool = False) -> dict:
    expected, notes = build_a10_expected()
    patterns = sorted(expected.keys(), key=lambda t: (len(t), t))
    a10m = json.loads(A10_T1_MANIFEST.read_text())
    container = Path(a10m["container"]["path"])
    run = run_token_view(
        xsa, container, A10_T1_MANIFEST, [list(p) for p in patterns],
        out_dir / "a10_patterns.ids", budget=20000, repeat=repeat, timeout=1800)
    rows, errors = compare_records(run["records"], expected,
                                   [list(p) for p in patterns], "a10")
    tmpdir = out_dir / "refusal_inputs_a10"
    tmpdir.mkdir(parents=True, exist_ok=True)
    refusals = refusal_checks(xsa, tmpdir, "a10")
    refusal_failures = [r for r in refusals if not r["passed"]]
    warm_measurement = None
    if warm:
        canon = json.loads(CANONICAL_VECTORS.read_text())
        canon_pats = [[int(t) for t in v["pattern"]] for v in canon["a10_token_vectors"]]
        canon_expected = {tuple(p): expected[tuple(p)] for p in canon_pats}
        wrun = run_token_view(
            xsa, container, A10_T1_MANIFEST, canon_pats,
            out_dir / "a10_canonical_warm_patterns.ids", budget=20000,
            repeat=3, timeout=600)
        wrows, werrors = compare_records(wrun["records"], canon_expected,
                                         canon_pats, "a10-warm")
        warm_measurement = {
            "description": "A10 canonical 14 vectors, --repeat 3, -j 1: cold vs warm latency and RSS",
            "all_match": not werrors,
            "errors": werrors,
            "comparisons": wrows,
            "cost": {
                **cost_summary(wrows),
                "wall_sec": wrun["wall_sec"],
                "journal_open": wrun["journal_open"],
                "journal_stats": wrun["journal_stats"],
                "threads": 1,
            },
        }
    result = {
        "schema": "sxgc-arch-b-token-view-parity-v1",
        "gate_id": "ARCH-B-TOKEN-VIEW-PARITY-A10",
        "stage": "a10",
        "created_unix": int(time.time()),
        "xsa_binary": str(xsa),
        "assets": {
            "tier1_manifest": str(A10_T1_MANIFEST),
            "tier1_manifest_sha256": FROZEN_SHA[str(A10_T1_MANIFEST)],
            "container": str(container),
            "container_sha256": a10m["container"]["sha256"],
            "depth_sample_sha256": sha256_file(A10_DEPTH_SAMPLE),
            "frozen_sources_verified": frozen,
        },
        "comparisons": rows,
        "cost": {
            **cost_summary(rows),
            "wall_sec": run["wall_sec"],
            "journal_open": run["journal_open"],
            "journal_stats": run["journal_stats"],
            "threads": 1,
            "fanout_max_histogram_size": max(
                (r["histogram_size"] for r in rows), default=0),
            "baseline_reference": {
                "frozen_tier2_report_a10_latency": json.loads(
                    QUERY_EVAL_REPORT.read_text())["a10"]["latency"],
                "frozen_tier2_report_a10_lazy_load_sec": json.loads(
                    QUERY_EVAL_REPORT.read_text())["a10"]["lazy_load_sec"],
            },
        },
        "refusals": refusals,
        "warm_measurement": warm_measurement,
        "notes": notes + [
            "Frozen Tier-2 oracle outputs compared read-only; no Tier-2 write/rebuild/reshard.",
            "Canonical A10 vectors + accepted 42-pattern oracle + depth-1..16 sample compared.",
            "No host-model gate; no S3-PD reuse; no G4/serving/scale claim.",
        ],
        "all_match": not errors and not refusal_failures,
        "errors": errors,
        "refusal_failures": refusal_failures,
    }
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("xsa", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--stage", choices=["all", "a3", "a10"], default="all")
    ap.add_argument("--warm", action="store_true",
                    help="repeat the A10 parity run (and A3) to record warm latency")
    args = ap.parse_args()
    xsa = args.xsa.resolve()
    if not xsa.exists():
        raise SystemExit(f"xsa binary not found: {xsa}")
    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    frozen = verify_frozen_hashes()
    snap_paths = snapshot_paths()
    snap_before = stat_snapshot(snap_paths)
    repeat = 3 if args.warm else 1

    a3_result = None
    a10_result = None
    if args.stage in ("all", "a3"):
        a3_result = stage_a3(xsa, out_dir, frozen, repeat=repeat)
        (out_dir / "a3_parity_result.json").write_text(
            json.dumps(a3_result, indent=1, sort_keys=False) + "\n")
        print(f"A3 parity: all_match={a3_result['all_match']} "
              f"patterns={len(a3_result['comparisons'])} "
              f"refusals={sum(1 for r in a3_result['refusals'] if r['passed'])}/"
              f"{len(a3_result['refusals'])}")
        if not a3_result["all_match"]:
            print("A3 FAILED; stopping before A10.", file=sys.stderr)
            return 1
    if args.stage in ("all", "a10"):
        a10_result = stage_a10(xsa, out_dir, frozen, repeat=repeat, warm=args.warm)
        (out_dir / "a10_parity_result.json").write_text(
            json.dumps(a10_result, indent=1, sort_keys=False) + "\n")
        print(f"A10 parity: all_match={a10_result['all_match']} "
              f"patterns={len(a10_result['comparisons'])} "
              f"refusals={sum(1 for r in a10_result['refusals'] if r['passed'])}/"
              f"{len(a10_result['refusals'])}")
        if not a10_result["all_match"]:
            print("A10 FAILED.", file=sys.stderr)
            return 1
    snap_after = stat_snapshot(snap_paths)
    changed = [p for p in snap_before
               if snap_before[p] != snap_after.get(p)]
    summary = {
        "schema": "sxgc-arch-b-token-view-gate-summary-v1",
        "created_unix": int(time.time()),
        "stages": {
            "a3": None if a3_result is None else {
                "all_match": a3_result["all_match"],
                "patterns": len(a3_result["comparisons"]),
                "refusals": len(a3_result["refusals"]),
                "cost_wall_sec": a3_result["cost"]["wall_sec"],
            },
            "a10": None if a10_result is None else {
                "all_match": a10_result["all_match"],
                "patterns": len(a10_result["comparisons"]),
                "refusals": len(a10_result["refusals"]),
                "cost_wall_sec": a10_result["cost"]["wall_sec"],
            },
        },
        "no_mutation": {
            "checked_paths": len(snap_before),
            "changed_paths": changed,
            "passed": not changed,
        },
        "frozen_sources_verified": frozen,
    }
    (out_dir / "gate_summary.json").write_text(
        json.dumps(summary, indent=1, sort_keys=False) + "\n")
    if changed:
        print(f"NO-MUTATION FAILURE: changed paths: {changed}", file=sys.stderr)
        return 1
    print("gate PASS")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except GateError as e:
        print(f"GATE ERROR: {e}", file=sys.stderr)
        sys.exit(2)
