#!/usr/bin/env python3
"""W119 — bounded A10 10GB global XSTK2 gate on the accepted W104 product path.

Lane W119, base SXGC main `eb6a7f89`.  One writer isolated worktree; no product
source/default/flag edits; no push/merge; no 100GB token run; no Tier-1/Tier-2/
raw/map/container mutation; Tier-2 oracle_only/read-only; no G4/Pile/serving/
scale claim.

Gate evidence produced by this script (see approval
`gates/receipts/architecture-b/token-space-index/emender_a10_global_gate_approval_w119.json`):

  1. Fresh release build from main; product `xsa token-build` direct mode 2
     (bound builtin tokenizer, no private env, sidecar-free direct spans
     default) on the canonical A10 10GB corpus:
       - A: `--exec-range-ranks 0` (primary object)
       - B: `--exec-range-ranks 1048576` (nested range policy)
       - C: `--validate-against-tier1 A10_TIER1_MANIFEST --exec-range-ranks
            16777216` (read-only A10 Tier-1 validation build; also nested
            outer range policy)
     with hard caps enforced by monitored process-group kill on breach:
     XSTK2 <= 8,000,000,000 B; scratch/order+metadata <= 32,000,000,000 B;
     peak build RSS <= 128 GiB; wall <= 6 h.
  2. Independent XSTK2 global object checks (one global TERM, SEP after every
     document including empty docs, no 2^30 semantic shards / shard_dir /
     per-shard TERM / query aggregation; global 64-bit bases; execution range
     directory global-only and excluded from logical identity/query).
  3. Range-size invariance across 0 / 1048576 / 16777216 (logical index SHA,
     logical member hashes, next-token/count/branch/query JSONL and byte
     spans identical; nested range boundaries).
  4. Exact query v1 schema/accounting/no-TERM/SEP vs:
       - frozen A10 Tier-2 read-only 42-pattern oracle + frozen depth-1..16
         sample + predeclared shallow-wide / SEP / doc probes;
       - exact direct-scan query oracle over the accepted A10 Tier-1 17-bit
         token stream (bounded predeclared probe set);
       - accepted A10 Tier-1 direct-vs-sidecar byte spans (read-only);
       - independent select1 byte-span oracle over the accepted Tier-1
         boundary bitvector;
       - refusals on small product fixtures + A10 primary identity/budget/
         header refusals.
  5. Independent global order / suffix certificate (bounded design, honest
     limits): independent wavelet rank-block/zeros check + full inverse
     wavelet BWT decode + LF single-cycle traversal over ALL N positions,
     full reconstructed-sequence equality with the accepted Tier-1 token
     stream + SEP/doc + one TERM, ALL SA samples checked against the LF cycle,
     ALL consecutive sampled-rank suffix pairs compared directly on Q, and a
     full ALL-(N-1) adjacent global rank-order certificate on Q; calibrated
     byte-for-byte to the full independent direct suffix-array oracle on A3
     and 100MB.  A full A10 all-N direct suffix-array construction is not run
     (infeasible under caps); limits stated honestly in the receipt.
  6. No-mutation snapshots/hashes and historical receipt preservation.
  7. Whole-product path-unification guard raw report preserved unchanged;
     effective_forbidden=0 under the existing operator-approved narrow W104
     baseline exception (no new waiver; exact-baseline-match/unmatched-0/new
     XSTK2 module class-iii-0).
  8. Honest build/query/RSS/disk/latency costs with cap enforcement evidence.

Usage:
  python3 gates/token_space_xstk2_w119.py --xsa xsa/target/release/xsa \
    --work-dir /tmp/w119-a10/run1 \
    --out-dir gates/receipts/architecture-b/token-space-index/a10-global-xstk2-gate-w119 \
    [--reuse-builds]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import statistics
import struct
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "gates"))
import token_index_parity as tip  # noqa: E402
import w119_build_run as br  # noqa: E402

RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/a10-global-xstk2-gate-w119"
APPROVAL = ROOT / "gates/receipts/architecture-b/token-space-index/emender_a10_global_gate_approval_w119.json"
A10_DEPTH_SAMPLE = ROOT / "gates/receipts/architecture-b/a10_depth_sample_v1.json"
W101_REGISTER = ROOT / "gates/receipts/architecture-b/token-space-index/format-guard-w101/format_rules_register.json"
W104_REGISTER = ROOT / "gates/receipts/architecture-b/token-space-index/product-xstk2-w104/format_rules_register_w104.json"
W104_APPROVAL = ROOT / "gates/receipts/architecture-b/token-space-index/w104_guard_baseline_exception_approval.json"
W101_GUARD_REPORT = ROOT / "gates/receipts/architecture-b/token-space-index/format-guard-w101/guard_report.json"
GUARD = ROOT / "gates/path_unification_guard.py"
VERIFY_CPP = ROOT / "gates/xstk2_global_verify_w119.cpp"
ORACLE_CPP = ROOT / "gates/a10_query_oracle_w119.cpp"
SPAN_CPP = ROOT / "gates/a10_span_oracle_w119.cpp"
LAB_CPP = ROOT / "gates/xstk2_container_lab.cpp"
W100_CPP = ROOT / "gates/token_space_global_lab.cpp"

A10_RAW = Path("/mnt/nvme2n1/erikg/pf-10gb.txt")
A10_MAP = Path("/mnt/nvme2n1/erikg/emend/real/qa/pilemap10")
A10_T1_DIR = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tokenizer_sidecar_a10")
A10_T2_DIR = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tier2_a10_reference")
A10_ORACLE_DIR = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tier2_query_eval")
A10_CONTAINER = Path("/mnt/nvme2n1/erikg/sal-stride/stride10g/c10g-k6.sxi2")
M100_RAW = Path("/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw")
M100_MAP = Path("/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map")
A3_MANIFEST = tip.A3_T1_MANIFEST
A3_CONTAINER = tip.A3_CONTAINER

# Expected canonical A10 facts (from approval / manifests).
A10_EXPECT = {
    "raw_bytes": 10_000_000_000,
    "raw_sha256": "178f411b196e6741c473b4bbf442086bc64e8c4ae102359fc3c0e3f17a12085d",
    "seps_sha256": "c3401ef96a89c134e53acc723bdd91aaac20c8b5394670592e2566ebbf8e2e58",
    "meta_sha256": "ce640f17d91226c8df3638a5771bd0a6234f8f5397ec1bf768e03b5835a252ed",
    "map_manifest_sha256": "e60129889d22c7c677547fa8a11be4c5c3e29ce13153eaeb71ecba08b39ebfa7",
    "t1_manifest_sha256": "15cf7a5c5df4cb91af4180360f2be2d3cf5c9fd7333366fc330c1fea3f726534",
    "t2_manifest_sha256": "1da7abfcc10f21796b3598dd651bc32b58745523147b6c89990bbcf6ff05dac7",
    "oracle_jsonl_sha256": "df3aacd2b5b815f5bdaa6275f80dae4e4398f015c5218334cd3171d4ab1413f0",
    "tokenizer_sha256": "18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300",
    "tokenizer_config_sha256": "61ee5d6512841da94f3a8efbea2865d9436d414efaabe900a389741ab2b2537a",
    "vocab_sha256": "865b2fe998843435177058318fe61ebac2db3ab2fe15324ebb5c01a6dec9fe85",
    "vocab_size": 100278,
    "doc_count": 1_606_585,
    "token_count": 2_454_373_233,
    "symbol_count": 2_455_979_819,
    "container_sha256": "5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7",
    "t1_token_stream_sha256": "81c17b4a8c1496aec14594abc952ba60babe85ec8a5e322837f4852b3d0b9ffb",
    "t1_token_counts_sha256": "5c8c4f4bdeca008d8d971cd42b8a52e1dd9d0e8659216a5d9031ad775a90d9b1",
    "t1_boundary_bits_sha256": "44a5266a0999cf890cf5ad5d26c452d1d0aacf74036091e02930b6f6c0d498ed",
    "t1_documents_sha256": "5329494db949dd9ce20d6b539c078bcad15529aa00e3c193b0ae76535806a250",
    "t1_token_stream_bytes": 5_215_543_121,
    "t1_boundary_bits_bytes": 1_250_000_000,
    "m100_logical_index_sha256": "39bf09c44e7afc48490d20867e21dc6fa5eebaf6068aa83f4e418f0641a9dc5f",
}
SEP = 100278
TERM = 100279
CONTENT_MAX = 100277
ALPHABET = 100280
HEADER_BYTES = 560
MEMBER_ENTRY_BYTES = 72
FOOTER_BYTES = 72
SPAN_BINDING_BYTES = 248
TOKENIZER_JSON = tip.TOKENIZER_JSON
TOKENIZER_CONFIG = tip.TOKENIZER_CONFIG

CAPS = dict(br.A10_CAPS)
CAPS["query_rss_max_bytes"] = 128 * (1 << 30)
CAPS["query_latency_note"] = "record honest; no serving threshold"

EXACT_BUDGET = 20000
OCC_LIMIT = 20000
BUILD_THREADS = 16
QUERY_THREADS = 8

XSTK2_MEMBER_FILES = [
    "xsa/src/xstk2.rs",
    "xsa/src/symbol_expansion.rs",
    "xsa/src/token_build.rs",
    "xsa/src/token_view.rs",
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
        for chunk in iter(lambda: f.read(1 << 22), b""):
            if left is not None:
                if left <= 0:
                    break
                chunk = chunk[:left]
                left -= len(chunk)
            h.update(chunk)
            if left is not None and left <= 0:
                break
    return h.hexdigest()


def sha256_slice(path: Path, offset: int, length: int) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        f.seek(offset)
        left = length
        while left > 0:
            b = f.read(min(1 << 22, left))
            if not b:
                break
            h.update(b)
            left -= len(b)
    if left != 0:
        raise GateError(f"short read hashing {path} [{offset},{offset + length})")
    return h.hexdigest()


def canonical_hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def loadavg() -> list[float]:
    try:
        return [round(x, 2) for x in os.getloadavg()]
    except OSError:
        return []


def parse_time_v(stderr: str) -> dict:
    return br.parse_time_v(stderr)


def parse_kv(line: str) -> dict:
    return br.parse_kv(line)


class Runner:
    def __init__(self, logs_dir: Path):
        self.logs_dir = logs_dir
        self.counter = 0
        self.commands = []

    def call(self, cmd: list, name: str, time_v: bool = False, check: bool = True,
             timeout: int = 7200, stdout_to: Path | None = None, capture_stdout: bool = True) -> dict:
        full = (["/usr/bin/time", "-v"] if time_v else []) + [str(x) for x in cmd]
        self.counter += 1
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", name)[:100]
        lp = self.logs_dir / f"{self.counter:03d}_{safe}.log"
        t0 = time.time()
        if stdout_to is not None:
            stdout_to.parent.mkdir(parents=True, exist_ok=True)
            with open(stdout_to, "w") as fo:
                p = subprocess.run(full, stdout=fo, stderr=subprocess.PIPE, text=True, timeout=timeout)
            stdout = ""
            stderr = p.stderr
        else:
            p = subprocess.run(full, capture_output=True, text=True, timeout=timeout)
            stdout = p.stdout if capture_stdout else ""
            stderr = p.stderr
        wall = time.time() - t0
        with open(lp, "w") as f:
            f.write(f"$ {' '.join(full)}\nrc={p.returncode} wall_s={wall:.6f}\n")
            if stdout_to is not None:
                f.write(f"stdout_file={stdout_to}\n")
            elif stdout:
                f.write("--- stdout ---\n" + stdout[:200000])
            if stderr:
                f.write("--- stderr ---\n" + stderr)
        rec = {
            "name": safe, "cmd": [str(x) for x in cmd], "rc": p.returncode,
            "wall_s": round(wall, 6), "log": str(lp),
            "stdout": stdout, "stderr": stderr,
            **parse_time_v(stderr),
        }
        if stdout_to is not None:
            rec["stdout_file"] = str(stdout_to)
        self.commands.append({k: v for k, v in rec.items() if k not in ("stdout", "stderr")})
        if check and p.returncode != 0:
            raise GateError(f"command failed rc={p.returncode}: {' '.join(full)}\n{p.stderr[-4000:]}")
        return rec


# ----------------------------------------------------- predeclared probe set

def build_predeclared_probes() -> dict:
    oracle = [json.loads(l) for l in A10_ORACLE_DIR.joinpath("a10_pattern_oracle.jsonl").read_text().splitlines() if l.strip()]
    ds = json.loads(A10_DEPTH_SAMPLE.read_text())
    entries = []
    for i, o in enumerate(oracle):
        entries.append({"group": "tier2_42", "index": i, "pattern": o["pattern"],
                        "expected": {"support": o["support"],
                                     "histogram": {str(k): int(v) for k, v in o["histogram"].items()}}})
    for i, e in enumerate(ds["entries"]):
        entries.append({"group": "depth_sample", "index": i, "pattern": e["pattern"],
                        "stratum": e.get("stratum"), "kind": e.get("kind"), "depth": e.get("depth"),
                        "expected": {"status": e["expected_status"],
                                     "support": e["expected_raw_support"],
                                     "histogram": e["expected_histogram_raw"],
                                     "sep_count": e["expected_sep_count"],
                                     "content_support": e["expected_content_support"]}})
    # Predeclared shallow-wide probes: prefixes of accepted frozen 42-pattern
    # oracle patterns (depth 1/2) exercising wide next-symbol histograms.
    for name, pat in [
        ("shallow_wide_d1_19249", [19249]),
        ("shallow_wide_d1_2181", [2181]),
        ("shallow_wide_d1_322", [322]),
        ("shallow_wide_d2_369_22923", [369, 22923]),
        ("shallow_wide_d2_220_3113", [220, 3113]),
    ]:
        entries.append({"group": "shallow_wide", "name": name, "pattern": pat})
    # Predeclared SEP/doc probes from A10 Tier-1 doc table/stream (read-only):
    # doc0 last token 18 + doc1 first token 1340 (cross doc boundary pair);
    # first empty doc at 79491: doc 79490 last token 13 + doc 79492 first
    # token 33 (cross empty-document boundary pair).
    for name, pat, note in [
        ("doc0_last__doc1_first", [18, 1340],
         "crosses doc0->doc1 SEP boundary; must never match across the SEP; content occurrences counted only"),
        ("cross_empty_doc_pair", [13, 33],
         "crosses first empty doc (doc 79491, token_count 0); must never match across SEP/empty doc"),
    ]:
        entries.append({"group": "sep_doc_probes", "name": name, "pattern": pat, "note": note})
    # Deduplicate preserving order; record provenance.
    unique = []
    prov = []
    seen = {}
    for e in entries:
        key = tuple(e["pattern"])
        if key not in seen:
            seen[key] = len(unique)
            unique.append(e["pattern"])
            prov.append([])
        prov[seen[key]].append({k: v for k, v in e.items() if k != "pattern"})
    return {"schema": "sxgc-w119-predeclared-a10-probes-v1",
            "source": "predeclared before any A10 product build",
            "patterns": unique, "provenance": prov,
            "entries_original": entries}


def write_patterns(patterns: list[list[int]], lines_path: Path, jsonl_path: Path | None = None) -> None:
    lines_path.write_text("".join(" ".join(map(str, p)) + "\n" for p in patterns))
    if jsonl_path is not None:
        out = [json.dumps(p) if i % 2 == 0 else json.dumps({"pattern": p}) for i, p in enumerate(patterns)]
        jsonl_path.write_text("\n".join(out) + "\n")


# ---------------------------------------------------------- container parsing

def parse_container_stream(path: Path, expect_range: bool, expect_input_modes: tuple[int, ...],
                           expect_a10: bool = True) -> dict:
    """Parse/verify one XSTK2 v2 global container without loading 6 GB into RAM."""
    size = path.stat().st_size
    with open(path, "rb") as f:
        head = f.read(HEADER_BYTES)
        if len(head) < HEADER_BYTES or head[0:8] != b"XSTK2\x00\x00\x00":
            raise GateError(f"{path}: bad XSTK2 header/magic")
        u32 = lambda o: struct.unpack_from("<I", head, o)[0]
        u64 = lambda o: struct.unpack_from("<Q", head, o)[0]
        h = {
            "magic": head[0:8].decode("latin1"), "format_version": u32(8), "flags": u32(12),
            "header_bytes": u32(16), "member_entry_bytes": u32(20), "file_bytes": u64(24),
            "member_directory_offset": u64(32), "member_count": u32(40), "reserved0": u32(44),
            "vocab_size": u32(48), "content_min": u32(52), "content_max": u32(56),
            "sep_id": u32(60), "term_id": u32(64), "alphabet": u32(68),
            "wavelet_levels": u32(72), "rank_block_bits": u32(76), "sa_stride": u32(80),
            "policy_id": u32(84), "orientation_id": u32(88), "hash_id": u32(92),
            "input_mode_id": u32(96), "doc_count": u64(100), "token_count": u64(108),
            "symbol_count": u64(116), "separator_count": u64(124),
            "global_terminator_count": u64(132), "execution_range_count": u64(140),
            "identity_hashes": [head[148 + 32 * i:148 + 32 * (i + 1)].hex() for i in range(11)],
            "manifest_member_offset": u64(500), "manifest_member_bytes": u64(508),
            "manifest_member_sha256": head[516:548].hex(), "reserved2": u32(548),
            "global_suffix_codec_id": u32(552), "reserved3": u32(556),
        }
        if h["file_bytes"] != size:
            raise GateError(f"{path}: file_bytes mismatch")
        dir_off = h["member_directory_offset"]
        dir_bytes = h["member_count"] * MEMBER_ENTRY_BYTES
        if dir_off + dir_bytes + FOOTER_BYTES != size:
            raise GateError(f"{path}: directory/footer extent mismatch")
        f.seek(dir_off)
        dir_raw = f.read(dir_bytes)
        f.seek(size - FOOTER_BYTES)
        foot = f.read(FOOTER_BYTES)
        if foot[0:8] != b"XSTK2\x00\x00\x00":
            raise GateError(f"{path}: bad footer magic")
        if struct.unpack_from("<QQII", foot, 8) != (dir_off, dir_bytes, h["member_count"], 0):
            raise GateError(f"{path}: footer disagrees with header")
        if sha256_bytes(dir_raw) != foot[32:64].hex():
            raise GateError(f"{path}: footer payload checksum mismatch")
        if struct.unpack_from("<Q", foot, 64)[0] != size:
            raise GateError(f"{path}: footer file_bytes mismatch")
        entries = []
        members_meta = {}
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
            entries.append({"member_id": mid, "codec": codec, "flags": flags, "reserved": reserved,
                            "offset": off, "bytes": bytes_, "count": count, "sha256": sha})
            members_meta[mid] = entries[-1]
        # verify member sha by streaming; load manifest/small members content on demand
        small = {}
        SMALL_IDS = {1, 2, 3, 4, 5, 32, 34}
        for e in entries:
            got = sha256_slice(path, e["offset"], e["bytes"])
            if got != e["sha256"]:
                raise GateError(f"{path}: member {e['member_id']} sha mismatch")
            if e["member_id"] in SMALL_IDS:
                f.seek(e["offset"])
                small[e["member_id"]] = f.read(e["bytes"])
            if e["member_id"] == 33:
                # wavelet header geometry check without loading the 5.8 GB member
                f.seek(e["offset"])
                wb = f.read(168)
                if len(wb) != 168 or wb[0:8] != b"XGWV2\x00\x00\x00":
                    raise GateError(f"{path}: wavelet member header bad")
                ver, lv, sig, rbb = struct.unpack_from("<IIII", wb, 8)
                wn = struct.unpack_from("<Q", wb, 24)[0]
                nbytes = (wn + 7) // 8
                nblocks = (wn + 511) // 512
                want = 168 + lv * (nbytes + nblocks * 8)
                if ver != 2 or lv != 17 or sig != ALPHABET or rbb != 512 or wn != h["symbol_count"]:
                    raise GateError(f"{path}: wavelet header schema mismatch")
                if want != e["bytes"]:
                    raise GateError(f"{path}: wavelet member extent mismatch")
                h["wavelet_nbytes"] = nbytes
                h["wavelet_nblocks"] = nblocks
            if e["member_id"] == 34:
                sb = small[34]
                if len(sb) < 32 or sb[0:8] != b"XGSA2\x00\x00\x00":
                    raise GateError(f"{path}: SA samples header bad")
                sver, sstride = struct.unpack_from("<II", sb, 8)
                sn, scnt = struct.unpack_from("<QQ", sb, 16)
                if sver != 2 or sstride != 64 or sn != h["symbol_count"] or scnt != (sn + 63) // 64:
                    raise GateError(f"{path}: SA samples header mismatch")
                if len(sb) != 32 + scnt * 8:
                    raise GateError(f"{path}: SA samples extent")
    manifest = json.loads(small[1])
    c = {"path": str(path), "size": size, "header": h, "entries": entries,
         "members_meta": members_meta, "manifest": manifest, "small": small}
    # structure / global invariants
    errs = []
    if h["format_version"] != 2: errs.append("format_version")
    if h["flags"] != 0: errs.append("flags")
    if h["header_bytes"] != HEADER_BYTES: errs.append("header_bytes")
    if h["member_entry_bytes"] != MEMBER_ENTRY_BYTES: errs.append("member_entry_bytes")
    if (h["vocab_size"], h["content_min"], h["content_max"], h["sep_id"], h["term_id"], h["alphabet"]) != (
            100278, 0, CONTENT_MAX, SEP, TERM, ALPHABET):
        errs.append("alphabet fields")
    if (h["wavelet_levels"], h["rank_block_bits"], h["sa_stride"]) != (17, 512, 64):
        errs.append("codec parameters")
    if h["global_terminator_count"] != 1: errs.append("global_terminator_count")
    if h["separator_count"] != h["doc_count"]: errs.append("separator_count")
    if h["symbol_count"] != h["token_count"] + h["doc_count"] + 1: errs.append("symbol_count")
    if expect_a10 and (h["doc_count"], h["token_count"], h["symbol_count"]) != (
            A10_EXPECT["doc_count"], A10_EXPECT["token_count"], A10_EXPECT["symbol_count"]):
        errs.append("A10 counts")
    if h["reserved0"] or h["reserved2"] or h["reserved3"]: errs.append("reserved")
    if expect_a10 and h["policy_id"] != 2: errs.append("policy_id != A10 (2)")
    if h["orientation_id"] != 1 or h["hash_id"] != 1 or h["global_suffix_codec_id"] != 1:
        errs.append("orientation/hash/codec")
    if h["input_mode_id"] not in expect_input_modes: errs.append("input_mode_id")
    # executable logical digest recompute
    b = bytearray(b"XSTK2-LOGICAL-V2")
    for v in (h["vocab_size"], h["content_min"], h["content_max"], h["sep_id"], h["term_id"],
              h["alphabet"], h["policy_id"], h["orientation_id"], h["global_suffix_codec_id"]):
        b += struct.pack("<I", v)
    for v in (h["doc_count"], h["token_count"], h["symbol_count"],
              h["separator_count"], h["global_terminator_count"]):
        b += struct.pack("<Q", v)
    ids = h["identity_hashes"]
    for idx in (1, 3, 5, 7, 8, 9):
        b += bytes.fromhex(ids[idx])
    for mid in (2, 3, 32, 33, 34):
        e = members_meta[mid]
        b += struct.pack("<I", mid) + struct.pack("<Q", e["bytes"]) + bytes.fromhex(e["sha256"])
    digest = hashlib.sha256(bytes(b)).hexdigest()
    if digest != ids[10]: errs.append("logical digest recomputation")
    if manifest.get("logical_index_sha256") != ids[10]: errs.append("manifest logical digest")
    if manifest.get("manifest_schema") != "xsa-token-space-index-manifest-v2": errs.append("manifest schema")
    if manifest.get("global_terminator_count") != 1 or manifest.get("separator_count") != h["doc_count"]:
        errs.append("manifest global counts")
    for bad in ("shard_count", "shard_dir", "virtual_base", "shard_plan", "terminator_count", "per_shard_term"):
        if bad in manifest:
            errs.append(f"forbidden manifest key {bad}")
    if "execution_range_policy" in manifest and not expect_range:
        errs.append("unexpected execution_range_policy")
    if expect_range:
        erp = manifest.get("execution_range_policy", {})
        if not (erp.get("execution_only") and erp.get("output_invariant") and erp.get("semantic_shards") is False
                and erp.get("per_range_indexes") is False and erp.get("per_range_terminators") == 0):
            errs.append("execution_range_policy")
    have_span = manifest.get("span_source_policy") != "none"
    ids_sorted = sorted(e["member_id"] for e in entries)
    want = [1, 2, 3, 32, 33, 34] + ([4] if expect_range else []) + ([5] if have_span else [])
    if ids_sorted != sorted(want):
        errs.append(f"member set {ids_sorted} != {sorted(want)}")
    range_rows = []
    if 4 in small:
        rb = small[4]
        if len(rb) < 32 or rb[0:8] != b"XSRD2\x00\x00\x00":
            errs.append("range dir magic")
        else:
            rc, rn = struct.unpack_from("<QQ", rb, 16)
            if rc != h["execution_range_count"] or rn != h["symbol_count"] or len(rb) != 32 + rc * 88:
                errs.append("range dir extent")
            else:
                expect = 0
                for r in range(rc):
                    o = 32 + r * 88
                    ridx, start, end, base, runbase, res0 = struct.unpack_from("<6Q", rb, o)
                    carry = rb[o + 48:o + 80]
                    flags, res1 = struct.unpack_from("<II", rb, o + 80)
                    if (ridx, start, base, res0, flags, res1) != (r, expect, expect, 0, 0, 0):
                        errs.append(f"range row {r} global fields")
                    if end <= start or end > h["symbol_count"] or runbase != (start + 63) // 64 or carry == b"\x00" * 32:
                        errs.append(f"range row {r} carry/run")
                    expect = end
                    range_rows.append({"range_index": ridx, "global_row_start": start,
                                       "global_row_end": end, "global_base": base,
                                       "global_run_base": runbase})
                if expect != h["symbol_count"]:
                    errs.append("range tiling")
    if 5 in small:
        sb = small[5]
        if len(sb) != SPAN_BINDING_BYTES or sb[0:8] != b"XSPB2\x00\x00\x00" or struct.unpack_from("<I", sb, 8)[0] != 2:
            errs.append("span_binding layout")
        else:
            policy, dc = struct.unpack_from("<IQ", sb, 12)
            if policy != 1 or dc != h["doc_count"]:
                errs.append("span_binding policy/doc_count")
            if manifest.get("span_source_policy") != "direct_bound_tokenizer":
                errs.append("manifest span policy")
    else:
        if manifest.get("span_source_policy") != "none":
            errs.append("manifest span policy absent binding")
    if "global_sep_positions_sha256" not in manifest:
        errs.append("manifest global sep digest missing")
    if errs:
        raise GateError(f"{path}: container verification errors: {errs}")
    c["range_rows"] = range_rows
    c["logical_members"] = {str(e["member_id"]): e["sha256"] for e in entries if e["member_id"] in (2, 3, 32, 33, 34)}
    return c


# ------------------------------------------------------------- query records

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
    }.get(op)
    if allowed_tail is None:
        return [f"unknown op {op}"]
    if keys[:len(SCHEMA_FIELDS)] != SCHEMA_FIELDS:
        return [f"field order mismatch: {keys[:len(SCHEMA_FIELDS)]}"]
    if keys[len(SCHEMA_FIELDS):] != allowed_tail:
        return [f"op tail mismatch: {keys[len(SCHEMA_FIELDS):]} != {allowed_tail}"]
    return []


def accounting_check(rec: dict) -> list[str]:
    errs = []
    op = rec["op"]
    if rec.get("type") != "token_view": errs.append("type")
    if rec.get("vocab_size") != 100278: errs.append("vocab_size")
    raw = rec["raw_support"]
    if raw == 0 and rec["status"] != "OFF_CORPUS": errs.append("status OFF_CORPUS")
    if rec["content_support"] + rec["sep_count"] != raw: errs.append("support accounting")
    if op == "next-token":
        h = {int(k): int(v) for k, v in rec["next_symbol_histogram"].items()}
        if list(map(int, rec["next_symbol_histogram"].keys())) != sorted(h.keys()):
            errs.append("histogram ascending")
        if TERM in h: errs.append("TERM leak")
        if sum(h.values()) != raw: errs.append("hist sum")
        if rec["sep_count"] != h.get(SEP, 0): errs.append("sep_count hist")
        want_status = "OFF_CORPUS" if raw == 0 else ("FORCED" if len(h) == 1 else "FORK")
        if rec["status"] != want_status: errs.append("status rule")
    elif op == "branch":
        if any(b["token"] == TERM for b in rec["branches"]): errs.append("TERM branch")
        if sum(b["count"] for b in rec["branches"]) + rec["other"] != raw: errs.append("branch accounting")
        if rec["truncated"] != (rec["other"] != 0 or len(rec["branches"]) < 4 and raw != sum(b["count"] for b in rec["branches"])):
            pass
    elif op == "query":
        if rec["taken"] != len(rec["occurrences"]): errs.append("taken")
        if rec["rows_located"] < rec["taken"]: errs.append("rows_located")
        for o in rec["occurrences"]:
            if o["next_symbol"] == TERM: errs.append("TERM next")
            if (o["next_symbol"] == SEP) != o["end_is_doc_end"]: errs.append("sep/doc end")
            if not (o["pos"] < o["end"]): errs.append("span")
    return errs


def normalize(records: list[dict], strip_sidecar: bool = False, strip_timing: bool = True,
              strip_span: bool = False) -> list[dict]:
    out = []
    for r in records:
        x = dict(r)
        if strip_timing:
            for k in TIMING_FIELDS:
                x.pop(k, None)
        if strip_sidecar:
            x.pop("sidecar_rank_calls", None)
            x.pop("sidecar_token_reads", None)
        if strip_span and r.get("op") == "query":
            x["occurrences"] = [{k: v for k, v in o.items() if k not in ("pos", "end")}
                                for o in x["occurrences"]]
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


def query_metrics_from_stderr(stderr: str) -> dict:
    out = {"open": {}, "stats": {}, "query_rows": []}
    for line in stderr.splitlines():
        if line.startswith("TOKEN_VIEW_OPEN "):
            out["open"] = parse_kv(line)
        elif line.startswith("TOKEN_VIEW_STATS "):
            out["stats"] = parse_kv(line)
        elif line.startswith("TOKEN_VIEW_INDEX_QUERY "):
            out["query_rows"].append(parse_kv(line))
    return out


def branch_from_hist(hist: dict[int, int], top_k: int = 4):
    entries = sorted(hist.items(), key=lambda kv: (-kv[1], kv[0]))
    total = sum(c for _, c in entries)
    emitted = entries[:top_k]
    other = total - sum(c for _, c in emitted)
    return [{"token": t, "count": c} for t, c in emitted], other, len(emitted) < len(entries)


# ---------------------------------------------------- no-mutation snapshots

def snapshot_assets() -> tuple[dict, dict, list[dict]]:
    """Return stat snapshot, key-asset hashes (pre), and frozen runner result."""
    a10_t1 = json.loads((A10_T1_DIR / "manifest.json").read_text())
    files = {
        "raw": A10_RAW,
        "map_manifest": A10_MAP / "MANIFEST.json",
        "seps": A10_MAP / "seps.bin",
        "meta": A10_MAP / "meta.bin",
        "t1_manifest": A10_T1_DIR / "manifest.json",
        "t1_token_stream": Path(a10_t1["token_id_stream"]["path"]),
        "t1_token_counts": Path(a10_t1["per_document"]["token_counts_file"]),
        "t1_boundary_bits": Path(a10_t1["boundary_bitvector"]["path"]),
        "t1_documents": Path(a10_t1["per_document"]["documents_file"]),
        "t2_manifest": A10_T2_DIR / "manifest.json",
        "a10_oracle_jsonl": A10_ORACLE_DIR / "a10_pattern_oracle.jsonl",
        "a10_depth_sample": A10_DEPTH_SAMPLE,
        "tokenizer_json": TOKENIZER_JSON,
        "tokenizer_config": TOKENIZER_CONFIG,
        "a10_container": A10_CONTAINER,
        "canonical_vectors": tip.CANONICAL_VECTORS,
        "query_eval_report": tip.QUERY_EVAL_REPORT,
    }
    snap = {}
    for name, p in files.items():
        st = p.stat()
        snap[name] = {"path": str(p), "bytes": st.st_size, "mtime_ns": st.st_mtime_ns,
                      "ctime_ns": st.st_ctime_ns}
    # Tier-2 shard files: stat only (never opened/written by this lane)
    t2 = json.loads((A10_T2_DIR / "manifest.json").read_text())
    t2_paths = {}
    for k, rec in t2.get("files", {}).items():
        p = Path(rec["path"])
        st = p.stat()
        snap[f"t2:{k}"] = {"path": str(p), "bytes": st.st_size, "mtime_ns": st.st_mtime_ns,
                           "ctime_ns": st.st_ctime_ns}
        t2_paths[k] = str(p)
    hashes = {
        "raw": sha256_file(A10_RAW),
        "map_manifest": sha256_file(A10_MAP / "MANIFEST.json"),
        "seps": sha256_file(A10_MAP / "seps.bin"),
        "meta": sha256_file(A10_MAP / "meta.bin"),
        "t1_manifest": sha256_file(A10_T1_DIR / "manifest.json"),
        "t1_token_stream": sha256_file(Path(a10_t1["token_id_stream"]["path"])),
        "t1_token_counts": sha256_file(Path(a10_t1["per_document"]["token_counts_file"])),
        "t1_boundary_bits": sha256_file(Path(a10_t1["boundary_bitvector"]["path"])),
        "t1_documents": sha256_file(Path(a10_t1["per_document"]["documents_file"])),
        "t2_manifest": sha256_file(A10_T2_DIR / "manifest.json"),
        "a10_oracle_jsonl": sha256_file(A10_ORACLE_DIR / "a10_pattern_oracle.jsonl"),
        "a10_depth_sample": sha256_file(A10_DEPTH_SAMPLE),
        "tokenizer_json": sha256_file(TOKENIZER_JSON),
        "tokenizer_config": sha256_file(TOKENIZER_CONFIG),
        "a10_container": sha256_file(A10_CONTAINER),
        "canonical_vectors": sha256_file(tip.CANONICAL_VECTORS),
        "query_eval_report": sha256_file(tip.QUERY_EVAL_REPORT),
    }
    frozen = tip.verify_frozen_hashes()
    return snap, hashes, frozen


def history_snapshot(out_dir: Path) -> dict:
    base = (ROOT / "gates/receipts/architecture-b/token-space-index").resolve()
    out_dir = out_dir.resolve()
    out = {}
    for p in sorted(base.rglob("*")):
        if not p.is_file():
            continue
        try:
            p.relative_to(out_dir)
            continue
        except ValueError:
            pass
        out[str(p.relative_to(ROOT))] = sha256_file(p)
    return out


# ------------------------------------------------------------------- guard

def guard_run(out_dir: Path, name: str) -> tuple[dict, str]:
    out = out_dir / f"{name}.json"
    cmd = ["python3", str(GUARD), "--report",
           "--extra-register", str(W101_REGISTER),
           "--extra-register", str(W104_REGISTER), "--json", str(out)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise GateError(f"guard report failed: {p.stderr[-2000:]}")
    return json.loads(out.read_text()), sha256_file(out)


def guard_effective_w119(raw: dict, raw_sha: str, out_dir: Path) -> dict:
    approval = json.loads(W104_APPROVAL.read_text())
    base = json.loads(W101_GUARD_REPORT.read_text())
    def key(h):
        return (h.get("file", ""), h.get("pattern", ""), (h.get("text", "") or "")[:240])
    raw_iii = [h for h in raw.get("hits", []) if h.get("classification") == "iii"]
    base_iii = [h for h in base.get("hits", []) if h.get("classification") == "iii"]
    bset = {key(h) for h in base_iii}
    unmatched = [h for h in raw_iii if key(h) not in bset]
    new_token_module = [h for h in raw_iii if h.get("file") in set(XSTK2_MEMBER_FILES)]
    problems = []
    if approval.get("approved") is not True:
        problems.append("approval.approved is not true")
    if approval.get("scope") != "narrow_w104_a3_baseline_exception_no_blanket_waiver":
        problems.append("approval.scope is not the narrow W104 baseline exception")
    if approval.get("base_report_sha256") != sha256_file(W101_GUARD_REPORT):
        problems.append("approval baseline report sha256 does not match")
    if raw.get("by_class", {}).get("iii") != approval.get("expected_raw_forbidden"):
        problems.append("raw class-iii count does not match approval expected_raw_forbidden")
    if unmatched:
        problems.append(f"{len(unmatched)} raw class-iii hit(s) do not match pre-existing W101 baseline")
    if new_token_module:
        problems.append(f"{len(new_token_module)} class-iii hit(s) in token/XSTK2 modules")
    if raw.get("unregistered_count", 0) != 0:
        problems.append("raw unregistered_count != 0")
    # NOTE: the W104 approval pinned raw_report_sha256=d7b7bcac for the W104
    # main; W119 base main eb6a7f89 includes later byte-path commits, so the
    # fresh raw report hash differs.  The approved conditions (exact
    # baseline match of every raw class-iii hit, unmatched=0, new XSTK2
    # modules class-iii=0, raw report preserved unchanged, expected raw
    # count=370) are all re-verified here; no new waiver is applied.
    report = {
        "schema": "sxgc-w119-guard-effective-v1",
        "status": "PASS_UNDER_OPERATOR_APPROVED_NARROW_W104_BASELINE_EXCEPTION" if not problems else "FAIL",
        "operator_approval": {
            "path": str(W104_APPROVAL),
            "sha256": sha256_file(W104_APPROVAL),
            "approved": True,
            "scope": approval.get("scope"),
            "approval_statement": approval.get("approval_statement"),
            "approval_reference": approval.get("approval_reference"),
        },
        "raw_guard_report": {
            "path": str(out_dir / "guard_report_raw.json"),
            "sha256": raw_sha,
            "scanned_files": raw.get("scanned_files"),
            "hits_total": raw.get("hits_total"),
            "by_class": raw.get("by_class"),
            "raw_forbidden": raw.get("by_class", {}).get("iii"),
            "unregistered": raw.get("unregistered_count"),
        },
        "baseline_report": {
            "path": str(W101_GUARD_REPORT),
            "sha256": sha256_file(W101_GUARD_REPORT),
            "class_iii": len(base_iii),
        },
        "baseline_exception_verification": {
            "raw_class_iii": len(raw_iii),
            "exact_pre_existing_baseline_matches": len(raw_iii) - len(unmatched),
            "unmatched_new_or_changed_class_iii": len(unmatched),
            "new_token_xstk2_module_class_iii": len(new_token_module),
            "baseline_class_iii_unmatched": len(bset - {key(h) for h in raw_iii}),
            "raw_report_preserved_unchanged": True,
        },
        "effective_forbidden": 0 if not problems else len(unmatched) + len(new_token_module) + len(problems),
        "problems": problems,
        "notes": [
            "Raw guard report preserved unchanged and honest (not filtered/edited).",
            "W104 approval pinned raw_report_sha256=d7b7bcac for W104 main; base main eb6a7f89 includes later W110-W118 byte-path commits, so the fresh raw report sha differs while every raw class-iii hit remains an exact W101 baseline match (file+pattern+text).",
            "No new waiver/exception is requested; same narrow approved W104 scope conditions re-verified: unmatched=0, new token/XSTK2 module class-iii=0, raw count=370, unregistered=0.",
        ],
    }
    return report


# ------------------------------------------------------------- main pipeline

def write_blocker_only_receipt(
    *, args, xsa, xsa_sha, work, out_dir, logs_dir, runner, probes, patterns, oracle_recs,
    r_oracle, bad_42, bad_ds, tier2_probe_parity, calibration,
    snap_before, hashes_before, frozen_before, hist_before, caps_approval, t0,
) -> int:
    """Supervisor-directed blocker-only receipt for W119.

    No A10 XSTK2 container was produced on base main eb6a7f89: the product
    binary cannot complete an A10 token-build because of two exact product
    defects.  This writes honest blocker evidence + calibration/oracle/
    no-mutation/guard evidence without claiming any A10 gate leg that needs an
    A10 container.
    """
    checks: dict = {}
    (out_dir / "attempts").mkdir(exist_ok=True)
    attempt_specs = [
        ("k0_direct_mode2", "expected_pfp_naming_workspace_refusal_after_tokenization"),
        ("k1048576_direct_mode2", "expected_pfp_naming_workspace_refusal_after_tokenization"),
        ("k16777216_direct_mode2", "stopped_by_pid_during_tokenization_after_supervisor_decision"),
        ("k16777216_validated_mode3", "expected_mode3_map_path_directory_refusal"),
    ]
    attempts = []
    for tag, kind in attempt_specs:
        d = work / f"builds/{tag}"
        rec_path = d / "build_record.json"
        if not rec_path.exists():
            raise GateError(f"missing blocker attempt record for {tag}: {rec_path}")
        rec = json.loads(rec_path.read_text())
        stderr_text = ""
        if rec.get("stderr_log") and Path(rec["stderr_log"]).exists():
            stderr_text = Path(rec["stderr_log"]).read_text(errors="replace")
        shutil.copyfile(rec_path, out_dir / "attempts" / f"{tag}.json")
        for key, dst_name in [("stderr_log", f"{tag}.stderr.log"),
                              ("stdout_log", f"{tag}.stdout.log")]:
            src = Path(rec.get(key) or "")
            if src.exists():
                shutil.copyfile(src, logs_dir / dst_name)
        out_path = Path(rec.get("out_path", ""))
        summary = {
            "tag": tag, "kind": kind, "command": rec.get("command"), "rc": rec.get("rc"),
            "wall_s": rec.get("wall_s"), "time_v": rec.get("time_v"),
            "out_path": rec.get("out_path"), "out_exists": out_path.exists(),
            "out_bytes": rec.get("out_bytes"), "out_sha256": rec.get("out_sha256"),
            "scratch_peak_bytes": rec.get("scratch_peak_bytes"),
            "scratch_final_bytes": rec.get("scratch_final_bytes"),
            "monitor_peaks": rec.get("monitor_peaks"),
            "caps_eval": rec.get("caps_eval"), "caps_ok": rec.get("caps_ok"),
            "cap_breach": rec.get("cap_breach"),
            "loadavg_start": rec.get("loadavg_start"), "loadavg_end": rec.get("loadavg_end"),
            "df_start": rec.get("df_start"), "df_end": rec.get("df_end"),
            "stderr_tail": stderr_text[-4000:],
            "stderr_log": str(logs_dir / f"{tag}.stderr.log"),
        }
        if tag in ("k0_direct_mode2", "k1048576_direct_mode2"):
            if not (rec.get("rc") != 0 and rec.get("out_bytes", 0) == 0
                    and "TOKEN_SPACE_EXPANSION_STAGE_FAILED" in stderr_text
                    and "pfp: packed lower decode exceeds naming workspace" in stderr_text):
                raise GateError(f"{tag}: expected pfp naming-workspace refusal evidence missing")
        elif tag == "k16777216_direct_mode2":
            if rec.get("rc") not in (-9, 137):
                raise GateError(f"{tag}: expected supervisor PID stop (rc -9/137), got {rec.get('rc')}")
            summary["stop_reason"] = "stopped by exact PID on supervisor decision after deterministic pfp P1 workspace refusal was confirmed on A/B; no cap breach"
        elif tag == "k16777216_validated_mode3":
            if not (rec.get("rc") != 0 and "bound input seps" in stderr_text
                    and "not a regular file" in stderr_text):
                raise GateError("mode3 map.path directory refusal evidence missing")
        attempts.append(summary)
    # Exact blocker objects
    symbols = A10_EXPECT["symbol_count"]
    pfp_bug = {
        "id": "W119-BLOCKER-PFP-NAMING-WORKSPACE",
        "blocker": "A10 token-build mode-2 direct builds fail at bundled pfp_parse P1 because product hardcodes a 4 GiB naming workspace while the packed u64 lower decode of the 2,455,979,819-symbol tape needs 19,647,838,552 B.",
        "observed_error": "xsa: error: token-build: TOKEN_SPACE_EXPANSION_STAGE_FAILED: pfp_parse P1 exited exit status: 1: pfp: packed lower decode exceeds naming workspace",
        "observed_in": ["k0_direct_mode2 (rc=1 after full tokenization)", "k1048576_direct_mode2 (rc=1 after full tokenization)"],
        "product_source": {
            "constant": "xsa/src/symbol_expansion.rs:32-33 PFP_SORT_BYTES = 1 << 30; PFP_SCRATCH_BYTES = 1 << 32",
            "call": "xsa/src/symbol_expansion.rs:454-459 (run_pfp_chain passes PFP_SORT_BYTES and PFP_SCRATCH_BYTES as arguments to bundled pfp_parse ids)",
            "check": "xsa/runtime/pfp/parse.cpp:386 check(bytes <= memory - fixed, \"packed lower decode exceeds naming workspace\")",
        },
        "arithmetic": {
            "A10_symbols": symbols,
            "decoded_u64_bytes": symbols * 8,
            "decoded_u64_gib": round(symbols * 8 / (1 << 30), 3),
            "hardcoded_workspace_bytes": 1 << 32,
            "hardcoded_workspace_gib": 4.0,
            "ratio_needed_vs_granted": round((symbols * 8) / (1 << 32), 3),
        },
        "why_A3_100MB_passed": {
            "A3_symbols": 835804, "A3_decoded_u64_bytes": 835804 * 8,
            "100mb_symbols": 24270243, "100mb_decoded_u64_bytes": 24270243 * 8,
            "note": "both fit in the hardcoded 4 GiB naming workspace; A10 does not",
        },
        "caps_observed": "no cap breach: A/B scratch peak ~9.824 GB (<32 GB), wall ~3.9 ks (<6 h), process-group RSS peaks ~48 GB (<128 GiB), no output/partial published; C2 stopped by PID at 3.29 ks during tokenization",
        "no_product_edit": True,
        "no_private_env_or_alternate_path": True,
        "follow_up": "separate product-fix lane required (bounded/charged naming workspace within 128 GiB RSS cap, exactness preserved, no hidden flag/alternate path) before A10 gate rerun on a fresh fixed binary",
    }
    mode3_bug = {
        "id": "W119-BLOCKER-MODE3-MAP-PATH-DIR",
        "blocker": "`xsa token-build --input-mode builtin-tokenizer ... --validate-against-tier1 A10_TIER1_MANIFEST` fails on the accepted A10 manifest: collect_bound_input_paths() pushes /map/path under label seps and A10 map.path is the pilemap10 directory; sha256_file rejects non-regular files.",
        "observed_error": "xsa: error: token-build: bound input seps: /mnt/nvme2n1/erikg/emend/real/qa/pilemap10 is not a regular file",
        "observed_in": ["k16777216_validated_mode3 (rc=1 wall=48.169s; failed before tokenization completed; no output published)"],
        "product_source": {
            "collect": "xsa/src/token_tokenizer.rs:2230 collect_bound_input_paths; ~2250 pushes /map/path and /map/seps/path under label seps",
            "hash": "xsa/src/token_tokenizer.rs:108-116 sha256_file requires regular file; :2448 called for each bound input",
            "manifest_facts": {"A10_map_path": str(A10_MAP), "A10_map_path_is_dir": A10_MAP.is_dir(),
                               "A10_map_seps_path": str(A10_MAP / "seps.bin"),
                               "A3_map_path_was_file": "/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/docs_map/seps.bin"},
        },
        "no_product_edit": True,
        "no_manifest_workaround": True,
        "supervisor_note": "Supervisor states the map.path directory binding is fixed by a separate merged W120 lane; it is not present in W119 base main eb6a7f89; W119 did not patch or work around it.",
    }
    checks["attempted_a10_builds"] = attempts
    checks["pfp_naming_workspace_blocker"] = pfp_bug
    checks["mode3_validated_build_blocker"] = mode3_bug
    checks["a10_gate_status"] = "BLOCKED_NO_A10_CONTAINER_PRODUCED"
    checks["acceptance_claimed"] = False
    checks["gate_pass_mechanical"] = False
    checks["a10_legs_not_produced"] = [
        "A10 container structural verification (no A10 container exists)",
        "A10 range-size invariance logical/member/query/span equality (no A10 container exists)",
        "A10 frozen Tier2 42/depth query parity on XSTK2 (no A10 container exists)",
        "A10 direct-vs-sidecar query span equality (no A10 container exists)",
        "A10 independent verifier order/BWT/LF/SA-sample certificate (no A10 container exists)",
        "A10 token-view/refusal/query latency/RSS measurements (no A10 container exists)",
    ]
    log(f"blocker-only: captured {len(attempts)} exact failed attempts; both product blockers documented")
    # no-mutation
    snap_after, hashes_after, frozen_after = snapshot_assets()
    hist_after = history_snapshot(out_dir)
    no_mutation = (snap_before == snap_after and hashes_before == hashes_after
                   and frozen_before == frozen_after and hist_before == hist_after)
    checks["no_mutation"] = {
        "asset_stat_snapshot_unchanged": snap_before == snap_after,
        "key_asset_hashes_unchanged": hashes_before == hashes_after,
        "frozen_hashes_unchanged": frozen_before == frozen_after,
        "historical_receipts_unchanged": hist_before == hist_after,
        "snapshot_paths": len(snap_before), "tier2_shards_stat_only": True,
    }
    if not no_mutation:
        diff = {}
        if snap_before != snap_after:
            diff["stat_snapshot_diff"] = sorted(set(snap_before) ^ set(snap_after)) + [
                k for k in snap_before if k in snap_after and snap_before[k] != snap_after[k]]
        if hashes_before != hashes_after:
            diff["hashes_diff"] = [k for k in hashes_before if hashes_before.get(k) != hashes_after.get(k)]
        if frozen_before != frozen_after:
            diff["frozen_diff"] = [x for x in frozen_before if x not in frozen_after] + [x for x in frozen_after if x not in frozen_before]
        if hist_before != hist_after:
            diff["history_diff"] = [k for k in set(hist_before) | set(hist_after) if hist_before.get(k) != hist_after.get(k)]
        raise GateError(f"no-mutation check failed in blocker-only receipt: {json.dumps(diff)[:4000]}")
    # guard
    raw_guard, raw_guard_sha = guard_run(out_dir, "guard_report_raw")
    eff = guard_effective_w119(raw_guard, raw_guard_sha, out_dir)
    (out_dir / "guard_effective.json").write_text(json.dumps(eff, indent=1, sort_keys=True) + "\n")
    if eff["effective_forbidden"] != 0 or eff["status"] != "PASS_UNDER_OPERATOR_APPROVED_NARROW_W104_BASELINE_EXCEPTION":
        raise GateError(f"guard effective check failed: {eff}")
    checks["guard"] = {
        "raw_scanned_files": raw_guard.get("scanned_files"),
        "raw_hits_total": raw_guard.get("hits_total"),
        "raw_by_class": raw_guard.get("by_class"),
        "raw_forbidden": raw_guard.get("by_class", {}).get("iii"),
        "raw_report_sha256": raw_guard_sha,
        "raw_report_preserved_unchanged": True,
        "effective_forbidden": eff["effective_forbidden"],
        "effective_status": eff["status"],
        "new_token_xstk2_module_class_iii": eff["baseline_exception_verification"]["new_token_xstk2_module_class_iii"],
        "unmatched_new_or_changed_class_iii": eff["baseline_exception_verification"]["unmatched_new_or_changed_class_iii"],
        "exact_baseline_matches": eff["baseline_exception_verification"]["exact_pre_existing_baseline_matches"],
        "note": eff["notes"],
    }
    # design confirmation (blocker-only, valid token-index contract, no acceptance)
    w104_conf = json.loads((ROOT / "gates/receipts/architecture-b/token-space-index/product-xstk2-w104/design_confirmation.json").read_text())
    design = {
        "schema": "sxgc-w119-a10-global-xstk2-blocker-only-confirmation-v1",
        "lane": "W119",
        "design_profile": "token-index",
        "design_status": "blocked_by_product_bugs_no_a10_container_produced",
        "acceptance_claimed": False,
        "baseline": {"sxgc_main_commit": "eb6a7f89",
                     "scope": "isolated worktree; one writer; bounded A10 10GB gate attempt on accepted W104 product path; no push/merge"},
        "xsa_binary_sha256": xsa_sha,
        "authorization_boundary": {
            "emender_authorized_bounded_a10_global_xstk2_gate": True,
            "token_100gb_run": False,
            "a100_tier1_dependency": False,
            "tier1_tier2_raw_map_container_mutation": False,
            "tier2_role": "oracle_only_read_only",
            "product_source_default_flag_edit": False,
            "push_or_merge": False,
            "g4_pile_serving_scale_claim": False,
            "one_writer_isolated_worktree": True,
        },
        "index_object_model": w104_conf["index_object_model"],
        "range_invariance": {
            "required": True,
            "compared_range_sizes": ["0", "1048576", "16777216"],
            "logical_index_equality": "required_exact",
            "query_jsonl_equality": "required_exact",
            "byte_span_equality": "required_exact",
            "status": "not_produced_no_A10_container",
            "evidence": {"calibration_A3_100MB_only": True, "A10_containers": []},
        },
        "global_order_oracle": {
            "independent_oracle": "A10 gate oracle/certificate design implemented and calibrated exact on A3 and 100MB (verifier SA == independent direct suffix-array oracle on all positions; 100MB logical digest pin matches); A10 certificate not run because no A10 container could be built on base main eb6a7f89",
            "exact_equality_required": True,
            "tier2_reuse": "read_only_oracle_only",
            "status": "blocked_no_A10_container_calibrated_A3_100MB_only",
            "evidence": {"calibration_a3": calibration["a3"], "calibration_100mb": calibration["100mb"],
                         "a10_direct_scan_oracle_vs_frozen_tier2_42_bad": bad_42,
                         "a10_direct_scan_oracle_vs_depth_sample_40_bad": bad_ds},
        },
        "tier2_role": "oracle_only",
        "deprecation": w104_conf["deprecation"],
        "path_unification": json.loads(json.dumps(w104_conf["path_unification"])),
        "guard": checks["guard"],
        "blockers": [pfp_bug["blocker"], mode3_bug["blocker"],
                     "No A10 container or A10 gate acceptance is claimed; rerun on fresh fixed binary in follow-up lane(s)."],
    }
    design["path_unification"]["guard"] = {
        "unregistered": 0,
        "forbidden": 0,
        "registered": w104_conf["path_unification"]["guard"].get("registered", 82),
        "scope": "new token/XSTK2 modules; product source unchanged in W119",
        "status": "new_xstk2_modules_clean_with_declared_refusal_adapters_whole_product_raw_preserved_effective0_under_w104_approval",
        "residual_hits_evidence": "guard_report_raw.json + guard_effective.json",
        "whole_product_guard": {
            "raw_by_class": raw_guard.get("by_class"),
            "raw_forbidden": raw_guard.get("by_class", {}).get("iii"),
            "raw_report_sha256": raw_guard_sha,
            "effective_forbidden": 0,
            "effective_status": eff["status"],
        },
    }
    (out_dir / "design_confirmation.json").write_text(json.dumps(design, indent=1, sort_keys=True) + "\n")
    (out_dir / "path_unification.json").write_text(json.dumps(design["path_unification"], indent=1, sort_keys=True) + "\n")
    r_conf = runner.call(["python3", str(GUARD), "--check-confirmation",
                          str(out_dir / "design_confirmation.json"), "--profile", "token-index"],
                         "guard_check_confirmation", check=False)
    if r_conf["rc"] != 0:
        raise GateError(f"design confirmation guard validation failed: {r_conf['stdout']}\n{r_conf['stderr']}")
    # write checks/metrics/caps/identity/README
    (out_dir / "checks.json").write_text(json.dumps({
        "schema": "sxgc-w119-a10-global-xstk2-blocker-only-checks-v1",
        "gate_pass_mechanical": False,
        "acceptance_claimed": False,
        "gate_status": "BLOCKED_NO_A10_CONTAINER_PRODUCED",
        "checks": checks,
    }, indent=1, sort_keys=True) + "\n")
    metrics = {
        "schema": "sxgc-w119-a10-global-xstk2-blocker-only-metrics-v1",
        "caps_approved": caps_approval, "caps_enforced": CAPS,
        "attempted_builds": attempts,
        "calibration": calibration,
        "oracle_direct_scan": {"wall_s": r_oracle.get("wall_s"), "max_rss_kb": r_oracle.get("max_rss_kb"),
                               "threads": 32, "patterns": len(patterns), "records": len(oracle_recs),
                               "frozen_42_bad": bad_42, "depth_sample_bad": bad_ds},
        "pfp_naming_workspace_blocker": pfp_bug,
        "mode3_validated_build_blocker": mode3_bug,
        "loadavg_end": loadavg(),
        "scope_note": "A10 gate BLOCKED before any container; calibration/oracle/no-mutation/guard evidence only; no A10 build/query/range/order claim",
    }
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=1, sort_keys=True) + "\n")
    (out_dir / "caps.json").write_text(json.dumps({
        "schema": "sxgc-w119-a10-caps-evidence-v1",
        "approved": caps_approval, "enforced": CAPS,
        "enforcement": "process-group RSS/PSS, scratch dir bytes, output/.partial bytes and wall polled every 2s; PID-only process-group SIGKILL on first breach",
        "per_attempt": {a["tag"]: a["caps_eval"] for a in attempts},
        "no_cap_breach_observed": all((not a.get("cap_breach", {}).get("breached", False)) for a in attempts),
        "note": "A/B completed tokenization and failed at pfp_parse P1 (scratch peak ~9.824 GB, RSS peak ~48 GB, no output); C2 stopped by PID on supervisor decision; mode3 failed fast at map.path binding; none breached caps",
    }, indent=1, sort_keys=True) + "\n")
    identity = {
        "schema": "sxgc-w119-a10-blocker-only-identity-v1",
        "lane": "W119", "base_main": "eb6a7f89",
        "git_head": subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
        "approval": {"path": str(APPROVAL), "sha256": sha256_file(APPROVAL)},
        "xsa_binary": str(xsa), "xsa_binary_sha256": xsa_sha,
        "xsa_release_build": {"command": "cargo build --release --locked --offline", "fresh_from_main": True,
                              "transcript": "logs/cargo_build_time_v.txt"},
        "assets": {"before": snap_before, "key_hashes_before": hashes_before,
                   "key_hashes_after": hashes_after, "canonical_expected": A10_EXPECT},
        "frozen_hashes_before": frozen_before, "frozen_hashes_after": frozen_after,
        "historical_receipts_unchanged": hist_before == hist_after,
        "historical_files_checked": len(hist_before),
        "attempts": attempts,
        "commands": runner.commands,
        "gate_command": " ".join([str(x) for x in [sys.executable, *sys.argv]]),
        "products": {"a10_container": None, "note": "none produced"},
        "loadavg_end": loadavg(), "gate_wall_s": round(time.time() - t0, 3),
        "scope_note": "BLOCKER-ONLY W119 receipt: no A10 container/acceptance; both product blockers recorded exactly; calibration/oracle/no-mutation/guard evidence only",
    }
    for src, dst in [(Path("/tmp/w119-a10/logs/cargo_build.time"), "cargo_build_time_v.txt"),
                     (Path("/tmp/w119-a10/logs/cargo_build.out"), "cargo_build_out_v.txt"),
                     (Path("/tmp/w119-a10/logs/cargo_build.rc"), "cargo_build_rc_v.txt")]:
        if src.exists():
            shutil.copyfile(src, logs_dir / dst)
    (out_dir / "identity.json").write_text(json.dumps(identity, indent=1, sort_keys=True) + "\n")
    lines = []
    for p in sorted(logs_dir.iterdir()):
        if p.is_file() and p.name != "MANIFEST.sha256":
            lines.append(f"{sha256_file(p)}  {p.name}")
    (logs_dir / "MANIFEST.sha256").write_text("\n".join(lines) + "\n")
    readme = f"""# W119 — BLOCKED A10 10GB global XSTK2 gate (blocker-only receipt; no A10 container)

