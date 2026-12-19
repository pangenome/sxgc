#!/usr/bin/env python3
"""Architecture B token-space view tests for `xsa token-view`.

Usage: token_view.py PATH/TO/xsa

Exercises the accepted A3 Tier-1 manifest against the frozen canonical oracle
vectors and accepted A3 report, the framing probe (token 218 = raw 0x1E), all
four operations (next-token/count/query/branch), and fail-closed refusals.
A10 full startup is run only when XSA_TEST_A10=1 (it validates the 10 GB
sidecar/container). No accepted asset is modified.
"""
from __future__ import annotations

import json
import subprocess as sp
import sys
import tempfile
from pathlib import Path

xsa = Path(sys.argv[1]).resolve()

A3_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a3/manifest.json")
A10_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a10/manifest.json")
CANONICAL = Path(
    "/home/erikg/emender/docs/paper/architecture_b/"
    "canonical_oracle_vectors_v1.json")
REPORT = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tier2_query_eval/tier2_query_eval_report.json")
FRAMING_PROBE = Path(__file__).resolve().parent.parent.parent / (
    "gates/receipts/architecture-b/a3_framing_probe_v1.json")

# Stable versioned `--op next-token` JSONL schema
# (sxgc-arch-b-token-view-next-token-schema-v1). One object per input pattern,
# deterministic key order; only query_us_cold/query_us_warm vary between runs.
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


def run(xsa_args, timeout=300):
    return sp.run([str(xsa)] + xsa_args, capture_output=True, text=True,
                  timeout=timeout)


def check_next_token_schema(rec, pattern_id, pattern, label):
    assert list(rec.keys()) == NEXT_TOKEN_KEYS, (label, list(rec.keys()))
    assert rec["type"] == "token_view", (label, rec["type"])
    assert rec["op"] == "next-token", (label, rec["op"])
    assert rec["pattern_id"] == pattern_id, (label, rec["pattern_id"])
    assert rec["pattern"] == pattern, (label, rec["pattern"])
    hist = rec["next_symbol_histogram"]
    keys = [int(k) for k in hist.keys()]
    assert keys == sorted(keys), (label, "histogram keys not ascending", keys)
    assert 100279 not in keys, (label, "TERM leaked")
    assert all(k == 100278 or 0 <= k < 100278 for k in keys), (label, keys)
    assert sum(hist.values()) == rec["raw_support"], (label, "hist sum")
    assert (rec["content_support"] + rec["sep_count"]
            == rec["raw_support"]), (label, "accounting")
    assert rec["sep_count"] == hist.get("100278", 0), (label, "sep_count")
    assert rec["vocab_size"] == 100278, label


def answer_fields(rec):
    return {k: v for k, v in rec.items() if k not in TIMING_KEYS}


def check_record(rec, expected, pattern, label):
    hist = {str(k): int(v) for k, v in
            sorted((int(k), int(v)) for k, v in rec["next_symbol_histogram"].items())}
    assert rec["pattern"] == pattern, (label, rec["pattern"], pattern)
    assert rec["status"] == expected["status"], (label, rec["status"], expected["status"])
    assert rec["raw_support"] == expected["support"], (label, rec["raw_support"], expected["support"])
    assert rec["sep_count"] == expected["sep_count"], (label, rec["sep_count"], expected["sep_count"])
    assert rec["content_support"] == expected["content_support"], (label, rec)
    assert hist == expected["histogram"], (label, hist, expected["histogram"])
    assert "100279" not in hist, (label, "TERM leaked")
    assert sum(hist.values()) == rec["raw_support"], (label, "hist sum")
    assert rec["content_support"] + rec["sep_count"] == rec["raw_support"], label
    assert rec["vocab_size"] == 100278, label


