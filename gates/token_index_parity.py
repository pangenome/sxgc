#!/usr/bin/env python3
"""Architecture B token-space index prototype W78A gate (A3 only).

Usage:
  token_index_parity.py XSA --out DIR [--skip-byte-pins]

Verifies frozen A3 Tier-1/Tier-2 inputs read-only, builds the XSTK1 container in
both local modes (b) tier1-sidecar and (a) builtin-tokenizer, checks exact A3
oracle/canonical/report/framing parity at depths 1..16 with SEP/doc probes,
checks query/count/branch/query occurrences and byte spans, checks XSTK1
corruption/version/identity/refusal behavior, checks no mutation (22-path stat
snapshot), checks byte SXI2 tests/pins unchanged, measures build/query cost, and
writes receipts. No A10/10GB/100GB run; no Tier1/Tier2/container writes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
DEFAULT_RECEIPT = HERE / "receipts" / "architecture-b" / "token-index-prototype-w78a"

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
TOKENIZER_CONFIG = Path(
    "/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json")
A3_FRAMING_PROBE = HERE / "receipts" / "architecture-b" / "a3_framing_probe_v1.json"
A10_DEPTH_SAMPLE = HERE / "receipts" / "architecture-b" / "a10_depth_sample_v1.json"
EMENDER_BYTE = Path("/home/erikg/emender/emender_byte")
FROZEN_A3_TIER2_DIR = A3_T2_MANIFEST.parent

FROZEN_SHA = {
    str(A3_T1_MANIFEST): "db74eee6296bc7511d753141bee117252dedc2837c68e129fe9be6dba1a8e5ec",
    str(A10_T1_MANIFEST): "15cf7a5c5df4cb91af4180360f2be2d3cf5c9fd7333366fc330c1fea3f726534",
    str(A3_T2_MANIFEST): "9f36f27a27cfa08fb4b8e4df562fb7273dfa9b205a4938816dedc3cc30cb53a7",
    str(A10_T2_MANIFEST): "1da7abfcc10f21796b3598dd651bc32b58745523147b6c89990bbcf6ff05dac7",
    str(CANONICAL_VECTORS): "a6d67953bd8da8e361e9e16c9e4c6ef5fcb80ba07c9626929818ce09db11a460",
    str(QUERY_EVAL_REPORT): "9f0f1a0e8902b50eb1ef7c8e11ce492a938c2d5c57da8a805ab974fdef787884",
    str(A10_ORACLE_JSONL): "df3aacd2b5b815f5bdaa6275f80dae4e4398f015c5218334cd3171d4ab1413f0",
    str(TOKENIZER_JSON): "18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300",
    str(TOKENIZER_CONFIG): "61ee5d6512841da94f3a8efbea2865d9436d414efaabe900a389741ab2b2537a",
}
A3_CONTAINER_SHA = "253a4e9f0f4287c867a97dbd43d2c0acffd95d94d1aa6bcaaa45474bea808b1b"
A3_CONTAINER = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/a3.sxi2")
A10_CONTAINER = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/c10g-k6.sxi2")
FROZEN_A3_WAVELET_SHA = "d6edc0436912cf5b8e97b5c23d40fdef5d3e2546ad0214adcc4d297892e4fd27"
FROZEN_A3_SA_SHA = "f6080ef77ec34bd064276262474931a3d48c25db0ac29a30af68a01d3747871f"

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


class GateError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(16 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_json_bytes(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def verify_frozen_hashes() -> list[dict]:
    out = []
    for path, want in FROZEN_SHA.items():
        p = Path(path)
        if not p.exists():
            raise GateError(f"frozen asset missing: {p}")
        got = sha256_file(p)
        if got != want:
            raise GateError(f"frozen asset sha256 mismatch: {p} got {got} expected {want}")
        out.append({"path": str(p), "sha256": got})
    got = sha256_file(A3_CONTAINER)
    if got != A3_CONTAINER_SHA:
        raise GateError(f"A3 container sha mismatch: {got}")
    out.append({"path": str(A3_CONTAINER), "sha256": got})
    return out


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
        if line.startswith("TOKEN_BUILD_OPEN "):
            open_rec = parse_kv_line(line)
        elif line.startswith("TOKEN_BUILD_STATS "):
            stats_rec = parse_kv_line(line)
        elif line.startswith("TOKEN_VIEW_OPEN "):
            open_rec = parse_kv_line(line)
        elif line.startswith("TOKEN_VIEW_STATS "):
            stats_rec = parse_kv_line(line)
    return open_rec, stats_rec


def run_cmd(cmd: list[str], timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run([str(x) for x in cmd], capture_output=True, text=True, timeout=timeout)


# --------------------------------------------------------------- XSTK1 parser

def member_name(mid: int) -> str:
    if mid == 1:
        return "manifest"
    if mid == 2:
        return "docs"
    if mid == 3:
        return "shard_dir"
    s = (mid - 16) // 8
    k = (mid - 16) % 8
    return f"shard_{s:05d}." + ("c_table", "wavelet", "sa_samples")[k]


def parse_container(path: Path) -> dict:
    data = path.read_bytes()
    if data[:8] != b"XSTK1\x00\x00\x00":
        raise GateError(f"{path} is not XSTK1")
    dir_off = struct.unpack_from("<Q", data, 32)[0]
    mc = struct.unpack_from("<I", data, 40)[0]
    entries = []
    for i in range(mc):
        o = dir_off + i * 72
        mid, codec, flags, res = struct.unpack_from("<IIII", data, o)
        off, bytes_, count = struct.unpack_from("<QQQ", data, o + 16)
        sha = data[o + 40:o + 72]
        entries.append({
            "member_id": mid, "codec": codec, "flags": flags, "reserved": res,
            "offset": off, "bytes": bytes_, "count": count, "sha256": sha,
        })
    members = {e["member_id"]: data[e["offset"]:e["offset"] + e["bytes"]] for e in entries}
    return {
        "data": data,
        "header": data[:520],
        "entries": entries,
        "members": members,
        "manifest": json.loads(members[1]),
    }


def repack_container(parsed: dict, out_path: Path, overrides: dict[int, bytes] | None = None,
                     patch_header=None) -> None:
    overrides = overrides or {}
    entries = parsed["entries"]
    manifest = json.loads(json.dumps(parsed["manifest"]))
    members = {e["member_id"]: overrides.get(e["member_id"], parsed["members"][e["member_id"]])
               for e in entries}
    receipts = {}
    for e in entries:
        mid = e["member_id"]
        if mid == 1:
            continue
        b = members[mid]
        receipts[member_name(mid)] = {"bytes": len(b),
                                      "sha256": hashlib.sha256(b).hexdigest()}
    manifest["members"] = receipts
    manifest["checksum"]["value"] = hashlib.sha256(canonical_json_bytes(receipts)).hexdigest()
    members[1] = canonical_json_bytes(manifest)
    header = bytearray(parsed["header"])
    off = 520
    new_entries = []
    for mid in sorted(members):
        off = (off + 7) // 8 * 8
        b = members[mid]
        eold = next(e for e in entries if e["member_id"] == mid)
        new_entries.append({
            "member_id": mid, "codec": eold["codec"], "flags": 0, "reserved": 0,
            "offset": off, "bytes": len(b), "count": eold["count"],
            "sha256": hashlib.sha256(b).digest(), "data": b,
        })
        off += len(b)
    dir_off = (off + 7) // 8 * 8
    dir_bytes = 72 * len(new_entries)
    file_bytes = dir_off + dir_bytes + 72
    struct.pack_into("<Q", header, 24, file_bytes)
    struct.pack_into("<Q", header, 32, dir_off)
    struct.pack_into("<I", header, 40, len(new_entries))
    me = next(e for e in new_entries if e["member_id"] == 1)
    struct.pack_into("<Q", header, 468, me["offset"])
    struct.pack_into("<Q", header, 476, me["bytes"])
    header[484:516] = me["sha256"]
    if patch_header is not None:
        patch_header(header)
    payload_checksum = hashlib.sha256(canonical_json_bytes(receipts)).digest()
    out = bytearray(header)
    pos = len(out)
    for e in new_entries:
        while pos < e["offset"]:
            out.append(0)
            pos += 1
        out.extend(e["data"])
        pos += len(e["data"])
    while pos < dir_off:
        out.append(0)
        pos += 1
    for e in new_entries:
        b = bytearray(72)
        struct.pack_into("<IIII", b, 0, e["member_id"], e["codec"], 0, 0)
        struct.pack_into("<QQQ", b, 16, e["offset"], e["bytes"], e["count"])
        b[40:72] = e["sha256"]
        out.extend(b)
    foot = bytearray(72)
    foot[0:8] = b"XSTK1\x00\x00\x00"
    struct.pack_into("<QQ", foot, 8, dir_off, dir_bytes)
    struct.pack_into("<II", foot, 24, len(new_entries), 0)
    foot[32:64] = payload_checksum
    struct.pack_into("<Q", foot, 64, file_bytes)
    out.extend(foot)
    out_path.write_bytes(out)


# ------------------------------------------------------------- oracle / data

def read_17bit_tokens(path: Path, tokens: int) -> list[int]:
    data = path.read_bytes()
    out = []
    for k in range(tokens):
        bit = 17 * k
        b0 = bit >> 3
        off = bit & 7
        acc = int.from_bytes(data[b0:b0 + 4], "little")
        out.append((acc >> off) & 0x1FFFF)
    return out


def set_17bit_token(data: bytearray, index: int, value: int) -> None:
    bit0 = 17 * index
    for j in range(17):
        bit = bit0 + j
        byte = bit >> 3
        mask = 1 << (bit & 7)
        if (value >> j) & 1:
            data[byte] |= mask
        else:
            data[byte] &= ~mask & 0xFF


def load_oracle():
    sys.path.insert(0, str(EMENDER_BYTE))
    from tier2_lazy_reader import LazyTier2Index  # type: ignore
    return LazyTier2Index(str(A3_T2_MANIFEST), verify_manifest=True)


def hist_int(raw: dict) -> dict[int, int]:
    return {int(k): int(v) for k, v in raw.items()}


def oracle_expected(oracle, pattern: list[int], source: str) -> dict:
    res = oracle.query(pattern)
    hist = {int(k): int(v) for k, v in res["next_symbol_histogram"].items()}
    support = int(res["support"])
    return {
        "status": res["status"],
        "raw_support": support,
        "histogram": hist,
        "sep_count": hist.get(100278, 0),
        "content_support": support - hist.get(100278, 0),
        "source": source,
    }


def build_a3_expected(oracle) -> tuple[dict[tuple[int, ...], dict], dict]:
    report = json.loads(QUERY_EVAL_REPORT.read_text())
    canon = json.loads(CANONICAL_VECTORS.read_text())
    expected: dict[tuple[int, ...], dict] = {}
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
    for v in canon["a3_token_vectors"]:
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
        if pat not in expected:
            expected[pat] = rec
        exp = expected[pat]
        for field in ("status", "raw_support", "histogram", "sep_count", "content_support"):
            if exp[field] != rec[field]:
                raise GateError(f"A3 canonical vector disagrees with report for {pat} field {field}")
    # Cross-check every accepted expectation against the frozen Tier-2 oracle.
    for pat, exp in expected.items():
        oexp = oracle_expected(oracle, list(pat), "frozen Tier-2 A3 oracle")
        for field in ("status", "raw_support", "histogram", "sep_count", "content_support"):
            if exp[field] != oexp[field]:
                raise GateError(f"A3 report/probe vs frozen oracle disagree for {pat} field {field}")
    return expected, {"existing_patterns": len(expected)}


def build_a3_depth_and_sep_probes(oracle, a3m: dict) -> tuple[dict[tuple[int, ...], dict], dict]:
    docs_path = Path(a3m["files"]["documents"]["path"])
    stream_path = Path(a3m["files"]["token_id_stream"]["path"])
    tokens_total = int(a3m["token_id_stream"]["tokens"])
    docs = json.loads(docs_path.read_text())
    stream = read_17bit_tokens(stream_path, tokens_total)
    depth_doc = None
    for row in docs:
        if int(row["token_count"]) >= 16:
            depth_doc = row
            break
    if depth_doc is None:
        raise GateError("A3 has no document with >=16 tokens for depth sample")
    start = int(depth_doc["token_index_first"])
    base = stream[start:start + 16]
    expected = {}
    depth_patterns = []
    for depth in range(1, 17):
        pat = base[:depth]
        depth_patterns.append(pat)
        expected[tuple(pat)] = oracle_expected(
            oracle, pat, "frozen Tier-2 A3 oracle (predeclared depth 1..16 sample)")
    # SEP / doc-boundary probes from deterministic doc 0 / doc 1 boundaries.
    probes = []
    d0 = docs[0]
    if int(d0["token_count"]) < 1:
        raise GateError("A3 doc 0 has no tokens for SEP probe")
    last0 = stream[int(d0["token_index_first"]) + int(d0["token_count"]) - 1]
    sep_pat = [last0]
    sep_exp = oracle_expected(oracle, sep_pat, "frozen Tier-2 A3 oracle (SEP doc-end probe)")
    expected[tuple(sep_pat)] = sep_exp
    probes.append({
        "label": "doc0_last_token_sep_next",
        "pattern": sep_pat,
        "oracle_status": sep_exp["status"],
        "oracle_raw_support": sep_exp["raw_support"],
        "oracle_sep_count": sep_exp["sep_count"],
        "sep_present": 100278 in sep_exp["histogram"],
    })
    if len(docs) > 1 and int(docs[1]["token_count"]) >= 1:
        first1 = stream[int(docs[1]["token_index_first"])]
        cross_pat = [last0, first1]
        cross_exp = oracle_expected(
            oracle, cross_pat, "frozen Tier-2 A3 oracle (cross-document pair probe)")
        expected[tuple(cross_pat)] = cross_exp
        probes.append({
            "label": "doc0_last__doc1_first_cross_boundary_pair",
            "pattern": cross_pat,
            "oracle_status": cross_exp["status"],
            "oracle_raw_support": cross_exp["raw_support"],
            "oracle_sep_count": cross_exp["sep_count"],
            "note": "content pair spanning doc0->doc1 must never match across the SEP boundary",
        })
    info = {
        "depth_sample_doc": int(depth_doc["doc_id"]),
        "depth_sample_token_first": start,
        "depth_patterns": depth_patterns,
        "sep_doc_probes": probes,
    }
    return expected, info


def latency_summary(vals: list[float]) -> dict:
    if not vals:
        return {"n": 0, "mean": 0.0, "median": 0.0, "p95": 0.0, "max": 0.0}
    s = sorted(vals)

    def pct(p: float) -> float:
        if len(s) == 1:
            return float(s[0])
        k = int(round((p / 100.0) * (len(s) - 1)))
        k = max(0, min(len(s) - 1, k))
        return float(s[k])

    return {
        "n": len(s),
        "mean": sum(s) / len(s),
        "median": statistics.median(s),
        "p95": pct(95),
        "max": max(s),
    }


def check_next_schema(rec: dict, pid: int, pattern: list[int], label: str) -> None:
    if list(rec.keys()) != NEXT_TOKEN_KEYS:
        raise GateError(f"{label}: schema keys/order mismatch: {list(rec.keys())}")
    if rec["type"] != "token_view" or rec["op"] != "next-token":
        raise GateError(f"{label}: type/op mismatch")
    if rec["pattern_id"] != pid or rec["pattern"] != pattern:
        raise GateError(f"{label}: pattern id/list mismatch")
    if rec["vocab_size"] != 100278:
        raise GateError(f"{label}: vocab_size")
    for k in ("byte_interval_width", "byte_spelling_len", "rows_located",
              "lf_steps", "max_lf_steps", "rejected_start", "rejected_end",
              "rejected_token_mismatch", "rejected_cross_doc",
              "rejected_out_of_range", "sidecar_rank_calls", "sidecar_token_reads"):
        if rec[k] != 0:
            raise GateError(f"{label}: token-index byte-path counter {k}={rec[k]} != 0")


def compare_record(rec: dict, exp: dict, label: str) -> None:
    hist = {int(k): int(v) for k, v in rec["next_symbol_histogram"].items()}
    keys = list(hist.keys())
    if keys != sorted(keys):
        raise GateError(f"{label}: histogram keys not ascending")
    if 100279 in hist:
        raise GateError(f"{label}: TERM leaked in histogram")
    if sum(hist.values()) != rec["raw_support"]:
        raise GateError(f"{label}: histogram sum != raw_support")
    if rec["content_support"] + rec["sep_count"] != rec["raw_support"]:
        raise GateError(f"{label}: accounting mismatch")
    if rec["sep_count"] != hist.get(100278, 0):
        raise GateError(f"{label}: sep_count != histogram SEP")
    for field in ("status", "raw_support", "content_support", "sep_count"):
        if rec[field] != exp[field]:
            raise GateError(f"{label}: {field} got {rec[field]} expected {exp[field]}")
    if hist != exp["histogram"]:
        raise GateError(f"{label}: histogram mismatch got {hist} expected {exp['histogram']}")


def run_refusal(xsa: Path, args: list[str], must_contain: str, label: str,
                check_no_output: Path | None = None, timeout: int = 180) -> dict:
    proc = run_cmd([str(xsa)] + args, timeout=timeout)
    combined = (proc.stderr or "") + (proc.stdout or "")
    passed = (proc.returncode != 0
              and must_contain in combined
              and '"type":"token_view"' not in (proc.stdout or ""))
    if check_no_output is not None and check_no_output.exists():
        passed = False
    return {
        "label": label,
        "command": [str(xsa)] + [str(a) for a in args],
        "returncode": proc.returncode,
        "must_contain": must_contain,
        "passed": passed,
        "no_output_created": None if check_no_output is None else not check_no_output.exists(),
        "stderr_tail": (proc.stderr or "")[-700:],
        "stdout_len": len(proc.stdout or ""),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("xsa", type=Path)
    ap.add_argument("--out", type=Path, default=DEFAULT_RECEIPT)
    ap.add_argument("--skip-byte-pins", action="store_true")
    ap.add_argument("--byte-baseline", default="38cbc6a5adfd3d08d2309b05b345df6236452cd2",
                    help="git revision the byte SXI2 stack sources must be unchanged from")
    args = ap.parse_args()
    xsa = args.xsa.resolve()
    if not xsa.exists():
        raise GateError(f"xsa binary not found: {xsa}")
    receipt_dir = args.out.resolve()
    receipt_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = receipt_dir / "logs"
    logs_dir.mkdir(exist_ok=True)
    t_gate = time.time()
    gate_loadavg_start = Path("/proc/loadavg").read_text().strip().split()[:3]

    frozen = verify_frozen_hashes()
    xsa_sha = sha256_file(xsa)
    snap_paths = snapshot_paths()
    if len(snap_paths) != 22:
        raise GateError(f"expected 22 snapshot paths, got {len(snap_paths)}")
    snap_before = stat_snapshot(snap_paths)
    a3m = json.loads(A3_T1_MANIFEST.read_text())
    oracle = load_oracle()
    expected, expected_notes = build_a3_expected(oracle)
    depth_expected, depth_info = build_a3_depth_and_sep_probes(oracle, a3m)
    for pat, exp in depth_expected.items():
        if pat in expected and expected[pat] != exp:
            raise GateError(f"depth/SEP probe {pat} disagrees with existing expectation")
        expected[pat] = exp

    out_dir = Path(tempfile.mkdtemp(prefix="xstk-w78a-gate-"))
    results = {"schema": "sxgc-arch-b-token-index-prototype-w78a-gate-v1",
               "created_unix": int(time.time()),
               "xsa_binary": str(xsa),
               "xsa_binary_sha256": xsa_sha}

    # ------------------------------------------------------------ builds
    out_b = out_dir / "a3_mode_b.xstk"
    out_b4 = out_dir / "a3_mode_b_j4.xstk"
    out_a = out_dir / "a3_mode_a.xstk"
    scratch_b = out_dir / "scratch_b"
    scratch_b4 = out_dir / "scratch_b4"
    scratch_a = out_dir / "scratch_a"
    cmd_b = [
        "token-build", "--input-mode", "tier1-sidecar",
        "--tokenizer-sidecar", A3_T1_MANIFEST,
        "-o", out_b, "-T", scratch_b, "-j", "1",
    ]
    r_b = run_cmd([xsa] + [str(a) for a in cmd_b], timeout=300)
    (logs_dir / "build_mode_b.log").write_text(
        "$ " + " ".join(str(a) for a in cmd_b) + "\n--- stderr ---\n"
        + r_b.stderr + "\n--- stdout ---\n" + r_b.stdout)
    if r_b.returncode != 0:
        raise GateError(f"mode (b) build failed rc={r_b.returncode}\n{r_b.stderr[-4000:]}")
    open_b, stats_b = parse_journal(r_b.stderr)
    cmd_b4 = [
        "token-build", "--input-mode", "tier1-sidecar",
        "--tokenizer-sidecar", A3_T1_MANIFEST,
        "-o", out_b4, "-T", scratch_b4, "-j", "4",
    ]
    r_b4 = run_cmd([xsa] + [str(a) for a in cmd_b4], timeout=300)
    (logs_dir / "build_mode_b_j4.log").write_text(
        "$ " + " ".join(str(a) for a in cmd_b4) + "\n--- stderr ---\n"
        + r_b4.stderr + "\n--- stdout ---\n" + r_b4.stdout)
    if r_b4.returncode != 0:
        raise GateError(f"mode (b) -j4 build failed rc={r_b4.returncode}\n{r_b4.stderr[-4000:]}")
    _, stats_b4 = parse_journal(r_b4.stderr)
    sha_b = sha256_file(out_b)
    sha_b4 = sha256_file(out_b4)
    if sha_b != sha_b4:
        raise GateError(f"-j invariance failed: {sha_b} != {sha_b4}")
    cmd_a = [
        "token-build", "--input-mode", "builtin-tokenizer",
        "--tokenizer", TOKENIZER_JSON,
        "--tokenizer-config", TOKENIZER_CONFIG,
        "--validate-against-tier1", A3_T1_MANIFEST,
        "-o", out_a, "-T", scratch_a, "-j", "1",
    ]
    r_a = run_cmd([xsa] + [str(a) for a in cmd_a], timeout=600)
    (logs_dir / "build_mode_a.log").write_text(
        "$ " + " ".join(str(a) for a in cmd_a) + "\n--- stderr ---\n"
        + r_a.stderr + "\n--- stdout ---\n" + r_a.stdout)
    if r_a.returncode != 0:
        raise GateError(f"mode (a) build failed rc={r_a.returncode}\n{r_a.stderr[-4000:]}")
    open_a, stats_a = parse_journal(r_a.stderr)
    mode_a_evidence = None
    for line in r_a.stderr.splitlines():
        if line.startswith("TOKEN_BUILD_MODE_A_EVIDENCE "):
            mode_a_evidence = json.loads(line.split(" ", 1)[1])
    if mode_a_evidence is None:
        raise GateError("mode (a) build did not emit TOKEN_BUILD_MODE_A_EVIDENCE")

    parsed_b = parse_container(out_b)
    parsed_a = parse_container(out_a)
    core_member_ids = [2, 3, 16, 17, 18]
    core_identity = {}
    for mid in core_member_ids:
        sha_b_m = hashlib.sha256(parsed_b["members"][mid]).hexdigest()
        sha_a_m = hashlib.sha256(parsed_a["members"][mid]).hexdigest()
        core_identity[member_name(mid)] = {
            "mode_b_sha256": sha_b_m,
            "mode_a_sha256": sha_a_m,
            "equal": sha_b_m == sha_a_m,
        }
        if sha_b_m != sha_a_m:
            raise GateError(f"mode (a)/(b) core member {member_name(mid)} differs")
    # Frozen Tier-2 A3 payload parity (headers differ by magic; payload regions equal).
    wave_member = parsed_b["members"][17]
    sa_member = parsed_b["members"][18]
    frozen_wave = (FROZEN_A3_TIER2_DIR / "shard_00000.bwt.wavelet.bin").read_bytes()
    frozen_sa = (FROZEN_A3_TIER2_DIR / "shard_00000.sa.samples.bin").read_bytes()
    if wave_member[39:] != frozen_wave[39:]:
        raise GateError("XSTW1 payload differs from frozen Tier-2 A3 wavelet payload")
    if sa_member[39:] != frozen_sa[39:]:
        raise GateError("XSTS1 payload differs from frozen Tier-2 A3 SA-sample payload")
    if hashlib.sha256(frozen_wave).hexdigest() != FROZEN_A3_WAVELET_SHA:
        raise GateError("frozen A3 wavelet file sha changed")
    if hashlib.sha256(frozen_sa).hexdigest() != FROZEN_A3_SA_SHA:
        raise GateError("frozen A3 SA-sample file sha changed")
    payload_parity = {
        "wavelet_payload_equal_to_frozen_tier2_a3": True,
        "sa_samples_payload_equal_to_frozen_tier2_a3": True,
        "wavelet_payload_sha256": hashlib.sha256(wave_member[39:]).hexdigest(),
        "sa_samples_payload_sha256": hashlib.sha256(sa_member[39:]).hexdigest(),
        "frozen_wavelet_file_sha256": FROZEN_A3_WAVELET_SHA,
        "frozen_sa_samples_file_sha256": FROZEN_A3_SA_SHA,
        "wavelet_header_magic": wave_member[:7].decode("ascii", "replace"),
        "sa_header_magic": sa_member[:7].decode("ascii", "replace"),
    }

    # ------------------------------------------------- build cost metrics
    member_sizes = {member_name(e["member_id"]): e["bytes"] for e in parsed_b["entries"]}
    build_metrics_b = {
        "out_bytes": out_b.stat().st_size,
        "out_sha256": sha_b,
        "wall_s": float(stats_b.get("wall_s", 0.0)),
        "peak_rss_kb": int(stats_b.get("peak_rss_kb", 0)),
        "rss_start_kb": int(stats_b.get("rss_start_kb", 0)),
        "rss_end_kb": int(stats_b.get("rss_end_kb", 0)),
        "threads": int(stats_b.get("threads", 1)),
        "scratch_peak_bytes": int(stats_b.get("scratch_peak_bytes", 0)),
        "pack_ms": float(stats_b.get("pack_ms", 0.0)),
        "index_validation_ms": float(stats_b.get("index_validation_ms", 0.0)),
        "tier1_open_ms": float(stats_b.get("tier1_open_ms", 0.0)),
        "loadavg": stats_b.get("loadavg", "n/a"),
        "plan_sha256": stats_b.get("plan_sha256", ""),
        "member_sizes": member_sizes,
        "shards": int(stats_b.get("shards", 0)),
        "docs": int(stats_b.get("docs", 0)),
        "tokens": int(stats_b.get("tokens", 0)),
        "n_symbols_total": int(stats_b.get("n_symbols_total", 0)),
        "chi_entries": 0,
        "j4_out_sha256": sha_b4,
        "j4_invariant": True,
    }
    build_metrics_a = {
        "out_bytes": out_a.stat().st_size,
        "out_sha256": sha256_file(out_a),
        "wall_s": float(stats_a.get("wall_s", 0.0)),
        "peak_rss_kb": int(stats_a.get("peak_rss_kb", 0)),
        "threads": int(stats_a.get("threads", 1)),
        "loadavg": stats_a.get("loadavg", "n/a"),
        "mode_a_validation_wall_sec": mode_a_evidence.get("wall_sec"),
        "content_hashes_verified": mode_a_evidence.get("content_hashes_verified"),
        "boundary_rank_checks": mode_a_evidence.get("boundary_rank_checks"),
        "byte_roundtrip_docs": mode_a_evidence.get("byte_roundtrip_docs"),
        "implementation_identity": mode_a_evidence.get("implementation_identity"),
        "input_hashes_count": len(mode_a_evidence.get("input_hashes", [])),
    }
    # Core projection comparison: 2.829 MB projection; frozen A3 8,723,133 B.
    core_members_bytes = sum(parsed_b["members"][mid].__len__() for mid in core_member_ids)
    storage_comparison = {
        "xstk1_bytes": out_b.stat().st_size,
        "core_members_bytes_docs_shard_dir_c_wavelet_sa": core_members_bytes,
        "core_projection_bytes": 2_829_000,
        "xstk1_vs_projection_bytes_delta": out_b.stat().st_size - 2_829_000,
        "frozen_a3_tier2_bytes": 8_723_133,
        "frozen_a3_tier2_chi_entries": 210_352,
        "frozen_a3_tier2_build_wall_g1_s": 31.827,
        "frozen_a3_tier2_build_wall_g3_s": 0.30,
        "frozen_a3_tier2_peak_rss_kb": 242_560,
        "xstk1_size_ratio_vs_frozen": out_b.stat().st_size / 8_723_133.0,
        "note": "v1 core omits token-chi (0 entries); exact histograms need no chi",
    }

    # ------------------------------------------------- query parity (A3)
    patterns_sorted = sorted(expected.keys(), key=lambda t: (len(t), t))
    pat_file = out_dir / "a3_patterns.ids"
    pat_file.write_text("".join(" ".join(map(str, p)) + "\n" for p in patterns_sorted))
    cmd_q = [
        "token-view", "--token-index", out_b, "--tokenizer-sidecar", A3_T1_MANIFEST,
        "--patterns", pat_file, "--op", "next-token", "--repeat", "3", "-j", "1",
    ]
    r_q = run_cmd([xsa] + [str(a) for a in cmd_q], timeout=600)
    (logs_dir / "query_next_token.log").write_text(
        "$ " + " ".join(str(a) for a in cmd_q) + "\n--- stderr ---\n"
        + r_q.stderr + "\n--- stdout ---\n" + r_q.stdout)
    if r_q.returncode != 0:
        raise GateError(f"token-index next-token query failed rc={r_q.returncode}\n{r_q.stderr[-4000:]}")
    recs = [json.loads(line) for line in r_q.stdout.splitlines() if line.strip()]
    if len(recs) != len(patterns_sorted):
        raise GateError(f"query returned {len(recs)} records for {len(patterns_sorted)} patterns")
    comparisons = []
    answer_fields = []
    for pid, (rec, pat) in enumerate(zip(recs, patterns_sorted)):
        exp = expected[pat]
        check_next_schema(rec, pid, list(pat), f"a3 pid {pid}")
        compare_record(rec, exp, f"a3 pid {pid} pattern {list(pat)}")
        comparisons.append({
            "pattern_id": pid,
            "pattern": list(pat),
            "depth": len(pat),
            "expected_source": exp["source"],
            "match": True,
            "status": rec["status"],
            "raw_support": rec["raw_support"],
            "content_support": rec["content_support"],
            "sep_count": rec["sep_count"],
            "histogram_size": len(rec["next_symbol_histogram"]),
            "byte_interval_width": rec["byte_interval_width"],
            "rows_located": rec["rows_located"],
            "lf_steps": rec["lf_steps"],
            "sidecar_rank_calls": rec["sidecar_rank_calls"],
            "sidecar_token_reads": rec["sidecar_token_reads"],
            "query_us_cold": rec["query_us_cold"],
            "query_us_warm": rec["query_us_warm"],
        })
        answer_fields.append({k: v for k, v in rec.items() if k not in TIMING_KEYS})
    # SEP/doc probes assertions.
    sep_probe_ok = {}
    for p in depth_info["sep_doc_probes"]:
        rec = recs[patterns_sorted.index(tuple(p["pattern"]))]
        if p["label"] == "doc0_last_token_sep_next":
            sep_probe_ok["sep_present_in_histogram"] = (100278 in
                {int(k) for k in rec["next_symbol_histogram"]})
            if not sep_probe_ok["sep_present_in_histogram"]:
                raise GateError("SEP doc-end probe missing SEP in histogram")
        else:
            sep_probe_ok["cross_boundary_expected_support"] = p["oracle_raw_support"]
            sep_probe_ok["cross_boundary_observed_support"] = rec["raw_support"]
    # depth 1..16 coverage check.
    depth_sample_pats = [tuple(p) for p in depth_info["depth_patterns"]]
    for d, pat in enumerate(depth_sample_pats, start=1):
        rec = recs[patterns_sorted.index(pat)]
        if len(pat) != d or rec["raw_support"] < 1:
            raise GateError(f"depth {d} sample missing/empty")
    depth_counts = Counter(len(r["pattern"]) for r in comparisons)
    for d in range(1, 17):
        if depth_counts.get(d, 0) == 0:
            raise GateError(f"no depth {d} comparison in A3 parity set")

    open_q, stats_q = parse_journal(r_q.stderr)
    # Per-query index counters from stderr.
    index_query_lines = [parse_kv_line(l) for l in r_q.stderr.splitlines()
                         if l.startswith("TOKEN_VIEW_INDEX_QUERY ")]
    if len(index_query_lines) != len(patterns_sorted):
        raise GateError("TOKEN_VIEW_INDEX_QUERY line count mismatch")
    cold = [float(r["query_us_cold"]) for r in recs]
    warm = [float(r["query_us_warm"]) for r in recs]
    by_depth: dict[str, dict] = {}
    for row in comparisons:
        d = str(row["depth"])
        b = by_depth.setdefault(d, {"n": 0, "status_counts": {}, "supports": [],
                                    "cold_us": [], "warm_us": [], "hist_sizes": []})
        b["n"] += 1
        b["status_counts"][row["status"]] = b["status_counts"].get(row["status"], 0) + 1
        b["supports"].append(row["raw_support"])
        b["cold_us"].append(row["query_us_cold"])
        b["warm_us"].append(row["query_us_warm"])
        b["hist_sizes"].append(row["histogram_size"])
    depth_metrics = {}
    for d, b in sorted(by_depth.items(), key=lambda kv: int(kv[0])):
        depth_metrics[d] = {
            "n": b["n"],
            "status_counts": b["status_counts"],
            "support_max": max(b["supports"]),
            "support_sum": sum(b["supports"]),
            "histogram_size_max": max(b["hist_sizes"]),
            "latency_cold_us": latency_summary(b["cold_us"]),
            "latency_warm_us": latency_summary(b["warm_us"]),
        }
    query_metrics = {
        "patterns": len(patterns_sorted),
        "repeat": 3,
        "threads": 1,
        "latency_cold_us": latency_summary(cold),
        "latency_warm_us": latency_summary(warm),
        "latency_cold_ms_mean": sum(cold) / len(cold) / 1000.0,
        "latency_warm_ms_mean": sum(warm) / len(warm) / 1000.0,
        "by_depth": depth_metrics,
        "fanout": {
            "shards_queried_sum": int(stats_q.get("shards_queried_sum", 0)),
            "wavelet_rank_steps_sum": int(stats_q.get("wavelet_rank_steps_sum", 0)),
            "histogram_symbols_sum": int(stats_q.get("histogram_symbols_sum", 0)),
            "token_lf_steps_sum": int(stats_q.get("token_lf_steps_sum", 0)),
            "per_pattern_shards_queried": sorted({int(l["shards_queried"])
                                                    for l in index_query_lines}),
        },
        "startup": {
            "open_journal": open_q,
            "stats_journal": stats_q,
            "sidecar_validation_ms": float(open_q.get("sidecar_validation_ms", 0.0)),
            "index_open_validation_ms": float(open_q.get("index_open_validation_ms", 0.0)),
            "startup_ms": float(open_q.get("startup_ms", 0.0)),
            "rss_start_kb": int(stats_q.get("rss_start_kb", 0)),
            "max_rss_kb": int(stats_q.get("max_rss_kb", 0)),
            "rss_end_kb": int(stats_q.get("rss_end_kb", 0)),
            "open_fds": int(stats_q.get("open_fds", 0)),
        },
        "baseline_reference": {
            "frozen_tier2_a3_query_eval_mean_ms": 1.2114480836316943,
            "frozen_tier2_a3_lazy_load_sec": 0.0003,
            "w67_xsa_byte_view_a3_wall_s": 0.72,
            "w67_xsa_byte_view_a3_startup_ms": 138.0,
            "w67_xsa_byte_view_a3_peak_mb": 57.8,
            "note": "timings recorded honestly under observed host loadavg; "
                    "no serving threshold claim",
        },
        "loadavg": Path("/proc/loadavg").read_text().strip().split()[:3],
        "host_loadavg_note": "1/5/15-minute load averages observed when the query "
                             "metrics were assembled; timings are honest under "
                             "host contention, no serving threshold claim",
    }

    # ----------------------------------------- other operations + mode a query
    ops_log = []
    one_pat = out_dir / "one.ids"
    # Pick a small-support FORCED/FORK pattern from the A3 report for query op.
    query_pat = [1884, 315, 279]
    one_pat.write_text(" ".join(map(str, query_pat)) + "\n")
    ops_checks = {}
    for op, extra in [
        ("count", []),
        ("branch", ["-k", "2"]),
        ("query", []),
    ]:
        cmd = ["token-view", "--token-index", out_b, "--tokenizer-sidecar", A3_T1_MANIFEST,
               "--patterns", one_pat, "--op", op, *extra]
        r = run_cmd([xsa] + [str(a) for a in cmd], timeout=300)
        ops_log.append({"op": op, "command": [str(x) for x in cmd],
                        "returncode": r.returncode,
                        "stderr": r.stderr[-1500:], "stdout": r.stdout})
        if r.returncode != 0:
            raise GateError(f"token-index {op} failed: {r.stderr[-2000:]}")
        rec = json.loads(r.stdout.splitlines()[0])
        exp = expected[tuple(query_pat)]
        # common fields
        common_hist = rec.get("next_symbol_histogram")
        if op in ("count", "branch", "query"):
            for field in ("status", "raw_support", "content_support", "sep_count"):
                if rec[field] != exp[field]:
                    raise GateError(f"{op}: {field} mismatch")
        if op == "count":
            if "next_symbol_histogram" in rec:
                raise GateError("count must not include histogram")
        elif op == "branch":
            if rec["truncated"] is not True or len(rec["branches"]) != 2:
                raise GateError("branch top-2 shape mismatch")
            if sum(b["count"] for b in rec["branches"]) + rec["other"] != rec["raw_support"]:
                raise GateError("branch other accounting mismatch")
        elif op == "query":
            if rec["taken"] != rec["raw_support"] or rec["truncated"] is not False:
                raise GateError("query full support/taken mismatch")
            if len(rec["occurrences"]) != rec["taken"]:
                raise GateError("query occurrences/taken mismatch")
            # Compare occurrence set with the byte-path v1 query source.
            cmd_b_byte = ["token-view", "--container", A3_CONTAINER,
                          "--tokenizer-sidecar", A3_T1_MANIFEST,
                          "--patterns", one_pat, "--op", "query",
                          "--exact-budget", "100000"]
            rb = run_cmd([xsa] + [str(a) for a in cmd_b_byte], timeout=300)
            if rb.returncode != 0:
                raise GateError(f"byte-path query comparison failed: {rb.stderr[-1500:]}")
            rec_byte = json.loads(rb.stdout.splitlines()[0])
            set_tok = sorted(tuple(sorted(o.items())) for o in rec["occurrences"])
            set_byte = sorted(tuple(sorted(o.items())) for o in rec_byte["occurrences"])
            if set_tok != set_byte:
                raise GateError("token-index query occurrence spans/fields differ from byte path")
            ops_checks["query_occurrences_equal_byte_path"] = True
            ops_checks["query_occurrences"] = len(rec["occurrences"])
            ops_checks["query_occurrence_fields"] = list(rec["occurrences"][0].keys())
        ops_checks[op] = {
            "status": rec["status"], "raw_support": rec["raw_support"],
            "sep_count": rec["sep_count"], "content_support": rec["content_support"],
        }
    # exact-budget: refusal on query when support > budget; next-token allowed.
    budget_refusal = run_refusal(
        xsa,
        ["token-view", "--token-index", out_b, "--tokenizer-sidecar", A3_T1_MANIFEST,
         "--patterns", one_pat, "--op", "query", "--exact-budget", "1"],
        "EXACT_BUDGET_EXCEEDED", "query_exact_budget_refusal")
    r_budget_next = run_cmd(
        [xsa, "token-view", "--token-index", out_b, "--tokenizer-sidecar",
         A3_T1_MANIFEST, "--patterns", one_pat, "--op", "next-token",
         "--exact-budget", "1"], timeout=120)
    budget_next_ok = r_budget_next.returncode == 0
    if not budget_next_ok:
        raise GateError("next-token must not be blocked by --exact-budget")

    # Mode (a) index query parity (same 20+ patterns, answers equal mode b).
    cmd_qa = [
        "token-view", "--token-index", out_a, "--tokenizer-sidecar", A3_T1_MANIFEST,
        "--patterns", pat_file, "--op", "next-token", "-j", "1",
    ]
    r_qa = run_cmd([xsa] + [str(a) for a in cmd_qa], timeout=600)
    (logs_dir / "query_mode_a.log").write_text(
        "$ " + " ".join(str(a) for a in cmd_qa) + "\n--- stderr ---\n"
        + r_qa.stderr + "\n--- stdout ---\n" + r_qa.stdout)
    if r_qa.returncode != 0:
        raise GateError(f"mode (a) index query failed: {r_qa.stderr[-2000:]}")
    recs_a = [json.loads(l) for l in r_qa.stdout.splitlines() if l.strip()]
    if len(recs_a) != len(recs):
        raise GateError("mode (a) query record count mismatch")
    mode_a_query_equal = all(
        {k: v for k, v in ra.items() if k not in TIMING_KEYS}
        == {k: v for k, v in rb.items() if k not in TIMING_KEYS}
        for ra, rb in zip(recs_a, recs))
    if not mode_a_query_equal:
        raise GateError("mode (a) vs mode (b) token-index query answers differ")
    # Resume / corrupt-scratch behavior.
    resume_scratch = out_dir / "resume_scratch"
    resume_scratch.mkdir()
    plan_sha = parsed_b["manifest"]["shard_plan"]
    plan_rows = [{k: s[k] for k in (
        "shard_id", "doc_start", "doc_count", "token_start", "token_count",
        "n_symbols", "virtual_base", "separator_count", "terminator_count")}
        for s in plan_sha]
    plan_hash = hashlib.sha256(canonical_json_bytes(plan_rows)).hexdigest()
    members_journal = {}
    for mid, name in [(16, "shard_00000.c_table.bin"),
                      (17, "shard_00000.wavelet.bin"),
                      (18, "shard_00000.sa_samples.bin")]:
        e = next(e for e in parsed_b["entries"] if e["member_id"] == mid)
        b = parsed_b["members"][mid]
        (resume_scratch / name).write_bytes(b)
        members_journal[member_name(mid).split(".")[1]] = {
            "file": name, "bytes": len(b), "sha256": e["sha256"].hex()}
    (resume_scratch / "journal.jsonl").write_text(
        json.dumps({"phase": "planned", "plan_sha256": plan_hash, "shard_count": 1,
                    "n_symbols_total": 835804, "input_mode_id": 1,
                    "policy": parsed_b["manifest"]["policy"], "threads": 1}) + "\n"
        + json.dumps({"phase": "shard_verified", "plan_sha256": plan_hash,
                      "shard_id": 0, "members": members_journal}) + "\n")
    out_resume = out_dir / "a3_resume.xstk"
    r_res = run_cmd([xsa, "token-build", "--input-mode", "tier1-sidecar",
                     "--tokenizer-sidecar", A3_T1_MANIFEST, "-o", out_resume,
                     "-T", resume_scratch], timeout=300)
    (logs_dir / "build_resume.log").write_text(r_res.stderr + "\n" + r_res.stdout)
    if r_res.returncode != 0 or "source=resume" not in r_res.stderr:
        raise GateError(f"resume from verified scratch failed: {r_res.stderr[-2000:]}")
    if sha256_file(out_resume) != sha_b:
        raise GateError("resume output differs from fresh build")
    # Corrupt scratch: tamper one byte in a recorded member; must rebuild cleanly.
    corrupt_scratch = out_dir / "corrupt_scratch"
    corrupt_scratch.mkdir()
    # Recreate from the container because the successful resume cleaned its scratch.
    for mid, name in [(16, "shard_00000.c_table.bin"),
                      (17, "shard_00000.wavelet.bin"),
                      (18, "shard_00000.sa_samples.bin")]:
        b = bytearray(parsed_b["members"][mid])
        if mid == 16:
            b[600] ^= 0x01
        (corrupt_scratch / name).write_bytes(bytes(b))
    (corrupt_scratch / "journal.jsonl").write_text(
        json.dumps({"phase": "planned", "plan_sha256": plan_hash, "shard_count": 1,
                    "n_symbols_total": 835804, "input_mode_id": 1,
                    "policy": parsed_b["manifest"]["policy"], "threads": 1}) + "\n"
        + json.dumps({"phase": "shard_verified", "plan_sha256": plan_hash,
                      "shard_id": 0, "members": members_journal}) + "\n")
    out_corrupt = out_dir / "a3_corrupt_scratch_rebuilt.xstk"
    r_cor = run_cmd([xsa, "token-build", "--input-mode", "tier1-sidecar",
                     "--tokenizer-sidecar", A3_T1_MANIFEST, "-o", out_corrupt,
                     "-T", corrupt_scratch], timeout=300)
    (logs_dir / "build_corrupt_scratch.log").write_text(r_cor.stderr + "\n" + r_cor.stdout)
    if r_cor.returncode != 0 or "source=built" not in r_cor.stderr:
        raise GateError(f"corrupt scratch rebuild failed: {r_cor.stderr[-2000:]}")
    if sha256_file(out_corrupt) != sha_b:
        raise GateError("corrupt scratch rebuild output differs")
    foreign_scratch = out_dir / "foreign_scratch"
    foreign_scratch.mkdir()
    (foreign_scratch / "journal.jsonl").write_text(
        json.dumps({"phase": "planned", "plan_sha256": "0" * 64}) + "\n")
    foreign_refusal = run_refusal(
        xsa,
        ["token-build", "--input-mode", "tier1-sidecar",
         "--tokenizer-sidecar", A3_T1_MANIFEST,
         "-o", out_dir / "a3_foreign_scratch.xstk", "-T", foreign_scratch],
        "TOKEN_INDEX_SCRATCH_PLAN_MISMATCH", "build_foreign_scratch_plan_refusal",
        check_no_output=out_dir / "a3_foreign_scratch.xstk")

    # ------------------------------------------------- refusals (query+build)
    refusals = []
    tmp = out_dir / "refusal_inputs"
    tmp.mkdir()
    bad = tmp / "bad_sep.ids"
    bad.write_text("100278\n")
    empty_jsonl = tmp / "empty.jsonl"
    empty_jsonl.write_text("{\"pattern\":[]}\n")
    oor = tmp / "oor.ids"
    oor.write_text("1000000\n")
    ok_ids = tmp / "ok.ids"
    ok_ids.write_text("2 362 26038\n")
    refusals.append(run_refusal(
        xsa, ["token-view", "--token-index", out_b, "--tokenizer-sidecar", A3_T1_MANIFEST,
              "--patterns", bad, "--op", "next-token"],
        "INVALID_PATTERN", "query_invalid_pattern_sep_token"))
    refusals.append(run_refusal(
        xsa, ["token-view", "--token-index", out_b, "--tokenizer-sidecar", A3_T1_MANIFEST,
              "--patterns", empty_jsonl, "--patterns-format", "jsonl", "--op", "next-token"],
        "INVALID_PATTERN", "query_invalid_pattern_empty"))
    refusals.append(run_refusal(
        xsa, ["token-view", "--token-index", out_b, "--tokenizer-sidecar", A3_T1_MANIFEST,
              "--patterns", oor, "--op", "next-token"],
        "INVALID_PATTERN", "query_invalid_pattern_out_of_vocab"))
    # stale container hash in temp Tier-1 manifest copy.
    stale = json.loads(A3_T1_MANIFEST.read_text())
    stale["container"]["sha256"] = "0" * 64
    stale_path = tmp / "a3_manifest_stale_container.json"
    stale_path.write_text(json.dumps(stale))
    refusals.append(run_refusal(
        xsa, ["token-view", "--token-index", out_b, "--tokenizer-sidecar", stale_path,
              "--patterns", ok_ids, "--op", "next-token"],
        "sha256 mismatch", "query_stale_container_sha"))
    # wrong A3 manifest paired with the A10 container (temp manifest copy).
    a10m_for_pair = json.loads(A10_T1_MANIFEST.read_text())
    wrong_pair = json.loads(A3_T1_MANIFEST.read_text())
    wrong_pair["container"] = dict(a10m_for_pair["container"])
    wrong_pair_path = tmp / "a3_manifest_wrong_a10_container.json"
    wrong_pair_path.write_text(json.dumps(wrong_pair))
    refusals.append(run_refusal(
        xsa, ["token-view", "--token-index", out_b, "--tokenizer-sidecar",
              wrong_pair_path, "--patterns", ok_ids, "--op", "next-token"],
        "m15 bytes", "query_wrong_a3_a10_pairing", timeout=180))
    # source selector refusals.
    refusals.append(run_refusal(
        xsa, ["token-view", "--token-index", out_b, "--container", A3_CONTAINER,
              "--tokenizer-sidecar", A3_T1_MANIFEST, "--patterns", ok_ids,
              "--op", "next-token"],
        "TOKEN_VIEW_SOURCE_CONFLICT", "query_source_conflict"))
    refusals.append(run_refusal(
        xsa, ["token-view", "--tokenizer-sidecar", A3_T1_MANIFEST,
              "--patterns", ok_ids, "--op", "next-token"],
        "TOKEN_VIEW_SOURCE_REQUIRED", "query_source_required"))
    # SXI2 given where XSTK1 expected, and XSTK1 given where SXI2 expected.
    refusals.append(run_refusal(
        xsa, ["token-view", "--token-index", A3_CONTAINER,
              "--tokenizer-sidecar", A3_T1_MANIFEST, "--patterns", ok_ids,
              "--op", "next-token"],
        "TOKEN_INDEX_FORMAT_REFUSED", "query_xstk_reader_refuses_sxi2"))
    xstk_as_sxi2 = run_cmd(
        [xsa, "token-view", "--container", out_b, "--tokenizer-sidecar",
         A3_T1_MANIFEST, "--patterns", ok_ids, "--op", "next-token"], timeout=120)
    refusals.append({
        "label": "query_sxi2_reader_refuses_xstk1",
        "command": [str(xsa), "token-view", "--container", str(out_b),
                    "--tokenizer-sidecar", str(A3_T1_MANIFEST), "--patterns",
                    str(ok_ids), "--op", "next-token"],
        "returncode": xstk_as_sxi2.returncode,
        "must_contain": "not a container|unsupported|SXI2",
        "passed": (xstk_as_sxi2.returncode != 0
                   and '"type":"token_view"' not in (xstk_as_sxi2.stdout or "")),
        "stderr_tail": (xstk_as_sxi2.stderr or "")[-500:],
        "stdout_len": len(xstk_as_sxi2.stdout or ""),
    })
    # Container corruption / version / structure checks.
    def corrupt_and_run(name: str, mutate, must: str) -> dict:
        p = tmp / f"{name}.xstk"
        if callable(mutate):
            mutate(p)
        r = run_refusal(
            xsa, ["token-view", "--token-index", p, "--tokenizer-sidecar",
                  A3_T1_MANIFEST, "--patterns", ok_ids, "--op", "next-token"],
            must, f"container_{name}")
        return r
    def copy_flip(path: Path, offset: int, xor: int = 0x01):
        data = bytearray(out_b.read_bytes())
        data[offset] ^= xor
        path.write_bytes(data)
    refusals.append(corrupt_and_run("member_sha_flip", lambda p: copy_flip(p, 600),
                                    "TOKEN_INDEX_MEMBER_SHA_MISMATCH"))
    refusals.append(corrupt_and_run("bad_magic", lambda p: copy_flip(p, 0),
                                    "TOKEN_INDEX_HEADER_MISMATCH"))
    def set_version(path: Path):
        data = bytearray(out_b.read_bytes())
        struct.pack_into("<I", data, 8, 2)
        path.write_bytes(data)
    refusals.append(corrupt_and_run("bad_version", set_version,
                                    "TOKEN_INDEX_UNSUPPORTED_VERSION"))
    refusals.append(corrupt_and_run(
        "truncated", lambda p: p.write_bytes(out_b.read_bytes()[:100]),
        "TOKEN_INDEX_TRUNCATED"))
    refusals.append(corrupt_and_run("header_identity_flip", lambda p: copy_flip(p, 148),
                                    "TOKEN_INDEX_MANIFEST_MISMATCH"))
    # Structural member corruptions (repacked with valid receipts/checksum).
    def repack_mutated(name: str, override_mid: int, mutator, must: str) -> dict:
        parsed = parse_container(out_b)
        b = bytearray(parsed["members"][override_mid])
        mutator(b, parsed)
        p = tmp / f"{name}.xstk"
        repack_container(parsed, p, {override_mid: bytes(b)})
        return run_refusal(
            xsa, ["token-view", "--token-index", p, "--tokenizer-sidecar",
                  A3_T1_MANIFEST, "--patterns", ok_ids, "--op", "next-token"],
            must, f"container_{name}")
    def docs_gap_mut(b: bytearray, _parsed):
        # docs header 31 B, row 5 at 31 + 5*16, token_first u64.
        struct.pack_into("<Q", b, 31 + 5 * 16, struct.unpack_from("<Q", b, 31 + 5 * 16)[0] + 1)
    refusals.append(repack_mutated("docs_gap", 2, docs_gap_mut, "TOKEN_INDEX_DOCS_INVALID"))
    def shard_dir_mut(b: bytearray, _parsed):
        # row 0 virtual_base at 23 + 40
        struct.pack_into("<Q", b, 23 + 40, 1)
    refusals.append(repack_mutated("shard_dir_virtual_base", 3, shard_dir_mut,
                                   "TOKEN_INDEX_SHARD_DIR_MISMATCH"))
    def c_table_mut(b: bytearray, _parsed):
        # C[TERM] += 1 -> TERM frequency mismatch (C[sigma]=N still).
        off = 31 + 8 * 100279
        struct.pack_into("<Q", b, off, struct.unpack_from("<Q", b, off)[0] + 1)
    refusals.append(repack_mutated("c_table_term_freq", 16, c_table_mut,
                                   "TOKEN_INDEX_C_TABLE_MISMATCH"))
    def wavelet_mut(b: bytearray, _parsed):
        n = 835804
        nbytes = (n + 7) // 8
        off = 39 + 17 * 8 + nbytes + 4 * 1
        struct.pack_into("<I", b, off, 0xFFFFFFFF)
    refusals.append(repack_mutated("wavelet_rank_block", 17, wavelet_mut,
                                   "TOKEN_INDEX_WAVELET_INVALID"))
    def sa_mut(b: bytearray, _parsed):
        struct.pack_into("<Q", b, 39, 835804 + 1000)
    refusals.append(repack_mutated("sa_sample_out_of_range", 18, sa_mut,
                                   "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE"))
    # Identity mismatch against a differently-hashed but self-consistent Tier-1.
    tok_copy = tmp / "tokenizer_modified.json"
    tok_copy.write_bytes(TOKENIZER_JSON.read_bytes() + b"\n")
    mod_manifest = json.loads(A3_T1_MANIFEST.read_text())
    mod_manifest["tokenizer"]["path"] = str(tok_copy)
    mod_manifest["tokenizer"]["sha256"] = sha256_file(tok_copy)
    mod_manifest_path = tmp / "a3_manifest_mod_tokenizer.json"
    mod_manifest_path.write_text(json.dumps(mod_manifest))
    refusals.append(run_refusal(
        xsa, ["token-view", "--token-index", out_b, "--tokenizer-sidecar",
              mod_manifest_path, "--patterns", ok_ids, "--op", "next-token"],
        "TOKEN_INDEX_IDENTITY_MISMATCH", "query_identity_mismatch_manifest_sha"))
    # Build refusals.
    nonexistent_out = out_dir / "should_not_exist.xstk"
    refusals.append(run_refusal(
        xsa, ["token-build", "--tokenizer-sidecar", A3_T1_MANIFEST, "-o", nonexistent_out],
        "TOKEN_INDEX_INPUT_MODE_REQUIRED", "build_missing_input_mode",
        check_no_output=nonexistent_out))
    refusals.append(run_refusal(
        xsa, ["token-build", "--input-mode", "weird-mode", "--tokenizer-sidecar",
              A3_T1_MANIFEST, "-o", nonexistent_out],
        "TOKEN_INDEX_INPUT_MODE_REQUIRED", "build_unknown_input_mode",
        check_no_output=nonexistent_out))
    refusals.append(run_refusal(
        xsa, ["token-build", "--input-mode", "tier1-sidecar", "--input-mode",
              "builtin-tokenizer", "--tokenizer-sidecar", A3_T1_MANIFEST,
              "-o", nonexistent_out],
        "TOKEN_INDEX_INPUT_MODE_REQUIRED", "build_both_input_modes",
        check_no_output=nonexistent_out))
    refusals.append(run_refusal(
        xsa, ["token-build", "--input-mode", "tier1-sidecar", "--tokenizer-sidecar",
              A3_T1_MANIFEST, "--tokenizer", TOKENIZER_JSON, "-o", nonexistent_out],
        "TOKEN_INDEX_INPUT_MODE_REQUIRED", "build_cross_mode_flags_b",
        check_no_output=nonexistent_out))
    refusals.append(run_refusal(
        xsa, ["token-build", "--input-mode", "builtin-tokenizer", "--tokenizer",
              TOKENIZER_JSON, "--validate-against-tier1", A3_T1_MANIFEST,
              "-o", nonexistent_out],
        "TOKEN_INDEX_TIER1_REFERENCE_REQUIRED", "build_mode_a_missing_config",
        check_no_output=nonexistent_out))
    refusals.append(run_refusal(
        xsa, ["token-build", "--input-mode", "tier1-sidecar", "--tokenizer-sidecar",
              A3_T1_MANIFEST, "--emit-tier1", tmp, "-o", nonexistent_out],
        "TOKEN_INDEX_TIER1_EMIT_UNSUPPORTED_W78A", "build_emit_tier1_deferred",
        check_no_output=nonexistent_out))
    refusals.append(run_refusal(
        xsa, ["token-build", "--input-mode", "tier1-sidecar", "--tokenizer-sidecar",
              "s3://bucket/a3/manifest.json", "-o", nonexistent_out],
        "TOKEN_INDEX_NONLOCAL_INPUT_REFUSED", "build_nonlocal_manifest",
        check_no_output=nonexistent_out))
    existing_out = tmp / "exists.xstk"
    existing_out.write_bytes(b"x")
    refusals.append(run_refusal(
        xsa, ["token-build", "--input-mode", "tier1-sidecar", "--tokenizer-sidecar",
              A3_T1_MANIFEST, "-o", existing_out],
        "TOKEN_INDEX_OUTPUT_EXISTS", "build_output_exists"))
    # Output inside a bound-input directory (temp manifest copy's directory).
    bound_dir_manifest = tmp / "a3_manifest_bound_dir.json"
    bound_dir_manifest.write_text(A3_T1_MANIFEST.read_text())
    inside_out = tmp / "inside_bound.xstk"
    refusals.append(run_refusal(
        xsa, ["token-build", "--input-mode", "tier1-sidecar", "--tokenizer-sidecar",
              bound_dir_manifest, "-o", inside_out],
        "TOKEN_INDEX_OUTPUT_PATH_REFUSED", "build_output_inside_bound_input_dir",
        check_no_output=inside_out))
    # Stored token ID >= 100278 refusal via self-consistent temp Tier-1 copy.
    stream_bytes = bytearray(
        Path(a3m["files"]["token_id_stream"]["path"]).read_bytes())
    set_17bit_token(stream_bytes, 100, 100278)
    bad_stream = tmp / "A3_tier1_token_ids_bad.bin"
    bad_stream.write_bytes(bytes(stream_bytes))
    bad_manifest = json.loads(A3_T1_MANIFEST.read_text())
    bad_stream_sha = sha256_file(bad_stream)
    bad_manifest["files"]["token_id_stream"]["path"] = str(bad_stream)
    bad_manifest["files"]["token_id_stream"]["bytes"] = len(stream_bytes)
    bad_manifest["files"]["token_id_stream"]["sha256"] = bad_stream_sha
    bad_manifest["token_id_stream"]["path"] = str(bad_stream)
    bad_manifest["token_id_stream"]["sha256"] = bad_stream_sha
    bad_manifest["checksum"]["value"] = hashlib.sha256(
        canonical_json_bytes(bad_manifest["files"])).hexdigest()
    bad_manifest_path = tmp / "a3_manifest_invalid_stored_id.json"
    bad_manifest_path.write_text(json.dumps(bad_manifest))
    invalid_id_out = out_dir / "should_not_exist_invalid_id.xstk"
    refusals.append(run_refusal(
        xsa, ["token-build", "--input-mode", "tier1-sidecar", "--tokenizer-sidecar",
              bad_manifest_path, "-o", invalid_id_out],
        "TOKEN_INDEX_INVALID_TOKEN_ID", "build_stored_token_id_ge_100278",
        check_no_output=invalid_id_out, timeout=300))
    # Mode (a) tokenizer policy refusal (corrupt config JSON in temp copy).
    bad_cfg = tmp / "bad_config.json"
    bad_cfg.write_text("{not json")
    refusals.append(run_refusal(
        xsa, ["token-build", "--input-mode", "builtin-tokenizer", "--tokenizer",
              TOKENIZER_JSON, "--tokenizer-config", bad_cfg,
              "--validate-against-tier1", A3_T1_MANIFEST,
              "-o", out_dir / "should_not_exist_modea_badcfg.xstk"],
        "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED", "build_mode_a_bad_config_policy",
        check_no_output=out_dir / "should_not_exist_modea_badcfg.xstk"))
    refusals.append(budget_refusal)
    refusals.extend([foreign_refusal])
    refusal_failures = [r for r in refusals if not r["passed"]]
    if refusal_failures:
        raise GateError(f"refusal failures: {[r['label'] for r in refusal_failures]}")

    # -------------------------------------------- byte SXI2 unchanged tests
    byte_checks = {}
    byte_logs = {}
    if not args.skip_byte_pins:
        for script, label, timeout in [
            (REPO / "xsa/tests/token_view.py", "token_view_bytes", 600),
            (REPO / "xsa/tests/tier1_sidecar.py", "tier1_sidecar", 600),
            (REPO / "xsa/tests/build_pfp.py", "byte_sxi2_pins", 600),
        ]:
            r = run_cmd([sys.executable, script, xsa], timeout=timeout)
            log_name = f"{label}.log"
            (logs_dir / log_name).write_text(
                f"$ {sys.executable} {script} {xsa}\nrc={r.returncode}\n"
                f"--- stderr ---\n{r.stderr}\n--- stdout ---\n{r.stdout}")
            byte_logs[label] = f"logs/{log_name}"
            byte_checks[label] = {"returncode": r.returncode,
                                  "passed": r.returncode == 0,
                                  "stdout_tail": (r.stdout or "")[-500:]}
            if r.returncode != 0:
                raise GateError(f"byte-path test {label} failed rc={r.returncode}\n{r.stderr[-2000:]}")
    byte_stack_files = [
        "xsa/src/sxi2.rs", "xsa/src/sxi.rs", "xsa/src/qlite.rs",
        "xsa/src/build.rs", "xsa/src/build_pfp.rs", "xsa/src/docstarts.rs",
    ]
    diff_proc = run_cmd(["git", "-C", str(REPO), "diff", "--name-only",
                         args.byte_baseline, "--",
                         *byte_stack_files], timeout=60)
    touched_byte_stack = [x for x in diff_proc.stdout.splitlines() if x.strip()]
    if diff_proc.returncode != 0:
        raise GateError(f"git diff check failed: {diff_proc.stderr[-500:]}")
    if touched_byte_stack:
        raise GateError(f"byte SXI2 stack sources changed: {touched_byte_stack}")
    byte_unchanged = {
        "sxi2_writer_and_reader_source_untouched": True,
        "byte_stack_sources_diff_vs_baseline": touched_byte_stack,
        "checks": byte_checks,
        "logs": byte_logs,
        "note": "xsa/tests/build_pfp.py asserts the SXI2 v10 shape, exact member "
                "layout, deterministic bytes and resume adoption; token_view.py "
                "and tier1_sidecar.py cover byte token-view and Tier-1 sample-rows "
                "paths. sxi2.rs/sxi.rs/qlite.rs/build*.rs/docstarts.rs are "
                "byte-identical to baseline 38cbc6a5.",
    }

    # -------------------------------------------------- no-mutation snapshot
    snap_after = stat_snapshot(snap_paths)
    changed = [p for p in snap_before if snap_before[p] != snap_after.get(p)]
    no_mutation = {
        "checked_paths": len(snap_before),
        "changed_paths": changed,
        "passed": not changed,
        "paths": sorted(snap_before.keys()),
    }
    if changed:
        raise GateError(f"NO-MUTATION FAILURE: changed paths: {changed}")

    # ---------------------------------------------------------- write receipts
    identity = {
        "schema": "sxgc-arch-b-token-index-prototype-w78a-identity-v1",
        "created_unix": int(time.time()),
        "lane": "W78A (A3-first prototype core)",
        "baseline_main": "38cbc6a5adfd3d08d2309b05b345df6236452cd2",
        "worktree_commit": subprocess.run(
            ["git", "-C", str(REPO), "rev-parse", "HEAD"],
            capture_output=True, text=True).stdout.strip(),
        "xsa_binary": str(xsa),
        "xsa_binary_sha256": xsa_sha,
        "frozen_sources_verified": frozen,
        "a3_tier1_manifest_sha256": FROZEN_SHA[str(A3_T1_MANIFEST)],
        "a3_tier2_manifest_sha256": FROZEN_SHA[str(A3_T2_MANIFEST)],
        "a3_container_sha256": A3_CONTAINER_SHA,
        "tokenizer_sha256": FROZEN_SHA[str(TOKENIZER_JSON)],
        "tokenizer_config_sha256": FROZEN_SHA[str(TOKENIZER_CONFIG)],
        "mode_b": {
            "input_mode": "tier1_sidecar_local",
            "input_mode_id": 1,
            "out_bytes": out_b.stat().st_size,
            "out_sha256": sha_b,
            "manifest_member_sha256": hashlib.sha256(parsed_b["members"][1]).hexdigest(),
            "members": [
                {"member_id": e["member_id"], "name": member_name(e["member_id"]),
                 "codec": e["codec"], "bytes": e["bytes"], "count": e["count"],
                 "sha256": e["sha256"].hex()} for e in parsed_b["entries"]],
        },
        "mode_a": {
            "input_mode": "builtin_tokenizer_local_validated_against_tier1",
            "input_mode_id": 2,
            "out_bytes": out_a.stat().st_size,
            "out_sha256": sha256_file(out_a),
            "manifest_member_sha256": hashlib.sha256(parsed_a["members"][1]).hexdigest(),
            "implementation_identity": mode_a_evidence.get("implementation_identity"),
            "tokenizer_identity": parsed_a["manifest"]["tokenizer"],
            "mode_a_validation": parsed_a["manifest"].get("mode_a_validation"),
        },
        "mode_a_b_core_members": core_identity,
        "container_design_notes": {
            "header_bytes": 520,
            "design_gap": "design §5.2 fixed header lists fields summing to 520 B "
                          "(not 512); supervisor decision: keep all fields and set "
                          "header_bytes=520 fixed, 8-byte aligned, payload at 520; "
                          "any header mismatch refuses by name.",
            "directory_entry_bytes": 72,
            "directory_design_gap": "design §5.7 enumerates 76 B of directory entry "
                                    "fields (two reserved u32) while fixing 72 B entries "
                                    "and member_entry_bytes=72; the second unused "
                                    "reserved u32 is folded so entries are exactly 72 B.",
            "magic": "XSTK1\\0\\0\\0",
            "member_magics": ["XSTW1\\0\\0", "XSTS1\\0\\0", "XSTC1\\0\\0",
                              "XSTD1\\0\\0", "XSHD1\\0\\0"],
            "token_chi_v1_core": False,
        },
        "input_mode_semantics": {
            "exactly_one_source_selector_query": ["--container", "--token-index"],
            "query_source_refusal_names": ["TOKEN_VIEW_SOURCE_REQUIRED",
                                            "TOKEN_VIEW_SOURCE_CONFLICT"],
            "build_input_modes": ["tier1-sidecar (mode b)",
                                  "builtin-tokenizer (mode a, W78B component integrated)"],
            "emit_refresh_tier1": "deferred to a later lane; W78A refuses by name",
        },
    }
    metrics = {
        "schema": "sxgc-arch-b-token-index-prototype-w78a-metrics-v1",
        "created_unix": int(time.time()),
        "build": {
            "mode_b": build_metrics_b,
            "mode_a": build_metrics_a,
            "storage_comparison": storage_comparison,
        },
        "query": query_metrics,
        "operations": {"log": "logs/query_ops.log", "checks": ops_checks,
                       "exact_budget_query_refusal": budget_refusal["passed"],
                       "exact_budget_next_token_allowed": budget_next_ok},
        "resume": {"verified_scratch_reused": True, "corrupt_scratch_rebuilt": True,
                   "foreign_plan_refused": foreign_refusal["passed"]},
    }
    parity = {
        "schema": "sxgc-arch-b-token-index-prototype-w78a-parity-v1",
        "gate_id": "ARCH-B-TOKEN-INDEX-PARITY-A3-W78A",
        "created_unix": int(time.time()),
        "stage": "a3",
        "assets": {
            "tier1_manifest": str(A3_T1_MANIFEST),
            "tier1_manifest_sha256": FROZEN_SHA[str(A3_T1_MANIFEST)],
            "tier2_manifest": str(A3_T2_MANIFEST),
            "tier2_manifest_sha256": FROZEN_SHA[str(A3_T2_MANIFEST)],
            "container": str(A3_CONTAINER),
            "container_sha256": A3_CONTAINER_SHA,
        },
        "expected_notes": expected_notes,
        "depth_and_sep_probes": depth_info,
        "comparisons": comparisons,
        "all_match": all(c["match"] for c in comparisons),
        "patterns": len(comparisons),
        "depth_coverage_1_16": {str(k): depth_counts[k] for k in range(1, 17)},
        "sep_doc_probe_checks": sep_probe_ok,
        "frozen_tier2_payload_parity": payload_parity,
        "mode_a_b_core_member_identity": core_identity,
        "mode_a_query_answers_equal_mode_b": mode_a_query_equal,
        "operations": ops_checks,
        "schema_compatible_sxgc_arch_b_token_view_next_token_schema_v1": True,
        "no_mutation": no_mutation,
        "byte_sxi2_unchanged": byte_unchanged,
        "no_a10_or_100gb_claim": True,
        "notes": [
            "A3-only gate: no A10/10GB/100GB run; no Tier-1/Tier-2/container write.",
            "Frozen Tier-2 A3 oracle and accepted report/canonical/framing expectations compared read-only.",
            "Both local modes built; core member hashes identical; query answers identical.",
            "XSTW1/XSTS1 payload regions byte-equal to frozen Tier-2 A3 payloads.",
            "Byte-path JSONL counters report 0 for token-index queries; index counters on stderr.",
            "Timings are honest measurements under observed host loadavg; no serving claim.",
        ],
    }
    (receipt_dir / "identity.json").write_text(json.dumps(identity, indent=1) + "\n")
    (receipt_dir / "metrics.json").write_text(json.dumps(metrics, indent=1) + "\n")
    (receipt_dir / "refusals.json").write_text(json.dumps({
        "schema": "sxgc-arch-b-token-index-prototype-w78a-refusals-v1",
        "created_unix": int(time.time()),
        "refusals": refusals,
        "passed": sum(1 for r in refusals if r["passed"]),
        "total": len(refusals),
    }, indent=1) + "\n")
    (receipt_dir / "parity.json").write_text(json.dumps(parity, indent=1) + "\n")
    summary = {
        "schema": "sxgc-arch-b-token-index-prototype-w78a-summary-v1",
        "created_unix": int(time.time()),
        "gate_wall_sec": time.time() - t_gate,
        "host_loadavg_start": gate_loadavg_start,
        "host_loadavg_end": Path("/proc/loadavg").read_text().strip().split()[:3],
        "all_pass": True,
        "a3_patterns_match": parity["all_match"],
        "a3_patterns": len(comparisons),
        "refusals_passed": sum(1 for r in refusals if r["passed"]),
        "refusals_total": len(refusals),
        "no_mutation": no_mutation,
        "byte_sxi2_unchanged": byte_unchanged,
        "mode_a_b_core_identical": all(v["equal"] for v in core_identity.values()),
        "payload_parity_with_frozen_tier2_a3": payload_parity,
        "xstk1_bytes": out_b.stat().st_size,
        "build_wall_s_mode_b": build_metrics_b["wall_s"],
        "build_wall_s_mode_a": build_metrics_a["wall_s"],
        "build_peak_rss_kb_mode_b": build_metrics_b["peak_rss_kb"],
        "build_peak_rss_kb_mode_a": build_metrics_a["peak_rss_kb"],
        "query_latency_cold_us": query_metrics["latency_cold_us"],
        "query_latency_warm_us": query_metrics["latency_warm_us"],
        "loadavg": query_metrics["loadavg"],
        "a10_or_100gb_claim": False,
    }
    (receipt_dir / "gate_summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    # Also write operation logs to logs/query_ops.log if not already.
    if not (logs_dir / "query_ops.log").exists():
        (logs_dir / "query_ops.log").write_text(json.dumps(ops_log, indent=1) + "\n")
    oracle.close()
    print("token-index W78A gate PASS")
    print(f"A3 parity: {len(comparisons)}/{len(comparisons)} patterns exact; "
          f"refusals {sum(1 for r in refusals if r['passed'])}/{len(refusals)}")
    print(f"XSTK1 {out_b.stat().st_size} B; mode-b wall {build_metrics_b['wall_s']:.3f}s "
          f"RSS {build_metrics_b['peak_rss_kb']} KB; mode-a wall {build_metrics_a['wall_s']:.3f}s "
          f"RSS {build_metrics_a['peak_rss_kb']} KB")
    print(f"query cold mean {query_metrics['latency_cold_ms_mean']:.4f} ms, "
          f"warm mean {query_metrics['latency_warm_ms_mean']:.4f} ms")
    shutil.rmtree(out_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except GateError as e:
        print(f"GATE ERROR: {e}", file=sys.stderr)
        sys.exit(2)