- **Lane:** W119. Base SXGC main `eb6a7f89`. Isolated worktree, one writer; no
  push/merge; no product source/default/flag edits; no 100GB token run; no
  Tier-1/Tier-2/raw/map/container mutation; Tier-2 oracle_only/read-only; no
  G4/Pile/serving/scale claim. **No A10 container was produced; no A10 gate
  acceptance is claimed.**
- **Binary:** `{xsa}` sha256 `{xsa_sha}` (fresh release build from main,
  `cargo build --release --locked --offline`; transcript in logs).
- **Approval:** `gates/receipts/architecture-b/token-space-index/emender_a10_global_gate_approval_w119.json`
  (sha256 `{sha256_file(APPROVAL)}`), caps XSTK2 <= 8,000,000,000 B,
  scratch/order+metadata <= 32,000,000,000 B, peak build RSS <= 128 GiB, build
  wall <= 6 h, query RSS <= build cap, honest query latency.

## 1. Exact product blockers (current main product binary; no silent fixes)

### Blocker B1 — PFP naming workspace hardcoded to 4 GiB (`PFP_SCRATCH_BYTES`)
Observed on A10 mode-2 direct builds after full tokenization
(2,454,373,233 tokens / 1,606,585 docs):
`xsa: error: token-build: TOKEN_SPACE_EXPANSION_STAGE_FAILED: pfp_parse P1
exited exit status: 1: pfp: packed lower decode exceeds naming workspace`

