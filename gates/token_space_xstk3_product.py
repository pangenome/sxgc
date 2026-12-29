#!/usr/bin/env python3
"""XSTK3 product A3 gate (current token-space product gate; supersedes W104).

Runs the product `xsa token-build` / `xsa token-view` / `xsa consult` binary on
the accepted A3 Tier-1 assets (read-only) and verifies:
  * fresh A3 XSTK3 v3 build pins: logical index digest 48ae06cb... is
    deterministic across builds and execution range policies; logical members
    (docs XSTD3, C/wavelet/SA) are reproducible; exact build container sha is
    recorded (container bytes may include binary path provenance);
  * XSTK3 560 B header, 72 B member directory/footer, fixed constants,
    required members (1 manifest, 2 docs, 32 C, 33 wavelet, 34 SA), no
    token_starts member 3, member digests/extents, and the XSTK3-LOGICAL-V3
    logical digest;
  * END=0 frequency 1 C table (sigma=100279, sigma+1 entries, content sum
    token_count) and DocumentTable docs tiling/content counts;
  * old XSTK2 magic refused by name (`TOKEN_INDEX_SUPERSEDED_XSTK2_REFUSED`);
  * A3 next-token/count/branch/query semantic parity against a direct
    document-order content oracle on the same A3 content/document table, plus
    frozen Tier-2/canonical/framing next-token expectations; optional old XSTK2
    container content-identity bridge recorded read-only;
  * consult batch (v5 rows) and XTQC1 online smoke parity (virtual SEP=100278
    branch stays; retired TERM=100279 is never emitted or accepted);
  * honest query cost fields: candidate interval rows, LF steps, DocumentTable
    touches, SA samples, rows_located, wall/RSS, and candidate-row exact-budget
    refusal;
  * path-unification guard class-iii baseline evidence: exact baseline hit-set
    digest/counts, zero unregistered, zero class-iii in XSTK3 product modules.

Historical W104/W103/W119+ gate files and receipts are left untouched. This is
an A3 product gate only: no A10/10 GB/100 GB/1 TB/Pile/serving/scale run, no
push/merge.
"""

from __future__ import annotations

import argparse
import array
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import time
from bisect import bisect_right
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUARD = ROOT / "gates/path_unification_guard.py"
W101_REGISTER = (
    ROOT
    / "gates/receipts/architecture-b/token-space-index/format-guard-w101"
    / "format_rules_register.json"
)
XSTK3_REGISTER = (
    ROOT
    / "gates/receipts/architecture-b/token-space-index/product-xstk3"
    / "format_rules_register_xstk3.json"
)
DEFAULT_OUT_DIR = (
    ROOT / "gates/receipts/architecture-b/token-space-index/product-xstk3"
)
A3_T1_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a3/manifest.json"
)
TOKENIZER_JSON = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json")
TOKENIZER_CONFIG = Path(
    "/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json"
)
CANONICAL_VECTORS = Path(
    "/home/erikg/emender/docs/paper/architecture_b/"
    "canonical_oracle_vectors_v1.json"
)
QUERY_EVAL_REPORT = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tier2_query_eval/tier2_query_eval_report.json"
)
A3_FRAMING_PROBE = ROOT / "gates/receipts/architecture-b/a3_framing_probe_v1.json"
DEFAULT_OLD_XSTK2 = Path(
    "/mnt/nvme2n1/erikg/xstk2-100gb-gate/a3work_finish/build_k0/a3.xstk2"
)

EXPECTED_A3_LOGICAL = (
    "48ae06cbe8a5886e28e50bc0876d741012e691c593c0ed499cfc977890e3399b"
)
A3_DOCS = 2209
A3_TOKENS = 833594
A3_SYMBOLS = 833595
SEP = 100278
TERM = 100279
CONTENT_MAX = 100277
ALPHABET = 100280
HEADER_BYTES = 560
MEMBER_ENTRY_BYTES = 72
FOOTER_BYTES = 72
SPAN_BINDING_BYTES = 248
THIS_SCRIPT = Path(__file__).resolve()

