#!/usr/bin/env python3
"""W104 product XSTK2 global token-space index A3 global gate (implementation lane).

Runs the product `xsa token-build` / `xsa token-view` binary on the accepted A3
Tier-1 assets (read-only) and verifies:
  * product XSTK2 v2 global container (560 B header, 72 B directory/footer,
    global docs/token_starts, one global C/wavelet/FM/SA structure, one global
    TERM, SEP after every document including empty, optional global-only
    exec_range_dir excluded from logical identity/query, optional 248 B
    span_binding);
  * independent full-order direct suffix-array oracle on all N positions
    (W100/W102 committed lab oracle) and byte-identical global logical members
    from an independent C++ XSTK2 writer built from that oracle order;
  * range-size invariance across >=2 execution range policies (logical digest,
    logical members, next-token/count/branch/query JSONL and byte spans);
  * exact 38/38 A3 pattern parity vs frozen Tier-2 read-only positive control,
    canonical vectors/report/framing probes, and independent direct-scan query
    oracle for all four ops; exact schema v1 field order/accounting/SEP/no-TERM;
  * accepted A3 Tier-1 read-only span equality (direct bound tokenizer spans ==
    accepted Tier-1 sidecar spans) and sidecar-free default counters;
  * fail-closed XSTK1/SXI2/version/corruption/structure/identity/logical-digest
    refusals and query refusals, with no JSONL stdout on refusal;
  * frozen/read-only asset no-mutation snapshots (Tier-1/Tier-2/canonical
    vectors/tokenizer/container) and historical receipt non-modification;
  * honest build/expansion/query/RSS/locate cost for the product binary;
  * product path-unification guard evidence and honest whole-product baseline.

This is product implementation verification; acceptance is NOT claimed here.
No A10/10GB/100GB/Pile/serving/scale run, no push/merge.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "gates"))
import token_index_parity as tip  # noqa: E402
import token_pfp_census as w95  # noqa: E402

RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/product-xstk2-w104"
GUARD = ROOT / "gates/path_unification_guard.py"
W101_REGISTER = ROOT / "gates/receipts/architecture-b/token-space-index/format-guard-w101/format_rules_register.json"
W104_REGISTER = RECEIPT / "format_rules_register_w104.json"
ORACLE_CPP = ROOT / "gates/token_space_global_lab.cpp"
XSTK2_LAB_CPP = ROOT / "gates/xstk2_container_lab.cpp"
SEP = 100278
TERM = 100279
CONTENT_MAX = 100277
ALPHABET = 100280
HEADER_BYTES = 560
MEMBER_ENTRY_BYTES = 72
FOOTER_BYTES = 72
SPAN_BINDING_BYTES = 248
POLICY_A3 = "xsep_v1_flags1_last_partial_tail"
XSTK2_PATH_FILES = [
    "xsa/src/xstk2.rs",
    "xsa/src/symbol_expansion.rs",
    "xsa/src/token_build.rs",
    "xsa/src/token_view.rs",
]
XSTK2_MODIFIED_WITH_PREEXISTING_TEST_HARNESS = "xsa/src/token_tokenizer.rs"

IDENTITY_NAMES = [
    "tier1_manifest_sha256", "tokenizer_sha256", "container_sha256", "raw_sha256",
    "m15_sha256", "seps_sha256", "meta_sha256", "token_id_stream_sha256",
    "docs_sha256", "token_counts_sha256", "logical_index_sha256",
]
SCHEMA_FIELDS = [
    "type", "op", "pattern_id", "pattern", "status", "raw_support",
    "content_support", "sep_count", "vocab_size", "byte_interval_width",
    "byte_spelling_len", "rows_located", "lf_steps", "max_lf_steps",
    "rejected_start", "rejected_end", "rejected_token_mismatch",
    "rejected_cross_doc", "rejected_out_of_range", "sidecar_rank_calls",
    "sidecar_token_reads", "query_us_cold", "query_us_warm",
]
TIMING_FIELDS = ("query_us_cold", "query_us_warm")
INVALID_KINDS = [
    ("xstk1_magic", "TOKEN_INDEX_SHARDED_XSTK1_REFUSED", False),
    ("sxi2_magic", "TOKEN_INDEX_FORMAT_REFUSED", False),
    ("version3", "TOKEN_INDEX_VERSION_UNSUPPORTED", False),
    ("version1", "TOKEN_INDEX_SHARDED_XSTK1_REFUSED", False),
    ("flags1", "TOKEN_INDEX_VERSION_UNSUPPORTED", False),
    ("header_bytes_bad", "TOKEN_INDEX_VERSION_UNSUPPORTED", False),
    ("truncated_head", "TOKEN_INDEX_TRUNCATED", False),
    ("footer_checksum_bad", "TOKEN_INDEX_FOOTER_MISMATCH", False),
    ("member_sha_bad", "TOKEN_INDEX_MEMBER_SHA_MISMATCH", False),
    ("legacy_member_id16", "TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN", False),
    ("shard_dir_magic", "TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN", False),
    ("unknown_member6", "TOKEN_INDEX_UNSUPPORTED_MEMBER", False),
    ("codec2", "TOKEN_INDEX_UNSUPPORTED_MEMBER", False),
    ("term_count2", "TOKEN_INDEX_TERM_POLICY_INVALID", False),
    ("sep_count_bad", "TOKEN_INDEX_SEP_POLICY_INVALID", False),
    ("symbol_count_bad", "TOKEN_INDEX_GLOBAL_TABLE_INVALID", False),
    ("docs_tiling_bad", "TOKEN_INDEX_GLOBAL_TABLE_INVALID", False),
    ("token_starts_bad", "TOKEN_INDEX_GLOBAL_TABLE_INVALID", False),
    ("range_dir_bad", "TOKEN_INDEX_RANGE_DIR_INVALID", True),
    ("sa_sample_bad", "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE", False),
    ("c_table_bad", "TOKEN_INDEX_C_TABLE_MISMATCH", False),
    ("wavelet_bad", "TOKEN_INDEX_WAVELET_INVALID", False),
    ("manifest_identity_bad", "TOKEN_INDEX_IDENTITY_MISMATCH", False),
    ("manifest_shard_field", "TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN", False),
    ("logical_digest_bad", "TOKEN_INDEX_LOGICAL_DIGEST_MISMATCH", False),
    ("span_short_bad", "TOKEN_INDEX_UNSUPPORTED_MEMBER", False),
]


class GateError(RuntimeError):
    pass


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path, limit: int | None = None) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        left = limit
        while True:
            take = 1 << 20 if left is None else min(1 << 20, left)
            if take <= 0:
                break
            c = f.read(take)
            if not c:
                break
            h.update(c)
            if left is not None:
                left -= len(c)
    return h.hexdigest()


def canonical_hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def loadavg() -> list[float]:
    try:
        return [round(x, 2) for x in os.getloadavg()]
    except OSError:
        return []


def parse_time_v(stderr: str) -> dict:
    out = {}
    for raw in stderr.splitlines():
        line = raw.strip()
        if "Elapsed (wall clock) time" in line:
            tail = line.split("):", 1)[-1].strip()
            parts = tail.split(":")
            try:
                if len(parts) == 3:
                    out["wall_s"] = int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
                elif len(parts) == 2:
                    out["wall_s"] = int(parts[0]) * 60 + float(parts[1])
                else:
                    out["wall_s"] = float(tail)
            except ValueError:
                out["wall_raw"] = tail
        elif "Maximum resident set size" in line:
            m = re.search(r":\s*(\d+)", line)
            if m:
                out["max_rss_kb"] = int(m.group(1))
        elif line.startswith("User time (seconds):"):
            try:
                out["user_s"] = float(line.split(":", 1)[1])
            except ValueError:
                pass
        elif line.startswith("System time (seconds):"):
            try:
                out["sys_s"] = float(line.split(":", 1)[1])
            except ValueError:
                pass
    return out


def run(cmd: list, cwd: Path | None = None, timeout: int = 1800) -> dict:
    t0 = time.time()
    p = subprocess.run([str(x) for x in cmd], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return {
        "cmd": [str(x) for x in cmd],
        "rc": p.returncode,
        "stdout": p.stdout,
        "stderr": p.stderr,
        "wall_s_outer": time.time() - t0,
        **parse_time_v(p.stderr),
    }


class Runner:
    def __init__(self, logs_dir: Path):
        self.logs_dir = logs_dir
        self.counter = 0
        self.commands = []

    def call(self, cmd: list, name: str, time_v: bool = False, check: bool = True,
             timeout: int = 1800) -> dict:
        full = (["/usr/bin/time", "-v"] if time_v else []) + [str(x) for x in cmd]
        r = run(full, timeout=timeout)
        self.counter += 1
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", name)[:100]
        lp = self.logs_dir / f"{self.counter:03d}_{safe}.log"
        with open(lp, "w") as f:
            f.write(f"$ {' '.join(full)}\nrc={r['rc']} wall_s={r['wall_s_outer']:.6f}\n")
            if r["stdout"]:
                f.write("--- stdout ---\n" + r["stdout"])
            if r["stderr"]:
                f.write("--- stderr ---\n" + r["stderr"])
        self.commands.append({
            "name": safe, "cmd": [str(x) for x in cmd], "rc": r["rc"],
            "wall_s": round(r["wall_s_outer"], 6), "log": str(lp.relative_to(self.logs_dir.parent)),
        })
        if check and r["rc"] != 0:
            raise GateError(f"command failed rc={r['rc']}: {' '.join(full)}\n{r['stderr'][-4000:]}")
        return r


# ----------------------------------------------------------- XSTK2 parser

def parse_container(path: Path) -> dict:
    d = path.read_bytes()
    if len(d) < HEADER_BYTES:
        raise GateError(f"{path}: shorter than 560 B")
    if d[0:8] != b"XSTK2\x00\x00\x00":
        raise GateError(f"{path}: not XSTK2 magic")
    u32 = lambda o: struct.unpack_from("<I", d, o)[0]
    u64 = lambda o: struct.unpack_from("<Q", d, o)[0]
    h = {
        "magic": d[0:8].decode("latin1"),
        "format_version": u32(8), "flags": u32(12), "header_bytes": u32(16),
        "member_entry_bytes": u32(20), "file_bytes": u64(24),
        "member_directory_offset": u64(32), "member_count": u32(40),
        "reserved0": u32(44), "vocab_size": u32(48), "content_min": u32(52),
        "content_max": u32(56), "sep_id": u32(60), "term_id": u32(64),
        "alphabet": u32(68), "wavelet_levels": u32(72), "rank_block_bits": u32(76),
        "sa_stride": u32(80), "policy_id": u32(84), "orientation_id": u32(88),
        "hash_id": u32(92), "input_mode_id": u32(96), "doc_count": u64(100),
        "token_count": u64(108), "symbol_count": u64(116),
        "separator_count": u64(124), "global_terminator_count": u64(132),
        "execution_range_count": u64(140),
        "identity_hashes": [d[148 + 32 * i:148 + 32 * (i + 1)].hex() for i in range(11)],
        "manifest_member_offset": u64(500), "manifest_member_bytes": u64(508),
        "manifest_member_sha256": d[516:548].hex(), "reserved2": u32(548),
        "global_suffix_codec_id": u32(552), "reserved3": u32(556),
    }
    if h["file_bytes"] != len(d):
        raise GateError(f"{path}: file_bytes mismatch")
    dir_off = h["member_directory_offset"]
    dir_bytes = h["member_count"] * MEMBER_ENTRY_BYTES
    if dir_off + dir_bytes + FOOTER_BYTES != len(d):
        raise GateError(f"{path}: directory/footer extent mismatch")
    foot = d[len(d) - FOOTER_BYTES:]
    if foot[0:8] != b"XSTK2\x00\x00\x00":
        raise GateError(f"{path}: bad footer magic")
    if struct.unpack_from("<QQII", foot, 8) != (dir_off, dir_bytes, h["member_count"], 0):
        raise GateError(f"{path}: footer disagrees with header")
    dir_raw = d[dir_off:dir_off + dir_bytes]
    if sha256_bytes(dir_raw) != foot[32:64].hex():
        raise GateError(f"{path}: footer payload checksum mismatch")
    if struct.unpack_from("<Q", foot, 64)[0] != len(d):
        raise GateError(f"{path}: footer file_bytes mismatch")
    entries = []
    members = {}
    for i in range(h["member_count"]):
        o = i * MEMBER_ENTRY_BYTES
        mid, codec, flags, reserved = struct.unpack_from("<IIII", dir_raw, o)
        off, bytes_, count = struct.unpack_from("<QQQ", dir_raw, o + 16)
        sha = dir_raw[o + 40:o + 72].hex()
        if 16 <= mid <= 31:
            raise GateError(f"{path}: legacy sharded member id {mid}")
        if flags or reserved:
            raise GateError(f"{path}: member {mid} flags/reserved nonzero")
        if o > 0 and mid <= entries[-1]["member_id"]:
            raise GateError(f"{path}: directory not strictly sorted")
        if off % 8 != 0 or off + bytes_ > dir_off:
            raise GateError(f"{path}: member {mid} offset/extent invalid")
        if sha256_bytes(d[off:off + bytes_]) != sha:
            raise GateError(f"{path}: member {mid} sha mismatch")
        entries.append({"member_id": mid, "codec": codec, "flags": flags, "reserved": reserved,
                        "offset": off, "bytes": bytes_, "count": count, "sha256": sha})
        members[mid] = d[off:off + bytes_]
    manifest = json.loads(members[1])
    return {"data": d, "header": h, "entries": entries, "members": members, "manifest": manifest}


def recompute_logical_digest(h: dict, entries: list[dict]) -> str:
    b = bytearray(b"XSTK2-LOGICAL-V2")
    for v in (h["vocab_size"], h["content_min"], h["content_max"], h["sep_id"],
              h["term_id"], h["alphabet"], h["policy_id"], h["orientation_id"],
              h["global_suffix_codec_id"]):
        b += struct.pack("<I", v)
    for v in (h["doc_count"], h["token_count"], h["symbol_count"],
              h["separator_count"], h["global_terminator_count"]):
        b += struct.pack("<Q", v)
    ids = h["identity_hashes"]
    for idx in (1, 3, 5, 7, 8, 9):
        b += bytes.fromhex(ids[idx])
    by_id = {e["member_id"]: e for e in entries}
    for mid in (2, 3, 32, 33, 34):
        e = by_id[mid]
        b += struct.pack("<I", mid) + struct.pack("<Q", e["bytes"]) + bytes.fromhex(e["sha256"])
    return hashlib.sha256(bytes(b)).hexdigest()


def verify_container(path: Path, expect_range: bool) -> dict:
    c = parse_container(path)
    h = c["header"]
    m = c["manifest"]
    errs = []
    if h["format_version"] != 2: errs.append("format_version")
    if h["flags"] != 0: errs.append("flags")
    if h["header_bytes"] != 560: errs.append("header_bytes")
    if h["member_entry_bytes"] != 72: errs.append("member_entry_bytes")
    if (h["vocab_size"], h["content_min"], h["content_max"], h["sep_id"], h["term_id"], h["alphabet"]) != (100278, 0, 100277, SEP, TERM, ALPHABET):
        errs.append("alphabet fields")
    if (h["wavelet_levels"], h["rank_block_bits"], h["sa_stride"]) != (17, 512, 64):
        errs.append("codec parameters")
    if h["global_terminator_count"] != 1: errs.append("global_terminator_count")
    if h["separator_count"] != h["doc_count"]: errs.append("separator_count")
    if h["symbol_count"] != h["token_count"] + h["doc_count"] + 1: errs.append("symbol_count")
    if h["doc_count"] != 2209 or h["token_count"] != 833594 or h["symbol_count"] != 835804:
        errs.append("A3 counts")
    if h["reserved0"] or h["reserved2"] or h["reserved3"]: errs.append("reserved")
    if h["policy_id"] != 1 or h["orientation_id"] != 1 or h["hash_id"] != 1 or h["global_suffix_codec_id"] != 1:
        errs.append("policy/orientation/hash/codec")
    if h["input_mode_id"] not in (1, 2, 3): errs.append("input_mode_id")
    if h["identity_hashes"][10] != recompute_logical_digest(h, c["entries"]):
        errs.append("logical digest recomputation")
    if m.get("logical_index_sha256") != h["identity_hashes"][10]:
        errs.append("manifest logical digest")
    if m.get("manifest_schema") != "xsa-token-space-index-manifest-v2":
        errs.append("manifest schema")
    if m.get("global_terminator_count") != 1 or m.get("separator_count") != h["doc_count"]:
        errs.append("manifest global counts")
    # Forbidden sharded manifest keys must be absent.
    for bad in ("shard_count", "shard_dir", "virtual_base", "shard_plan", "terminator_count", "per_shard_term"):
        if bad in m:
            errs.append(f"forbidden manifest key {bad}")
    if "execution_range_policy" in m and not expect_range:
        errs.append("unexpected execution_range_policy")
    if expect_range:
        erp = m.get("execution_range_policy", {})
        if not (erp.get("execution_only") and erp.get("output_invariant") and erp.get("semantic_shards") is False
                and erp.get("per_range_indexes") is False and erp.get("per_range_terminators") == 0):
            errs.append("execution_range_policy")
    # Member set exact for codec 1.
    ids = sorted(e["member_id"] for e in c["entries"])
    have_span = m.get("span_source_policy") != "none"
    want = [1, 2, 3, 32, 33, 34] + ([4] if expect_range else []) + ([5] if have_span else [])
    if ids != sorted(want):
        errs.append(f"member set {ids} != {sorted(want)}")
    if 4 in c["members"]:
        b = c["members"][4]
        if len(b) < 32 or b[0:8] != b"XSRD2\x00\x00\x00":
            errs.append("range dir magic")
        else:
            rc, n = struct.unpack_from("<QQ", b, 16)
            if rc != h["execution_range_count"] or n != h["symbol_count"] or len(b) != 32 + rc * 88:
                errs.append("range dir extent")
            else:
                expect = 0
                for r in range(rc):
                    o = 32 + r * 88
                    ridx, start, end, base, runbase, res0 = struct.unpack_from("<6Q", b, o)
                    carry = b[o + 48:o + 80]
                    flags, res1 = struct.unpack_from("<II", b, o + 80)
                    if (ridx, start, base, res0, flags, res1) != (r, expect, expect, 0, 0, 0):
                        errs.append(f"range row {r} global fields")
                    if end <= start or end > h["symbol_count"] or runbase != (start + 63) // 64 or carry == b"\x00" * 32:
                        errs.append(f"range row {r} carry/run")
                    expect = end
                if expect != h["symbol_count"]:
                    errs.append("range tiling")
    # Span binding optional and exact 248 B.
    if 5 in c["members"]:
        b = c["members"][5]
        if len(b) != SPAN_BINDING_BYTES or b[0:8] != b"XSPB2\x00\x00\x00" or struct.unpack_from("<I", b, 8)[0] != 2:
            errs.append("span_binding layout")
        else:
            policy, dc = struct.unpack_from("<IQ", b, 12)
            if policy != 1 or dc != h["doc_count"]:
                errs.append("span_binding policy/doc_count")
            if m.get("span_source_policy") != "direct_bound_tokenizer":
                errs.append("manifest span policy")
    else:
        if m.get("span_source_policy") != "none":
            errs.append("manifest span policy absent binding")
    if "global_sep_positions_sha256" not in m:
        errs.append("manifest global sep digest missing")
    return c, errs


# ----------------------------------------------------------- helpers

def write_patterns(patterns: list[list[int]], lines_path: Path, jsonl_path: Path) -> None:
    lines_path.write_text("".join(" ".join(map(str, p)) + "\n" for p in patterns))
    out = []
    for i, p in enumerate(patterns):
        out.append(json.dumps(p) if i % 2 == 0 else json.dumps({"pattern": p}))
    jsonl_path.write_text("\n".join(out) + "\n")


def ordered_pairs_hook(pairs):
    return list(pairs)


def check_schema_order(line: str) -> list[str]:
    pairs = json.loads(line, object_pairs_hook=ordered_pairs_hook)
    keys = [k for k, _ in pairs]
    rec = dict(pairs)
    op = rec.get("op")
    allowed_tail = {
        "next-token": ["next_symbol_histogram"],
        "count": [],
        "branch": ["branches", "other", "truncated"],
        "query": ["occurrences", "taken", "truncated"],
    }[op]
    if keys[:len(SCHEMA_FIELDS)] != SCHEMA_FIELDS:
        return [f"field order mismatch: {keys[:len(SCHEMA_FIELDS)]}"]
    if keys[len(SCHEMA_FIELDS):] != allowed_tail:
        return [f"op tail mismatch: {keys[len(SCHEMA_FIELDS):]} != {allowed_tail}"]
    return []


def accounting_check(rec: dict) -> list[str]:
    errs = []
    op = rec["op"]
    if rec.get("type") != "token_view":
        errs.append("type")
    if rec.get("vocab_size") != 100278:
        errs.append("vocab_size")
    raw = rec["raw_support"]
    if rec["status"] != ("OFF_CORPUS" if raw == 0 else None) and raw == 0:
        errs.append("status OFF_CORPUS")
    if not (rec["content_support"] + rec["sep_count"] == raw):
        errs.append("support accounting")
    if op == "next-token":
        h = {int(k): int(v) for k, v in rec["next_symbol_histogram"].items()}
        if list(map(int, rec["next_symbol_histogram"].keys())) != sorted(h.keys()):
            errs.append("histogram ascending")
        if TERM in h:
            errs.append("TERM leak")
        if sum(h.values()) != raw:
            errs.append("hist sum")
        if rec["sep_count"] != h.get(SEP, 0):
            errs.append("sep_count hist")
        want_status = "OFF_CORPUS" if raw == 0 else ("FORCED" if len(h) == 1 else "FORK")
        if rec["status"] != want_status:
            errs.append("status rule")
    elif op == "branch":
        if any(b["token"] == TERM for b in rec["branches"]):
            errs.append("TERM branch")
        if sum(b["count"] for b in rec["branches"]) + rec["other"] != raw:
            errs.append("branch accounting")
    elif op == "query":
        if rec["taken"] != len(rec["occurrences"]):
            errs.append("taken")
        for o in rec["occurrences"]:
            if o["next_symbol"] == TERM:
                errs.append("TERM next")
            if (o["next_symbol"] == SEP) != o["end_is_doc_end"]:
                errs.append("sep/doc end")
            if not (o["pos"] < o["end"]):
                errs.append("span")
    return errs


def normalize(records: list[dict], strip_sidecar: bool = False, strip_span: bool = False) -> list[dict]:
    out = []
    for r in records:
        x = dict(r)
        for k in TIMING_FIELDS:
            x.pop(k, None)
        if strip_sidecar:
            x.pop("sidecar_rank_calls", None)
            x.pop("sidecar_token_reads", None)
        if strip_span and r.get("op") == "query":
            x["occurrences"] = [
                {k: v for k, v in o.items() if k not in ("pos", "end")}
                for o in x["occurrences"]
            ]
        out.append(x)
    return out


def read_jsonl(path: Path) -> tuple[list[dict], list[str]]:
    recs = []
    errs = []
    with open(path) as f:
        for i, line in enumerate(f):
            if not line.strip():
                continue
            errs += [f"line {i}: {e}" for e in check_schema_order(line)]
            rec = json.loads(line)
            errs += [f"line {i}: {e}" for e in accounting_check(rec)]
            recs.append(rec)
    return recs, errs


def snapshot_paths() -> list[Path]:
    paths = list(tip.snapshot_paths())
    extra = [tip.A3_CONTAINER, tip.TOKENIZER_CONFIG]
    m = json.loads(tip.A3_T1_MANIFEST.read_text())
    for rec in [m.get("raw_corpus"), m.get("map")] + list(m.get("files", {}).values()):
        if isinstance(rec, dict) and rec.get("path"):
            extra.append(Path(rec["path"]))
    for p in extra:
        if p not in paths and p.exists():
            paths.append(p)
    return paths


def stat_snapshot(paths: list[Path]) -> dict:
    snap = {}
    for p in paths:
        st = p.stat()
        snap[str(p)] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns}
    return snap


def parse_kv(line: str) -> dict:
    out = {}
    for tok in line.split()[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def build_metrics_from_journal(stderr: str) -> dict:
    out = {"open": {}, "plan": {}, "stats": {}}
    for line in stderr.splitlines():
        if line.startswith("TOKEN_BUILD_OPEN "):
            out["open"] = parse_kv(line)
        elif line.startswith("TOKEN_BUILD_PLAN "):
            out["plan"] = parse_kv(line)
        elif line.startswith("TOKEN_BUILD_STATS "):
            out["stats"] = parse_kv(line)
    return out


def query_metrics_from_journal(stderr: str) -> dict:
    out = {"open": {}, "stats": {}, "query_rows": []}
    for line in stderr.splitlines():
        if line.startswith("TOKEN_VIEW_OPEN "):
            out["open"] = parse_kv(line)
        elif line.startswith("TOKEN_VIEW_STATS "):
            out["stats"] = parse_kv(line)
        elif line.startswith("TOKEN_VIEW_INDEX_QUERY "):
            out["query_rows"].append(parse_kv(line))
    return out


def oracle_expected_all():
    oracle = tip.load_oracle()
    exp, info = tip.build_a3_expected(oracle)
    depth, dinfo = tip.build_a3_depth_and_sep_probes(oracle, json.loads(tip.A3_T1_MANIFEST.read_text()))
    allp = {**exp, **depth}
    return oracle, allp, info, dinfo


def check_frozen_expected(recs: list[dict], patterns: list[list[int]], expected: dict) -> int:
    bad = 0
    for pid, (rec, pat) in enumerate(zip(recs, patterns)):
        e = expected[tuple(pat)]
        h = {int(k): int(v) for k, v in rec["next_symbol_histogram"].items()}
        if (rec["pattern"] != pat or rec["status"] != e["status"]
                or rec["raw_support"] != e["raw_support"]
                or rec["content_support"] != e["content_support"]
                or rec["sep_count"] != e["sep_count"] or h != e["histogram"]):
            bad += 1
    return bad


def guard_run(out_dir: Path, extra_register: Path | None, name: str) -> dict:
    cmd = ["python3", str(GUARD), "--report",
           "--extra-register", str(W101_REGISTER)]
    if extra_register:
        cmd += ["--extra-register", str(extra_register)]
    out = out_dir / f"{name}.json"
    cmd += ["--json", str(out)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise GateError(f"guard report failed: {p.stderr[-2000:]}")
    return json.loads(out.read_text())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("xsa", type=Path, help="product xsa binary")
    ap.add_argument("--work-dir", type=Path, default=Path("/tmp/w104-xstk2-product-gate"))
    ap.add_argument("--out-dir", type=Path, default=RECEIPT)
    args = ap.parse_args()
    xsa = args.xsa.resolve()
    if not xsa.is_file():
        raise GateError(f"xsa binary missing: {xsa}")
    work = args.work_dir
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = out_dir / "logs"
    if logs_dir.exists():
        shutil.rmtree(logs_dir)
    logs_dir.mkdir(parents=True)
    runner = Runner(logs_dir)
    t_start = time.time()
    checks: dict = {}
    metrics: dict = {}

    log(f"xsa={xsa} sha256={sha256_file(xsa)}")
    frozen_paths = snapshot_paths()
    snap_before = stat_snapshot(frozen_paths)
    frozen_hashes_before = tip.verify_frozen_hashes()
    git_head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"],
                              capture_output=True, text=True).stdout.strip()

    # Compile independent oracle and lab helpers.
    bindir = work / "bin"
    bindir.mkdir()
    oracle_bin = bindir / "token_space_global_lab"
    lab_bin = bindir / "xstk2_container_lab"
    runner.call(["g++", "-O3", "-std=c++20", str(ORACLE_CPP), "-o", str(oracle_bin)], "build_w100_oracle")
    runner.call(["g++", "-O3", "-std=c++20", str(XSTK2_LAB_CPP), "-lcrypto", "-o", str(lab_bin)], "build_xstk2_lab")

    # A3 tape S/Q + independent direct-suffix-array oracle on ALL N positions.
    a3 = w95.build_a3_tape(work / "a3_inputs")
    S_path = Path(a3["S_u32_path"])
    S = np.fromfile(S_path, dtype="<u4")
    N = int(S.size)
    if N != 835804 or int((S == SEP).sum()) != 2209 or int((S == TERM).sum()) != 1:
        raise GateError("A3 tape shape mismatch")
    Q = np.empty_like(S)
    Q[:-1] = S[-2::-1]
    Q[-1] = TERM
    Q_path = work / "Q.u32"
    Q.tofile(Q_path)
    oracle_sa = work / "Q.sa.oracle.u32"
    r_oracle = runner.call([oracle_bin, "direct-sa", str(Q_path), str(oracle_sa)], "independent_direct_sa_Q", time_v=True)
    oracle_sa_sha = sha256_file(oracle_sa)
    oracle_bytes = np.fromfile(oracle_sa, dtype="<u4")
    if len(oracle_bytes) != N or len(set(oracle_bytes.tolist())) != N:
        raise GateError("independent oracle is not a permutation of all N positions")
    checks["independent_full_order_oracle_all_N"] = {
        "N": N, "sha256": oracle_sa_sha, "permutation_all_positions": True,
        "oracle_wall_s": r_oracle.get("wall_s"), "oracle_max_rss_kb": r_oracle.get("max_rss_kb"),
        "warning": "direct suffix oracle is verification-only; never called by the product builder",
    }
    # Independent C++ XSTK2 writer from the oracle order (expected logical members).
    expected_xstk2 = work / "expected_oracle.xstk2"
    runner.call([lab_bin, "build-xstk2", str(S_path), str(oracle_sa), str(expected_xstk2), "0", "-", "--span-policy", "0"],
                "independent_oracle_xstk2_writer")
    expected_c = parse_container(expected_xstk2)
    expected_members = {e["member_id"]: e["sha256"] for e in expected_c["entries"]
                        if e["member_id"] in (2, 3, 32, 33, 34)}

    # Frozen Tier-2 read-only positive control and 38 patterns.
    oracle, expected, exp_info, depth_info = oracle_expected_all()
    patterns = sorted(expected.keys(), key=lambda t: (len(t), t))
    if len(patterns) != 38:
        raise GateError(f"expected 38 A3 patterns, got {len(patterns)}")
    pat_lines = work / "a3_patterns.ids"
    pat_jsonl = work / "a3_patterns.jsonl"
    write_patterns([list(p) for p in patterns], pat_lines, pat_jsonl)

    # Product A3 builds across execution range policies.
    tok_json = tip.TOKENIZER_JSON
    tok_cfg = tip.TOKENIZER_CONFIG
    raw = Path(json.loads(tip.A3_T1_MANIFEST.read_text())["raw_corpus"]["path"])
    docs_map = Path(json.loads(tip.A3_T1_MANIFEST.read_text())["map"]["path"]).parent
    builds = {}
    for tag, k in (("k0", 0), ("k262144", 262144), ("k4096", 4096)):
        odir = work / f"build_{tag}"
        odir.mkdir()
        out = odir / "a3.xstk2"
        r = runner.call([
            str(xsa), "token-build", "--input-mode", "builtin-tokenizer",
            "--tokenizer", str(tok_json), "--tokenizer-config", str(tok_cfg),
            "--corpus", str(raw), "--docs-map", str(docs_map),
            "-o", str(out), "-T", str(odir / "scratch"), "-j", "8",
            "--exec-range-ranks", str(k),
        ], f"build_product_a3_{tag}", time_v=True)
        builds[tag] = {
            "path": out, "k": k, "wall_s": r.get("wall_s"), "max_rss_kb": r.get("max_rss_kb"),
            "user_s": r.get("user_s"), "sys_s": r.get("sys_s"),
            "out_sha256": sha256_file(out), "out_bytes": out.stat().st_size,
            "journal": build_metrics_from_journal(r["stderr"]),
        }
        log(f"build {tag} ok bytes={builds[tag]['out_bytes']} wall={r.get('wall_s')} rss_kb={r.get('max_rss_kb')}")
    # Deterministic rebuild: the same inputs/options must publish byte-identical bytes.
    det_dir = work / "build_k0_rebuild"
    det_dir.mkdir()
    det_out = det_dir / "a3.xstk2"
    r_det = runner.call([
        str(xsa), "token-build", "--input-mode", "builtin-tokenizer",
        "--tokenizer", str(tok_json), "--tokenizer-config", str(tok_cfg),
        "--corpus", str(raw), "--docs-map", str(docs_map),
        "-o", str(det_out), "-T", str(det_dir / "scratch"), "-j", "8",
        "--exec-range-ranks", "0",
    ], "build_product_a3_k0_deterministic_rebuild", time_v=True)
    checks["deterministic_rebuild"] = {
        "k0_sha256_first": builds["k0"]["out_sha256"],
        "k0_sha256_rebuild": sha256_file(det_out),
        "byte_identical": builds["k0"]["out_sha256"] == sha256_file(det_out),
        "rebuild_wall_s": r_det.get("wall_s"),
    }
    if not checks["deterministic_rebuild"]["byte_identical"]:
        raise GateError("product XSTK2 container rebuild is not byte-identical")
    # Direct validated-against-Tier1 and Tier1-sidecar builds (read-only reference).
    for tag, mode, extra in (
        ("direct_validated", "builtin-tokenizer", ["--validate-against-tier1", str(tip.A3_T1_MANIFEST)]),
        ("tier1", "tier1-sidecar", ["--tokenizer-sidecar", str(tip.A3_T1_MANIFEST)]),
    ):
        odir = work / f"build_{tag}"
        odir.mkdir()
        out = odir / "a3.xstk2"
        cmd = [str(xsa), "token-build", "--input-mode", mode]
        if mode == "builtin-tokenizer":
            cmd += ["--tokenizer", str(tok_json), "--tokenizer-config", str(tok_cfg),
                    "--corpus", str(raw), "--docs-map", str(docs_map)]
        cmd += extra + ["-o", str(out), "-T", str(odir / "scratch"), "-j", "8", "--exec-range-ranks", "0"]
        r = runner.call(cmd, f"build_product_a3_{tag}", time_v=True)
        builds[tag] = {
            "path": out, "k": 0, "wall_s": r.get("wall_s"), "max_rss_kb": r.get("max_rss_kb"),
            "user_s": r.get("user_s"), "sys_s": r.get("sys_s"),
            "out_sha256": sha256_file(out), "out_bytes": out.stat().st_size,
            "journal": build_metrics_from_journal(r["stderr"]),
        }
        log(f"build {tag} ok bytes={builds[tag]['out_bytes']} wall={r.get('wall_s')}")

    # Verify product container structure, logical members, oracle parity, range invariance.
    container_checks = {}
    parsed = {}
    for tag, b in builds.items():
        expect_range = b["k"] > 0
        c, errs = verify_container(b["path"], expect_range)
        container_checks[tag] = {
            "errors": errs,
            "logical_index_sha256": c["header"]["identity_hashes"][10],
            "file_bytes": c["header"]["file_bytes"],
            "logical_members": {str(e["member_id"]): e["sha256"] for e in c["entries"]
                                if e["member_id"] in (2, 3, 32, 33, 34)},
            "members": {str(e["member_id"]): {"bytes": e["bytes"], "sha256": e["sha256"],
                                              "count": e["count"]}
                        for e in c["entries"]},
            "input_mode_id": c["header"]["input_mode_id"],
            "execution_range_count": c["header"]["execution_range_count"],
            "span_source_policy": c["manifest"].get("span_source_policy"),
            "manifest_extra_keys": sorted(c["manifest"].keys()),
        }
        parsed[tag] = c
    if any(v["errors"] for v in container_checks.values()):
        raise GateError(f"container verification errors: {container_checks}")
    base = builds["k0"]
    base_members = container_checks["k0"]["logical_members"]
    oracle_members = {str(k): v for k, v in expected_members.items()}
    # Compare product logical members to independent oracle-writer logical members.
    oracle_member_match = base_members == oracle_members
    logical_sha_set = {container_checks[t]["logical_index_sha256"] for t in ("k0", "k262144", "k4096")}
    membership_range_inv = all(
        container_checks[t]["logical_members"] == base_members for t in ("k262144", "k4096")
    )
    direct_tier1_logical_equal = (
        container_checks["direct_validated"]["logical_index_sha256"]
        == container_checks["k0"]["logical_index_sha256"]
        == container_checks["tier1"]["logical_index_sha256"]
    )
    checks["product_xstk2_container"] = {
        "all_policies_valid": True,
        "logical_members_equal_independent_oracle_writer": oracle_member_match,
        "logical_members": base_members,
        "oracle_writer_members": oracle_members,
        "logical_index_sha256_all_range_policies_equal": len(logical_sha_set) == 1,
        "logical_index_sha256": container_checks["k0"]["logical_index_sha256"],
        "range_policy_members_identical": membership_range_inv,
        "direct_sidecar_free_validated_tier1_logical_equal": direct_tier1_logical_equal,
        "exec_range_dir_present_at_k262144_k4096_absent_at_k0": (
            container_checks["k0"]["execution_range_count"] == 0
            and container_checks["k262144"]["execution_range_count"] > 1
            and container_checks["k4096"]["execution_range_count"] > 1
        ),
        "span_binding_248B_direct_absent_tier1": (
            container_checks["k0"]["span_source_policy"] == "direct_bound_tokenizer"
            and container_checks["tier1"]["span_source_policy"] == "none"
        ),
    }
    if not (oracle_member_match and len(logical_sha_set) == 1 and membership_range_inv
            and direct_tier1_logical_equal):
        raise GateError("logical/index oracle/range invariance check failed")

    # Independent direct-scan query oracle outputs for all four ops.
    oracle_outputs = {}
    for op in ("next-token", "count", "branch", "query"):
        opath = work / f"oracle_{op}.jsonl"
        r = runner.call([
            str(lab_bin), "query-oracle", str(S_path), "-", str(pat_lines), op,
            "4", "10000", str(opath),
        ], f"oracle_query_{op}", time_v=True)
        oracle_outputs[op] = {"path": opath, "wall_s": r.get("wall_s"), "max_rss_kb": r.get("max_rss_kb")}

    query_results = {}
    for tag in ("k0", "k262144", "k4096"):
        b = builds[tag]
        tag_res = {}
        for op, extra in (
            ("next-token", ["--repeat", "2"]),
            ("count", []),
            ("branch", ["-k", "4"]),
            ("query", ["--limit", "10000"]),
        ):
            outp = work / f"query_{tag}_{op}.jsonl"
            r = runner.call([
                str(xsa), "token-view", "--token-index", str(b["path"]),
                "--patterns", str(pat_lines), "--op", op, "--exact-budget", "1000000",
                "-j", "8", *extra,
            ], f"query_product_{tag}_{op}", time_v=True)
            outp.write_text(r["stdout"])
            recs, errs = read_jsonl(outp)
            if errs:
                raise GateError(f"{tag}/{op} schema/accounting errors: {errs[:5]}")
            if len(recs) != 38:
                raise GateError(f"{tag}/{op} returned {len(recs)} records")
            if "shards_queried" in r["stderr"] or "per_shard" in r["stderr"]:
                raise GateError("sharded query journal field leaked")
            if "global_index_queries=1" not in r["stderr"]:
                raise GateError("missing global_index_queries=1 journal")
            if "range_dir_consulted=false" not in r["stderr"]:
                raise GateError("query did not declare range_dir_consulted=false")
            tag_res[op] = {
                "records": recs,
                "normalized": normalize(recs),
                "stderr": r["stderr"],
                "wall_s": r.get("wall_s"), "max_rss_kb": r.get("max_rss_kb"),
                "metrics": query_metrics_from_journal(r["stderr"]),
            }
        query_results[tag] = tag_res
    # Range invariance of normalized query JSONL for all four ops.
    range_query_equal = {}
    for op in ("next-token", "count", "branch", "query"):
        base_n = query_results["k0"][op]["normalized"]
        range_query_equal[op] = all(
            query_results[t][op]["normalized"] == base_n for t in ("k262144", "k4096")
        )
    # Frozen Tier2 38/38 next-token parity on every policy.
    frozen_bad = {t: check_frozen_expected(query_results[t]["next-token"]["records"], [list(p) for p in patterns], expected)
                  for t in ("k0", "k262144", "k4096")}
    # Independent direct-scan oracle parity for all ops on k0 (token coords; span synthetic ignored).
    oracle_parity = {}
    oracle_occ_multiset = {}
    for op in ("next-token", "count", "branch", "query"):
        orecs, oerrs = read_jsonl(oracle_outputs[op]["path"])
        if oerrs:
            raise GateError(f"oracle {op} schema errors: {oerrs[:5]}")
        prod_n = normalize(query_results["k0"][op]["records"], strip_span=(op == "query"))
        oracle_n = normalize(orecs, strip_span=(op == "query"))
        if op == "query":
            # Product query walks one global SA-order interval; direct-scan oracle walks document order.
            # Exactness is occurrence multiset equality plus all token-level fields/counts.
            from collections import Counter
            key = lambda o: (o["doc_id"], o["token_global_index"], o["token_index_local"],
                             o["next_symbol"], o["end_is_doc_end"])
            pm = Counter((r["pattern_id"], key(o)) for r in prod_n for o in r["occurrences"])
            om = Counter((r["pattern_id"], key(o)) for r in oracle_n for o in r["occurrences"])
            oracle_occ_multiset[op] = pm == om
            if pm != om:
                raise GateError(f"query occurrence multiset mismatch: only_prod={list((pm-om).items())[:3]} only_oracle={list((om-pm).items())[:3]}")
            for r in prod_n:
                r["occurrences"] = sorted(r["occurrences"], key=key)
            for r in oracle_n:
                r["occurrences"] = sorted(r["occurrences"], key=key)
        oracle_parity[op] = prod_n == oracle_n
    # Direct vs accepted A3 Tier1 sidecar span equality on k0 query.
    sidecar_out = work / "query_k0_sidecar.jsonl"
    r_side = runner.call([
        str(xsa), "token-view", "--token-index", str(builds["k0"]["path"]),
        "--tokenizer-sidecar", str(tip.A3_T1_MANIFEST),
        "--patterns", str(pat_lines), "--op", "query", "--exact-budget", "1000000",
        "--limit", "10000", "-j", "8",
    ], "query_product_k0_query_tier1_sidecar", time_v=True)
    sidecar_out.write_text(r_side["stdout"])
    side_recs, side_errs = read_jsonl(sidecar_out)
    if side_errs:
        raise GateError(f"tier1 sidecar query errors: {side_errs[:5]}")
    direct_recs = query_results["k0"]["query"]["records"]
    direct_n = normalize(direct_recs, strip_sidecar=True)
    side_n = normalize(side_recs, strip_sidecar=True)
    direct_sidecar_span_equal = direct_n == side_n
    direct_sidecar_counters = (
        query_results["k0"]["query"]["metrics"]["stats"].get("sidecar_rank_calls_sum") == "0"
        and query_results["k0"]["query"]["metrics"]["stats"].get("sidecar_token_reads_sum") == "0"
        and int(query_metrics_from_journal(r_side["stderr"])["stats"].get("sidecar_rank_calls_sum", "0")) > 0
        and int(query_metrics_from_journal(r_side["stderr"])["stats"].get("sidecar_token_reads_sum", "0")) > 0
    )
    # JSONL batch determinism vs lines.
    batch_out = work / "query_k0_next_jsonl.jsonl"
    r_batch = runner.call([
        str(xsa), "token-view", "--token-index", str(builds["k0"]["path"]),
        "--patterns", str(pat_jsonl), "--patterns-format", "jsonl",
        "--op", "next-token", "--exact-budget", "1000000", "-j", "8",
    ], "query_product_k0_next_jsonl_batch")
    batch_out.write_text(r_batch["stdout"])
    batch_recs, batch_errs = read_jsonl(batch_out)
    batch_equal = (not batch_errs and len(batch_recs) == 38
                   and normalize(batch_recs) == query_results["k0"]["next-token"]["normalized"])
    checks["product_xstk2_query"] = {
        "range_policy_normalized_jsonl_identical": range_query_equal,
        "frozen_tier2_38_mismatches_by_policy": frozen_bad,
        "frozen_tier2_38_exact_all_policies": all(v == 0 for v in frozen_bad.values()),
        "independent_direct_scan_oracle_exact_all_ops": oracle_parity,
        "independent_direct_scan_oracle_query_occurrence_multiset_exact": oracle_occ_multiset,
        "independent_direct_scan_oracle_query_order_note": "product query walks one global SA-order interval; direct-scan oracle walks document order; exact token-level occurrence multiset equality is the contract",
        "accepted_a3_tier1_span_equality_direct_vs_sidecar": direct_sidecar_span_equal,
        "direct_sidecar_counter_contract": direct_sidecar_counters,
        "jsonl_batch_deterministic_equals_lines": batch_equal,
        "schema_accounting_sep_no_term_checked_records": 38 * 4 * 3,
    }
    if not (all(range_query_equal.values()) and all(v == 0 for v in frozen_bad.values())
            and all(oracle_parity.values()) and direct_sidecar_span_equal
            and direct_sidecar_counters and batch_equal):
        raise GateError(f"query checks failed: {checks['product_xstk2_query']}")

    # Refusals: corrupt product container fixtures via independent lab helper.
    invalid_dir = work / "invalid"
    invalid_dir.mkdir()
    refusal_results = {}
    one_pat = work / "one.pat"
    one_pat.write_text("1\n")
    for kind, expect_code, need_range in INVALID_KINDS:
        src = builds["k262144"]["path"] if need_range else builds["k0"]["path"]
        bad = invalid_dir / f"{kind}.xstk2"
        runner.call([lab_bin, "make-invalid", str(src), str(bad), kind], f"make_invalid_{kind}")
        r = runner.call([
            str(xsa), "token-view", "--token-index", str(bad), "--patterns", str(one_pat),
            "--op", "next-token",
        ], f"refusal_{kind}", check=False)
        refusal_results[kind] = {
            "rc": r["rc"], "expected_code": expect_code,
            "code_present": expect_code in r["stderr"],
            "stdout_empty": r["stdout"].strip() == "",
            "stderr_tail": r["stderr"].strip().splitlines()[-1] if r["stderr"].strip() else "",
        }
    # SXI2 mutual refusal and historical XSTK1.
    r = runner.call([str(xsa), "token-view", "--token-index", str(tip.A3_CONTAINER),
                     "--patterns", str(one_pat), "--op", "next-token"],
                    "refusal_sxi2_mutual", check=False)
    refusal_results["sxi2_container_path"] = {
        "rc": r["rc"], "expected_code": "TOKEN_INDEX_FORMAT_REFUSED",
        "code_present": "TOKEN_INDEX_FORMAT_REFUSED" in r["stderr"],
        "stdout_empty": r["stdout"].strip() == "",
    }
    # Tier1-built container has no span binding: query without a span source refuses.
    r = runner.call([str(xsa), "token-view", "--token-index", str(builds["tier1"]["path"]),
                     "--patterns", str(one_pat), "--op", "query"],
                    "refusal_span_source_required", check=False)
    refusal_results["span_source_required"] = {
        "rc": r["rc"], "expected_code": "TOKEN_INDEX_SPAN_SOURCE_REQUIRED",
        "code_present": "TOKEN_INDEX_SPAN_SOURCE_REQUIRED" in r["stderr"],
        "stdout_empty": r["stdout"].strip() == "",
    }
    # Wrong direct raw corpus assertion refuses by identity code.
    wrong_raw = work / "wrong_raw.bin"
    wrong_raw.write_bytes(b"wrong")
    r = runner.call([str(xsa), "token-view", "--token-index", str(builds["k0"]["path"]),
                     "--patterns", str(one_pat), "--op", "query",
                     "--corpus", str(wrong_raw)],
                    "refusal_direct_identity_mismatch", check=False)
    refusal_results["direct_identity_mismatch"] = {
        "rc": r["rc"], "expected_code": "TOKEN_INDEX_IDENTITY_MISMATCH",
        "code_present": "TOKEN_INDEX_IDENTITY_MISMATCH" in r["stderr"],
        "stdout_empty": r["stdout"].strip() == "",
    }
    # Pattern / budget / source refusals.
    for name, pat_text, extra, code in (
        ("invalid_sep_pattern", f"{SEP}\n", ["--op", "next-token"], "INVALID_PATTERN"),
        ("invalid_term_pattern", f"{TERM}\n", ["--op", "next-token"], "INVALID_PATTERN"),
        ("invalid_out_of_vocab", "100280\n", ["--op", "next-token"], "INVALID_PATTERN"),
        ("exact_budget", "2\n", ["--op", "query", "--exact-budget", "1"], "EXACT_BUDGET_EXCEEDED"),
    ):
        pf = work / f"{name}.pat"
        pf.write_text(pat_text)
        r = runner.call([str(xsa), "token-view", "--token-index", str(builds["k0"]["path"]),
                         "--patterns", str(pf), *extra],
                        f"refusal_{name}", check=False)
        refusal_results[name] = {
            "rc": r["rc"], "expected_code": code,
            "code_present": code in r["stderr"],
            "stdout_empty": r["stdout"].strip() == "",
        }
    r = runner.call([str(xsa), "token-view", "--token-index", str(builds["k0"]["path"]),
                     "--container", str(tip.A3_CONTAINER), "--tokenizer-sidecar", str(tip.A3_T1_MANIFEST),
                     "--patterns", str(one_pat), "--op", "next-token"],
                    "refusal_source_conflict", check=False)
    refusal_results["source_conflict"] = {
        "rc": r["rc"], "expected_code": "TOKEN_VIEW_SOURCE_CONFLICT",
        "code_present": "TOKEN_VIEW_SOURCE_CONFLICT" in r["stderr"],
        "stdout_empty": r["stdout"].strip() == "",
    }
    r = runner.call([str(xsa), "token-view", "--patterns", str(one_pat), "--op", "next-token"],
                    "refusal_source_required", check=False)
    refusal_results["source_required"] = {
        "rc": r["rc"], "expected_code": "TOKEN_VIEW_SOURCE_REQUIRED",
        "code_present": "TOKEN_VIEW_SOURCE_REQUIRED" in r["stderr"],
        "stdout_empty": r["stdout"].strip() == "",
    }
    refusal_ok = all(
        v["rc"] != 0 and v["code_present"] and v.get("stdout_empty", True)
        for v in refusal_results.values()
    )
    checks["refusals"] = {"all_pass": refusal_ok, "results": refusal_results}
    if not refusal_ok:
        bad = {k: v for k, v in refusal_results.items()
               if not (v["rc"] != 0 and v["code_present"] and v.get("stdout_empty", True))}
        raise GateError(f"refusal checks failed: {bad}")

    # No-mutation snapshots and frozen hashes.
    snap_after = stat_snapshot(frozen_paths)
    frozen_hashes_after = tip.verify_frozen_hashes()
    no_mutation = snap_before == snap_after and frozen_hashes_before == frozen_hashes_after
    checks["no_mutation"] = {
        "frozen_asset_stat_snapshot_unchanged": snap_before == snap_after,
        "frozen_asset_hashes_unchanged": frozen_hashes_before == frozen_hashes_after,
        "snapshot_path_count": len(frozen_paths),
        "paths": [str(p) for p in frozen_paths],
    }
    if not no_mutation:
        raise GateError("frozen/read-only asset mutation detected")

    # Guard reports: keep the FULL product report honest. W104 refusal adapters
    # are declared in the extra register; residual whole-product class-iii hits
    # are recorded exactly as blockers (no filtering/obfuscation).
    whole_guard = guard_run(out_dir, W104_REGISTER, "guard_report")
    baseline_summary = {
        "scanned_files": 191, "hits_total": 837,
        "by_class": {"i": 130, "ii": 147, "iii": 560, "unregistered": 0},
        "forbidden_count": 560,
        "source": "W101 format-guard baseline receipt (read-only)",
    }
    w101_report_path = ROOT / "gates/receipts/architecture-b/token-space-index/format-guard-w101/guard_report.json"
    if w101_report_path.exists():
        try:
            wr = json.loads(w101_report_path.read_text())
            baseline_summary = {
                "scanned_files": wr.get("scanned_files"),
                "hits_total": wr.get("hits_total"),
                "by_class": wr.get("by_class"),
                "forbidden_count": wr.get("forbidden_count"),
                "source": str(w101_report_path),
            }
        except Exception:
            pass
    all_forbidden = [h for h in whole_guard.get("hits", []) if h.get("classification") == "iii"]
    grouped = {}
    for h in all_forbidden:
        k = f"{h['file']}:{h['pattern']}"
        g = grouped.setdefault(k, {"file": h["file"], "pattern": h["pattern"],
                                   "classification": h["classification"],
                                   "register_id": h.get("register_id"), "count": 0, "examples": []})
        g["count"] += 1
        if len(g["examples"]) < 3:
            g["examples"].append({"line": h["line"], "text": h["text"][:180]})
    new_module_hits = [h for h in whole_guard.get("hits", []) if h["file"] in XSTK2_PATH_FILES]
    new_module_iii = [h for h in new_module_hits if h.get("classification") == "iii"]
    refusal_adapter_hits = [h for h in new_module_hits if h.get("classification") == "i"]
    modified_hits = [h for h in whole_guard.get("hits", [])
                     if h["file"] in (XSTK2_MODIFIED_WITH_PREEXISTING_TEST_HARNESS, "xsa/src/build_pfp.rs")]
    modified_iii = [h for h in modified_hits if h.get("classification") == "iii"]
    target_threshold_hits = [h for h in whole_guard.get("hits", [])
                             if h["file"] == "xsa/src/build_pfp.rs"
                             and (h.get("pattern") == "alphabet_size_branch" or "n >= 16" in h.get("text", ""))]
    residual_threshold_hits = [h for h in whole_guard.get("hits", [])
                               if h.get("pattern") == "tape_size_threshold"]
    xstk2_guard = {
        "schema": "sxgc-w104-product-guard-evidence-v1",
        "whole_product_guard": {
            "scanned_files": whole_guard.get("scanned_files"),
            "hits_total": whole_guard.get("hits_total"),
            "by_class": whole_guard.get("by_class"),
            "forbidden_count": whole_guard.get("forbidden_count"),
            "unregistered_count": whole_guard.get("unregistered_count"),
            "baseline_w101": baseline_summary,
            "residual_forbidden_grouped": sorted(grouped.values(), key=lambda g: (-g["count"], g["file"], g["pattern"])),
            "residual_forbidden_hits_exact": all_forbidden,
            "status": "blocked_residual_whole_product_class_iii_hits_outside_w104_scope",
        },
        "new_xstk2_modules": {
            "files": XSTK2_PATH_FILES,
            "hits_total": len(new_module_hits),
            "classification_i_refusal_adapters": len(refusal_adapter_hits),
            "classification_iii": new_module_iii,
            "unregistered": [h for h in new_module_hits if not h.get("register_id")],
        },
        "modified_files_residual": {
            "files": [XSTK2_MODIFIED_WITH_PREEXISTING_TEST_HARNESS, "xsa/src/build_pfp.rs"],
            "class_iii_hits": modified_iii,
            "note": "token_tokenizer.rs retains 4 pre-existing test-harness env_toggle hits identical to W101 baseline; build_pfp.rs retains pre-existing byte-path controls",
        },
        "build_pfp_target_census_threshold": {
            "removed": len(target_threshold_hits) == 0,
            "remaining_alphabet_or_n16_hits": target_threshold_hits,
            "remaining_tape_size_threshold_hits_product_wide": residual_threshold_hits,
            "note": "build_pfp.rs rank_tape alphabet/n>=16 threshold removed; residual product tape_size_threshold hits are pre-existing non-ordering byte-format/env exceptions (including xsa/runtime/bit6/sxi_format.hpp CRC byte loop) and remain blockers",
        },
        "blocker": "whole-product path-unification guard forbidden_count > 0 due to pre-existing non-XSTK2 byte-path/legacy/env/CRC hits; no broad byte change is authorized in W104; XSTK2 new modules have no class-iii hits beyond declared literal refusal adapters, and this receipt does NOT claim accepted",
    }
    (out_dir / "guard_report_xstk2_path.json").write_text(json.dumps(xstk2_guard, indent=1, sort_keys=True) + "\n")
    checks["guard"] = {
        "whole_product_forbidden_count": whole_guard.get("forbidden_count"),
        "whole_product_by_class": whole_guard.get("by_class"),
        "whole_product_blocker": whole_guard.get("forbidden_count", 0) != 0,
        "new_xstk2_module_class_iii_count": len(new_module_iii),
        "new_xstk2_module_registered_refusal_adapters": len(refusal_adapter_hits),
        "new_xstk2_module_unregistered": len(xstk2_guard["new_xstk2_modules"]["unregistered"]),
        "modified_file_residual_class_iii_count": len(modified_iii),
        "build_pfp_target_census_threshold_removed": len(target_threshold_hits) == 0,
        "product_wide_tape_size_threshold_residual_hits": residual_threshold_hits,
        "receipt_claims_accepted": False,
    }
    if new_module_iii or xstk2_guard["new_xstk2_modules"]["unregistered"] or target_threshold_hits:
        raise GateError(f"new XSTK2 code/target threshold guard violation: new_iii={len(new_module_iii)} target={len(target_threshold_hits)}")

    # Metrics and identity.
    metrics["builds"] = {t: {k: v for k, v in b.items() if k != "path" and k != "journal"} | {
        "journal_open": b["journal"]["open"],
        "journal_plan": b["journal"]["plan"],
        "journal_stats": b["journal"]["stats"],
    } for t, b in builds.items()}
    metrics["queries"] = {}
    for tag, ops in query_results.items():
        metrics["queries"][tag] = {}
        for op, r in ops.items():
            stats = r["metrics"]["stats"]
            metrics["queries"][tag][op] = {
                "wall_s": r["wall_s"], "max_rss_kb": r["max_rss_kb"],
                "query_total_ms": stats.get("query_total_ms"),
                "rows_located_sum": stats.get("rows_located_sum"),
                "wavelet_rank_steps_sum": stats.get("wavelet_rank_steps_sum"),
                "token_lf_steps_sum": stats.get("token_lf_steps_sum"),
            }
    metrics["oracle"] = {
        "direct_sa_oracle": checks["independent_full_order_oracle_all_N"],
        "query_oracles": {op: {"wall_s": v["wall_s"], "max_rss_kb": v["max_rss_kb"]}
                          for op, v in oracle_outputs.items()},
    }
    metrics["locate_cost_note"] = (
        "A3 --op query locate cost (global SA samples + LF walk, up to 63 steps/row) is measured against direct "
        "scan oracle; locate is slower than direct scan for dense supports and is reported honestly (no serving claim)."
    )
    metrics["build_cost_note"] = (
        "A3 product build includes bound tokenizer direct tokenization, generic PFP parse recursion/lift, "
        "owned-offset prefix-radix expansion, global wavelet/C/SA build, pack and validation; measured wall/RSS recorded."
    )
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=1, sort_keys=True) + "\n")
    (out_dir / "checks.json").write_text(json.dumps({
        "schema": "sxgc-w104-product-xstk2-a3-gate-checks-v1",
        "gate_pass_mechanical": True,
        "gate_status": "mechanical_checks_pass_with_whole_product_guard_blocker",
        "acceptance_claimed": False,
        "checks": checks,
    }, indent=1, sort_keys=True) + "\n")
    identity = {
        "schema": "sxgc-w104-product-xstk2-a3-gate-identity-v1",
        "lane": "W104",
        "baseline_main": "831d8fde",
        "git_head": git_head,
        "xsa_binary": str(xsa),
        "xsa_binary_sha256": sha256_file(xsa),
        "xsa_binary_bytes": xsa.stat().st_size,
        "a3_assets": {
            "tier1_manifest": str(tip.A3_T1_MANIFEST),
            "tier1_manifest_sha256": sha256_file(tip.A3_T1_MANIFEST),
            "tier2_manifest": str(tip.A3_T2_MANIFEST),
            "tier2_manifest_sha256": sha256_file(tip.A3_T2_MANIFEST),
            "canonical_vectors_sha256": sha256_file(tip.CANONICAL_VECTORS),
            "container": str(tip.A3_CONTAINER),
            "container_sha256": sha256_file(tip.A3_CONTAINER),
            "raw": str(raw), "raw_sha256": sha256_file(raw),
            "seps_sha256": sha256_file(docs_map / "seps.bin"),
            "tokenizer_sha256": sha256_file(tip.TOKENIZER_JSON),
            "tokenizer_config_sha256": sha256_file(tip.TOKENIZER_CONFIG),
            "S_u32_sha256": a3["S_u32_sha256"],
        },
        "oracle": {
            "direct_sa_binary_source": str(ORACLE_CPP),
            "direct_sa_source_sha256": sha256_file(ORACLE_CPP),
            "xstk2_lab_source": str(XSTK2_LAB_CPP),
            "xstk2_lab_source_sha256": sha256_file(XSTK2_LAB_CPP),
            "direct_sa_sha256": oracle_sa_sha,
            "direct_sa_N": N,
        },
        "frozen_hashes_before": frozen_hashes_before,
        "frozen_hashes_after": frozen_hashes_after,
        "commands": runner.commands,
        "gate_command": " ".join([str(x) for x in [sys.executable, *sys.argv]]),
        "products": {
            tag: {"path": str(b["path"]), "sha256": b["out_sha256"], "bytes": b["out_bytes"]}
            for tag, b in builds.items()
        },
        "loadavg_end": loadavg(),
        "gate_wall_s": round(time.time() - t_start, 3),
        "scope_note": "A3 product gate only; no A10/10GB/100GB/Pile/serving/scale; acceptance NOT claimed",
    }
    (out_dir / "identity.json").write_text(json.dumps(identity, indent=1, sort_keys=True) + "\n")

    # Logs manifest.
    manifest_lines = []
    for p in sorted(logs_dir.iterdir()):
        if p.is_file():
            manifest_lines.append(f"{sha256_file(p)}  {p.name}")
    (logs_dir / "MANIFEST.sha256").write_text("\n".join(manifest_lines) + "\n")

    log(f"W104 A3 product gate mechanical PASS with guard blocker; whole-product guard forbidden={whole_guard.get('forbidden_count')} "
        f"new XSTK2 module class-iii={len(new_module_iii)} registered refusal adapters={len(refusal_adapter_hits)}")
    log(f"gate wall={time.time()-t_start:.2f}s; receipt={out_dir}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except GateError as e:
        print(f"GATE FAILED: {e}", file=sys.stderr)
        sys.exit(1)