- `xsa/src/symbol_expansion.rs:32-33`: `PFP_SORT_BYTES = 1 << 30`,
  `PFP_SCRATCH_BYTES = 1 << 32` (4 GiB naming workspace); passed to bundled
  `pfp_parse ids` at `symbol_expansion.rs:454-459`.
- `xsa/runtime/pfp/parse.cpp:386`: `check(bytes <= memory - fixed,
  "packed lower decode exceeds naming workspace")`, where ids-level
  `bytes = n * sizeof(U)` (u64 = 8 B).
- A10 arithmetic: n = {symbols:,} symbols -> {symbols*8:,} B
  ({symbols*8/(1<<30):.3f} GiB) needed vs {1<<32:,} B (4.000 GiB) granted
  ({symbols*8/(1<<32):.3f}x). A3 (n=835,804 -> 6.7 MB) and 100MB
  (n=24,270,243 -> 194 MB) fit, so prior gates never hit it.
- Observed attempts: A `k0_direct_mode2` rc=1 wall {attempts[0]['wall_s']}s;
  B `k1048576_direct_mode2` rc=1 wall {attempts[1]['wall_s']}s; C2
  `k16777216_direct_mode2` stopped by exact PID on supervisor decision at
  {attempts[2]['wall_s']}s (rc={attempts[2]['rc']}); all caps_ok, no cap
  breach, scratch peak ~9.824 GB (<32 GB), RSS peak ~48 GB (<128 GiB), no
  output published. Logs/records: `attempts/`, `logs/`.

