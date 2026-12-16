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


def run(xsa_args, timeout=300):
    return sp.run([str(xsa)] + xsa_args, capture_output=True, text=True,
                  timeout=timeout)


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