def main():
    if not (A3_MANIFEST.exists() and CANONICAL.exists() and REPORT.exists()):
        print("SKIP: accepted A3 assets not present")
        return 0
    a3m = json.loads(A3_MANIFEST.read_text())
    a3_container = a3m["container"]["path"]
    canon = json.loads(CANONICAL.read_text())
    report = json.loads(REPORT.read_text())

    # Expected map from the accepted A3 report (exhaustive 19) plus framing probe.
    expected = {}
    for r in report["a3"]["sample_results"]:
        lz = r["lazy"]
        h = {str(k): int(v) for k, v in
             sorted((int(k), int(v)) for k, v in lz["next_symbol_histogram"].items())}
        expected[tuple(r["pattern"])] = {
            "status": lz["status"], "support": int(lz["support"]),
            "sep_count": h.get("100278", 0),
            "content_support": int(lz["support"]) - h.get("100278", 0),
            "histogram": h,
        }
    probe = json.loads(FRAMING_PROBE.read_text())
    for e in probe["entries"]:
        h = {str(k): int(v) for k, v in sorted(
            (int(k), int(v)) for k, v in e["expected_histogram_raw"].items())}
        expected[tuple(e["pattern"])] = {
            "status": e["expected_status"],
            "support": int(e["expected_raw_support"]),
            "sep_count": int(e["expected_sep_count"]),
            "content_support": int(e["expected_content_support"]),
            "histogram": h,
        }
    # Canonical vectors must agree.
    for v in canon["a3_token_vectors"]:
        key = tuple(v["pattern"])
        assert key in expected, key
        h = {str(k): int(val) for k, val in
             sorted((int(k), int(val)) for k, val in v["next_symbol_histogram_raw"].items())}
        e = expected[key]
        assert (e["status"] == v["expected_status"]
                and e["support"] == int(v["expected_raw_support"])
                and e["sep_count"] == int(v["sep_count"])
                and e["content_support"] == int(v["content_support"])
                and e["histogram"] == h), key

    patterns = sorted(expected.keys(), key=lambda t: (len(t), t))
    with tempfile.TemporaryDirectory() as td:
        pf = Path(td) / "patterns.ids"
        pf.write_text("".join(" ".join(map(str, p)) + "\n" for p in patterns))
        r = run(["token-view", "--container", a3_container,
                 "--tokenizer-sidecar", str(A3_MANIFEST),
                 "--patterns", str(pf), "--op", "next-token", "--exact-budget", "10000"])
        assert r.returncode == 0, r.stderr[-2000:]
        recs = [json.loads(line) for line in r.stdout.splitlines() if line.strip()]
        assert len(recs) == len(patterns), (len(recs), len(patterns))
        for pid, (rec, pat) in enumerate(zip(recs, patterns)):
            assert rec["pattern_id"] == pid, (pid, rec["pattern_id"])
            check_record(rec, expected[pat], list(pat), f"next-token pid {pid}")

        # op=count on one FORCED vector: exact support/status/accounting.
        k_pattern = (1884, 315, 279)
        pf1 = Path(td) / "one.ids"
        pf1.write_text(" ".join(map(str, k_pattern)) + "\n")
        r = run(["token-view", "--container", a3_container,
                 "--tokenizer-sidecar", str(A3_MANIFEST),
                 "--patterns", str(pf1), "--op", "count"])
        assert r.returncode == 0, r.stderr[-2000:]
        rec = json.loads(r.stdout.splitlines()[0])
        e = expected[k_pattern]
        assert rec["status"] == e["status"]
        assert rec["raw_support"] == e["support"]
        assert rec["sep_count"] == e["sep_count"]
        assert rec["content_support"] == e["content_support"]

        # op=branch with top-2: explicit other accounting.
        r = run(["token-view", "--container", a3_container,
                 "--tokenizer-sidecar", str(A3_MANIFEST),
                 "--patterns", str(pf1), "--op", "branch", "-k", "2"])
        assert r.returncode == 0, r.stderr[-2000:]
        rec = json.loads(r.stdout.splitlines()[0])
        assert rec["truncated"] is True
        assert len(rec["branches"]) == 2
        assert (sum(b["count"] for b in rec["branches"]) + rec["other"]
                == rec["raw_support"])

        # op=query with an output limit keeps full exact support.
        r = run(["token-view", "--container", a3_container,
                 "--tokenizer-sidecar", str(A3_MANIFEST),
                 "--patterns", str(pf1), "--op", "query", "--limit", "2"])
        assert r.returncode == 0, r.stderr[-2000:]
        rec = json.loads(r.stdout.splitlines()[0])
        assert rec["raw_support"] == e["support"]
        assert rec["taken"] <= 2
        assert len(rec["occurrences"]) == rec["taken"]
        assert rec["truncated"] == (rec["raw_support"] > rec["taken"])

        # Fail-closed refusals.
        bad = Path(td) / "bad.ids"
        bad.write_text("100278\n")
        r = run(["token-view", "--container", a3_container,
                 "--tokenizer-sidecar", str(A3_MANIFEST),
                 "--patterns", str(bad), "--op", "next-token"])
        assert r.returncode != 0 and "INVALID_PATTERN" in r.stderr, r.stderr[-500:]
        assert '"type":"token_view"' not in r.stdout

        # JSONL batch: one-time startup validation per batch, deterministic
        # one-object-per-input output in input order, stable schema/ordering.
        batch_patterns = [(2, 362, 26038), (1884, 315, 279), (2, 3277, 3021)]
        batch_jsonl = Path(td) / "batch.jsonl"
        batch_jsonl.write_text(
            "[2,362,26038]\n{\"pattern\":[1884,315,279]}\n"
            "{\"pattern\":[2,3277,3021]}\n")
        batch_runs = []
        for attempt in range(2):
            r = run(["token-view", "--container", a3_container,
                     "--tokenizer-sidecar", str(A3_MANIFEST),
                     "--patterns", str(batch_jsonl),
                     "--patterns-format", "jsonl", "--op", "next-token"])
            assert r.returncode == 0, r.stderr[-2000:]
            assert r.stderr.count("TOKEN_VIEW_OPEN ") == 1, r.stderr[-500:]
            assert r.stderr.count("TOKEN_VIEW_STATS ") == 1, r.stderr[-500:]
            recs = [json.loads(line) for line in r.stdout.splitlines()
                    if line.strip()]
            assert len(recs) == len(batch_patterns), (attempt, len(recs))
            for pid, (rec, pat) in enumerate(zip(recs, batch_patterns)):
                check_next_token_schema(rec, pid, list(pat), f"batch {attempt} {pid}")
                exp = expected[pat]
                assert rec["status"] == exp["status"], (attempt, pid, rec)
                assert rec["raw_support"] == exp["support"], (attempt, pid, rec)
                assert rec["sep_count"] == exp["sep_count"], (attempt, pid, rec)
                assert rec["content_support"] == exp["content_support"], (attempt, pid)
                assert rec["next_symbol_histogram"] == exp["histogram"], (attempt, pid)
            batch_runs.append([answer_fields(rec) for rec in recs])
        assert batch_runs[0] == batch_runs[1], "jsonl batch answer not deterministic"

        # A batch with one invalid line refuses fail-closed before any output.
        batch_bad = Path(td) / "batch_bad.jsonl"
        batch_bad.write_text("[2,362,26038]\n[100278]\n[2,3277,3021]\n")
        r = run(["token-view", "--container", a3_container,
                 "--tokenizer-sidecar", str(A3_MANIFEST),
                 "--patterns", str(batch_bad),
                 "--patterns-format", "jsonl", "--op", "next-token"])
        assert r.returncode != 0 and "INVALID_PATTERN" in r.stderr, r.stderr[-500:]
        assert '"type":"token_view"' not in r.stdout

        # Exact mode guard: explicit --exact-budget refusal, never sampling.
        probe_pf = Path(td) / "framing_probe.ids"
        probe_pf.write_text("218\n")
        r = run(["token-view", "--container", a3_container,
                 "--tokenizer-sidecar", str(A3_MANIFEST),
                 "--patterns", str(probe_pf), "--op", "next-token",
                 "--exact-budget", "10"])
        assert r.returncode != 0, r.stderr[-500:]
        assert "EXACT_BUDGET_EXCEEDED" in r.stderr, r.stderr[-500:]
        assert "byte_interval_width=2208" in r.stderr, r.stderr[-500:]
        assert '"type":"token_view"' not in r.stdout
        r = run(["token-view", "--container", a3_container,
                 "--tokenizer-sidecar", str(A3_MANIFEST),
                 "--patterns", str(probe_pf), "--op", "next-token",
                 "--exact-budget", "2208"])
        assert r.returncode == 0, r.stderr[-2000:]
        rec = json.loads(r.stdout.splitlines()[0])
        check_next_token_schema(rec, 0, [218], "framing probe exact-budget")
        assert rec["status"] == "OFF_CORPUS" and rec["raw_support"] == 0, rec

        # Occurrence records carry the exact sidecar-derived byte span and
        # next symbol; document/boundary fields are preserved.
        r = run(["token-view", "--container", a3_container,
                 "--tokenizer-sidecar", str(A3_MANIFEST),
                 "--patterns", str(pf1), "--op", "query"])
        assert r.returncode == 0, r.stderr[-2000:]
        rec = json.loads(r.stdout.splitlines()[0])
        assert rec["op"] == "query" and rec["pattern"] == list(k_pattern)
        assert rec["taken"] == rec["raw_support"] == e["support"]
        assert all(o["end"] > o["pos"] for o in rec["occurrences"])
        for o in rec["occurrences"]:
            assert o["end"] - o["pos"] == rec["byte_spelling_len"], o
            assert o["next_symbol"] == (100278 if o["end_is_doc_end"]
                                         else o["next_symbol"]), o
            assert (o["token_global_index"] - o["token_index_local"]) >= 0, o
            assert o["next_symbol"] in (
                {int(k) for k in e["histogram"]}), o

        if A10_MANIFEST.exists():
            # Temp copy with stale container hash must refuse by name.
            stale = json.loads(A3_MANIFEST.read_text())
            stale["container"]["sha256"] = "0" * 64
            sp_path = Path(td) / "a3_stale.json"
            sp_path.write_text(json.dumps(stale))
            r = run(["token-view", "--container", a3_container,
                     "--tokenizer-sidecar", str(sp_path),
                     "--patterns", str(pf1), "--op", "next-token"])
            assert r.returncode != 0 and "sha256 mismatch" in r.stderr, r.stderr[-500:]

    if __import__("os").environ.get("XSA_TEST_A10") == "1":
        a10m = json.loads(A10_MANIFEST.read_text())
        a10_container = a10m["container"]["path"]
        with tempfile.TemporaryDirectory() as td:
            pf = Path(td) / "a10.ids"
            pats = [v["pattern"] for v in canon["a10_token_vectors"]]
            pf.write_text("".join(" ".join(map(str, p)) + "\n" for p in pats))
            r = run(["token-view", "--container", a10_container,
                     "--tokenizer-sidecar", str(A10_MANIFEST),
                     "--patterns", str(pf), "--op", "next-token",
                     "--exact-budget", "20000"], timeout=1800)
            assert r.returncode == 0, r.stderr[-2000:]
            recs = [json.loads(line) for line in r.stdout.splitlines() if line.strip()]
            for rec, v in zip(recs, canon["a10_token_vectors"]):
                h = {str(k): int(val) for k, val in
                     sorted((int(k), int(val)) for k, val
                            in v["next_symbol_histogram_raw"].items())}
                e = {
                    "status": v["expected_status"],
                    "support": int(v["expected_raw_support"]),
                    "sep_count": int(v["sep_count"]),
                    "content_support": int(v["content_support"]),
                    "histogram": h,
                }
                check_record(rec, e, v["pattern"], f"a10 {v['pattern']}")
    print("token-view tests PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