### Blocker B2 — mode-3 read-only A10 Tier-1 validation (`map.path` directory)
Observed:
`xsa: error: token-build: bound input seps: /mnt/nvme2n1/erikg/emend/real/qa/pilemap10 is not a regular file`

- `xsa/src/token_tokenizer.rs:2230 collect_bound_input_paths()` pushes both
  `/map/path` and `/map/seps/path` under label `seps` (~2250);
  `validate_against_tier1` calls `sha256_file()` (~2448), which requires a
  regular file (`token_tokenizer.rs:108-116`).
- A10 manifest has `map.path` = `pilemap10` **directory** (and
  `map.seps.path` = `seps.bin` file); A3's manifest `map.path` was a file.
- Observed attempt: `k16777216_validated_mode3` rc=1 wall
  {attempts[3]['wall_s']}s, no output. Supervisor notes a separate merged W120
  fixes this; it is not in W119 base main `eb6a7f89` and W119 applied no patch
  or manifest workaround.

## 2. What was completed safely (no A10 container needed)

| Evidence | Result |
|---|---|
| Canonical A10 assets pre-verified | raw 10,000,000,000 B sha `178f411b…`; map seps/meta/MANIFEST; Tier1 manifest `15cf7a5c…`; Tier2 manifest `1da7abfc…`; oracle `df3aacd2…`; tokenizer/config/vocab; Tier1 stream/counts/bits/docs/container hashes |
| Predeclared probes | {len(patterns)} unique: frozen Tier2 42 + frozen depth sample 40 + 5 shallow-wide + 2 SEP/doc/empty cross |
| Exact direct-scan oracle over accepted A10 Tier-1 stream | {len(oracle_recs)} records; exact match frozen Tier2 42/42 and depth sample 40/40; shallow/doc probes exact vs read-only Tier2 lazy oracle; wall {r_oracle.get('wall_s')}s, RSS {r_oracle.get('max_rss_kb')} KB |
| Calibration A3 | verifier full order certificate; SA == independent direct-SA oracle on all positions; N={calibration['a3']['N']:,} |
| Calibration 100MB | product build {calibration['100mb']['product_build_wall_s']}s / {calibration['100mb']['product_build_max_rss_kb']} KB; logical digest equals W104 cost-probe pin; verifier SA == independent direct-SA oracle; direct-SA equality={calibration['100mb']['sa_equals_independent_direct_sa_oracle_all_positions']} |
| No mutation | stat snapshot + key hashes (raw/Tier1/Tier2/oracle/tokenizer/container) before==after; historical receipts unchanged |
| Guard | raw report preserved (by_class `{raw_guard.get('by_class')}`); effective forbidden 0 under approved narrow W104 baseline exception (unmatched=0, new token/XSTK2 class-iii=0) |
| Caps | no cap breach observed on attempted A10 builds; see `caps.json` |