# Guard baseline from base main 5dc0a45d (unchanged Rust sources this lane).
GUARD_BASELINE = {
    "base_main": "5dc0a45d",
    "scanned_files": 195,
    "hits_total": 652,
    "by_class": {"i": 134, "ii": 148, "iii": 370, "unregistered": 0},
    "forbidden_count": 370,
    "unregistered_count": 0,
    "class_iii_key_digest": (
        "f53c4a4e797525c9c6335e791c53d518ba93763c38874cf900119bc84f582250"
    ),
    "w101_guard_report_sha256": (
        "5622f85f7befc61610080afd112461743846486e9ca05f2ca20ae67b179b5b31"
    ),
}
XSTK3_PRODUCT_MODULES = [
    "xsa/src/xstk3.rs",
    "xsa/src/token_view.rs",
    "xsa/src/consult_token.rs",
    "xsa/src/token_build.rs",
    "xsa/src/symbol_expansion.rs",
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
IDENTITY_NAMES = [
    "tier1_manifest_sha256", "tokenizer_sha256", "container_sha256",
    "raw_sha256", "m15_sha256", "seps_sha256", "meta_sha256",
    "token_id_stream_sha256", "docs_sha256", "token_counts_sha256",
    "logical_index_sha256",
]


class GateError(RuntimeError):
    pass


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(16 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_hash(obj) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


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
                    out["wall_s"] = (
                        int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
                    )
                elif len(parts) == 2:
                    out["wall_s"] = int(parts[0]) * 60 + float(parts[1])
                else:
                    out["wall_s"] = float(tail)
            except ValueError:
                out["wall_raw"] = tail
        elif "Maximum resident set size" in line:
            m = line.rsplit(":", 1)[-1].strip()
            if m.isdigit():
                out["max_rss_kb"] = int(m)
    return out


def run(cmd: list, timeout: int = 1800, time_v: bool = False) -> dict:
    full = (["/usr/bin/time", "-v"] if time_v else []) + [str(x) for x in cmd]
    t0 = time.time()
    p = subprocess.run(full, capture_output=True, text=True, timeout=timeout)
    return {
        "cmd": [str(x) for x in cmd],
        "full_cmd": full,
        "rc": p.returncode,
        "stdout": p.stdout,
        "stderr": p.stderr,
        "wall_s": round(time.time() - t0, 6),
        **parse_time_v(p.stderr),
    }


def parse_kv(line: str) -> dict:
    out = {}
    for tok in line.split()[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


# ----------------------------------------------------------- XSTK3 container

def parse_header(data: bytes) -> dict:
    if len(data) < HEADER_BYTES:
        raise GateError("XSTK3 container shorter than 560 B")
    if data[:8] != b"XSTK3\x00\x00\x00":
        raise GateError(f"not XSTK3 magic: {data[:8]!r}")
    u32 = lambda o: struct.unpack_from("<I", data, o)[0]
    u64 = lambda o: struct.unpack_from("<Q", data, o)[0]
    h = {
        "magic": data[:8],
        "format_version": u32(8),
        "flags": u32(12),
        "header_bytes": u32(16),
        "member_entry_bytes": u32(20),
        "file_bytes": u64(24),
        "member_directory_offset": u64(32),
        "member_count": u32(40),
        "public_token_space": u32(44),
        "vocab_size": u32(48),
        "content_min": u32(52),
        "content_max": u32(56),
        "public_sep_id": u32(60),
        "internal_end_code": u32(64),
        "internal_symbol_bias": u32(68),
        "internal_sigma": u32(72),
        "internal_content_max": u32(76),
        "wavelet_levels": u32(80),
        "rank_block_bits": u32(84),
        "sa_stride": u32(88),
        "policy_id": u32(92),
        "orientation_id": u32(96),
        "hash_id": u32(100),
        "input_mode_id": u32(104),
        "global_suffix_codec_id": u32(108),
        "boundary_policy_id": u32(112),
        "doc_count": u64(116),
        "token_count": u64(124),
        "symbol_count": u64(132),
        "virtual_end_count": u64(140),
        "execution_range_count": u64(148),
        "identity_hashes": [
            data[156 + 32 * i:156 + 32 * (i + 1)].hex() for i in range(11)
        ],
        "manifest_member_offset": u64(508),
        "manifest_member_bytes": u64(516),
        "manifest_member_sha256": data[524:556].hex(),
        "word_bits": u32(556),
    }
    h["identity"] = dict(zip(IDENTITY_NAMES, h["identity_hashes"]))
    return h


def recompute_logical_digest(h: dict, entries: list[dict]) -> str:
    b = bytearray(b"XSTK3-LOGICAL-V3")
    for key in (
        "public_token_space", "vocab_size", "content_min", "content_max",
        "public_sep_id", "internal_end_code", "internal_symbol_bias",
        "internal_sigma", "internal_content_max", "wavelet_levels",
        "rank_block_bits", "sa_stride", "policy_id", "orientation_id",
        "boundary_policy_id", "hash_id", "global_suffix_codec_id",
    ):
        b += struct.pack("<I", h[key])
    for key in ("doc_count", "token_count", "symbol_count", "virtual_end_count"):
        b += struct.pack("<Q", h[key])
    for idx in (1, 3, 5, 7, 8, 9):
        b += bytes.fromhex(h["identity_hashes"][idx])
    by_id = {e["member_id"]: e for e in entries}
    for mid in (2, 32, 33, 34):
        e = by_id[mid]
        b += struct.pack("<I", mid)
        b += struct.pack("<Q", e["bytes"])
        b += bytes.fromhex(e["sha256"])
    return hashlib.sha256(bytes(b)).hexdigest()


def parse_container(path: Path) -> dict:
    d = path.read_bytes()
    h = parse_header(d)
    if h["format_version"] != 3:
        raise GateError(f"{path}: format_version {h['format_version']}")
    if h["flags"] != 0:
        raise GateError(f"{path}: flags {h['flags']}")
    if h["header_bytes"] != HEADER_BYTES or h["member_entry_bytes"] != MEMBER_ENTRY_BYTES:
        raise GateError(f"{path}: header/member entry size mismatch")
    if h["file_bytes"] != len(d):
        raise GateError(f"{path}: file_bytes mismatch")
    dir_off = h["member_directory_offset"]
    dir_bytes = h["member_count"] * MEMBER_ENTRY_BYTES
    if dir_off + dir_bytes + FOOTER_BYTES != len(d):
        raise GateError(f"{path}: directory/footer extent mismatch")
    foot = d[-FOOTER_BYTES:]
    if foot[:8] != b"XSTK3\x00\x00\x00":
        raise GateError(f"{path}: bad footer magic")
    if struct.unpack_from("<QQII", foot, 8) != (dir_off, dir_bytes, h["member_count"], 0):
        raise GateError(f"{path}: footer disagrees with header")
    dir_raw = d[dir_off:dir_off + dir_bytes]
    if sha256_bytes(dir_raw) != foot[32:64].hex():
        raise GateError(f"{path}: footer payload checksum mismatch")
    if struct.unpack_from("<Q", foot, 64)[0] != len(d):
        raise GateError(f"{path}: footer file_bytes mismatch")
    entries, members = [], {}
    last_id = -1
    last_end = HEADER_BYTES
    for i in range(h["member_count"]):
        o = i * MEMBER_ENTRY_BYTES
        mid, codec, flags, reserved = struct.unpack_from("<IIII", dir_raw, o)
        off, nbytes, count = struct.unpack_from("<QQQ", dir_raw, o + 16)
        sha = dir_raw[o + 40:o + 72].hex()
        if flags or reserved:
            raise GateError(f"{path}: member {mid} flags/reserved nonzero")
        if mid <= last_id:
            raise GateError(f"{path}: directory not strictly sorted")
        if mid == 3:
            raise GateError(f"{path}: forbidden token_starts member id 3")
        if 16 <= mid <= 31:
            raise GateError(f"{path}: legacy sharded member id {mid}")
        if off % 8 != 0 or off < last_end or off + nbytes > dir_off:
            raise GateError(f"{path}: member {mid} offset/extent invalid")
        if sha256_bytes(d[off:off + nbytes]) != sha:
            raise GateError(f"{path}: member {mid} sha mismatch")
        entries.append({
            "member_id": mid, "codec": codec, "flags": flags,
            "reserved": reserved, "offset": off, "bytes": nbytes,
            "count": count, "sha256": sha,
        })
        members[mid] = d[off:off + nbytes]
        last_id = mid
        last_end = off + nbytes
    manifest = json.loads(members[1])
    # Header/identity/manifest agreement.
    fixed_u32 = {
        "public_token_space": 100280, "vocab_size": 100278,
        "content_min": 0, "content_max": 100277, "public_sep_id": SEP,
        "internal_end_code": 0, "internal_symbol_bias": 1,
        "internal_sigma": 100279, "internal_content_max": 100278,
        "wavelet_levels": 17, "rank_block_bits": 512, "sa_stride": 64,
        "orientation_id": 3, "hash_id": 1, "global_suffix_codec_id": 1,
        "boundary_policy_id": 1, "word_bits": 17,
    }
    for key, want in fixed_u32.items():
        if h[key] != want:
            raise GateError(f"{path}: header {key}={h[key]} != {want}")
    if h["policy_id"] not in (1, 2):
        raise GateError(f"{path}: policy_id {h['policy_id']}")
    if h["input_mode_id"] not in (1, 2, 3):
        raise GateError(f"{path}: input_mode_id {h['input_mode_id']}")
    if h["virtual_end_count"] != 1:
        raise GateError(f"{path}: virtual_end_count {h['virtual_end_count']}")
    if h["symbol_count"] != h["token_count"] + 1:
        raise GateError(f"{path}: symbol_count != token_count + 1")
    if h["identity"]["logical_index_sha256"] != recompute_logical_digest(h, entries):
        raise GateError(f"{path}: logical index digest recomputation mismatch")
    manifest_entry = None
    for e in entries:
        if e["member_id"] == 1:
            manifest_entry = e
            break
    if manifest_entry is None:
        raise GateError(f"{path}: missing manifest member")
    if (
        manifest.get("logical_index_sha256") != h["identity"]["logical_index_sha256"]
        or manifest.get("manifest_schema") != "xsa-token-space-index-manifest-v3"
        or manifest.get("container_schema") != "xsa-token-space-index-container-v3"
        or manifest.get("format_version") != 3
        or manifest.get("stored_separators") != 0
        or manifest.get("stored_terminators") != 0
        or manifest.get("virtual_end_count") != 1
    ):
        raise GateError(f"{path}: manifest schema/logical policy mismatch")
    if manifest.get("identity_hashes") != h["identity"]:
        raise GateError(f"{path}: manifest identity_hashes disagree with header")
    for bad_key in (
        "token_starts", "separator_count", "global_terminator_count",
        "shard_count", "shard_dir", "shard_plan", "shard_cap", "shards",
        "virtual_base", "per_shard_term", "terminator_count",
        "global_sep_positions_sha256",
    ):
        if bad_key in manifest:
            raise GateError(f"{path}: retired manifest key {bad_key}")
    # Required/optional member set and codecs.
    allowed_codec = {1: 1, 2: 2, 4: 4, 5: 5, 32: 6, 33: 7, 34: 8}
    ids = [e["member_id"] for e in entries]
    if any(mid not in allowed_codec for mid in ids):
        raise GateError(f"{path}: unknown member ids {ids}")
    required = {1, 2, 32, 33, 34}
    if not required.issubset(set(ids)):
        raise GateError(f"{path}: missing required members {required - set(ids)}")
    for e in entries:
        if e["codec"] != allowed_codec[e["member_id"]]:
            raise GateError(
                f"{path}: member {e['member_id']} codec {e['codec']} != "
                f"{allowed_codec[e['member_id']]}"
            )
    # docs DocumentTable member.
    docs = members[2]
    if len(docs) < 32 or docs[:8] != b"XSTD3\x00\x00\x00":
        raise GateError(f"{path}: docs member magic/length invalid")
    dver, drow = struct.unpack_from("<II", docs, 8)
    dcount, dtokens = struct.unpack_from("<QQ", docs, 16)
    if (dver, drow) != (3, 16) or (dcount, dtokens) != (h["doc_count"], h["token_count"]):
        raise GateError(f"{path}: docs header mismatch")
    if len(docs) != 32 + dcount * 16:
        raise GateError(f"{path}: docs extent mismatch")
    expect_first, total = 0, 0
    counts_level = array.array("I")
    for d in range(dcount):
        o = 32 + d * 16
        first, count, flags = struct.unpack_from("<QII", docs, o)
        if first != expect_first:
            raise GateError(f"{path}: docs row {d} not tiled")
        if flags & ~1:
            raise GateError(f"{path}: docs row {d} flags {flags}")
        if bool(flags & 1) != (count == 0):
            raise GateError(f"{path}: docs row {d} empty flag mismatch")
        expect_first += count
        total += count
        counts_level.append(count)
    if total != h["token_count"] or expect_first != h["token_count"]:
        raise GateError(f"{path}: docs token sum mismatch")
    if sha256_bytes(counts_level.tobytes()) != h["identity"]["token_counts_sha256"]:
        raise GateError(f"{path}: token_counts_sha256 mismatch")
    if sha256_bytes(docs) != h["identity"]["docs_sha256"]:
        raise GateError(f"{path}: docs_sha256 mismatch")
    # C table: sigma=100279, sigma+1 entries, END=0 freq 1, content sum T.
    c = members[32]
    if len(c) < 24 or c[:8] != b"XGTC3\x00\x00\x00":
        raise GateError(f"{path}: C table magic/length invalid")
    cver, csigma = struct.unpack_from("<II", c, 8)
    cn = struct.unpack_from("<Q", c, 16)[0]
    if (cver, csigma, cn) != (3, 100279, h["symbol_count"]):
        raise GateError(f"{path}: C table header mismatch")
    if len(c) != 24 + (csigma + 1) * 8:
        raise GateError(f"{path}: C table extent mismatch")
    cvals = struct.unpack_from(f"<{csigma + 1}Q", c, 24)
    if cvals[0] != 0 or cvals[csigma] != h["symbol_count"]:
        raise GateError(f"{path}: C table bounds")
    if any(cvals[i] > cvals[i + 1] for i in range(csigma)):
        raise GateError(f"{path}: C table not monotone")
    if cvals[1] - cvals[0] != 1:
        raise GateError(f"{path}: C table END code 0 frequency != 1")
    if cvals[csigma] - cvals[1] != h["token_count"]:
        raise GateError(f"{path}: C table content frequency != token_count")
    # Wavelet/SA headers + extents (product open validates full payload).
    w = members[33]
    if len(w) < 168 or w[:8] != b"XGWV3\x00\x00\x00":
        raise GateError(f"{path}: wavelet magic/length invalid")
    wver, wlevels, wsigma, wrbb = struct.unpack_from("<IIII", w, 8)
    wn = struct.unpack_from("<Q", w, 24)[0]
    if (wver, wlevels, wsigma, wrbb, wn) != (3, 17, 100279, 512, h["symbol_count"]):
        raise GateError(f"{path}: wavelet header mismatch")
    nbytes = (h["symbol_count"] + 7) // 8
    nblocks = (h["symbol_count"] + 511) // 512
    if len(w) != 168 + 17 * (nbytes + nblocks * 8):
        raise GateError(f"{path}: wavelet extent mismatch")
    sa = members[34]
    if len(sa) < 32 or sa[:8] != b"XGSA3\x00\x00\x00":
        raise GateError(f"{path}: SA samples magic/length invalid")
    saver, sastride = struct.unpack_from("<II", sa, 8)
    san, sacount = struct.unpack_from("<QQ", sa, 16)
    want_sa_count = (h["symbol_count"] + 63) // 64
    if (saver, sastride, san, sacount) != (3, 64, h["symbol_count"], want_sa_count):
        raise GateError(f"{path}: SA samples header mismatch")
    if len(sa) != 32 + sacount * 8:
        raise GateError(f"{path}: SA samples extent mismatch")
    sa_vals = struct.unpack_from(f"<{sacount}Q", sa, 32)
    if any(v >= h["symbol_count"] for v in sa_vals):
        raise GateError(f"{path}: SA sample value out of range")
    # Optional exec range dir (global base/carry only; excluded from logical).
    if 4 in members:
        b = members[4]
        if len(b) < 32 or b[:8] != b"XSRD3\x00\x00\x00":
            raise GateError(f"{path}: exec range dir magic/length invalid")
        rver, rrow = struct.unpack_from("<II", b, 8)
        rc, rn = struct.unpack_from("<QQ", b, 16)
        if (rver, rrow, rc, rn) != (3, 88, h["execution_range_count"], h["symbol_count"]):
            raise GateError(f"{path}: exec range dir header mismatch")
        if len(b) != 32 + rc * 88:
            raise GateError(f"{path}: exec range dir extent mismatch")
        expect = 0
        for r in range(rc):
            o = 32 + r * 88
            ridx, start, end, base, runbase, res0 = struct.unpack_from("<6Q", b, o)
            carry = b[o + 48:o + 80]
            flags, res1 = struct.unpack_from("<II", b, o + 80)
            if (ridx, start, base, res0, flags, res1) != (r, expect, expect, 0, 0, 0):
                raise GateError(f"{path}: exec range row {r} fields invalid")
            if end <= start or end > h["symbol_count"] or runbase != (start + 63) // 64:
                raise GateError(f"{path}: exec range row {r} extent/runbase invalid")
            if carry == b"\x00" * 32:
                raise GateError(f"{path}: exec range row {r} zero carry")
            expect = end
        if expect != h["symbol_count"]:
            raise GateError(f"{path}: exec range dir does not tile [0,N)")
    elif h["execution_range_count"] != 0:
        raise GateError(f"{path}: execution_range_count without member 4")
    # Optional span_binding exact 248 B.
    if 5 in members:
        b = members[5]
        if len(b) != SPAN_BINDING_BYTES or b[:8] != b"XSPB3\x00\x00\x00":
            raise GateError(f"{path}: span binding layout invalid")
        sver, spolicy = struct.unpack_from("<II", b, 8)
        sdoc = struct.unpack_from("<Q", b, 16)[0]
        if sver != 3 or spolicy not in (1, 2, 3) or sdoc != h["doc_count"]:
            raise GateError(f"{path}: span binding header invalid")
        if manifest.get("span_source_policy") not in (
            "direct_bound_tokenizer", "optional_tier1_sidecar", "none"
        ):
            raise GateError(f"{path}: manifest span_source_policy invalid")
    elif manifest.get("span_source_policy") != "none":
        raise GateError(f"{path}: span binding absent but manifest policy not none")
    return {
        "data": d, "header": h, "entries": entries, "members": members,
        "manifest": manifest, "member_ids": ids,
        "document_table": {
            "doc_count": dcount, "token_count": dtokens,
            "starts": [struct.unpack_from("<Q", docs, 32 + d * 16)[0]
                       for d in range(dcount)],
            "counts": list(counts_level),
        },
    }


def parse_old_xstk2(path: Path) -> dict:
    d = path.read_bytes()
    if d[:8] != b"XSTK2\x00\x00\x00":
        raise GateError(f"{path}: not old XSTK2 magic")
    mo = struct.unpack_from("<Q", d, 500)[0]
    mb = struct.unpack_from("<Q", d, 508)[0]
    manifest = json.loads(d[mo:mo + mb])
    return {
        "path": str(path),
        "sha256": sha256_bytes(d),
        "bytes": len(d),
        "logical_index_sha256": manifest.get("logical_index_sha256"),
        "sep_id": manifest.get("sep_id"),
        "term_id": manifest.get("term_id"),
        "doc_count": manifest.get("doc_count"),
        "token_count": manifest.get("token_count"),
        "symbol_count": manifest.get("symbol_count"),
        "separator_count": manifest.get("separator_count"),
        "global_terminator_count": manifest.get("global_terminator_count"),
        "identity_hashes": manifest.get("identity_hashes", {}),
    }


# ------------------------------------------------------- direct A3 oracle

def read_17bit_tokens(path: Path, tokens: int) -> list[int]:
    data = path.read_bytes()
    out = []
    bit = 0
    for _ in range(tokens):
        b0 = bit >> 3
        off = bit & 7
        if b0 + 4 <= len(data):
            acc = int.from_bytes(data[b0:b0 + 4], "little")
        else:
            acc = int.from_bytes(data[b0:] + b"\0" * (b0 + 4 - len(data)), "little")
        out.append((acc >> off) & 0x1FFFF)
        bit += 17
    return out


class DirectOracle:
    """Direct document-order semantic oracle from A3 Tier-1 content/docs."""

    def __init__(self, a3m: dict):
        self.docs = json.loads(Path(a3m["files"]["documents"]["path"]).read_text())
        self.stream_path = Path(a3m["files"]["token_id_stream"]["path"])
        self.t = int(a3m["token_id_stream"]["tokens"])
        self.tokens = read_17bit_tokens(self.stream_path, self.t)
        self.starts = [int(r["token_index_first"]) for r in self.docs]
        self.counts = [int(r["token_count"]) for r in self.docs]
        self.ends = [s + c for s, c in zip(self.starts, self.counts)]
        self.content_starts = [int(r["content_start"]) for r in self.docs]
        self.content_ends = [int(r["content_end"]) for r in self.docs]
        if len(self.docs) != A3_DOCS or self.t != A3_TOKENS:
            raise GateError(f"oracle A3 shape mismatch: docs={len(self.docs)} T={self.t}")
        if self.starts[0] != 0 or self.ends[-1] != self.t:
            raise GateError("oracle docs do not tile [0,T)")
        for i in range(1, len(self.starts)):
            if self.starts[i] != self.ends[i - 1]:
                raise GateError(f"oracle docs non-contiguous at doc {i}")
        if sum(self.counts) != self.t:
            raise GateError("oracle doc token counts sum mismatch")
        if sha256_file(self.stream_path) != a3m["files"]["token_id_stream"]["sha256"]:
            raise GateError("oracle 17-bit token stream sha mismatch")
        counts_blob = b"".join(struct.pack("<I", c) for c in self.counts)
        self.token_counts_sha256 = sha256_bytes(counts_blob)
        self.positions: dict[int, list[int]] = defaultdict(list)
        for i, tok in enumerate(self.tokens):
            self.positions[tok].append(i)

    def solve(self, pattern: list[int]) -> dict:
        d = len(pattern)
        hist: Counter[int] = Counter()
        occ = []
        for p in self.positions.get(pattern[0], ()):
            if p + d > self.t:
                break
            if self.tokens[p:p + d] != pattern:
                continue
            di = bisect_right(self.starts, p) - 1
            if p + d > self.ends[di]:
                continue  # cross-document pseudo-occurrence excluded
            end_is_doc_end = (p + d == self.ends[di])
            nxt = SEP if end_is_doc_end else self.tokens[p + d]
            hist[nxt] += 1
            occ.append({
                "doc_id": di,
                "token_global_index": p,
                "token_index_local": p - self.starts[di],
                "next_symbol": nxt,
                "end_is_doc_end": end_is_doc_end,
            })
        raw = sum(hist.values())
        sep = hist.get(SEP, 0)
        content = raw - sep
        status = "OFF_CORPUS" if raw == 0 else ("FORCED" if len(hist) == 1 else "FORK")
        return {
            "status": status, "raw_support": raw, "content_support": content,
            "sep_count": sep, "histogram": dict(hist), "occurrences": occ,
        }


def build_patterns_and_expectations(oracle: DirectOracle) -> tuple[list[tuple], dict, dict]:
    """Return sorted patterns, direct-oracle expectations, frozen cross-check."""
    patterns: set[tuple[int, ...]] = set()
    frozen_expected: dict[tuple[int, ...], dict] = {}

    def add_frozen(pat: tuple[int, ...], exp: dict, source: str) -> None:
        patterns.add(pat)
        prev = frozen_expected.get(pat)
        if prev is not None:
            for field in ("status", "raw_support", "histogram", "sep_count", "content_support"):
                if prev[field] != exp[field]:
                    raise GateError(f"frozen A3 expectations disagree for {pat} {field}")
            return
        frozen_expected[pat] = {**exp, "source": source}

    report = json.loads(QUERY_EVAL_REPORT.read_text())
    for r in report["a3"]["sample_results"]:
        pat = tuple(int(x) for x in r["pattern"])
        lz = r["lazy"]
        hist = {int(k): int(v) for k, v in lz["next_symbol_histogram"].items()}
        add_frozen(pat, {
            "status": lz["status"], "raw_support": int(lz["support"]),
            "histogram": hist, "sep_count": hist.get(SEP, 0),
            "content_support": int(lz["support"]) - hist.get(SEP, 0),
        }, "tier2_query_eval_report.a3")
    canon = json.loads(CANONICAL_VECTORS.read_text())
    for v in canon["a3_token_vectors"]:
        pat = tuple(int(x) for x in v["pattern"])
        hist = {int(k): int(val) for k, val in v["next_symbol_histogram_raw"].items()}
        add_frozen(pat, {
            "status": v["expected_status"],
            "raw_support": int(v["expected_raw_support"]),
            "histogram": hist, "sep_count": int(v["sep_count"]),
            "content_support": int(v["content_support"]),
        }, "canonical_oracle_vectors_v1.json")
    probe = json.loads(A3_FRAMING_PROBE.read_text())
    for e in probe["entries"]:
        pat = tuple(int(x) for x in e["pattern"])
        hist = {int(k): int(v) for k, v in e["expected_histogram_raw"].items()}
        add_frozen(pat, {
            "status": e["expected_status"],
            "raw_support": int(e["expected_raw_support"]),
            "histogram": hist, "sep_count": int(e["expected_sep_count"]),
            "content_support": int(e["expected_content_support"]),
        }, "a3_framing_probe_v1.json")
    # Depth 1..16 and SEP/cross-document boundary probes (deterministic).
    depth_doc = next(r for r in oracle.docs if int(r["token_count"]) >= 16)
    start = int(depth_doc["token_index_first"])
    base = oracle.tokens[start:start + 16]
    for depth in range(1, 17):
        patterns.add(tuple(base[:depth]))
    d0 = oracle.docs[0]
    last0 = oracle.tokens[int(d0["token_index_first"]) + int(d0["token_count"]) - 1]
    patterns.add((last0,))
    if len(oracle.docs) > 1 and int(oracle.docs[1]["token_count"]) >= 1:
        first1 = oracle.tokens[int(oracle.docs[1]["token_index_first"])]
        patterns.add((last0, first1))
    pats = sorted(patterns, key=lambda p: (len(p), p))
    if len(pats) != 38:
        raise GateError(f"expected 38 frozen/direct A3 patterns, got {len(pats)}")
    direct_expected = {}
    for pat in pats:
        res = oracle.solve(list(pat))
        direct_expected[pat] = res
        if pat in frozen_expected:
            fe = frozen_expected[pat]
            for field in ("status", "raw_support", "histogram", "sep_count", "content_support"):
                if res[field] != fe[field]:
                    raise GateError(f"direct oracle disagrees with frozen A3 for {pat} {field}")
    frozen_cross = {
        "frozen_patterns": len(frozen_expected),
        "direct_oracle_agreement": True,
    }
    return pats, direct_expected, frozen_cross


# ------------------------------------------------------------- query helpers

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
    errs = []
    if keys[:len(SCHEMA_FIELDS)] != SCHEMA_FIELDS:
        errs.append(f"field order mismatch: {keys[:len(SCHEMA_FIELDS)]}")
    if keys[len(SCHEMA_FIELDS):] != allowed_tail:
        errs.append(f"op tail mismatch: {keys[len(SCHEMA_FIELDS):]} != {allowed_tail}")
    return errs


def read_jsonl(text: str, op: str) -> list[dict]:
    recs = []
    for i, line in enumerate(text.splitlines()):
        if not line.strip():
            continue
        errs = check_schema_order(line)
        if errs:
            raise GateError(f"{op} line {i} schema: {errs[:3]}")
        rec = json.loads(line)
        if rec.get("type") != "token_view" or rec.get("op") != op:
            raise GateError(f"{op} line {i} type/op mismatch")
        if rec.get("vocab_size") != 100278:
            raise GateError(f"{op} line {i} vocab_size")
        if rec["content_support"] + rec["sep_count"] != rec["raw_support"]:
            raise GateError(f"{op} line {i} support accounting")
        recs.append(rec)
    return recs


def parse_journal(stderr: str) -> dict:
    out = {"open": {}, "stats": {}, "query": {}, "query_order": []}
    for line in stderr.splitlines():
        if line.startswith("TOKEN_VIEW_OPEN "):
            out["open"] = parse_kv(line)
        elif line.startswith("TOKEN_VIEW_STATS "):
            out["stats"] = parse_kv(line)
        elif line.startswith("TOKEN_VIEW_INDEX_QUERY "):
            kv = parse_kv(line)
            if "pattern_id" in kv:
                out["query"][kv["pattern_id"]] = kv
                out["query_order"].append(kv["pattern_id"])
    return out


def normalize_answer(rec: dict) -> dict:
    return {k: v for k, v in rec.items() if k not in TIMING_FIELDS}


def compare_next_token_record(rec: dict, exp: dict, pat: list[int], label: str) -> None:
    hist = {int(k): int(v) for k, v in rec["next_symbol_histogram"].items()}
    if rec["pattern"] != pat:
        raise GateError(f"{label}: pattern mismatch")
    if rec["status"] != exp["status"] or rec["raw_support"] != exp["raw_support"]:
        raise GateError(f"{label}: status/support mismatch {rec['status']}/{rec['raw_support']} != {exp['status']}/{exp['raw_support']}")
    if rec["content_support"] != exp["content_support"] or rec["sep_count"] != exp["sep_count"]:
        raise GateError(f"{label}: support/SEP mismatch")
    if hist != exp["histogram"]:
        raise GateError(f"{label}: histogram mismatch")
    if TERM in hist:
        raise GateError(f"{label}: retired TERM leaked")
    if rec["sep_count"] != hist.get(SEP, 0):
        raise GateError(f"{label}: sep_count/accounting mismatch")
    if sum(hist.values()) != rec["raw_support"]:
        raise GateError(f"{label}: histogram sum mismatch")


def compare_branch_record(rec: dict, exp: dict, label: str, top_k: int = 4) -> None:
    if rec["status"] != exp["status"] or rec["raw_support"] != exp["raw_support"]:
        raise GateError(f"{label}: branch status/support mismatch")
    if rec["content_support"] != exp["content_support"] or rec["sep_count"] != exp["sep_count"]:
        raise GateError(f"{label}: branch support/SEP mismatch")
    ranked = sorted(exp["histogram"].items(), key=lambda kv: (-kv[1], kv[0]))
    want = ranked[:top_k]
    want_other = sum(c for _, c in ranked[top_k:])
    got = [(b["token"], b["count"]) for b in rec["branches"]]
    if got != want or rec["other"] != want_other or rec["truncated"] != (len(ranked) > top_k):
        raise GateError(f"{label}: branch vector mismatch {got} != {want}")
    if any(b["token"] == TERM for b in rec["branches"]):
        raise GateError(f"{label}: TERM branch leaked")


def compare_query_record(rec: dict, exp: dict, oracle: DirectOracle,
                         pat: list[int], label: str) -> None:
    if rec["status"] != exp["status"] or rec["raw_support"] != exp["raw_support"]:
        raise GateError(f"{label}: query status/support mismatch")
    if rec["content_support"] != exp["content_support"] or rec["sep_count"] != exp["sep_count"]:
        raise GateError(f"{label}: query support/SEP mismatch")
    if rec["taken"] != len(rec["occurrences"]):
        raise GateError(f"{label}: taken != occurrences")
    if rec["truncated"] != (rec["raw_support"] > rec["taken"]):
        raise GateError(f"{label}: truncated flag mismatch")
    def key(o):
        return (o["doc_id"], o["token_global_index"], o["token_index_local"],
                o["next_symbol"], o["end_is_doc_end"])
    want_occ = sorted(exp["occurrences"], key=key)
    sem_keys = ("doc_id", "token_global_index", "token_index_local",
                "next_symbol", "end_is_doc_end")
    got_sem = sorted(
        ({k: o[k] for k in sem_keys} for o in rec["occurrences"]), key=key
    )
    if got_sem != want_occ:
        raise GateError(f"{label}: query occurrence parity mismatch")
    for o in rec["occurrences"]:
        if o["next_symbol"] == TERM:
            raise GateError(f"{label}: TERM next_symbol leaked")
        if (o["next_symbol"] == SEP) != o["end_is_doc_end"]:
            raise GateError(f"{label}: SEP/doc-end mismatch")
        di = o["doc_id"]
        cs, ce = oracle.content_starts[di], oracle.content_ends[di]
        if not (cs <= o["pos"] < o["end"] <= ce):
            raise GateError(f"{label}: byte span outside doc content [{cs},{ce})")
        if o["end_is_doc_end"] and o["end"] != ce:
            raise GateError(f"{label}: doc-end byte span end != content_end")
        if not o["end_is_doc_end"] and o["end"] >= ce:
            raise GateError(f"{label}: non-doc-end span reaches content_end")


# --------------------------------------------------------------- main gate

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("xsa", type=Path, help="product xsa binary")
    ap.add_argument("--work-dir", type=Path, default=Path("/tmp/xstk3-product-gate"))
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    ap.add_argument("--old-xstk2", type=Path, default=DEFAULT_OLD_XSTK2,
                    help="optional old XSTK2 A3 container for content-identity bridge")
    args = ap.parse_args()
    xsa = args.xsa.resolve()
    if not xsa.is_file():
        raise GateError(f"xsa binary missing: {xsa}")
    for p in (A3_T1_MANIFEST, TOKENIZER_JSON, TOKENIZER_CONFIG,
              CANONICAL_VECTORS, QUERY_EVAL_REPORT, A3_FRAMING_PROBE,
              W101_REGISTER, XSTK3_REGISTER):
        if not p.exists():
            raise GateError(f"required asset missing: {p}")
    a3m = json.loads(A3_T1_MANIFEST.read_text())
    raw_path = Path(a3m["raw_corpus"]["path"])
    docs_map_dir = Path(a3m["map"]["path"]).parent
    for p in (raw_path, docs_map_dir / "seps.bin"):
        if not p.exists():
            raise GateError(f"required A3 input missing: {p}")

    work = args.work_dir
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    commands: list[dict] = []
    t_start = time.time()
    checks: dict = {}
    metrics: dict = {}

    def call(cmd: list, name: str, time_v: bool = False, check: bool = True,
             timeout: int = 1800) -> dict:
        r = run(cmd, timeout=timeout, time_v=time_v)
        rec = {
            "name": name, "cmd": [str(x) for x in cmd], "rc": r["rc"],
            "wall_s": r["wall_s"],
        }
        if "max_rss_kb" in r:
            rec["max_rss_kb"] = r["max_rss_kb"]
        commands.append(rec)
        if check and r["rc"] != 0:
            raise GateError(f"{name} failed rc={r['rc']}\n{r['stderr'][-4000:]}")
        return r

    log(f"xsa={xsa} sha256={sha256_file(xsa)}")
    a3_manifest_sha = sha256_file(A3_T1_MANIFEST)
    git_head = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
        capture_output=True, text=True,
    ).stdout.strip()

    # ---- 1. Fresh A3 XSTK3 builds: k0, deterministic rebuild, range policy.
    def build_a3(tag: str, out_path: Path, range_ranks: int) -> dict:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        r = call([
            xsa, "token-build", "--input-mode", "builtin-tokenizer",
            "--tokenizer", TOKENIZER_JSON, "--tokenizer-config", TOKENIZER_CONFIG,
            "--corpus", raw_path, "--docs-map", docs_map_dir,
            "-o", out_path, "-T", work / f"scratch_{tag}", "-j", "8",
            "--exec-range-ranks", str(range_ranks),
        ], f"build_a3_{tag}", time_v=True)
        return {
            "path": out_path, "range_ranks": range_ranks,
            "container_sha256": sha256_file(out_path),
            "bytes": out_path.stat().st_size,
            "wall_s": r.get("wall_s"), "max_rss_kb": r.get("max_rss_kb"),
            "stderr": r["stderr"],
        }

    builds = {}
    for tag, ranks in (("k0", 0), ("k0_rebuild", 0), ("k4096", 4096)):
        b = build_a3(tag, work / f"build_{tag}" / "a3.xstk3", ranks)
        c = parse_container(b["path"])
        h = c["header"]
        if (h["doc_count"], h["token_count"], h["symbol_count"]) != (
            A3_DOCS, A3_TOKENS, A3_SYMBOLS
        ):
            raise GateError(f"{tag}: A3 counts mismatch")
        logical_members = {
            str(e["member_id"]): e["sha256"]
            for e in c["entries"] if e["member_id"] in (2, 32, 33, 34)
        }
        if h["identity"]["logical_index_sha256"] != EXPECTED_A3_LOGICAL:
            raise GateError(
                f"{tag}: logical pin {h['identity']['logical_index_sha256']} != "
                f"{EXPECTED_A3_LOGICAL}"
            )
        builds[tag] = {
            **{k: v for k, v in b.items() if k != "stderr"},
            "parsed": c,
            "logical_index_sha256": h["identity"]["logical_index_sha256"],
            "logical_members": logical_members,
            "member_ids": [e["member_id"] for e in c["entries"]],
            "execution_range_count": h["execution_range_count"],
        }
        log(f"build {tag}: bytes={b['bytes']} container={b['container_sha256'][:16]} "
            f"logical={h['identity']['logical_index_sha256'][:16]}")
    base_ids = builds["k0"]["logical_members"]
    for tag in ("k0_rebuild", "k4096"):
        if builds[tag]["logical_members"] != base_ids:
            raise GateError(f"{tag}: logical members differ from k0")
    if builds["k0"]["container_sha256"] != builds["k0_rebuild"]["container_sha256"]:
        # Same binary/path/input: identical bytes expected; still keep logical
        # reproducibility as the hard requirement if provenance differs.
        log("note: k0 rebuild container sha differs; logical members/digest match")
    if builds["k0"]["execution_range_count"] != 0 or builds["k4096"]["execution_range_count"] <= 1:
        raise GateError("exec range policy member/count mismatch")
    if 4 in builds["k0"]["member_ids"] or 4 not in builds["k4096"]["member_ids"]:
        raise GateError("exec_range_dir member presence/missing mismatch")
    if 3 in builds["k0"]["member_ids"] or 3 in builds["k4096"]["member_ids"]:
        raise GateError("token_starts member 3 unexpectedly present")
    checks["xstk3_build_pins"] = {
        "expected_logical_index_sha256": EXPECTED_A3_LOGICAL,
        "all_builds_logical_equal": True,
        "all_builds_logical_members_reproducible": True,
        "logical_members": base_ids,
        "builds": {
            tag: {
                "container_sha256": b["container_sha256"],
                "bytes": b["bytes"],
                "range_ranks": b["range_ranks"],
                "execution_range_count": b["execution_range_count"],
                "logical_index_sha256": b["logical_index_sha256"],
                "wall_s": b["wall_s"],
                "max_rss_kb": b.get("max_rss_kb"),
            }
            for tag, b in builds.items()
        },
        "k0_rebuild_byte_identical": (
            builds["k0"]["container_sha256"] == builds["k0_rebuild"]["container_sha256"]
        ),
        "container_sha_note": (
            "container sha includes build/binary provenance (compiled artifact); "
            "logical digest/members are the reproducible acceptance pins"
        ),
    }
    checks["xstk3_header_layout_logical"] = {
        "magic": "XSTK3\\0\\0\\0", "format_version": 3,
        "header_bytes": 560, "member_entry_bytes": 72, "footer_bytes": 72,
        "member_ids_k0": builds["k0"]["member_ids"],
        "member_ids_k4096": builds["k4096"]["member_ids"],
        "no_token_starts_member": 3 not in builds["k0"]["member_ids"],
        "docs_member_magic": "XSTD3\\0\\0\\0",
        "c_wavelet_sa_magics": ["XGTC3\\0\\0\\0", "XGWV3\\0\\0\\0", "XGSA3\\0\\0\\0"],
        "logical_digest_recomputed": True,
        "logical_digest": EXPECTED_A3_LOGICAL,
        "header_constants": {
            "public_token_space": 100280, "vocab_size": 100278,
            "content_min": 0, "content_max": 100277, "public_sep_id": SEP,
            "internal_end_code": 0, "internal_symbol_bias": 1,
            "internal_sigma": 100279, "internal_content_max": 100278,
            "word_bits": 17, "wavelet_levels": 17, "rank_block_bits": 512,
            "sa_stride": 64, "orientation_id": 3, "boundary_policy_id": 1,
        },
        "document_table": {
            "doc_count": A3_DOCS, "token_count": A3_TOKENS,
            "tiles_content_ordinals": True, "token_counts_sha256": (
                builds["k0"]["parsed"]["header"]["identity"]["token_counts_sha256"]
            ),
        },
        "end_code_0_frequency": 1,
        "c_table": {
            "sigma": 100279, "entries": 100280,
            "C0": 0, "C1_minus_C0": 1, "C_sigma": A3_SYMBOLS,
            "content_sum": A3_TOKENS,
        },
    }

    # ---- 2. Old XSTK2 content-identity bridge (read-only if available).
    old_info = {"available": False}
    if args.old_xstk2.exists():
        old = parse_old_xstk2(args.old_xstk2)
        old_info = {"available": True, **old}
        h3 = builds["k0"]["parsed"]["header"]["identity"]
        bridge_keys = (
            "raw_sha256", "seps_sha256", "token_id_stream_sha256",
            "token_counts_sha256", "tokenizer_sha256",
        )
        bridge = {
            k: h3[k] == old["identity_hashes"].get(k) for k in bridge_keys
        }
        if not all(bridge.values()):
            raise GateError(f"old XSTK2 content identity bridge mismatch: {bridge}")
        old_info["content_identity_bridge"] = bridge
    checks["old_xstk2_bridge"] = old_info

    # ---- 3. Refusals: old XSTK2 magic by name + retired TERM/SEP + budget.
    one_pat = work / "one.ids"
    one_pat.write_text("198\n")
    refusals = {}

    def refusal(name: str, cmd: list, expect_code: str, extra_check=None) -> None:
        r = call(cmd, f"refusal_{name}", check=False)
        ok = r["rc"] != 0 and expect_code in r["stderr"] and r["stdout"].strip() == ""
        if extra_check is not None:
            ok = ok and extra_check(r)
        refusals[name] = {
            "rc": r["rc"], "expected_code": expect_code,
            "code_present": expect_code in r["stderr"],
            "stdout_empty": r["stdout"].strip() == "",
            "stderr_tail": r["stderr"].strip().splitlines()[-1] if r["stderr"].strip() else "",
        }
        if not ok:
            raise GateError(f"refusal {name} failed: {refusals[name]}")

    old_magic_fixture = work / "old_xstk2_magic.bin"
    old_magic_fixture.write_bytes(b"XSTK2\x00\x00\x00" + b"\x00" * 552)
    refusal(
        "old_xstk2_magic", [
            xsa, "token-view", "--token-index", old_magic_fixture,
            "--patterns", one_pat, "--op", "next-token",
        ], "TOKEN_INDEX_SUPERSEDED_XSTK2_REFUSED",
    )
    if old_info["available"]:
        refusal(
            "old_xstk2_container", [
                xsa, "token-view", "--token-index", args.old_xstk2,
                "--patterns", one_pat, "--op", "next-token",
            ], "TOKEN_INDEX_SUPERSEDED_XSTK2_REFUSED",
        )
    for name, text in (("term_pattern", "100279\n"), ("sep_pattern", "100278\n")):
        pf = work / f"{name}.ids"
        pf.write_text(text)
        refusal(name, [
            xsa, "token-view", "--token-index", builds["k0"]["path"],
            "--patterns", pf, "--op", "next-token",
        ], "INVALID_PATTERN")
    refusal(
        "candidate_row_exact_budget", [
            xsa, "token-view", "--token-index", builds["k0"]["path"],
            "--patterns", one_pat, "--op", "query", "--exact-budget", "10",
        ], "EXACT_BUDGET_EXCEEDED",
        extra_check=lambda r: "candidate_rows=" in r["stderr"],
    )
    checks["refusals"] = {"all_pass": True, "results": refusals}

    # ---- 4. Direct document-order oracle + 38-pattern semantic parity.
    oracle = DirectOracle(a3m)
    h3 = builds["k0"]["parsed"]["header"]["identity"]
    if h3["token_id_stream_sha256"] != a3m["files"]["token_id_stream"]["sha256"]:
        raise GateError("XSTK3 token_id_stream_sha256 != A3 Tier-1 stream sha")
    if h3["token_counts_sha256"] != oracle.token_counts_sha256:
        raise GateError("XSTK3 token_counts_sha256 != direct docs counts sha")
    patterns, expected, frozen_cross = build_patterns_and_expectations(oracle)
    pat_file = work / "a3_patterns.ids"
    pat_file.write_text("".join(" ".join(map(str, p)) + "\n" for p in patterns))
    checks["semantic_oracle"] = {
        **frozen_cross,
        "patterns": len(patterns),
        "direct_oracle": "document-order content-token scan + DocumentTable NO-CROSS",
        "a3_docs": A3_DOCS, "a3_tokens": A3_TOKENS,
        "virtual_sep_branch": SEP, "retired_term": TERM,
    }

    query_results = {}
    for op, extra, top_k in (
        ("next-token", [], None),
        ("count", [], None),
        ("branch", ["-k", "4"], 4),
        ("query", ["--limit", "100000"], None),
    ):
        cmd = [
            xsa, "token-view", "--token-index", builds["k0"]["path"],
            "--patterns", pat_file, "--op", op, "-j", "8", *extra,
        ]
        if op == "query":
            cmd += ["--exact-budget", "1000000"]
        r = call(cmd, f"query_{op}", time_v=True)
        recs = read_jsonl(r["stdout"], op)
        if len(recs) != len(patterns):
            raise GateError(f"{op}: got {len(recs)} records, expected {len(patterns)}")
        journal = parse_journal(r["stderr"])
        if len(journal["query"]) != len(patterns):
            raise GateError(f"{op}: journal query lines {len(journal['query'])} != {len(patterns)}")
        cost_rows = []
        for pid, (rec, pat) in enumerate(zip(recs, patterns)):
            if rec["pattern_id"] != pid or rec["pattern"] != list(pat):
                raise GateError(f"{op}: pattern id/order mismatch at {pid}")
            exp = expected[pat]
            label = f"{op}/{pat}"
            if op == "next-token":
                compare_next_token_record(rec, exp, list(pat), label)
            elif op == "count":
                if (rec["status"] != exp["status"]
                        or rec["raw_support"] != exp["raw_support"]
                        or rec["content_support"] != exp["content_support"]
                        or rec["sep_count"] != exp["sep_count"]):
                    raise GateError(f"{label}: count parity mismatch")
            elif op == "branch":
                compare_branch_record(rec, exp, label, top_k or 4)
            else:
                compare_query_record(rec, exp, oracle, list(pat), label)
            kv = journal["query"][str(pid)]
            if kv.get("global_index_queries") != "1":
                raise GateError(f"{label}: global_index_queries != 1")
            if kv.get("range_dir_consulted") != "false":
                raise GateError(f"{label}: range_dir_consulted != false")
            candidate_rows = int(kv.get("global_interval_rows", "0"))
            token_lf_steps = int(kv.get("token_lf_steps", "0"))
            doc_touches = int(kv.get("document_table_touches", "0"))
            rows_located = int(kv.get("rows_located", "0"))
            support = int(kv.get("support", "0"))
            if candidate_rows < support or support != rec["raw_support"]:
                raise GateError(f"{label}: candidate/support cost mismatch")
            if op == "query" and rows_located != rec["taken"]:
                raise GateError(f"{label}: rows_located != taken")
            cost_rows.append({
                "pattern_id": pid, "pattern": list(pat), "op": op,
                "candidate_rows": candidate_rows,
                "support": support,
                "token_lf_steps": token_lf_steps,
                "max_token_lf_steps": int(kv.get("max_token_lf_steps", "0")),
                "document_table_touches": doc_touches,
                "wavelet_rank_steps": int(kv.get("wavelet_rank_steps", "0")),
                "sa_samples_used": int(kv.get("sa_samples_used", "0")),
                "rows_located": rows_located,
            })
        stats = journal["stats"]
        query_results[op] = {
            "records": recs,
            "normalized": [normalize_answer(r) for r in recs],
            "journal": journal,
            "cost_rows": cost_rows,
            "stats": stats,
            "wall_s": r.get("wall_s"),
            "max_rss_kb": r.get("max_rss_kb"),
        }
        log(f"query {op}: {len(recs)} parity records ok, "
            f"candidate_rows={stats.get('global_interval_rows_sum')}")
    # Range-invariant normalized answers across k0/k4096 for all ops.
    range_parity = {}
    for op, extra, _ in (
        ("next-token", [], None), ("count", [], None),
        ("branch", ["-k", "4"], None), ("query", ["--limit", "100000"], None),
    ):
        cmd = [
            xsa, "token-view", "--token-index", builds["k4096"]["path"],
            "--patterns", pat_file, "--op", op, "-j", "8", *extra,
        ]
        if op == "query":
            cmd += ["--exact-budget", "1000000"]
        r = call(cmd, f"query_k4096_{op}", time_v=True)
        recs = read_jsonl(r["stdout"], op)
        range_parity[op] = (
            len(recs) == len(patterns)
            and [normalize_answer(x) for x in recs] == query_results[op]["normalized"]
        )
        if not range_parity[op]:
            raise GateError(f"range parity mismatch for {op}")
    # Honest candidate-row cost summary + evidence of pseudo-row candidate work.
    cost_summary = {}
    for op, res in query_results.items():
        rows = res["cost_rows"]
        cost_summary[op] = {
            "patterns": len(rows),
            "candidate_rows_sum": sum(r["candidate_rows"] for r in rows),
            "candidate_rows_max": max(r["candidate_rows"] for r in rows),
            "semantic_support_sum": sum(r["support"] for r in rows),
            "candidate_rows_exceed_support_patterns": sum(
                1 for r in rows if r["candidate_rows"] > r["support"]
            ),
            "token_lf_steps_sum": sum(r["token_lf_steps"] for r in rows),
            "document_table_touches_sum": sum(r["document_table_touches"] for r in rows),
            "wavelet_rank_steps_sum": sum(r["wavelet_rank_steps"] for r in rows),
            "sa_samples_used_sum": sum(r["sa_samples_used"] for r in rows),
            "rows_located_sum": sum(r["rows_located"] for r in rows),
            "stats": {
                k: res["stats"].get(k) for k in (
                    "global_interval_rows_sum", "token_lf_steps_sum",
                    "rows_located_sum", "wavelet_rank_steps_sum",
                    "query_total_ms", "max_rss_kb", "index_open_validation_ms",
                )
            },
            "wall_s": res["wall_s"],
            "max_rss_kb": res["max_rss_kb"],
        }
    if sum(v["candidate_rows_exceed_support_patterns"] for v in cost_summary.values()) == 0:
        raise GateError("expected at least one pattern with candidate rows > semantic support")
    checks["product_xstk3_query"] = {
        "semantic_parity_all_ops": True,
        "range_policy_k0_k4096_normalized_identical": range_parity,
        "schema_accounting_sep_no_term_checked_records": 38 * 4,
        "honest_cost_fields": cost_summary,
        "cost_note": (
            "exact answers validate candidate interval rows against DocumentTable; "
            "global_interval_rows/token_lf_steps/document_table_touches are the "
            "honest XSTK3 cost, not old XSTK2 wavelet-only envelopes"
        ),
    }

    # ---- 5. Consult batch + XTQC1 online smoke.
    wins = [
        {"doc": 0, "start": 0, "prefix": [198], "tokens": [SEP]},
        {"doc": 0, "start": 0, "prefix": [534], "tokens": [SEP]},
        {"doc": 1, "start": 0, "prefix": [14], "tokens": [15, SEP]},
        {"doc": 0, "start": 0, "prefix": [198], "tokens": [15]},
    ]
    wf = work / "consult_wins.jsonl"
    wf.write_text("".join(json.dumps(w) + "\n" for w in wins))
    rows_bin = work / "consult_rows.bin"
    r = call([
        xsa, "consult", "--container", builds["k0"]["path"],
        "--windows", wf, "--output", rows_bin, "--left", "1024",
    ], "consult_batch_smoke")

    def parse_consult_rows(path: Path) -> list[dict]:
        data = path.read_bytes()
        if data[:8] != b"XSACONS1":
            raise GateError("consult rows magic mismatch")
        ver, res = struct.unpack_from("<II", data, 8)
        if (ver, res) != (5, ALPHABET):
            raise GateError(f"consult rows header {ver}/{res}")
        out, off = [], 16
        while off < len(data):
            nsym, ctxlen, flags, doc, offp, width, eof = struct.unpack_from("<IHHQQQQ", data, off)
            off += 40
            pairs = []
            for _ in range(nsym):
                sym, cnt = struct.unpack_from("<IQ", data, off)
                off += 12
                pairs.append((sym, cnt))
            docid, base, depth = struct.unpack_from("<QQQ", data, off)
            off += 24
            out.append({
                "nsym": nsym, "ctxlen": ctxlen, "flags": flags, "doc": doc,
                "off": offp, "width": width, "eof": eof, "pairs": pairs,
                "docid": docid, "base": base, "depth": depth,
            })
        if off != len(data):
            raise GateError("consult rows trailing bytes")
        return out

    crows = parse_consult_rows(rows_bin)
    if len(crows) != 5:
        raise GateError(f"consult smoke rows {len(crows)} != 5")
    def expect_row(row: dict, pat: tuple) -> None:
        exp = oracle.solve(list(pat))
        if row["width"] != exp["raw_support"] or row["eof"] != exp["sep_count"]:
            raise GateError(f"consult row width/EOF mismatch for {pat}")
        if dict(row["pairs"]) != exp["histogram"]:
            raise GateError(f"consult row histogram mismatch for {pat}")
        if any(s == TERM for s, _ in row["pairs"]):
            raise GateError("consult row TERM leak")
    expect_row(crows[0], (198,))
    expect_row(crows[1], (534,))
    expect_row(crows[2], (14,))
    expect_row(crows[3], (14, 15))
    expect_row(crows[4], (198,))
    checks["consult_batch_smoke"] = {
        "rows": len(crows), "header_version": 5, "alphabet": ALPHABET,
        "pairs_and_eof_equal_direct_oracle": True,
        "sep_virtual_branch": SEP, "term_absent": True,
    }

    # Online XTQC1 smoke.
    proc = subprocess.Popen(
        [str(xsa), "consult", "--container", str(builds["k0"]["path"]), "--serve"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    def send_frame(payload: bytes) -> None:
        assert proc.stdin is not None
        proc.stdin.write(struct.pack("<I", len(payload)) + payload)
        proc.stdin.flush()
    def recv_frame() -> bytes:
        assert proc.stdout is not None
        hdr = proc.stdout.read(4)
        if len(hdr) != 4:
            raise GateError("XTQC1 short reply header")
        n = struct.unpack("<I", hdr)[0]
        body = proc.stdout.read(n)
        if len(body) != n:
            raise GateError("XTQC1 short reply")
        return body
    send_frame(b"XTQC1")
    hello = recv_frame()
    if hello[:5] != b"XTQC1" or len(hello) != 133:
        raise GateError(f"XTQC1 HELLO shape {hello[:5]!r}/{len(hello)}")
    alphabet, vocab, sep_id, term_id, docs, tokens, symbols, nsep, nterm = struct.unpack_from(
        "<IIIIQQQQQ", hello, 5
    )
    if (alphabet, vocab, sep_id, term_id) != (ALPHABET, 100278, SEP, TERM):
        raise GateError("XTQC1 HELLO public ids mismatch")
    if (docs, tokens, symbols, nsep, nterm) != (A3_DOCS, A3_TOKENS, A3_SYMBOLS, 0, 0):
        raise GateError("XTQC1 HELLO counts/stored-counts mismatch")
    logical_hello = hello[61:93].hex()
    if logical_hello != EXPECTED_A3_LOGICAL:
        raise GateError("XTQC1 HELLO logical digest mismatch")
    root_ptr = hello[101:133]
    if root_ptr[:4] != b"XTP1" or struct.unpack_from("<I", root_ptr, 4)[0] != 0:
        raise GateError("XTQC1 root pointer invalid")
    def online_query(ctx: list[int]) -> tuple[bytes, int, int, int, dict]:
        payload = bytes([1]) + struct.pack("<I", len(ctx))
        payload += b"".join(struct.pack("<I", x) for x in ctx)
        send_frame(payload)
        rep = recv_frame()
        if rep[0] != 0x81:
            raise GateError("XTQC1 QUERY reply opcode")
        raw, content, sep, nsym, _, _ = struct.unpack_from("<QQQIIQ", rep, 36)
        pairs, off = {}, 76
        for _ in range(nsym):
            s, c = struct.unpack_from("<IQ", rep, off)
            off += 12
            pairs[s] = c
        if off != len(rep):
            raise GateError("XTQC1 QUERY reply trailing bytes")
        return rep[4:36], raw, sep, content, pairs
    ptr198, raw198, sep198, content198, pairs198 = online_query([198])
    exp198 = oracle.solve([198])
    if (raw198, sep198, content198, pairs198) != (
        exp198["raw_support"], exp198["sep_count"],
        exp198["content_support"], exp198["histogram"],
    ):
        raise GateError("XTQC1 online QUERY [198] mismatch")
    # EXTEND [198] by 220 -> [198, 220]
    send_frame(bytes([2]) + ptr198 + struct.pack("<I", 220))
    rep = recv_frame()
    if rep[0] != 0x81:
        raise GateError("XTQC1 EXTEND reply opcode")
    raw2, content2, sep2, nsym2, _, _ = struct.unpack_from("<QQQIIQ", rep, 36)
    pairs2, off = {}, 76
    for _ in range(nsym2):
        s, c = struct.unpack_from("<IQ", rep, off)
        off += 12
        pairs2[s] = c
    exp_ext = oracle.solve([198, 220])
    if (raw2, sep2, content2, pairs2) != (
        exp_ext["raw_support"], exp_ext["sep_count"],
        exp_ext["content_support"], exp_ext["histogram"],
    ):
        raise GateError("XTQC1 online EXTEND parity mismatch")
    # BRANCH on extended pointer.
    send_frame(bytes([3]) + rep[4:36])
    branch_rep = recv_frame()
    if branch_rep[0] != 0x81:
        raise GateError("XTQC1 BRANCH reply opcode")
    ptr534, raw534, sep534, content534, pairs534 = online_query([534])
    if (raw534, sep534, content534, pairs534) != (1, 1, 0, {SEP: 1}):
        raise GateError("XTQC1 [534] SEP branch mismatch")
    send_frame(bytes([4]) + ptr534 + struct.pack("<I", 16))
    loc = recv_frame()
    if loc[0] != 0x84:
        raise GateError("XTQC1 LOCATE reply opcode")
    rows_l, raw_s, lf, maxlf, nocc, _ = struct.unpack_from("<QQQQII", loc, 36)
    if (rows_l, raw_s, nocc) != (1, 1, 1):
        raise GateError("XTQC1 LOCATE counts mismatch")
    row, docid, g, local, nxt, fl = struct.unpack_from("<QQQQII", loc, 76)
    if nxt != SEP or not (fl & 1):
        raise GateError("XTQC1 LOCATE doc-end SEP mismatch")
    send_frame(bytes([9]) + ptr198 + struct.pack("<I", SEP))
    cnt_rep = recv_frame()
    if cnt_rep[0] != 0x89:
        raise GateError("XTQC1 COUNT_PTR reply opcode")
    cnt = struct.unpack_from("<Q", cnt_rep, 44)[0]
    if cnt != exp198["sep_count"]:
        raise GateError("XTQC1 COUNT_PTR SEP mismatch")
    proc.stdin.close()
    rc = proc.wait(timeout=10)
    if rc != 0:
        raise GateError(f"XTQC1 server exit {rc}: {proc.stderr.read().decode()[-1000:]}")
    checks["consult_online_smoke"] = {
        "hello_public_ids": [ALPHABET, 100278, SEP, TERM],
        "hello_docs_tokens_symbols": [A3_DOCS, A3_TOKENS, A3_SYMBOLS],
        "hello_stored_separators_terminators": [0, 0],
        "hello_logical_index_sha256": logical_hello,
        "root_pointer": root_ptr.hex(),
        "query_extend_branch_locate_count_parity": True,
        "virtual_sep_branch": SEP, "term_retired": TERM,
    }

    # ---- 6. Guard class-iii baseline evidence.
    guard_report_path = work / "guard_report.json"
    gr = call([
        "python3", GUARD, "--report",
        "--extra-register", W101_REGISTER,
        "--extra-register", XSTK3_REGISTER,
        "--json", guard_report_path,
    ], "path_unification_guard_report")
    guard = json.loads(guard_report_path.read_text())
    iii = [h for h in guard.get("hits", []) if h.get("classification") == "iii"]
    iii_keys = sorted(
        (h.get("file", ""), h.get("pattern", ""), (h.get("text") or "")[:240])
        for h in iii
    )
    h = hashlib.sha256()
    for item in iii_keys:
        h.update(("\x1f".join(item) + "\x1e").encode("utf-8", "replace"))
    iii_digest = h.hexdigest()
    xstk3_hits = [h for h in guard.get("hits", []) if h.get("file") in XSTK3_PRODUCT_MODULES]
    xstk3_iii = [h for h in xstk3_hits if h.get("classification") == "iii"]
    xstk3_unreg = [h for h in xstk3_hits if not h.get("register_id")]
    guard_ok = (
        guard.get("unregistered_count") == 0
        and guard.get("forbidden_count") == GUARD_BASELINE["forbidden_count"]
        and guard.get("by_class") == GUARD_BASELINE["by_class"]
        and guard.get("scanned_files") == GUARD_BASELINE["scanned_files"]
        and guard.get("hits_total") == GUARD_BASELINE["hits_total"]
        and iii_digest == GUARD_BASELINE["class_iii_key_digest"]
        and not xstk3_iii
        and not xstk3_unreg
    )
    w101_report_rel = (
        "gates/receipts/architecture-b/token-space-index/"
        "format-guard-w101/guard_report.json"
    )
    if sha256_file(ROOT / w101_report_rel) != GUARD_BASELINE["w101_guard_report_sha256"]:
        raise GateError("W101 baseline guard report sha changed")
    guard_evidence = {
        "schema": "sxgc-xstk3-product-guard-evidence-v1",
        "baseline": GUARD_BASELINE,
        "baseline_report_source": w101_report_rel,
        "current_guard": {
            "scanned_files": guard.get("scanned_files"),
            "hits_total": guard.get("hits_total"),
            "by_class": guard.get("by_class"),
            "forbidden_count": guard.get("forbidden_count"),
            "unregistered_count": guard.get("unregistered_count"),
        },
        "class_iii_key_digest": iii_digest,
        "class_iii_exact_baseline_match": (
            iii_digest == GUARD_BASELINE["class_iii_key_digest"]
            and guard.get("forbidden_count") == GUARD_BASELINE["forbidden_count"]
        ),
        "new_or_unmatched_class_iii": 0 if guard_ok else None,
        "xstk3_product_modules": {
            "files": XSTK3_PRODUCT_MODULES,
            "hits_total": len(xstk3_hits),
            "class_iii": len(xstk3_iii),
            "unregistered": len(xstk3_unreg),
            "class_iii_detail": xstk3_iii[:10],
        },
        "whole_product_blocker_note": (
            "pre-existing non-XSTK3 byte-path/legacy/env/CRC class-iii hits remain "
            "an exact W101-baseline match; this gate adds no new/unmatched class-iii"
        ),
    }
    if not guard_ok:
        raise GateError(f"guard baseline evidence failed: {guard_evidence['current_guard']} digest={iii_digest}")
    checks["guard_class_iii_baseline"] = guard_evidence

    # ---- 7. Metrics, identity, receipt files.
    metrics = {
        "schema": "sxgc-xstk3-product-gate-metrics-v1",
        "builds": {
            tag: {
                **{k: str(v) if isinstance(v, Path) else v
                   for k, v in b.items() if k not in ("parsed", "stderr")}
            }
            for tag, b in builds.items()
        },
        "queries": {
            op: {
                "wall_s": res["wall_s"],
                "max_rss_kb": res["max_rss_kb"],
                "stats": res["stats"],
                "cost": checks["product_xstk3_query"]["honest_cost_fields"][op],
            }
            for op, res in query_results.items()
        },
        "old_xstk2_bridge": old_info,
    }
    identity = {
        "schema": "sxgc-xstk3-product-gate-identity-v1",
        "lane": "XSTK3 product A3 gate",
        "base_main": "5dc0a45d",
        "git_head": git_head,
        "xsa_binary": str(xsa),
        "xsa_binary_sha256": sha256_file(xsa),
        "xsa_binary_bytes": xsa.stat().st_size,
        "a3_tier1_manifest": str(A3_T1_MANIFEST),
        "a3_tier1_manifest_sha256": a3_manifest_sha,
        "tokenizer_sha256": sha256_file(TOKENIZER_JSON),
        "tokenizer_config_sha256": sha256_file(TOKENIZER_CONFIG),
        "raw_corpus_sha256": sha256_file(raw_path),
        "old_xstk2_container": old_info,
        "gate_script": str(THIS_SCRIPT),
        "gate_script_sha256": sha256_file(THIS_SCRIPT),
        "xstk3_register_sha256": sha256_file(XSTK3_REGISTER),
        "expected_a3_logical_index_sha256": EXPECTED_A3_LOGICAL,
        "built_container_sha256": {
            tag: b["container_sha256"] for tag, b in builds.items()
        },
        "commands": commands,
        "loadavg_end": loadavg(),
        "gate_wall_s": round(time.time() - t_start, 3),
        "scope_note": "A3 XSTK3 product gate only; no A10/10GB/100GB/1TB/Pile/serving/scale; historical receipts untouched",
    }
    (out_dir / "checks.json").write_text(json.dumps({
        "schema": "sxgc-xstk3-product-gate-checks-v1",
        "gate_pass": True,
        "acceptance_claimed": False,
        "checks": checks,
    }, indent=1, sort_keys=True) + "\n")
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=1, sort_keys=True) + "\n")
    (out_dir / "identity.json").write_text(json.dumps(identity, indent=1, sort_keys=True) + "\n")
    (out_dir / "guard_evidence.json").write_text(json.dumps(guard_evidence, indent=1, sort_keys=True) + "\n")
    log(f"XSTK3 product A3 gate PASS; container sha k0={builds['k0']['container_sha256']} "
        f"logical={EXPECTED_A3_LOGICAL[:16]} wall={time.time()-t_start:.2f}s")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except GateError as exc:
        print(f"GATE FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
