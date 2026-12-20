#!/usr/bin/env python3
"""Architecture B token-space index tests for `xsa token-build` / `xsa token-view --token-index`.

Usage: token_index.py PATH/TO/xsa

Exercises A3 mode (b) tier1-sidecar and mode (a) builtin-tokenizer builds,
payload parity with the frozen A3 Tier-2 wavelet/SA samples, exact A3
report/canonical/framing parity at depths 1..16, schema/zero byte counters,
count/branch/query operations with byte-span equality to the byte path,
deterministic JSONL batches, resume/atomic publish and named refusals. No
accepted Tier-1/Tier-2/container file is modified.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess as sp
import sys
import tempfile
from pathlib import Path

xsa = Path(sys.argv[1]).resolve()

A3_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a3/manifest.json")
A3_T2_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tier2_a3_reference/manifest.json")
CANONICAL = Path(
    "/home/erikg/emender/docs/paper/architecture_b/"
    "canonical_oracle_vectors_v1.json")
REPORT = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tier2_query_eval/tier2_query_eval_report.json")
TOKENIZER = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json")
TOKENIZER_CONFIG = Path(
    "/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json")
FRAMING_PROBE = Path(__file__).resolve().parent.parent.parent / (
    "gates/receipts/architecture-b/a3_framing_probe_v1.json")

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


def run(args, timeout=300):
    return sp.run([str(xsa)] + [str(a) for a in args], capture_output=True,
                  text=True, timeout=timeout)


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def parse_kv(line: str) -> dict:
    out = {}
    for tok in line.split()[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def parse_container(path: Path) -> dict:
    data = Path(path).read_bytes()
    assert data[:8] == b"XSTK1\x00\x00\x00", data[:8]
    dir_off = struct.unpack_from("<Q", data, 32)[0]
    mc = struct.unpack_from("<I", data, 40)[0]
    members, entries = {}, []
    for i in range(mc):
        o = dir_off + i * 72
        mid, codec, flags, res = struct.unpack_from("<IIII", data, o)
        off, nbytes, count = struct.unpack_from("<QQQ", data, o + 16)
        members[mid] = data[off:off + nbytes]
        entries.append({"member_id": mid, "codec": codec, "bytes": nbytes,
                        "count": count, "sha256": data[o + 40:o + 72]})
    return {"data": data, "members": members, "entries": entries,
            "manifest": json.loads(members[1])}


def check_schema(rec, pid, pattern, label):
    assert list(rec.keys()) == NEXT_TOKEN_KEYS, (label, list(rec.keys()))
    assert rec["op"] == "next-token" and rec["pattern_id"] == pid
    assert rec["pattern"] == pattern and rec["vocab_size"] == 100278
    for k in ("byte_interval_width", "byte_spelling_len", "rows_located",
              "lf_steps", "max_lf_steps", "rejected_start", "rejected_end",
              "rejected_token_mismatch", "rejected_cross_doc",
              "rejected_out_of_range", "sidecar_rank_calls",
              "sidecar_token_reads"):
        assert rec[k] == 0, (label, k, rec[k])
    hist = rec["next_symbol_histogram"]
    keys = [int(k) for k in hist]
    assert keys == sorted(keys) and 100279 not in keys, (label, keys)
    assert sum(hist.values()) == rec["raw_support"], label
    assert rec["content_support"] + rec["sep_count"] == rec["raw_support"], label
    assert rec["sep_count"] == hist.get("100278", 0), label


def answer(rec):
    return {k: v for k, v in rec.items() if k not in TIMING_KEYS}


def build_expected():
    rep = json.loads(REPORT.read_text())
    canon = json.loads(CANONICAL.read_text())
    expected = {}
    for r in rep["a3"]["sample_results"]:
        h = {str(k): int(v) for k, v in sorted(
            (int(k), int(v)) for k, v in r["lazy"]["next_symbol_histogram"].items())}
        expected[tuple(r["pattern"])] = {
            "status": r["lazy"]["status"], "support": int(r["lazy"]["support"]),
            "sep": h.get("100278", 0),
            "content": int(r["lazy"]["support"]) - h.get("100278", 0),
            "hist": h,
        }
    probe = json.loads(FRAMING_PROBE.read_text())
    for e in probe["entries"]:
        h = {str(k): int(v) for k, v in sorted(
            (int(k), int(v)) for k, v in e["expected_histogram_raw"].items())}
        expected[tuple(e["pattern"])] = {
            "status": e["expected_status"], "support": int(e["expected_raw_support"]),
            "sep": int(e["expected_sep_count"]),
            "content": int(e["expected_content_support"]), "hist": h,
        }
    for v in canon["a3_token_vectors"]:
        key = tuple(v["pattern"])
        h = {str(k): int(val) for k, val in sorted(
            (int(k), int(val)) for k, val in v["next_symbol_histogram_raw"].items())}
        e = expected[key]
        assert (e["status"] == v["expected_status"]
                and e["support"] == int(v["expected_raw_support"])
                and e["sep"] == int(v["sep_count"])
                and e["content"] == int(v["content_support"])
                and e["hist"] == h), key
    return expected


def main() -> int:
    if not (A3_MANIFEST.exists() and A3_T2_MANIFEST.exists()
            and CANONICAL.exists() and REPORT.exists()):
        print("SKIP: accepted A3 assets not present")
        return 0
    a3m = json.loads(A3_MANIFEST.read_text())
    container = a3m["container"]["path"]
    expected = build_expected()
    patterns = sorted(expected, key=lambda t: (len(t), t))
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        out_b = td / "a3.xstk"
        out_a = td / "a3_modea.xstk"
        sc_b = td / "scratch_b"
        sc_a = td / "scratch_a"
        r = run(["token-build", "--input-mode", "tier1-sidecar",
                 "--tokenizer-sidecar", A3_MANIFEST, "-o", out_b,
                 "-T", sc_b, "-j", "1"])
        assert r.returncode == 0, r.stderr[-3000:]
        stats = parse_kv([l for l in r.stderr.splitlines()
                          if l.startswith("TOKEN_BUILD_STATS ")][0])
        assert int(stats["shards"]) == 1 and int(stats["docs"]) == 2209
        assert int(stats["tokens"]) == 833594 and int(stats["n_symbols_total"]) == 835804
        assert int(stats["out_bytes"]) == out_b.stat().st_size
        assert out_b.stat().st_size < 2_900_000, out_b.stat().st_size
        # -j invariance
        out_j4 = td / "a3_j4.xstk"
        r = run(["token-build", "--input-mode", "tier1-sidecar",
                 "--tokenizer-sidecar", A3_MANIFEST, "-o", out_j4,
                 "-T", td / "scratch_j4", "-j", "4"])
        assert r.returncode == 0, r.stderr[-2000:]
        assert sha(out_j4) == sha(out_b)
        parsed = parse_container(out_b)
        assert parsed["manifest"]["schema"] == "xsa-token-space-index-manifest-v1"
        assert parsed["manifest"]["input_mode"] == "tier1_sidecar_local"
        assert parsed["manifest"]["shard_plan"][0]["chi"] is None
        assert 19 not in parsed["members"]  # no token-chi member in v1 core
        # Payload parity with frozen A3 Tier-2 wavelet/SA samples.
        t2 = A3_T2_MANIFEST.parent
        fw = (t2 / "shard_00000.bwt.wavelet.bin").read_bytes()
        fs = (t2 / "shard_00000.sa.samples.bin").read_bytes()
        assert parsed["members"][17][39:] == fw[39:]
        assert parsed["members"][18][39:] == fs[39:]
        # Mode (a) built-in tokenizer build: core payloads identical.
        if TOKENIZER.exists() and TOKENIZER_CONFIG.exists():
            r = run(["token-build", "--input-mode", "builtin-tokenizer",
                     "--tokenizer", TOKENIZER, "--tokenizer-config", TOKENIZER_CONFIG,
                     "--validate-against-tier1", A3_MANIFEST, "-o", out_a,
                     "-T", sc_a, "-j", "1"], timeout=600)
            assert r.returncode == 0, r.stderr[-3000:]
            assert "TOKEN_BUILD_MODE_A_EVIDENCE " in r.stderr
            pa = parse_container(out_a)
            assert pa["manifest"]["input_mode"] == (
                "builtin_tokenizer_local_validated_against_tier1")
            assert pa["manifest"]["mode_a_validation"]["content_hashes_verified"] == 2209
            for mid in (2, 3, 16, 17, 18):
                assert sha_bytes(parsed["members"][mid]) == sha_bytes(pa["members"][mid])

        # Sidecar-free direct builtin-tokenizer build (raw corpus + docs map).
        direct = td / "a3_direct.xstk"
        sc_direct = td / "scratch_direct"
        a3_raw = Path(a3m["raw_corpus"]["path"])
        a3_map_dir = Path(a3m["map"]["path"]).parent
        r = run(["token-build", "--input-mode", "builtin-tokenizer",
                 "--tokenizer", TOKENIZER, "--tokenizer-config", TOKENIZER_CONFIG,
                 "--corpus", a3_raw, "--docs-map", a3_map_dir,
                 "-o", direct, "-T", sc_direct, "-j", "1"], timeout=600)
        assert r.returncode == 0, r.stderr[-3000:]
        assert "TOKEN_BUILD_MODE_A_EVIDENCE" not in r.stderr
        pd = parse_container(direct)
        assert pd["manifest"]["input_mode"] == "builtin_tokenizer_local_direct"
        db = pd["manifest"]["direct_binding"]
        assert db["schema"] == "sxgc-arch-b-token-index-direct-binding-v1"
        assert db["raw_corpus"]["sha256"] == sha(a3_raw)
        assert db["token_id_stream_sha256_recomputed"] == (
            "90aa05fe59104a73282a5f4f37547d4d31fccc4e08598a40f497eda6e8e47672")
        assert db["token_counts_sha256_recomputed"] == (
            "96af9eec4f83d3172164e00392888939921813e4eb4008f6a413a5ac149447ff")
        assert pd["manifest"]["header_identity"]["tier1_manifest_sha256"] == "0" * 64
        for mid in (2, 3, 16, 17, 18):
            assert sha_bytes(parsed["members"][mid]) == sha_bytes(pd["members"][mid])
        # Sidecar-free histogram query and direct byte-span query.
        pf_d = td / "direct_patterns.ids"
        pats = [list(p) for p in patterns[:3]]
        pf_d.write_text("".join(" ".join(map(str, p)) + "\n" for p in pats))
        r = run(["token-view", "--token-index", direct, "--patterns", pf_d,
                 "--op", "next-token"])
        assert r.returncode == 0, r.stderr[-2000:]
        recs_d = [json.loads(l) for l in r.stdout.splitlines() if l.strip()]
        for pid, (rec, pat) in enumerate(zip(recs_d, pats)):
            check_schema(rec, pid, pat, f"direct pid {pid}")
            e = expected[tuple(pat)]
            hist = {str(k): int(v) for k, v in sorted(
                (int(k), int(v)) for k, v in rec["next_symbol_histogram"].items())}
            assert (rec["status"], rec["raw_support"], rec["sep_count"],
                    rec["content_support"], hist) == (
                e["status"], e["support"], e["sep"], e["content"], e["hist"])
        r = run(["token-view", "--token-index", direct, "--patterns", pf_d,
                 "--op", "query"])
        assert r.returncode == 0, r.stderr[-2000:]
        recs_dq = [json.loads(l) for l in r.stdout.splitlines() if l.strip()]
        assert all(rec["sidecar_rank_calls"] == 0 and rec["sidecar_token_reads"] == 0
                   for rec in recs_dq)
        assert all(len(rec["occurrences"]) == rec["raw_support"] for rec in recs_dq)
        # Direct index can still be queried with an optional sidecar, same answers.
        r = run(["token-view", "--token-index", direct,
                 "--tokenizer-sidecar", A3_MANIFEST, "--patterns", pf_d,
                 "--op", "next-token"])
        assert r.returncode == 0, r.stderr[-2000:]
        recs_ds = [json.loads(l) for l in r.stdout.splitlines() if l.strip()]
        for a, b in zip(recs_d, recs_ds):
            assert answer(a) == answer(b)

        # Exact A3 parity on report + canonical + framing probes.
        pf = td / "patterns.ids"
        pf.write_text("".join(" ".join(map(str, p)) + "\n" for p in patterns))
        r = run(["token-view", "--token-index", out_b,
                 "--tokenizer-sidecar", A3_MANIFEST, "--patterns", pf,
                 "--op", "next-token", "--repeat", "2"])
        assert r.returncode == 0, r.stderr[-3000:]
        recs = [json.loads(l) for l in r.stdout.splitlines() if l.strip()]
        assert len(recs) == len(patterns)
        for pid, (rec, pat) in enumerate(zip(recs, patterns)):
            check_schema(rec, pid, list(pat), f"pid {pid}")
            e = expected[pat]
            hist = {str(k): int(v) for k, v in sorted(
                (int(k), int(v)) for k, v in rec["next_symbol_histogram"].items())}
            assert rec["status"] == e["status"] and rec["raw_support"] == e["support"]
            assert rec["sep_count"] == e["sep"] and rec["content_support"] == e["content"]
            assert hist == e["hist"], (pid, pat, hist, e["hist"])
        assert "TOKEN_VIEW_OPEN source=token_index " in r.stderr
        assert "TOKEN_VIEW_STATS source=token_index " in r.stderr
        assert "TOKEN_VIEW_INDEX_QUERY pattern_id=" in r.stderr

        # A deterministic JSONL batch (startup once, identical answers).
        batch = td / "batch.jsonl"
        batch.write_text("[2,362,26038]\n{\"pattern\":[1884,315,279]}\n"
                         "[2,3277,3021]\n")
        runs = []
        for _ in range(2):
            r = run(["token-view", "--token-index", out_b,
                     "--tokenizer-sidecar", A3_MANIFEST, "--patterns", batch,
                     "--patterns-format", "jsonl", "--op", "next-token"])
            assert r.returncode == 0, r.stderr[-2000:]
            assert r.stderr.count("TOKEN_VIEW_OPEN ") == 1
            assert r.stderr.count("TOKEN_VIEW_STATS ") == 1
            runs.append([answer(json.loads(l)) for l in r.stdout.splitlines()
                         if l.strip()])
        assert runs[0] == runs[1]
        bad_batch = td / "bad.jsonl"
        bad_batch.write_text("[2,362,26038]\n[100278]\n")
        r = run(["token-view", "--token-index", out_b,
                 "--tokenizer-sidecar", A3_MANIFEST, "--patterns", bad_batch,
                 "--patterns-format", "jsonl", "--op", "next-token"])
        assert r.returncode != 0 and "INVALID_PATTERN" in r.stderr
        assert '"type":"token_view"' not in r.stdout

        # count / branch / query ops and byte-span equality with the byte path.
        kpat = [1884, 315, 279]
        one = td / "one.ids"
        one.write_text(" ".join(map(str, kpat)) + "\n")
        e = expected[tuple(kpat)]
        r = run(["token-view", "--token-index", out_b,
                 "--tokenizer-sidecar", A3_MANIFEST, "--patterns", one,
                 "--op", "count"])
        assert r.returncode == 0
        rec = json.loads(r.stdout.splitlines()[0])
        assert "next_symbol_histogram" not in rec
        assert (rec["status"], rec["raw_support"], rec["sep_count"],
                rec["content_support"]) == (e["status"], e["support"],
                                            e["sep"], e["content"])
        r = run(["token-view", "--token-index", out_b,
                 "--tokenizer-sidecar", A3_MANIFEST, "--patterns", one,
                 "--op", "branch", "-k", "2"])
        assert r.returncode == 0
        rec = json.loads(r.stdout.splitlines()[0])
        assert rec["truncated"] is True and len(rec["branches"]) == 2
        assert sum(b["count"] for b in rec["branches"]) + rec["other"] == rec["raw_support"]
        r = run(["token-view", "--token-index", out_b,
                 "--tokenizer-sidecar", A3_MANIFEST, "--patterns", one,
                 "--op", "query"])
        assert r.returncode == 0, r.stderr[-2000:]
        rec_i = json.loads(r.stdout.splitlines()[0])
        assert rec_i["taken"] == rec_i["raw_support"] == e["support"]
        assert rec_i["truncated"] is False
        assert rec_i["sidecar_rank_calls"] > 0 and rec_i["sidecar_token_reads"] > 0
        assert rec_i["rows_located"] == rec_i["raw_support"]
        assert rec_i["lf_steps"] == 0 and rec_i["max_lf_steps"] == 0
        r = run(["token-view", "--container", container,
                 "--tokenizer-sidecar", A3_MANIFEST, "--patterns", one,
                 "--op", "query", "--exact-budget", "100000"])
        assert r.returncode == 0, r.stderr[-2000:]
        rec_b = json.loads(r.stdout.splitlines()[0])
        assert sorted(tuple(sorted(o.items())) for o in rec_i["occurrences"]) == \
            sorted(tuple(sorted(o.items())) for o in rec_b["occurrences"])
        # limit changes only the output cap, never support.
        r = run(["token-view", "--token-index", out_b,
                 "--tokenizer-sidecar", A3_MANIFEST, "--patterns", one,
                 "--op", "query", "--limit", "2"])
        rec_l = json.loads(r.stdout.splitlines()[0])
        assert rec_l["raw_support"] == e["support"] and rec_l["taken"] == 2
        assert rec_l["truncated"] is True
        # exact-budget guards only query/enumeration.
        r = run(["token-view", "--token-index", out_b,
                 "--tokenizer-sidecar", A3_MANIFEST, "--patterns", one,
                 "--op", "query", "--exact-budget", "1"])
        assert r.returncode != 0 and "EXACT_BUDGET_EXCEEDED" in r.stderr
        r = run(["token-view", "--token-index", out_b,
                 "--tokenizer-sidecar", A3_MANIFEST, "--patterns", one,
                 "--op", "next-token", "--exact-budget", "1"])
        assert r.returncode == 0

        # Refusals (query + build) and container corruption/version.
        bad = td / "bad.ids"
        bad.write_text("100278\n")
        r = run(["token-view", "--token-index", out_b,
                 "--tokenizer-sidecar", A3_MANIFEST, "--patterns", bad,
                 "--op", "next-token"])
        assert r.returncode != 0 and "INVALID_PATTERN" in r.stderr
        r = run(["token-view", "--token-index", out_b, "--container", container,
                 "--tokenizer-sidecar", A3_MANIFEST, "--patterns", one,
                 "--op", "next-token"])
        assert r.returncode != 0 and "TOKEN_VIEW_SOURCE_CONFLICT" in r.stderr
        r = run(["token-view", "--tokenizer-sidecar", A3_MANIFEST,
                 "--patterns", one, "--op", "next-token"])
        assert r.returncode != 0 and "TOKEN_VIEW_SOURCE_REQUIRED" in r.stderr
        r = run(["token-view", "--token-index", container,
                 "--tokenizer-sidecar", A3_MANIFEST, "--patterns", one,
                 "--op", "next-token"])
        assert r.returncode != 0 and "TOKEN_INDEX_FORMAT_REFUSED" in r.stderr
        r = run(["token-view", "--container", out_b,
                 "--tokenizer-sidecar", A3_MANIFEST, "--patterns", one,
                 "--op", "next-token"])
        assert r.returncode != 0 and '"type":"token_view"' not in r.stdout
        # corruption / version / truncation
        data = bytearray(out_b.read_bytes())
        corrupt = td / "corrupt.xstk"
        data2 = bytearray(data)
        data2[600] ^= 1
        corrupt.write_bytes(data2)
        r = run(["token-view", "--token-index", corrupt,
                 "--tokenizer-sidecar", A3_MANIFEST, "--patterns", one,
                 "--op", "next-token"])
        assert r.returncode != 0 and "TOKEN_INDEX_MEMBER_SHA_MISMATCH" in r.stderr
        data2 = bytearray(data)
        struct.pack_into("<I", data2, 8, 2)
        corrupt.write_bytes(data2)
        r = run(["token-view", "--token-index", corrupt,
                 "--tokenizer-sidecar", A3_MANIFEST, "--patterns", one,
                 "--op", "next-token"])
        assert r.returncode != 0 and "TOKEN_INDEX_UNSUPPORTED_VERSION" in r.stderr
        corrupt.write_bytes(bytes(data[:100]))
        r = run(["token-view", "--token-index", corrupt,
                 "--tokenizer-sidecar", A3_MANIFEST, "--patterns", one,
                 "--op", "next-token"])
        assert r.returncode != 0 and "TOKEN_INDEX_TRUNCATED" in r.stderr
        # identity mismatch against a self-consistent temp Tier-1 manifest.
        tok_copy = td / "tokenizer_modified.json"
        tok_copy.write_bytes(TOKENIZER.read_bytes() + b"\n")
        mod = json.loads(A3_MANIFEST.read_text())
        mod["tokenizer"]["path"] = str(tok_copy)
        mod["tokenizer"]["sha256"] = sha(tok_copy)
        mod_path = td / "a3_mod_manifest.json"
        mod_path.write_text(json.dumps(mod))
        r = run(["token-view", "--token-index", out_b,
                 "--tokenizer-sidecar", mod_path, "--patterns", one,
                 "--op", "next-token"])
        assert r.returncode != 0 and "TOKEN_INDEX_IDENTITY_MISMATCH" in r.stderr
        # build refusals
        r = run(["token-build", "--tokenizer-sidecar", A3_MANIFEST,
                 "-o", td / "x1.xstk"])
        assert r.returncode != 0 and "TOKEN_INDEX_INPUT_MODE_REQUIRED" in r.stderr
        r = run(["token-build", "--input-mode", "tier1-sidecar",
                 "--tokenizer-sidecar", "s3://bucket/manifest.json",
                 "-o", td / "x2.xstk"])
        assert r.returncode != 0 and "TOKEN_INDEX_NONLOCAL_INPUT_REFUSED" in r.stderr
        r = run(["token-build", "--input-mode", "tier1-sidecar",
                 "--tokenizer-sidecar", A3_MANIFEST, "-o", out_b])
        assert r.returncode != 0 and "TOKEN_INDEX_OUTPUT_EXISTS" in r.stderr
        r = run(["token-build", "--input-mode", "tier1-sidecar",
                 "--tokenizer-sidecar", A3_MANIFEST, "--emit-tier1", td,
                 "-o", td / "x3.xstk"])
        assert r.returncode != 0 and "TOKEN_INDEX_TIER1_EMIT_UNSUPPORTED_W78A" in r.stderr
        r = run(["token-build", "--input-mode", "builtin-tokenizer",
                 "--tokenizer", TOKENIZER, "--tokenizer-config", TOKENIZER_CONFIG,
                 "--docs-map", a3_map_dir, "-o", td / "no_raw.xstk"])
        assert r.returncode != 0 and "TOKEN_INDEX_RAW_CORPUS_REQUIRED" in r.stderr
        r = run(["token-build", "--input-mode", "builtin-tokenizer",
                 "--tokenizer", TOKENIZER, "--tokenizer-config", TOKENIZER_CONFIG,
                 "--corpus", a3_raw, "-o", td / "no_map.xstk"])
        assert r.returncode != 0 and "TOKEN_INDEX_DOCS_MAP_REQUIRED" in r.stderr
        r = run(["token-view", "--token-index", out_b, "--patterns", one,
                 "--op", "query"])
        assert r.returncode != 0 and "TOKEN_INDEX_SPAN_SOURCE_REQUIRED" in r.stderr
        # resume from verified scratch (reconstructed from the container), and
        # corrupt scratch rebuild.
        parsed = parse_container(out_b)
        plan = parsed["manifest"]["shard_plan"]
        rows = [{k: s[k] for k in (
            "shard_id", "doc_start", "doc_count", "token_start", "token_count",
            "n_symbols", "virtual_base", "separator_count", "terminator_count")}
            for s in plan]
        plan_hash = hashlib.sha256(json.dumps(
            rows, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        sc = td / "resume_scratch"
        sc.mkdir()
        journal_members = {}
        for mid, fname, kind in [
            (16, "shard_00000.c_table.bin", "c_table"),
            (17, "shard_00000.wavelet.bin", "wavelet"),
            (18, "shard_00000.sa_samples.bin", "sa_samples"),
        ]:
            b = parsed["members"][mid]
            (sc / fname).write_bytes(b)
            journal_members[kind] = {
                "file": fname, "bytes": len(b),
                "sha256": hashlib.sha256(b).hexdigest()}
        (sc / "journal.jsonl").write_text(
            json.dumps({"phase": "planned", "plan_sha256": plan_hash}) + "\n"
            + json.dumps({"phase": "shard_verified", "plan_sha256": plan_hash,
                          "shard_id": 0, "members": journal_members}) + "\n")
        out_r = td / "resume_out.xstk"
        r = run(["token-build", "--input-mode", "tier1-sidecar",
                 "--tokenizer-sidecar", A3_MANIFEST, "-o", out_r, "-T", sc])
        assert r.returncode == 0 and "source=resume" in r.stderr, r.stderr[-2000:]
        assert sha(out_r) == sha(out_b)
        sc2 = td / "corrupt_scratch"
        sc2.mkdir()
        for mid, fname in [(16, "shard_00000.c_table.bin"),
                           (17, "shard_00000.wavelet.bin"),
                           (18, "shard_00000.sa_samples.bin")]:
            b = bytearray(parsed["members"][mid])
            if mid == 16:
                b[600] ^= 1
            (sc2 / fname).write_bytes(bytes(b))
        (sc2 / "journal.jsonl").write_text(
            json.dumps({"phase": "planned", "plan_sha256": plan_hash}) + "\n"
            + json.dumps({"phase": "shard_verified", "plan_sha256": plan_hash,
                          "shard_id": 0, "members": journal_members}) + "\n")
        out_c = td / "corrupt_out.xstk"
        r = run(["token-build", "--input-mode", "tier1-sidecar",
                 "--tokenizer-sidecar", A3_MANIFEST, "-o", out_c, "-T", sc2])
        assert r.returncode == 0 and "source=built" in r.stderr, r.stderr[-2000:]
        assert sha(out_c) == sha(out_b)
    print("token-index tests PASS")
    return 0


def sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


if __name__ == "__main__":
    sys.exit(main())