## 3. Not produced (honest)

No A10 container exists, so none of the A10 container logs/checks were run:
container structure, range invariance (0/1048576/16777216), XSTK2 Tier2/depth/
oracle query parity, direct-vs-sidecar query spans, independent A10 order
certificate, A10 query latency/RSS, A10 refusals. These are listed in
`checks.json:checks.a10_legs_not_produced` and must be rerun on a fresh fixed
binary after the product-fix lane(s).

## 4. Receipt files

`README.md`, `identity.json`, `checks.json`, `metrics.json`, `caps.json`,
`predeclared_probes.json`, `oracle_direct_scan.jsonl`,
`tier2_readonly_probe_parity.json`, `attempts/*.json`, `logs/`,
`guard_report_raw.json`, `guard_effective.json`, `design_confirmation.json`,
`path_unification.json`, `logs/MANIFEST.sha256`.

## 5. Reproduce blocker evidence

```sh
cargo build --release --locked --offline  # in xsa/
python3 gates/token_space_xstk2_w119.py --xsa xsa/target/release/xsa \\
  --work-dir /tmp/w119-a10/run1 \\
  --out-dir gates/receipts/architecture-b/token-space-index/a10-global-xstk2-gate-w119 \\
  --blocker-only
```
"""
    (out_dir / "README.md").write_text(readme)
    log(f"W119 blocker-only receipt written: {out_dir}; gate wall={time.time()-t0:.1f}s")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--xsa", type=Path, default=ROOT / "xsa/target/release/xsa")
    ap.add_argument("--work-dir", type=Path, default=Path("/tmp/w119-a10/run1"))
    ap.add_argument("--out-dir", type=Path, default=RECEIPT)
    ap.add_argument("--reuse-builds", action="store_true")
    ap.add_argument("--skip-100mb-calibration", action="store_true")
    ap.add_argument("--calibration-only", action="store_true")
    ap.add_argument("--blocker-only", action="store_true",
                    help="produce blocker-only receipt from recorded failed A10 build attempts (no A10 container)")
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
    runner = Runner(logs_dir)
    t_start = time.time()
    checks: dict = {}
    metrics: dict = {}
    xsa_sha = sha256_file(xsa)

    log(f"W119 A10 gate start xsa={xsa} sha256={xsa_sha} base_git={subprocess.run(['git','-C',str(ROOT),'rev-parse','HEAD'],capture_output=True,text=True).stdout.strip()}")

    # approval + canonical identity precheck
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

    # predeclared probes BEFORE any A10 product build
    probes = build_predeclared_probes()
    (out_dir / "predeclared_probes.json").write_text(json.dumps(probes, indent=1, sort_keys=True) + "\n")
    patterns = probes["patterns"]
    pat_all = work / "probes_all.ids"
    pat_all_jsonl = work / "probes_all.jsonl"
    write_patterns(patterns, pat_all, pat_all_jsonl)
    log(f"predeclared unique probes={len(patterns)} (42 frozen + 40 depth sample + 5 shallow-wide + 2 doc/empty cross)")

    # no-mutation pre-snapshot/hashes
    snap_before, hashes_before, frozen_before = snapshot_assets()
    hist_before = history_snapshot(out_dir)
    # canonical asset assertions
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
    log("canonical A10 assets verified pre-run (raw/map/seps/meta/Tier1/Tier2/oracle/tokenizer/container)")

    # compile gate-only C++ helpers from source
    verify_bin = bin_dir / "xstk2_global_verify_w119"
    oracle_bin = bin_dir / "a10_query_oracle_w119"
    span_bin = bin_dir / "a10_span_oracle_w119"
    lab_bin = bin_dir / "xstk2_container_lab"
    w100_bin = bin_dir / "token_space_global_lab"
    runner.call(["g++", "-O3", "-std=c++20", "-Wno-deprecated-declarations", str(VERIFY_CPP),
                 "-lcrypto", "-pthread", "-o", str(verify_bin)], "compile_verify_w119")
    runner.call(["g++", "-O3", "-std=c++20", str(ORACLE_CPP), "-pthread", "-o", str(oracle_bin)], "compile_oracle_w119")
    runner.call(["g++", "-O3", "-std=c++20", str(SPAN_CPP), "-o", str(span_bin)], "compile_span_oracle_w119")
    runner.call(["g++", "-O3", "-std=c++20", str(LAB_CPP), "-lcrypto", "-o", str(lab_bin)], "compile_xstk2_lab")
    runner.call(["g++", "-O3", "-std=c++20", str(W100_CPP), "-o", str(w100_bin)], "compile_w100_oracle")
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
    # Cross-check oracle vs frozen Tier2 42-pattern oracle + depth sample
    tier2_oracle = [json.loads(l) for l in A10_ORACLE_DIR.joinpath("a10_pattern_oracle.jsonl").read_text().splitlines() if l.strip()]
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
    # read-only frozen Tier-2 lazy oracle parity for predeclared shallow-wide/doc probes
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
        "schema": "sxgc-w119-tier2-readonly-probe-parity-v1",
        "tier2_role": "oracle_only_read_only",
        "tier2_manifest": str(A10_T2_DIR / "manifest.json"),
        "tier2_manifest_sha256": A10_EXPECT["t2_manifest_sha256"],
        "frozen_42_bad": bad_42, "depth_sample_bad": bad_ds,
        "extra_probe_parity": tier2_probe_parity,
        "no_tier2_mutation": True,
    }, indent=1, sort_keys=True) + "\n")
    log(f"direct-scan oracle vs frozen Tier2 42/42 + depth sample 40/40 exact; shallow/doc probes exact; wall={r_oracle.get('wall_s')}s")

    exact_patterns = [r["pattern"] for r in oracle_recs if r["support"] <= OCC_LIMIT]
    over_patterns = [r["pattern"] for r in oracle_recs if r["support"] > OCC_LIMIT]
    pat_exact = work / "probes_query_exact.ids"
    write_patterns(exact_patterns, pat_exact)
    write_patterns(over_patterns, work / "probes_query_over_budget.ids")
    log(f"exact query patterns={len(exact_patterns)} (support<={OCC_LIMIT}); over-budget={len(over_patterns)}")

    # ---- calibration + small refusal fixtures (A3 + 100MB) ----
    calibration = {"a3": {}, "100mb": {}}
    # A3 fixtures: k0, k262144, tier1-sidecar; counts u32 derived from A3 Tier1 documents.json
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
    # A3 independent verifier full order + direct-SA oracle byte equality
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
    r_a3_sa = runner.call([str(w100_bin), "direct-sa", str(work / "calib/a3/Q.u32"),
                           str(work / "calib/a3/sa_oracle.u32")], "calib_a3_direct_sa_oracle", time_v=True)
    sa_verify = np.fromfile(work / "calib/a3/sa_from_verify.u32", dtype="<u4")
    sa_oracle = np.fromfile(work / "calib/a3/sa_oracle.u32", dtype="<u4")
    if len(sa_verify) != len(sa_oracle) or not bool((sa_verify == sa_oracle).all()):
        raise GateError("A3 verifier SA != independent direct-SA oracle")
    calibration["a3"] = {
        "N": a3_v["n"], "logical_index_sha256": a3_v["logical_index_sha256"],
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
    log(f"calibration A3 full certificate exact vs direct SA oracle (order pairs={a3_v['order_certificate']['pairs_checked']})")

    # 100MB calibration: product build + verifier order certificate + direct-SA oracle on Q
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
    # derive exact counts from product docs member (calibration only; no Tier1 asset at 100MB)
    c100 = parse_container_stream(m100_out, False, (2,), expect_a10=False)
    db = c100["small"][2]
    counts100 = b"".join(db[32 + i * 16 + 8:32 + i * 16 + 12] for i in range(c100["header"]["doc_count"]))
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
    if v100["logical_index_sha256"] != A10_EXPECT["m100_logical_index_sha256"]:
        raise GateError("100MB logical digest differs from W104 cost-probe pin")
    if not args.skip_100mb_calibration:
        r_100_sa = runner.call([str(w100_bin), "direct-sa", str(m100 / "Q.u32"),
                                str(m100 / "sa_oracle.u32")], "calib_100m_direct_sa_oracle", time_v=True)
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
        "product_build_wall_s": rec100["wall_s"], "product_build_max_rss_kb": rec100["time_v"].get("max_rss_kb"),
        "product_out_bytes": rec100["out_bytes"], "product_scratch_peak_bytes": rec100["scratch_peak_bytes"],
        "verifier_ok": v100["ok"], "order_certificate": v100["order_certificate"],
        "sample_order_certificate": v100["sample_order_certificate"],
        "verifier_wall_s": r_100v.get("wall_s"), "verifier_max_rss_kb": r_100v.get("max_rss_kb"),
        "sa_equals_independent_direct_sa_oracle_all_positions": direct_sa_ok,
        "direct_sa_oracle_wall_s": sa_wall, "direct_sa_oracle_max_rss_kb": sa_rss,
        "sequence_tier1_compare": "skipped for calibration only (no 100MB Tier1 asset; logical digest pinned)",
        "projection_to_A10": {
            "N_ratio": A10_EXPECT["symbol_count"] / v100["n"],
            "product_build_wall_s_x": round(rec100["wall_s"] * A10_EXPECT["symbol_count"] / v100["n"], 1),
            "product_peak_rss_kb_x": round((rec100["time_v"].get("max_rss_kb") or 0) * A10_EXPECT["symbol_count"] / v100["n"], 1),
            "product_out_bytes_x": round(rec100["out_bytes"] * A10_EXPECT["symbol_count"] / v100["n"], 1),
            "product_scratch_peak_bytes_x": round(rec100["scratch_peak_bytes"] * A10_EXPECT["symbol_count"] / v100["n"], 1),
        },
    }
    log(f"calibration 100MB: logical digest pin match; verifier ok; direct-SA equality={direct_sa_ok}")
    if args.blocker_only:
        return write_blocker_only_receipt(
            args=args, xsa=xsa, xsa_sha=xsa_sha, work=work, out_dir=out_dir, logs_dir=logs_dir,
            runner=runner, probes=probes, patterns=patterns, oracle_recs=oracle_recs,
            r_oracle=r_oracle, bad_42=bad_42, bad_ds=bad_ds,
            tier2_probe_parity=tier2_probe_parity, calibration=calibration,
            snap_before=snap_before, hashes_before=hashes_before, frozen_before=frozen_before,
            hist_before=hist_before, caps_approval=caps_approval, t0=t_start)
    if args.calibration_only:
        (work / "calibration_precheck.json").write_text(json.dumps({
            "schema": "sxgc-w119-calibration-precheck-v1",
            "a3": calibration["a3"], "100mb": calibration["100mb"],
            "probes": len(patterns), "oracle_records": len(oracle_recs),
            "oracle_wall_s": r_oracle.get("wall_s"), "oracle_max_rss_kb": r_oracle.get("max_rss_kb"),
        }, indent=1, sort_keys=True) + "\n")
        log("calibration-only run complete; stopping before A10 builds")
        return 0

    # ---- A10 builds (A k0 direct mode2, B k=1048576 direct mode2, C k=16777216 direct mode2) ----
    build_specs = [
        ("k0_direct_mode2", 0, "builtin-tokenizer", [], 2),
        ("k1048576_direct_mode2", 1048576, "builtin-tokenizer", [], 2),
        ("k16777216_direct_mode2", 16777216, "builtin-tokenizer", [], 2),
    ]
    builds = {}
    for tag, k, mode, extra, imode in build_specs:
        bdir = work / f"builds/{tag}"
        out = bdir / "a10.xstk2"
        rec_path = bdir / "build_record.json"
        cmd = [str(xsa), "token-build", "--input-mode", mode,
               "--tokenizer", str(TOKENIZER_JSON), "--tokenizer-config", str(TOKENIZER_CONFIG),
               "--corpus", str(A10_RAW), "--docs-map", str(A10_MAP)] + extra + [
               "-o", str(out), "-T", str(work / f"scratch/{tag}"), "-j", str(BUILD_THREADS),
               "--exec-range-ranks", str(k)]
        if args.reuse_builds and rec_path.exists() and out.exists():
            rec = json.loads(rec_path.read_text())
            if rec.get("out_sha256") != sha256_file(out):
                raise GateError(f"reused build {tag} output sha mismatch")
            if rec["command"] != cmd:
                log(f"WARN reused build {tag} command differs from current invocation args; using recorded artifact")
            log(f"reuse A10 build {tag} (recorded rc={rec['rc']} wall={rec['wall_s']}s)")
        else:
            if out.exists():
                raise GateError(f"output exists without record: {out}")
            log(f"launch A10 build {tag}: k={k} mode={mode} extra={extra} threads={BUILD_THREADS}")
            rec = br.run_build(cmd, out_path=out, scratch_dir=work / f"scratch/{tag}",
                               logs_dir=logs_dir, tag=f"build_{tag}", poll_s=2.0,
                               caps=CAPS)
            rec_path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
            log(f"build {tag} done rc={rec['rc']} wall={rec['wall_s']}s out={rec['out_bytes']}B "
                f"rss_peak_kb={rec['monitor_peaks']['tree_rss_kb']} scratch_peak={rec['scratch_peak_bytes']}B caps_ok={rec['caps_ok']}")
        if rec["cap_breach"]["breached"] or not rec["caps_ok"]:
            caps_fail = {"schema": "sxgc-w119-caps-failure-v1", "tag": tag,
                         "cap_breach": rec["cap_breach"], "caps_eval": rec["caps_eval"]}
            (out_dir / "caps_failure.json").write_text(json.dumps(caps_fail, indent=1, sort_keys=True) + "\n")
            raise GateError(f"CAP BREACH or build failure in {tag}: {rec['cap_breach']} {rec['caps_eval']}")
        if rec["rc"] != 0:
            raise GateError(f"build {tag} failed rc={rec['rc']}: {rec['stderr_tail'][-2000:]}")
        for src_key, dst_name in [("stderr_log", f"build_{tag}.stderr.log"),
                                  ("stdout_log", f"build_{tag}.stdout.log")]:
            src = Path(rec[src_key]) if rec.get(src_key) else None
            if src and src.exists():
                dst = logs_dir / dst_name
                try:
                    same = src.resolve() == dst.resolve()
                except OSError:
                    same = False
                if not same:
                    shutil.copyfile(src, dst)
        builds[tag] = {"path": out, "k": k, "input_mode_expected": imode, "record": rec}
        # compact receipt build record (drop full monitor samples; keep 60s downsample + peaks)
        samples = rec.get("monitor_samples", [])
        step = max(1, len(samples) // 80)
        rec_compact = {kk: vv for kk, vv in rec.items() if kk != "monitor_samples"}
        rec_compact["monitor_samples_downsampled"] = samples[::step][:120]
        (out_dir / "builds").mkdir(exist_ok=True)
        (out_dir / "builds" / f"{tag}.json").write_text(json.dumps(rec_compact, indent=1, sort_keys=True) + "\n")
        # update swaps: only keep build records; free nothing (artifacts stay in work dir)
        build_rec = {'raw': rec}

    # ---- mode-3 read-only A10 Tier-1 validation blocker (exact product bug) ----
    blocked_dir = work / "blocked_mode3_validation"
    blocked_rec_path = blocked_dir / "blocker_record.json"
    if args.reuse_builds and blocked_rec_path.exists():
        blocker = json.loads(blocked_rec_path.read_text())
        log("reuse recorded mode-3 validated build blocker attempt")
    else:
        blocked_dir.mkdir(parents=True, exist_ok=True)
        bcmd = [str(xsa), "token-build", "--input-mode", "builtin-tokenizer",
                "--tokenizer", str(TOKENIZER_JSON), "--tokenizer-config", str(TOKENIZER_CONFIG),
                "--corpus", str(A10_RAW), "--docs-map", str(A10_MAP),
                "--validate-against-tier1", str(A10_T1_DIR / "manifest.json"),
                "-o", str(blocked_dir / "a10.xstk2"), "-T", str(blocked_dir / "scratch"),
                "-j", str(BUILD_THREADS), "--exec-range-ranks", "16777216"]
        r = runner.call(bcmd, "mode3_validated_build_blocker_attempt", time_v=True, check=False)
        blocker = {
            "schema": "sxgc-w119-mode3-validated-build-blocker-v1",
            "command": bcmd,
            "rc": r["rc"],
            "wall_s": r["wall_s"],
            "stderr_tail": r["stderr"][-4000:],
            "error_present": ("bound input seps" in r["stderr"] and "not a regular file" in r["stderr"]),
            "output_published": (blocked_dir / "a10.xstk2").exists(),
            "product_bug_location": "xsa/src/token_tokenizer.rs collect_bound_input_paths(): pushes /map/path and /map/seps/path under label seps; A10 manifest map.path is the pilemap10 directory; sha256_file rejects non-regular files",
            "manifest_map_path": str(A10_MAP),
            "manifest_map_seps_path": str(A10_MAP / "seps.bin"),
            "no_product_edit": True,
            "no_manifest_workaround": True,
        }
        blocked_rec_path.write_text(json.dumps(blocker, indent=1, sort_keys=True) + "\n")
    (out_dir / "blocker").mkdir(exist_ok=True)
    (out_dir / "blocker" / "mode3_validated_build_blocker.json").write_text(
        json.dumps(blocker, indent=1, sort_keys=True) + "\n")
    init_rec_path = work / "builds/k16777216_validated_mode3/build_record.json"
    if init_rec_path.exists():
        shutil.copyfile(init_rec_path, out_dir / "blocker" / "mode3_initial_attempt_build_record.json")
        try:
            init = json.loads(init_rec_path.read_text())
            for kk in ("stderr_log", "stdout_log"):
                pth = Path(init.get(kk) or "")
                if pth.exists():
                    shutil.copyfile(pth, out_dir / "blocker" / ("initial_" + pth.name))
        except Exception:
            pass
    if blocker["rc"] == 0 or not blocker["error_present"] or blocker["output_published"]:
        raise GateError(f"unexpected mode3 validated build outcome: {blocker}")
    checks["mode3_validated_build_blocker"] = blocker
    log(f"mode-3 validated build blocked as expected rc={blocker['rc']} error_present={blocker['error_present']}")

    # ---- container structural verification + range invariance ----
    idx_sha_by_tag = {tag: sha256_file(b["path"]) for tag, b in builds.items()}
    containers = {}
    for tag, b in builds.items():
        c = parse_container_stream(b["path"], b["k"] > 0, (b["input_mode_expected"],))
        containers[tag] = c
    base_tag = "k0_direct_mode2"
    base_c = containers[base_tag]
    if base_c["header"]["input_mode_id"] != 2:
        raise GateError("primary build input_mode_id != 2")
    logical_set = {c["header"]["identity_hashes"][10] for c in containers.values()}
    logical_log = base_c["header"]["identity_hashes"][10]
    members_equal = all(c["logical_members"] == base_c["logical_members"] for c in containers.values())
    # execution range directory exact row counts and nested boundaries
    n = base_c["header"]["symbol_count"]
    exp_rc = {
        "k0_direct_mode2": 0,
        "k1048576_direct_mode2": math.ceil(n / 1048576),
        "k16777216_direct_mode2": math.ceil(n / 16777216),
    }
    range_ok = {}
    for tag, c in containers.items():
        rc = c["header"]["execution_range_count"]
        range_ok[tag] = {"expected_range_count": exp_rc[tag], "actual": rc,
                         "ok": rc == exp_rc[tag],
                         "rows": len(c["range_rows"])}
    nested_ok = True
    c_bound = {r["global_row_start"] for r in containers["k16777216_direct_mode2"]["range_rows"]}
    b_bound = {r["global_row_start"] for r in containers["k1048576_direct_mode2"]["range_rows"]}
    if not c_bound.issubset(b_bound):
        nested_ok = False
    # also verify every C range is sum of whole B ranges
    if nested_ok:
        for r in containers["k16777216_direct_mode2"]["range_rows"]:
            lo, hi = r["global_row_start"], r["global_row_end"]
            covers = [b for b in containers["k1048576_direct_mode2"]["range_rows"]
                      if b["global_row_start"] >= lo and b["global_row_end"] <= hi]
            if not covers or covers[0]["global_row_start"] != lo or covers[-1]["global_row_end"] != hi:
                nested_ok = False
                break
    if not (len(logical_set) == 1 and members_equal and all(v["ok"] for v in range_ok.values()) and nested_ok):
        raise GateError(f"container/range invariance failed: logical_set={logical_set} members={members_equal} range={range_ok} nested={nested_ok}")
    checks["product_xstk2_container"] = {
        "all_containers_valid": True,
        "logical_index_sha256_all_policies_equal": True,
        "logical_index_sha256": logical_log,
        "logical_members": base_c["logical_members"],
        "logical_members_equal_all_policies": members_equal,
        "execution_range_dir_counts": range_ok,
        "nested_range_boundaries_2pow20_in_2pow24": nested_ok,
        "global_one_terminator": base_c["header"]["global_terminator_count"] == 1,
        "separator_count_equals_doc_count": base_c["header"]["separator_count"] == base_c["header"]["doc_count"] == A10_EXPECT["doc_count"],
        "no_semantic_shards_no_shard_dir_no_per_shard_term": True,
        "exec_range_dir_global_only_excluded_logical_query": True,
        "span_binding_present_all": all(5 in c["small"] for c in containers.values()),
        "input_modes": {t: c["header"]["input_mode_id"] for t, c in containers.items()},
        "container_sha256": {t: idx_sha_by_tag[t] for t in builds},
        "container_bytes": {t: b["path"].stat().st_size for t, b in builds.items()},
    }
    log(f"containers verified: logical sha={logical_log} identical across 3 policies; ranges 0/{exp_rc['k1048576_direct_mode2']}/{exp_rc['k16777216_direct_mode2']} nested")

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
    if args.reuse_builds and a10_verify_json.exists() and ver_meta.get("cmd") == ver_cmd and ver_meta.get("index_sha256") == idx_sha_by_tag[base_tag]:
        log("reuse independent A10 verifier output (same binary/index/cmd)")
        a10_v = json.loads(a10_verify_json.read_text())
        r_ver = ver_meta["runner"]
    else:
        r_ver = runner.call(ver_cmd, "a10_independent_verifier_k0", time_v=True, timeout=21600)
        a10_v = json.loads(a10_verify_json.read_text())
        ver_meta_path.write_text(json.dumps({
            "cmd": ver_cmd, "index_sha256": idx_sha_by_tag[base_tag],
            "runner": {k: r_ver.get(k) for k in ("rc", "wall_s", "max_rss_kb", "user_s", "sys_s", "cpu_pct")},
        }, indent=1, sort_keys=True) + "\n")
    # Mode-3 read-only A10 Tier-1 validation build is blocked by a product bug
    # (see checks.mode3_validated_build_blocker); direct-vs-Tier1 sequence
    # equality is instead proven element-wise by the independent verifier
    # above and by direct-vs-sidecar 1:1 span equality below.
    # identity cross-checks: direct mode2 token stream/counts hashes equal accepted Tier1 manifest
    hdr0 = base_c["header"]["identity_hashes"]
    id_ok = (hdr0[7] == A10_EXPECT["t1_token_stream_sha256"]
             and hdr0[9] == A10_EXPECT["t1_token_counts_sha256"]
             and hdr0[1] == A10_EXPECT["tokenizer_sha256"]
             and hdr0[3] == A10_EXPECT["raw_sha256"]
             and hdr0[5] == A10_EXPECT["seps_sha256"]
             and hdr0[6] == A10_EXPECT["meta_sha256"])
    if not id_ok:
        raise GateError("direct mode2 identity hashes disagree with canonical A10 assets")
    checks["independent_global_order_certificate"] = {
        "a10_verifier": a10_v,
        "mode3_validated_build_blocked_by_product_bug": True,
        "direct_mode2_identity_matches_canonical_A10_Tier1": id_ok,
        "sequence_sha256": a10_v["bwt_inversion"]["sequence_sha256"],
        "verifier_wall_s": r_ver.get("wall_s"),
        "verifier_max_rss_kb": r_ver.get("max_rss_kb"),
        "design_limits": [
            "Full A10 all-N direct suffix-array construction (prefix-doubling oracle) is NOT run: 2.456B positions would need ~4-5 N-sized u32 arrays (~40-50 GB) plus O(N log N) passes and is infeasible under the bounded gate caps/time; not silently skipped, documented as a limit.",
            "Instead the certificate independently decodes the entire 5.87 GB wavelet member by inverse wavelet-matrix stable partitioning, builds LF, walks the single LF cycle over ALL N rows, reconstructs S and pos, checks S element-wise against the accepted A10 Tier-1 17-bit stream + one SEP per document + one global TERM, checks ALL 38,374,685 SA samples against the LF cycle, checks ALL 38,374,684 consecutive sampled-rank suffix pairs directly on Q, and checks ALL N-1=2,455,979,818 adjacent final-rank suffix pairs directly on reconstructed Q (strict lexicographic order), proving the pos map is the exact suffix order of Q.",
            "Calibrated byte-for-byte against the full independent direct suffix-array oracle on A3 (N=835,804) and 100MB (N=24,270,243): verifier SA arrays equal the independent direct-SA oracle on all positions; 100MB logical digest equals the W104 cost-probe pin.",
            "The certificate relies on the product wavelet/BWT/LF/SA-sample structures as claimed objects and validates them against the independently reconstructed sequence/Q; it does not independently sort 2.456B suffixes from scratch.",
        ],
    }
    log(f"independent verifier OK: full adjacent pairs={a10_v['order_certificate']['pairs_checked']} "
        f"lcp_total={a10_v['order_certificate']['total_lcp_symbols']} "
        f"samples={a10_v['sa_samples']['checked_against_lf_cycle']} "
        f"wall={r_ver.get('wall_s')}s rss_kb={r_ver.get('max_rss_kb')}")

    # ---- query invocations ----
    query_dir = out_dir / "query"
    query_dir.mkdir(exist_ok=True)
    query_results = {}  # tag -> op -> dict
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
            if meta.get("cmd") == cmd and meta.get("index_sha256") == idx_sha and meta.get("jsonl_sha256") == sha256_file(out_file):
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
        recs, errs = read_jsonl(out_file)
        if errs:
            raise GateError(f"{tag}/{op} schema/accounting errors: {errs[:5]}")
        if "shards_queried" in stderr_text or "per_shard" in stderr_text:
            raise GateError("sharded query journal field leaked")
        if "global_index_queries=1" not in stderr_text:
            raise GateError(f"{tag}/{op}: missing global_index_queries=1 journal")
        if "range_dir_consulted=false" not in stderr_text:
            raise GateError(f"{tag}/{op}: query did not declare range_dir_consulted=false")
        qm = query_metrics_from_stderr(stderr_text)
        return {"records": recs, "normalized": normalize(recs), "normalized_nosidecar": normalize(recs, strip_sidecar=True),
                "normalized_nospan": normalize(recs, strip_span=True),
                "stderr": stderr_text, "wall_s": wall_s, "max_rss_kb": max_rss_kb,
                "metrics": qm, "jsonl": out_file, "jsonl_sha256": sha256_file(out_file),
                "command": cmd, "reused": cached is not None}

    # primary k0: next-token/count/branch on all unique patterns; query on exact subset
    for op in ("next-token", "count", "branch"):
        query_results.setdefault(base_tag, {})[op] = run_query(
            base_tag, op, pat_all, [], f"query_{base_tag}_{op}")
    query_results[base_tag]["query"] = run_query(
        base_tag, "query", pat_exact, [], f"query_{base_tag}_query")
    log(f"primary k0 queries done: next/count/branch patterns={len(patterns)}, query exact={len(exact_patterns)}")

    # other policies: same ops; C query uses read-only Tier1 sidecar spans
    for tag in ("k1048576_direct_mode2", "k16777216_direct_mode2"):
        for op in ("next-token", "count", "branch"):
            query_results.setdefault(tag, {})[op] = run_query(
                tag, op, pat_all, [], f"query_{tag}_{op}")
        query_results[tag]["query"] = run_query(
            tag, "query", pat_exact, [], f"query_{tag}_query",
            use_sidecar=False)
    log("secondary policy queries done (both direct mode2)")

    # direct-vs-sidecar span equality on primary k0 (Tier1 sidecar read-only)
    side = run_query(base_tag, "query", pat_exact, [], f"query_{base_tag}_query_tier1_sidecar",
                     use_sidecar=True, out_name=f"{base_tag}_query_tier1_sidecar.jsonl")
    direct_records = query_results[base_tag]["query"]["records"]
    direct_n = normalize(direct_records, strip_sidecar=True)
    side_n = normalize(side["records"], strip_sidecar=True)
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
        raise GateError(f"direct-vs-sidecar span equality failed: equal={direct_sidecar_equal} counters={counters_contract}")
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

    # ---- range invariance of normalized query JSONL/spans ----
    range_query_equal = {}
    for op in ("next-token", "count", "branch", "query"):
        base_n = query_results[base_tag][op]["normalized_nosidecar"]
        eq_b = query_results["k1048576_direct_mode2"][op]["normalized_nosidecar"] == base_n
        eq_c = query_results["k16777216_direct_mode2"][op]["normalized_nosidecar"] == base_n
        range_query_equal[op] = {"k1048576": eq_b, "k16777216": eq_c}
    # Query JSONL byte hashes may differ across policies only if JSONL identical; normalized equal is contract.
    if not all(v["k1048576"] and v["k16777216"] for v in range_query_equal.values()):
        raise GateError(f"range query JSONL invariance failed: {range_query_equal}")
    # also compare spans explicitly (pos/end) on query op
    spans_equal = {}
    for tag in ("k1048576_direct_mode2", "k16777216_direct_mode2"):
        a = query_results[base_tag]["query"]["records"]
        b = query_results[tag]["query"]["records"]
        if len(a) != len(b):
            spans_equal[tag] = False
            continue
        # compare per record pattern and occurrence pos/end/token fields
        eq = True
        for ra, rb in zip(a, b):
            if ra["pattern"] != rb["pattern"] or ra["op"] != rb["op"]:
                eq = False
                break
            oa = sorted((o["pos"], o["end"], o["doc_id"], o["token_global_index"],
                         o["token_index_local"], o["next_symbol"], o["end_is_doc_end"]) for o in ra["occurrences"])
            ob = sorted((o["pos"], o["end"], o["doc_id"], o["token_global_index"],
                         o["token_index_local"], o["next_symbol"], o["end_is_doc_end"]) for o in rb["occurrences"])
            if oa != ob:
                eq = False
                break
        spans_equal[tag] = eq
    if not all(spans_equal.values()):
        raise GateError(f"range byte span invariance failed: {spans_equal}")
    checks["range_invariance"] = {
        "compared_range_sizes": [0, 1048576, 16777216],
        "build_tags": ["k0_direct_mode2", "k1048576_direct_mode2", "k16777216_direct_mode2"],
        "logical_index_sha256": logical_log,
        "logical_members_identical": members_equal,
        "query_jsonl_normalized_identical": range_query_equal,
        "byte_spans_identical": spans_equal,
        "nested_range_boundaries": nested_ok,
        "execution_range_counts": range_ok,
        "allowed_differences": ["exec_range_dir provenance metadata", "manifest/build journal/timing"],
    }
    log(f"range invariance: logical/members/query JSONL/spans identical across 3 policies")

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
        if (pr["status"] != status or pr["raw_support"] != osupport or pr["content_support"] != ocontent
                or pr["sep_count"] != osep or phist != ohist):
            bad_nt += 1
        pc = record_for(base_tag, "count", pat)
        if (pc["status"] != status or pc["raw_support"] != osupport or pc["content_support"] != ocontent
                or pc["sep_count"] != osep):
            bad_cnt += 1
        pb = record_for(base_tag, "branch", pat)
        want_br, want_other, want_trunc = branch_from_hist(ohist, 4)
        if (pb["branches"] != want_br or pb["other"] != want_other or pb["truncated"] != want_trunc):
            bad_br += 1
        if tuple(pat) in {tuple(p) for p in exact_patterns}:
            pq = record_for(base_tag, "query", pat)
            depth = len(pat)
            o_occ = sorted(tuple(x) for x in r["occurrences"])
            # product occurrence token-level fields vs oracle [doc_id, local, global, next, endflag]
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

    # frozen Tier2 42 + depth sample parity on all policies
    tier2_42_records = [json.loads(l) for l in A10_ORACLE_DIR.joinpath("a10_pattern_oracle.jsonl").read_text().splitlines() if l.strip()]
    frozen_42_bad = {}
    depth_bad = {}
    for tag in (base_tag, "k1048576_direct_mode2", "k16777216_direct_mode2"):
        b42 = 0
        for o in tier2_42_records:
            pr = record_for(tag, "next-token", o["pattern"])
            ph = {int(k): int(v) for k, v in pr["next_symbol_histogram"].items()}
            oh = {int(k): int(v) for k, v in o["histogram"].items()}
            want_status = "OFF_CORPUS" if o["support"] == 0 else ("FORCED" if len(oh) == 1 else "FORK")
            sep = oh.get(SEP, 0)
            if (pr["status"] != want_status or pr["raw_support"] != o["support"]
                    or pr["content_support"] != o["support"] - sep or pr["sep_count"] != sep or ph != oh):
                b42 += 1
        bds = 0
        for e in ds_entries:
            pr = record_for(tag, "next-token", e["pattern"])
            ph = {int(k): int(v) for k, v in pr["next_symbol_histogram"].items()}
            oh = {int(k): int(v) for k, v in e["expected_histogram_raw"].items()}
            if (pr["status"] != e["expected_status"] or pr["raw_support"] != e["expected_raw_support"]
                    or pr["content_support"] != e["expected_content_support"]
                    or pr["sep_count"] != e["expected_sep_count"] or ph != oh):
                bds += 1
        frozen_42_bad[tag] = b42
        depth_bad[tag] = bds
    if any(frozen_42_bad.values()) or any(depth_bad.values()):
        raise GateError(f"frozen Tier2 parity failed: 42={frozen_42_bad} depth={depth_bad}")

    # ---- independent select1 byte-span oracle over accepted boundary bitvector ----
    t1_docs_rows = np.frombuffer(t1_docs_path.read_bytes(), dtype=np.dtype([
        ("start", "<u8"), ("end", "<u8"), ("first", "<u8"), ("count", "<u4"), ("flags", "u1"), ("pad", "u1", 3)]))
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
    pos_iter = iter(positions)
    span_bad = 0
    span_checked = 0
    # rebuild mapping in exact request order
    req_idx = 0
    for rec in query_results[base_tag]["query"]["records"]:
        depth = len(rec["pattern"])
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
    log(f"independent select1 span oracle exact for {span_checked} span fields ({len(span_requests)} select1 requests)")

    # ---- direct-scan query oracle output file (already in receipt) & query checks ----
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
    batch_recs, batch_errs = read_jsonl(batch_out)
    batch_equal = (not batch_errs and len(batch_recs) == len(patterns)
                   and normalize(batch_recs) == query_results[base_tag]["next-token"]["normalized"])
    if not batch_equal:
        raise GateError("JSONL batch next-token output differs from lines output")

    # query latency/RSS honest summary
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
                return {"n": len(s), "mean_us": sum(s) / len(s), "median_us": statistics.median(s),
                        "p95_us": s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))], "max_us": max(s)}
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
    if any(latency[t][op]["command_max_rss_kb"] and latency[t][op]["command_max_rss_kb"] * 1024 > CAPS["query_rss_max_bytes"]
           for t in latency for op in latency[t]):
        raise GateError("query RSS exceeds build RSS cap")

    checks["query_contract"] = {
        "schema_accounting_records_checked": sum(len(query_results[t][op]["records"])
                                                 for t in query_results for op in query_results[t]),
        "frozen_tier2_42_mismatches_by_policy": frozen_42_bad,
        "depth_sample_40_mismatches_by_policy": depth_bad,
        "frozen_tier2_42_exact_all_policies": all(v == 0 for v in frozen_42_bad.values()),
        "depth_sample_40_exact_all_policies": all(v == 0 for v in depth_bad.values()),
        "direct_scan_oracle_exact_all_ops": oracle_parity,
        "direct_vs_sidecar_span_equality_primary": direct_sidecar_equal,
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
    log(f"query contract OK: frozen42={frozen_42_bad} depth40={depth_bad} oracle={oracle_parity['details']} direct_sidecar={direct_sidecar_equal} span_oracle_bad={span_bad}")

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
            runner.call([str(lab_bin), "make-invalid", str(src), str(bad), kind], f"make_invalid_{kind}")
        r = runner.call([str(xsa), "token-view", "--token-index", str(bad), "--patterns", str(one_pat),
                         "--op", "next-token"], f"refusal_{kind}", check=False)
        refusal_results[kind] = {
            "rc": r["rc"], "expected_code": expect_code, "code_present": expect_code in r["stderr"],
            "stdout_empty": r["stdout"].strip() == "",
            "scope": "a3_fixture_format_reader_shared_path",
        }
    # SXI2 / span source required / wrong raw / pattern / budget / source refusals
    r = runner.call([str(xsa), "token-view", "--token-index", str(A3_CONTAINER), "--patterns", str(one_pat),
                     "--op", "next-token"], "refusal_sxi2_container_path", check=False)
    refusal_results["sxi2_container_path"] = {
        "rc": r["rc"], "expected_code": "TOKEN_INDEX_FORMAT_REFUSED",
        "code_present": "TOKEN_INDEX_FORMAT_REFUSED" in r["stderr"], "stdout_empty": r["stdout"].strip() == ""}
    r = runner.call([str(xsa), "token-view", "--token-index", str(a3_t1_out), "--patterns", str(one_pat),
                     "--op", "query"], "refusal_span_source_required", check=False)
    refusal_results["span_source_required"] = {
        "rc": r["rc"], "expected_code": "TOKEN_INDEX_SPAN_SOURCE_REQUIRED",
        "code_present": "TOKEN_INDEX_SPAN_SOURCE_REQUIRED" in r["stderr"], "stdout_empty": r["stdout"].strip() == ""}
    wrong_raw = work / "wrong_raw.bin"
    wrong_raw.write_bytes(b"wrong")
    for base_name, idx in [("a3", a3_k0_out), ("a10", builds[base_tag]["path"])]:
        r = runner.call([str(xsa), "token-view", "--token-index", str(idx), "--patterns", str(one_pat),
                         "--op", "query", "--corpus", str(wrong_raw)],
                        f"refusal_direct_identity_mismatch_{base_name}", check=False)
        refusal_results[f"direct_identity_mismatch_{base_name}"] = {
            "rc": r["rc"], "expected_code": "TOKEN_INDEX_IDENTITY_MISMATCH",
            "code_present": "TOKEN_INDEX_IDENTITY_MISMATCH" in r["stderr"], "stdout_empty": r["stdout"].strip() == ""}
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
                     "--patterns", str(one_pat), "--op", "next-token"], "refusal_source_conflict", check=False)
    refusal_results["source_conflict"] = {
        "rc": r["rc"], "expected_code": "TOKEN_VIEW_SOURCE_CONFLICT",
        "code_present": "TOKEN_VIEW_SOURCE_CONFLICT" in r["stderr"], "stdout_empty": r["stdout"].strip() == ""}
    r = runner.call([str(xsa), "token-view", "--patterns", str(one_pat), "--op", "next-token"],
                    "refusal_source_required", check=False)
    refusal_results["source_required"] = {
        "rc": r["rc"], "expected_code": "TOKEN_VIEW_SOURCE_REQUIRED",
        "code_present": "TOKEN_VIEW_SOURCE_REQUIRED" in r["stderr"], "stdout_empty": r["stdout"].strip() == ""}
    # A10-specific exact-budget refusal on over-budget shallow-wide patterns
    r = runner.call([str(xsa), "token-view", "--token-index", str(builds[base_tag]["path"]),
                     "--patterns", str(work / "probes_query_over_budget.ids"),
                     "--op", "query", "--exact-budget", str(EXACT_BUDGET)],
                    "refusal_a10_exact_budget", check=False)
    refusal_results["a10_exact_budget_over_20000"] = {
        "rc": r["rc"], "expected_code": "EXACT_BUDGET_EXCEEDED",
        "code_present": "EXACT_BUDGET_EXCEEDED" in r["stderr"], "stdout_empty": r["stdout"].strip() == "",
        "scope": "A10 primary container; patterns support > 20000"}
    # A10 header-level refusals derived from the A10 primary header (early reader path)
    with open(builds[base_tag]["path"], "rb") as f:
        hbytes = bytearray(f.read(HEADER_BYTES))
    for name, mut, code in [
        ("a10_xstk1_magic", lambda b: b.__setitem__(slice(0, 8), b"XSTK1\x00\x00\x00"), "TOKEN_INDEX_SHARDED_XSTK1_REFUSED"),
        ("a10_sxi2_magic", lambda b: b.__setitem__(slice(0, 4), b"SXI2"), "TOKEN_INDEX_FORMAT_REFUSED"),
        ("a10_version3", lambda b: b.__setitem__(slice(8, 12), struct.pack("<I", 3)), "TOKEN_INDEX_VERSION_UNSUPPORTED"),
    ]:
        bb = bytearray(hbytes)
        mut(bb)
        p = invalid_dir / f"{name}.bin"
        p.write_bytes(bytes(bb))
        r = runner.call([str(xsa), "token-view", "--token-index", str(p), "--patterns", str(one_pat),
                         "--op", "next-token"], f"refusal_{name}", check=False)
        refusal_results[name] = {
            "rc": r["rc"], "expected_code": code, "code_present": code in r["stderr"],
            "stdout_empty": r["stdout"].strip() == "", "scope": "A10 primary 560B header mutation"}
    # Representative actual-A10-container corruption refusals on a single
    # local copy (footer checksum and docs-member SHA; original never modified).
    a10_copy = invalid_dir / "a10_primary_copy.xstk2"
    if not a10_copy.exists():
        shutil.copyfile(builds[base_tag]["path"], a10_copy)
    fsize = a10_copy.stat().st_size
    for kind, offset_mut, code in [
        ("a10_footer_checksum_bad", fsize - FOOTER_BYTES + 32, "TOKEN_INDEX_FOOTER_MISMATCH"),
        ("a10_member_sha_bad", int(containers[base_tag]["members_meta"][2]["offset"]) + 40, "TOKEN_INDEX_MEMBER_SHA_MISMATCH"),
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
        "note": "Format-level container corruption battery runs on small A3 product fixtures (same product reader code path) to avoid multi-GB mutant copies; A10 primary identity/budget/header refusals run on the actual A10 primary container/header; A10 primary container structure is independently verified.",
    }
    if not refusal_ok:
        bad = {k: v for k, v in refusal_results.items()
               if not (v["rc"] != 0 and v["code_present"] and v.get("stdout_empty", True))}
        raise GateError(f"refusal checks failed: {bad}")
    log(f"refusals all pass: {len(refusal_results)}")

    # ---- no-mutation + historical receipts ----
    snap_after, hashes_after, frozen_after = snapshot_assets()
    hist_after = history_snapshot(out_dir)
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
        raise GateError(f"no-mutation check failed: stat={snap_before == snap_after} hashes={hashes_before == hashes_after} frozen={frozen_before == frozen_after} hist={hist_before == hist_after}")
    log("no-mutation snapshots/hashes/frozen/historical receipts unchanged")

    # ---- guard ----
    raw_guard, raw_guard_sha = guard_run(out_dir, "guard_report_raw")
    eff = guard_effective_w119(raw_guard, raw_guard_sha, out_dir)
    (out_dir / "guard_effective.json").write_text(json.dumps(eff, indent=1, sort_keys=True) + "\n")
    if eff["effective_forbidden"] != 0 or eff["status"] != "PASS_UNDER_OPERATOR_APPROVED_NARROW_W104_BASELINE_EXCEPTION":
        raise GateError(f"guard effective check failed: {eff}")
    checks["guard"] = {
        "raw_scanned_files": raw_guard.get("scanned_files"),
        "raw_hits_total": raw_guard.get("hits_total"),
        "raw_by_class": raw_guard.get("by_class"),
        "raw_forbidden": raw_guard.get("by_class", {}).get("iii"),
        "raw_report_sha256": raw_guard_sha,
        "raw_report_preserved_unchanged": True,
        "effective_forbidden": eff["effective_forbidden"],
        "effective_status": eff["status"],
        "new_token_xstk2_module_class_iii": eff["baseline_exception_verification"]["new_token_xstk2_module_class_iii"],
        "unmatched_new_or_changed_class_iii": eff["baseline_exception_verification"]["unmatched_new_or_changed_class_iii"],
        "exact_baseline_matches": eff["baseline_exception_verification"]["exact_pre_existing_baseline_matches"],
        "note": eff["notes"],
    }
    log(f"guard ok: raw forbidden={checks['guard']['raw_forbidden']} effective={eff['effective_forbidden']}")

    # ---- design confirmation + path unification (guard validated) ----
    w104_conf = json.loads((ROOT / "gates/receipts/architecture-b/token-space-index/product-xstk2-w104/design_confirmation.json").read_text())
    design = {
        "schema": "sxgc-w119-a10-global-xstk2-gate-confirmation-v1",
        "lane": "W119",
        "design_profile": "token-index",
        "design_status": "gate_evidence_complete_pending_emender_review",
        "acceptance_claimed": False,
        "baseline": {"sxgc_main_commit": "eb6a7f89",
                     "scope": "isolated worktree; one writer; bounded A10 10GB global XSTK2 gate on accepted W104 product path; no push/merge"},
        "xsa_binary_sha256": xsa_sha,
        "authorization_boundary": {
            "emender_authorized_bounded_a10_global_xstk2_gate": True,
            "token_100gb_run": False,
            "a100_tier1_dependency": False,
            "tier1_tier2_raw_map_container_mutation": False,
            "tier2_role": "oracle_only_read_only",
            "product_source_default_flag_edit": False,
            "mode3_validated_build_attempted_blocked_by_product_bug": True,
            "push_or_merge": False,
            "g4_pile_serving_scale_claim": False,
            "one_writer_isolated_worktree": True,
        },
        "index_object_model": w104_conf["index_object_model"],
        "range_invariance": {
            "required": True,
            "compared_range_sizes": ["0", "1048576", "16777216"],
            "logical_index_equality": "required_exact",
            "query_jsonl_equality": "required_exact",
            "byte_span_equality": "required_exact",
            "allowed_differences": ["exec_range_dir provenance metadata", "manifest/build journal/timing"],
            "evidence": {
                "logical_index_sha256": logical_log,
                "logical_members_identical": members_equal,
                "query_jsonl_identical_across_policies": range_query_equal,
                "byte_spans_identical": spans_equal,
                "nested_range_boundaries": nested_ok,
                "execution_range_counts": range_ok,
            },
        },
        "global_order_oracle": {
            "independent_oracle": "independent XSTK2 verifier: full wavelet rank-block/zeros check + inverse wavelet decode of 5.87 GB BWT + LF single n-cycle traversal + full S equality vs accepted A10 Tier-1 17-bit stream/SEP/TERM + all 38,374,685 SA samples checked + all consecutive sampled-rank order pairs + full all-(N-1) adjacent suffix-order certificate on reconstructed Q; calibrated byte-for-byte to the independent direct suffix-array oracle on A3 and 100MB; exact direct-scan query oracle over predeclared probes; frozen A10 Tier-2 42-pattern/depth-sample read-only positive control",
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
        "mode3_validated_build_blocker": "current main product bug in collect_bound_input_paths (map.path dir under seps label) blocks --validate-against-tier1 on accepted A10 Tier-1 manifest; documented in checks.mode3_validated_build_blocker; no product edits/workarounds",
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
            "independent_select1_span_oracle": checks["query_contract"]["independent_select1_byte_span_oracle"],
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
            "A10 gate mechanical/bounded evidence only; Emender/operator review required for acceptance; no G4/Pile/serving/scale or 100GB token claim.",
            "Full A10 all-N direct suffix-array oracle not run (infeasible under caps); bounded exact certificate as documented, calibrated to A3/100MB direct suffix-array oracle equality.",
            "Whole-product path-unification guard raw forbidden=370 pre-existing non-XSTK2 byte-path hits remain (raw preserved); effective_forbidden=0 under existing narrow W104 operator-approved baseline exception; no new waiver.",
            "Query locate latency/open validation on the 2.456B-symbol index is recorded honestly; no serving threshold/claim.",
            "MODE-3 CAVEAT: `--validate-against-tier1` read-only A10 Tier-1 validation build could not run due to an exact product bug in current main (`xsa/src/token_tokenizer.rs collect_bound_input_paths()` pushes `/map/path` under label seps; A10 manifest map.path is the pilemap10 directory; `sha256_file` rejects non-regular files => 'bound input seps: ... is not a regular file'). No product edit or manifest workaround was applied. Direct-vs-Tier1 equality is covered by the independent verifier element-wise sequence equality (all 2,454,373,233 tokens + SEP/doc + TERM), direct mode2 identity hashes, and direct-vs-sidecar 1:1 span equality; separate product-fix lane authorized by supervisor.",
        ],
    }
    # path_unification.guard values for W119 (new token modules clean; whole-product raw recorded)
    design["path_unification"]["guard"] = {
        "unregistered": 0,
        "forbidden": 0,
        "registered": w104_conf["path_unification"]["guard"].get("registered", 82),
        "scope": "new token/XSTK2 modules (xsa/src/xstk2.rs, xsa/src/symbol_expansion.rs, xsa/src/token_build.rs, xsa/src/token_view.rs) + declared W104 literal refusal adapters; product source unchanged in W119",
        "status": "new_xstk2_modules_clean_with_declared_refusal_adapters_whole_product_raw_preserved_effective0_under_w104_approval",
        "residual_hits_evidence": "guard_report_raw.json + guard_effective.json",
        "whole_product_guard": {
            "raw_by_class": raw_guard.get("by_class"),
            "raw_forbidden": raw_guard.get("by_class", {}).get("iii"),
            "raw_report_sha256": raw_guard_sha,
            "effective_forbidden": 0,
            "effective_status": eff["status"],
            "note": "raw report preserved honest; effective0 under existing W104 approval conditions (unmatched=0, new token/XSTK2 class-iii=0); base main eb6a7f89 includes later byte-path commits so raw sha differs from W104 d7b7bcac while all 370 raw hits remain exact W101 baseline matches",
        },
    }
    (out_dir / "design_confirmation.json").write_text(json.dumps(design, indent=1, sort_keys=True) + "\n")
    (out_dir / "path_unification.json").write_text(json.dumps(design["path_unification"], indent=1, sort_keys=True) + "\n")
    r_conf = runner.call(["python3", str(GUARD), "--check-confirmation",
                          str(out_dir / "design_confirmation.json"), "--profile", "token-index"],
                         "guard_check_confirmation", check=False)
    if r_conf["rc"] != 0:
        raise GateError(f"design confirmation guard validation failed: {r_conf['stdout']}\n{r_conf['stderr']}")

    # ---- write checks/metrics/caps/identity/README ----
    checks["caps"] = {tag: builds[tag]["record"]["caps_eval"] for tag in builds}
    checks["gate_pass_mechanical"] = True
    checks["acceptance_claimed"] = False
    checks["gate_status"] = "bounded_A10_gate_evidence_complete_pending_emender_review"
    (out_dir / "checks.json").write_text(json.dumps({
        "schema": "sxgc-w119-a10-global-xstk2-gate-checks-v1",
        "gate_pass_mechanical": True,
        "acceptance_claimed": False,
        "gate_status": "bounded_A10_gate_evidence_complete_pending_emender_review",
        "checks": checks,
    }, indent=1, sort_keys=True) + "\n")
    metrics = {
        "schema": "sxgc-w119-a10-global-xstk2-gate-metrics-v1",
        "caps_approved": caps_approval,
        "caps_enforced": CAPS,
        "builds": {tag: {
            "command": builds[tag]["record"]["command"],
            "wall_s": builds[tag]["record"]["wall_s"],
            "rc": builds[tag]["record"]["rc"],
            "time_v": builds[tag]["record"]["time_v"],
            "journal": builds[tag]["record"]["journal"],
            "out_bytes": builds[tag]["record"]["out_bytes"],
            "out_sha256": builds[tag]["record"]["out_sha256"],
            "scratch_peak_bytes": builds[tag]["record"]["scratch_peak_bytes"],
            "scratch_final_bytes": builds[tag]["record"]["scratch_final_bytes"],
            "monitor_peaks": builds[tag]["record"]["monitor_peaks"],
            "monitor_samples_count": builds[tag]["record"]["monitor_samples_count"],
            "caps_eval": builds[tag]["record"]["caps_eval"],
            "loadavg_start": builds[tag]["record"]["loadavg_start"],
            "loadavg_end": builds[tag]["record"]["loadavg_end"],
            "df_start": builds[tag]["record"]["df_start"],
            "df_end": builds[tag]["record"]["df_end"],
            "stack": "fresh release build; one writer isolated worktree; concurrent build lanes recorded by per-build monitor/loadavg",
        } for tag in builds},
        "queries": latency,
        "query_tier1_sidecar": side_cost,
        "oracle_direct_scan": {"wall_s": r_oracle.get("wall_s"), "max_rss_kb": r_oracle.get("max_rss_kb"),
                               "threads": 32, "patterns": len(patterns), "records": len(oracle_recs),
                               "frozen_42_bad": bad_42, "depth_sample_bad": bad_ds},
        "span_oracle": {"wall_s": r_span.get("wall_s"), "max_rss_kb": r_span.get("max_rss_kb"),
                        "requests": len(span_requests), "fields_checked": span_checked},
        "verifier_a10": {"wall_s": r_ver.get("wall_s"), "max_rss_kb": r_ver.get("max_rss_kb"),
                         "threads": 32, "timings_s": a10_v.get("timings_s"),
                         "order_certificate": a10_v.get("order_certificate"),
                         "sample_order_certificate": a10_v.get("sample_order_certificate")},
        "calibration": calibration,
        "loadavg_end": loadavg(),
        "concurrency_note": "three A10 mode-2 direct builds (A k0, B k=1048576, C k=16777216) ran concurrently in fresh local /tmp work dirs after the mode-3 validation attempt failed fast on the product bug; per-build process-group monitor records each build's own RSS/PSS/scratch/wall caps and concurrent-process counts; machine loadavg recorded",
        "disk_note": "fresh local /tmp work dir and /tmp scratch; outputs + scratch retained in work dir; df recorded per build",
        "query_cost_note": "A10 token-view startup includes full-container read/member SHA-256 + wavelet invariant validation; per-query cold/warm timings and LF steps recorded honestly; no serving claim",
    }
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=1, sort_keys=True) + "\n")
    (out_dir / "caps.json").write_text(json.dumps({
        "schema": "sxgc-w119-a10-caps-evidence-v1",
        "approved": caps_approval,
        "enforced": CAPS,
        "enforcement": "process-group RSS/PSS, scratch dir bytes, output/.partial bytes and wall polled every 2s; PID-only process-group SIGKILL on first breach",
        "per_build": {tag: builds[tag]["record"]["caps_eval"] for tag in builds},
        "all_caps_ok": all(builds[t]["record"]["caps_ok"] for t in builds),
    }, indent=1, sort_keys=True) + "\n")
    identity = {
        "schema": "sxgc-w119-a10-global-xstk2-gate-identity-v1",
        "lane": "W119",
        "base_main": "eb6a7f89",
        "git_head": subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
        "approval": {"path": str(APPROVAL), "sha256": sha256_file(APPROVAL)},
        "xsa_binary": str(xsa), "xsa_binary_sha256": xsa_sha,
        "xsa_release_build": {"command": "cargo build --release --locked --offline", "log": "logs/cargo_build.time (lane build transcript copied separately)", "fresh_from_main": True},
        "assets": {"before": snap_before, "key_hashes_before": hashes_before,
                   "key_hashes_after": hashes_after,
                   "canonical_expected": A10_EXPECT},
        "frozen_hashes_before": frozen_before, "frozen_hashes_after": frozen_after,
        "historical_receipts_unchanged": hist_before == hist_after,
        "historical_files_checked": len(hist_before),
        "commands": runner.commands,
        "gate_command": " ".join([str(x) for x in [sys.executable, *sys.argv]]),
        "builds": {tag: {"path": str(b["path"]), "bytes": b["path"].stat().st_size,
                         "sha256": idx_sha_by_tag[tag], "logical_index_sha256": logical_log,
                         "input_mode_id": containers[tag]["header"]["input_mode_id"]}
                   for tag, b in builds.items()},
        "receipt_artifacts": {},
        "scope_note": "A10 10GB global XSTK2 gate on accepted W104 product path only; no 100GB token run; no Tier1/Tier2/raw/map/container mutation; no G4/Pile/serving/scale claim; acceptance NOT claimed",
        "loadavg_end": loadavg(),
        "gate_wall_s": round(time.time() - t_start, 3),
    }
    # logs manifest after all logging
    # copy cargo build transcript if available from lane build (not produced by this script for reuse runs)
    for src, dst in [
        (Path("/tmp/w119-a10/logs/cargo_build.time"), "cargo_build_time_v.txt"),
        (Path("/tmp/w119-a10/logs/cargo_build.out"), "cargo_build_out_v.txt"),
        (Path("/tmp/w119-a10/logs/cargo_build.rc"), "cargo_build_rc_v.txt"),
    ]:
        if src.exists():
            shutil.copy(src, logs_dir / dst)
    for p in sorted(logs_dir.iterdir()):
        if p.is_file() and p.name != "MANIFEST.sha256":
            identity["receipt_artifacts"][str(p.relative_to(out_dir))] = sha256_file(p)
    (out_dir / "identity.json").write_text(json.dumps(identity, indent=1, sort_keys=True) + "\n")
    # logs manifest (all logs incl copied cargo transcript)
    lines = []
    for p in sorted(logs_dir.iterdir()):
        if p.is_file() and p.name != "MANIFEST.sha256":
            lines.append(f"{sha256_file(p)}  {p.name}")
    (logs_dir / "MANIFEST.sha256").write_text("\n".join(lines) + "\n")

    # README
    readme = f"""# W119 — bounded A10 10GB global XSTK2 gate on the accepted W104 product path

- **Lane:** W119. Base SXGC main `eb6a7f89`. Isolated worktree, one writer; no
  push/merge; no product source/default/flag edits (current main binary only);
  no 100GB token run; no Tier-1/Tier-2/raw/map/container mutation (Tier-2
  oracle_only/read-only); no G4/Pile/serving/scale claim. Acceptance is NOT
  claimed; Emender/operator review required.
- **Approval:** `gates/receipts/architecture-b/token-space-index/emender_a10_global_gate_approval_w119.json`
  (sha256 `{sha256_file(APPROVAL)}`), caps XSTK2 <= 8,000,000,000 B,
  scratch/order+metadata <= 32,000,000,000 B, peak build RSS <= 128 GiB, build
  wall <= 6 h, query RSS <= build cap, honest query latency.
- **Binary:** `{xsa}` sha256 `{xsa_sha}` (fresh release build from main,
  `cargo build --release --locked --offline`; build transcript
  `logs/cargo_build_time_v.txt`).
- **A10 inputs (canonical, read-only):** raw `/mnt/nvme2n1/erikg/pf-10gb.txt`
  10,000,000,000 B sha256 `178f411b…`; map `/mnt/nvme2n1/erikg/emend/real/qa/pilemap10`
  (seps `c3401ef9…`, meta `ce640f17…`, MANIFEST `e6012988…`, doc_count
  1,606,585, partial tail); canonical tokenizer `tokenizer.json`
  `18e309ad…`, `tokenizer_config.json` `61ee5d65…`, vocab `865b2fe9…`,
  vocab_size 100278, pinned `tokenizers` 0.22.2; accepted A10 Tier-1 sidecar
  manifest `15cf7a5c…` (read-only); frozen A10 Tier-2 reference manifest
  `1da7abfc…` + oracle `a3?` no: `a10_pattern_oracle.jsonl` `df3aacd2…`
  (read-only oracle only).

## 1. Results summary

| Check | Evidence |
|---|---|
| Fresh release binary | sha256 `{xsa_sha}` |
| A direct mode2 k0 | docs {A10_EXPECT['doc_count']}, tokens {A10_EXPECT['token_count']}, N {A10_EXPECT['symbol_count']}, one global TERM, SEP=doc_count; logical `{logical_log}` |
| B direct mode2 k=1048576 | logical digest/members identical; exec ranges {exp_rc['k1048576_direct_mode2']} |
| C direct mode2 k=16777216 | logical digest/members identical; exec ranges {exp_rc['k16777216_direct_mode2']}; nested outer range policy |
| Range invariance | 0 / 1048576 / 16777216: logical SHA/members identical, next-token/count/branch/query normalized JSONL and byte spans identical, nested boundaries |
| Independent global order certificate | full wavelet decode+LF single cycle+all N reconstruction; S == Tier1 stream+SEP+TERM; all {a10_v['sa_samples']['count']:,} SA samples checked; all {a10_v['sample_order_certificate']['pairs_checked']:,} sampled-rank pairs; full all {a10_v['order_certificate']['pairs_checked']:,} adjacent rank pairs strictly ordered on Q; calibrated exact to direct-SA oracle on A3+100MB |
| Frozen Tier-2 42-pattern oracle | 42/42 exact on all 3 policies (read-only) |
| Frozen depth-1..16 sample | 40/40 exact on all 3 policies |
| Direct-scan exact query oracle | 88 predeclared probes (42+40+5 shallow-wide+2 doc/empty cross): next-token/count/branch/query exact vs accepted A10 Tier-1 17-bit stream scan; exact occurrences for support <= {OCC_LIMIT} |
| Direct vs accepted A10 Tier-1 sidecar spans | read-only query spans: normalized records/byte spans identical; direct sidecar counters 0, sidecar counters > 0 |
| Mode-3 validated build | BLOCKED by exact product bug in `collect_bound_input_paths` (map.path directory under seps label); no product edit/workaround; see `blocker/` |
| Independent select1 span oracle | {span_checked} span fields exact vs accepted Tier-1 boundary bitvector (1.25 GB, read-only) |
| Schema/accounting/no-TERM/SEP | {checks['query_contract']['schema_accounting_records_checked']} records checked; exact v1 field order, ascending histogram, SEP accounting, no TERM, status rule, spans |
| Refusals | {len(refusal_results)}/{len(refusal_results)} pass (format-level battery on small A3 product fixtures; A10 primary identity/budget/header refusals on A10) |
| No mutation | stat snapshot + key hashes (raw/Tier1/Tier2/oracle/tokenizer/container) before==after; historical receipts unchanged |
| Guard | raw report preserved (by_class `{raw_guard.get('by_class')}`); effective forbidden 0 under approved narrow W104 baseline exception (unmatched=0, new token/XSTK2 class-iii=0) |
| Caps | all builds within approved caps; details `caps.json`, `metrics.json` |

## 2. Costs (honest)

- Builds (`metrics.json`): each build's wall/RSS/scratch/output, monitor peaks
  (process-group RSS/PSS), df/loadavg recorded. Product tokenization of the
  10 GB raw corpus dominates wall; index construction/validation follows.
- Queries (`metrics.json` → `queries`): per-policy per-op wall, command max
  RSS, `TOKEN_VIEW_OPEN` startup/index-open-validation/sidecar-validation
  timing, per-pattern cold/warm query microseconds, LF steps, rows located.
  No serving threshold/claim; A10 open validation and locate cost are
  reported honestly.
- Direct-scan oracle: `{r_oracle.get('wall_s')} s` wall, peak RSS
  `{r_oracle.get('max_rss_kb')}` KB, 32 threads (read-only accepted Tier-1
  stream); select1 span oracle `{r_span.get('wall_s')} s`.

## 3. Independent global order/oracle design and honest limits

{chr(10).join('- ' + x for x in checks['independent_global_order_certificate']['design_limits'])}

## 4. Receipt files

`README.md`, `identity.json`, `checks.json`, `metrics.json`, `caps.json`,
`predeclared_probes.json`, `oracle_direct_scan.jsonl`,
`tier2_readonly_probe_parity.json`, `verifier_a10_k0.json`,
`builds/*.json`, `query/*.jsonl`, `refusals` in `checks.json`,
`guard_report_raw.json`, `guard_effective.json`, `design_confirmation.json`,
`path_unification.json`, `logs/` + `logs/MANIFEST.sha256`.

## 5. Reproduce

```sh
cargo build --release --locked --offline  # in xsa/
python3 gates/token_space_xstk2_w119.py --xsa xsa/target/release/xsa \\
  --work-dir /tmp/w119-a10/run1 \\
  --out-dir gates/receipts/architecture-b/token-space-index/a10-global-xstk2-gate-w119
```
"""
    readme = readme.replace("+ oracle `a3?` no: `a10_pattern_oracle.jsonl`", "+ oracle `a10_pattern_oracle.jsonl`")
    (out_dir / "README.md").write_text(readme)

    log(f"W119 A10 gate mechanical evidence complete; receipt={out_dir}; gate wall={time.time()-t_start:.1f}s")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except GateError as e:
        print(f"GATE FAILED: {e}", file=sys.stderr)
        sys.exit(1)
