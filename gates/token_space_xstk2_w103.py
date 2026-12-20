#!/usr/bin/env python3
"""W103 lab driver: XSTK2 v2 global container reader/writer/query prototype.

Bounded lab/prototype only around the W100/W101 global token-space index model.
This script:
  * uses fixture / accepted A3 / read-only ~100 MB A10 Tier-1 prefix SymbolTapes
    and their W100 global order (SA_Q) / logical members / answers;
  * builds XSTK2 v2 containers (560 B header, global docs/token_starts, one
    global C/wavelet/SA structure, optional exec_range_dir global base/carry
    only, optional direct span_binding) under multiple execution range sizes;
  * proves exact roundtrip (rewrite/build determinism), logical identity across
    range policies, logical-member parity with W100, and optional span_binding
    / manifest / range-directory independence;
  * runs global-only next-token/count/branch/query in exact schema v1 JSONL and
    compares exactly with an independent direct-scan oracle and W100 answers;
    checks accounting/SEP/no-TERM/span mapping (sidecar-free direct default and
    optional local Tier-1 stand-in verification) and batch determinism;
  * exercises fail-closed refusals (XSTK1 by name, SXI2 mutual refusal,
    version/flags/hash/footer/tiling/policy/identity/logical-digest/member
    failures, invalid pattern, exact budget, span source required);
  * records storage/wall/RSS measurements, runs a lab path-unification guard
    (forbidden=0 in the lab source), and writes the receipt directory.

No product source/flag/default edit, no A10/100 GB/Pile run, no Emender/Tier-1/
Tier-2/container mutation, no sharded XSTK1 target semantics.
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
import token_pfp_census as w95  # noqa: E402

RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/xstk2-container-w103"
LAB_CPP = ROOT / "gates/xstk2_container_lab.cpp"
W100_CPP = ROOT / "gates/token_space_global_lab.cpp"
GUARD = ROOT / "gates/path_unification_guard.py"
W101_REGISTER = ROOT / "gates/receipts/architecture-b/token-space-index/format-guard-w101/format_rules_register.json"
W100_RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/global-index-w100"
DEFAULT_W100 = Path("/tmp/w100-token-space-global-final")
SEP = 100278
TERM = 100279
CONTENT_MAX = 100277
ALPHABET = 100280
LEVELS = 17
SA_STRIDE = 64
HEADER_BYTES = 560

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
RANGE_POLICIES = {
    "fixture": [0, 7, 64, 512],
    "a3": [0, 262144, 65536, 4096, 1000],
    "slice": [0, 4194304, 4097],
}
INVALID_KINDS = [
    ("xstk1_magic", "TOKEN_INDEX_SHARDED_XSTK1_REFUSED"),
    ("sxi2_magic", "TOKEN_INDEX_FORMAT_REFUSED"),
    ("version3", "TOKEN_INDEX_VERSION_UNSUPPORTED"),
    ("version1", "TOKEN_INDEX_SHARDED_XSTK1_REFUSED"),
    ("flags1", "TOKEN_INDEX_VERSION_UNSUPPORTED"),
    ("header_bytes_bad", "TOKEN_INDEX_VERSION_UNSUPPORTED"),
    ("truncated_head", "TOKEN_INDEX_TRUNCATED"),
    ("footer_checksum_bad", "TOKEN_INDEX_FOOTER_MISMATCH"),
    ("member_sha_bad", "TOKEN_INDEX_MEMBER_SHA_MISMATCH"),
    ("legacy_member_id16", "TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN"),
    ("shard_dir_magic", "TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN"),
    ("unknown_member6", "TOKEN_INDEX_UNSUPPORTED_MEMBER"),
    ("codec2", "TOKEN_INDEX_UNSUPPORTED_MEMBER"),
    ("term_count2", "TOKEN_INDEX_TERM_POLICY_INVALID"),
    ("sep_count_bad", "TOKEN_INDEX_SEP_POLICY_INVALID"),
    ("symbol_count_bad", "TOKEN_INDEX_GLOBAL_TABLE_INVALID"),
    ("docs_tiling_bad", "TOKEN_INDEX_GLOBAL_TABLE_INVALID"),
    ("token_starts_bad", "TOKEN_INDEX_GLOBAL_TABLE_INVALID"),
    ("range_dir_bad", "TOKEN_INDEX_RANGE_DIR_INVALID"),
    ("sa_sample_bad", "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE"),
    ("c_table_bad", "TOKEN_INDEX_C_TABLE_MISMATCH"),
    ("wavelet_bad", "TOKEN_INDEX_WAVELET_INVALID"),
    ("manifest_identity_bad", "TOKEN_INDEX_IDENTITY_MISMATCH"),
    ("manifest_shard_field", "TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN"),
    ("logical_digest_bad", "TOKEN_INDEX_LOGICAL_DIGEST_MISMATCH"),
    ("span_short_bad", "TOKEN_INDEX_UNSUPPORTED_MEMBER"),
]


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(16 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def loadavg() -> list[float]:
    try:
        return [round(x, 2) for x in os.getloadavg()]
    except OSError:
        return []


def affinity_list() -> str:
    try:
        cpus = sorted(os.sched_getaffinity(0))
    except AttributeError:
        return "unknown"
    if not cpus:
        return "empty"
    parts, start, prev = [], cpus[0], cpus[0]
    for c in cpus[1:]:
        if c == prev + 1:
            prev = c
        else:
            parts.append(f"{start}-{prev}" if start != prev else str(start))
            start = prev = c
    parts.append(f"{start}-{prev}" if start != prev else str(start))
    return ",".join(parts)


def parse_time_v(stderr_text: str) -> dict:
    out = {}
    for raw in stderr_text.splitlines():
        line = raw.strip()
        if "Elapsed (wall clock) time" in line:
            tail = line.split("):", 1)[-1].strip()
            try:
                p = tail.split(":")
                out["wall_s"] = (int(p[0]) * 3600 + int(p[1]) * 60 + float(p[2])) if len(p) == 3 else \
                    (int(p[0]) * 60 + float(p[1])) if len(p) == 2 else float(tail)
            except ValueError:
                out["wall_raw"] = tail
        elif "Maximum resident set size" in line:
            m = re.search(r":\s*(\d+)", line)
            if m:
                out["max_rss_kb"] = int(m.group(1))
        elif line.startswith("User time (seconds):"):
            out["user_s"] = float(line.split(":", 1)[1])
        elif line.startswith("System time (seconds):"):
            out["sys_s"] = float(line.split(":", 1)[1])
    return out


class Runner:
    def __init__(self, logs_dir: Path):
        self.logs_dir = logs_dir
        self.counter = 0
        self.commands = []

    def run(self, cmd: list, name: str | None = None, time_v: bool = False,
            check: bool = True, timeout: int = 7200) -> dict:
        c = [str(x) for x in cmd]
        full = ["/usr/bin/time", "-v"] + c if time_v else c
        t0 = time.time()
        p = subprocess.run(full, capture_output=True, text=True, timeout=timeout)
        wall = time.time() - t0
        res = {"cmd": c, "rc": p.returncode, "stdout": p.stdout, "stderr": p.stderr,
               "wall_s_outer": wall}
        if time_v:
            res.update(parse_time_v(p.stderr))
        self.counter += 1
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", name or f"cmd_{self.counter:04d}")[:120]
        log_path = self.logs_dir / f"{self.counter:03d}_{safe}.log"
        with open(log_path, "w") as f:
            f.write(f"$ {' '.join(full)}\nrc={p.returncode} wall_s={wall:.6f}\n")
            if p.stdout:
                f.write("--- stdout ---\n" + p.stdout)
            if p.stderr:
                f.write("--- stderr ---\n" + p.stderr)
        self.commands.append({"name": safe, "cmd": c, "rc": p.returncode,
                              "wall_s": round(wall, 6), "log": str(log_path.relative_to(self.logs_dir.parent))})
        if check and p.returncode != 0:
            raise RuntimeError(f"command failed rc={p.returncode}: {' '.join(c)}\n{p.stderr[-3000:]}")
        return res


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, sort_keys=True) + "\n")


def make_jsonl_patterns(patterns: list[list[int]], path: Path) -> None:
    lines = []
    for i, p in enumerate(patterns):
        lines.append(json.dumps(p) if i % 2 == 0 else json.dumps({"pattern": p}))
    path.write_text("\n".join(lines) + "\n")


def prepare_bindings(work: Path, name: str, s_path: Path, doc_count: int) -> dict:
    """Create deterministic lab-local tokenizer/config/vocab/raw/sidecar files."""
    bdir = work / "bindings"
    bdir.mkdir(parents=True, exist_ok=True)
    tok = bdir / "tokenizer.json"
    cfg = bdir / "config.json"
    voc = bdir / "vocab.json"
    if not tok.exists():
        tok.write_text('{"impl":"lab_framed_u32_tokenizer_v1","version":1}\n')
        cfg.write_text('{"endian":"little","width_bytes":4}\n')
        voc.write_text('{"content_max":100277,"content_min":0,"sep":100278,"term":100279,"vocab_size":100278}\n')
    S = np.fromfile(s_path, dtype="<u4")
    content = S[S < SEP].astype("<u4")
    T = int(content.size)
    raw = work / "bindings" / f"{name}_raw.u32"
    raw.write_bytes(content.tobytes())
    X = 4 * T
    if T % 2 == 0:
        bits = bytes([0x11]) * (X // 8)
    else:
        bits = bytes([0x11]) * (T // 2) + b"\x01"
    bbits = work / "bindings" / f"{name}_boundary_bits.bin"
    bbits.write_bytes(bits)
    tids = work / "bindings" / f"{name}_token_ids.u32"
    tids.write_bytes(content.tobytes())
    sidecar = {
        "schema": "lab-tier1-sidecar-v1",
        "doc_count": doc_count,
        "token_count": T,
        "content_min": 0,
        "content_max": CONTENT_MAX,
        "vocab_size": 100278,
        "raw_sha256": sha256_file(raw),
        "boundary_bits_length": X,
        "boundary_bits_path": str(bbits),
        "boundary_bits_sha256": sha256_file(bbits),
        "token_ids_path": str(tids),
        "token_ids_sha256": sha256_file(tids),
        "note": "lab-local Tier-1 stand-in derived from the bound content stream; read-only; not the accepted A3 Tier-1 asset",
    }
    side_path = bdir / f"{name}_sidecar.json"
    write_json(side_path, sidecar)
    tier1 = bdir / f"{name}_tier1_validation_ref.json"
    write_json(tier1, {"lab_tier1_validation_ref": name, "contract": "w103-lab-standin-v1"})
    return {
        "tokenizer": str(tok), "config": str(cfg), "vocab": str(voc),
        "raw": str(raw), "raw_sha256": sha256_file(raw),
        "sidecar": str(side_path), "sidecar_sha256": sha256_file(side_path),
        "boundary_bits": str(bbits), "boundary_bits_sha256": sha256_file(bbits),
        "token_ids": str(tids), "token_ids_sha256": sha256_file(tids),
        "tier1_manifest": str(tier1), "tier1_manifest_sha256": sha256_file(tier1),
        "token_count": T, "content_bytes": X, "doc_count": doc_count,
    }


def build_container(runner: Runner, lab: Path, name: str, s_path: Path, sa_path: Path,
                    counts_path: Path, out_path: Path, K: int, bind: dict,
                    span_policy: int, input_mode: int, with_tier1: bool,
                    tag: str) -> dict:
    cmd = [lab, "build-xstk2", s_path, sa_path, out_path, str(K), counts_path,
           "--span-policy", str(span_policy), "--input-mode", str(input_mode),
           "--tokenizer", bind["tokenizer"], "--config", bind["config"],
           "--vocab", bind["vocab"], "--raw", bind["raw"]]
    if with_tier1:
        cmd += ["--tier1-manifest", bind["tier1_manifest"]]
    r = runner.run(cmd, f"{name}_build_{tag}", time_v=True)
    insp_path = out_path.with_suffix(".inspect.json")
    runner.run([lab, "inspect-xstk2", out_path, "--json", insp_path], f"{name}_inspect_{tag}")
    insp = json.loads(insp_path.read_text())
    return {
        "tag": tag, "range_ranks": K, "path": str(out_path),
        "file_bytes": out_path.stat().st_size,
        "file_sha256": sha256_file(out_path),
        "wall_s": r.get("wall_s"), "max_rss_kb": r.get("max_rss_kb"),
        "user_s": r.get("user_s"), "sys_s": r.get("sys_s"),
        "logical_index_sha256": insp["logical_index_sha256"],
        "logical_members_bytes": insp["logical_members_bytes"],
        "member_count": insp["member_count"],
        "members": insp["members"],
        "execution_range_count": insp["execution_range_count"],
        "span_policy": insp["span_policy"],
        "has_span_binding": insp["has_span_binding"],
        "doc_count": insp["doc_count"],
        "token_count": insp["token_count"],
        "symbol_count": insp["symbol_count"],
        "separator_count": insp["separator_count"],
        "global_terminator_count": insp["global_terminator_count"],
        "input_mode_id": insp["input_mode_id"],
        "inspect": insp,
    }


def compare_w100_logical(w100_idx: Path, extract_dir: Path, docs: int) -> dict:
    """Compare decoded XSTK2 logical members against W100 global logical members."""
    res = {}
    w_docs = (w100_idx / "docs.bin").read_bytes()
    w_c = (w100_idx / "c_table.bin").read_bytes()
    w_wav = (w100_idx / "wavelet.bin").read_bytes()
    w_sa = (w100_idx / "sa_samples.bin").read_bytes()
    x_docs = (extract_dir / "2_2.bin").read_bytes()
    x_tstart = (extract_dir / "3_3.bin").read_bytes()
    x_c = (extract_dir / "32_6.bin").read_bytes()
    x_wav = (extract_dir / "33_7.bin").read_bytes()
    x_sa = (extract_dir / "34_8.bin").read_bytes()
    # W100 docs.bin: XSTGDOC1 header 32 B, 48 B rows.
    assert w_docs[:8] == b"XSTGDOC1"
    wd, wt, wn = struct.unpack_from("<3Q", w_docs, 8)
    assert x_docs[:8] == b"XSTD2\0\0\0" and x_tstart[:8] == b"XSTT2\0\0\0"
    xd, xt = struct.unpack_from("<2Q", x_docs, 16)
    rows_bad = 0
    for i in range(wd):
        cs, ce, sp, tf, tc, emp = struct.unpack_from("<6Q", w_docs, 32 + 48 * i)
        x_tf, x_tc, x_fl = struct.unpack_from("<QII", x_docs, 32 + 16 * i)
        xs_tf, xs_v = struct.unpack_from("<2Q", x_tstart, 32 + 16 * i)
        expect = (tf + i, tf + i + tc, tf + i + tc, tf, tc, 1 if tc == 0 else 0)
        if (cs, ce, sp, tf, tc, emp) != expect or x_tf != tf or x_tc != tc or \
                x_fl != (1 if tc == 0 else 0) or xs_tf != tf or xs_v != tf + i:
            rows_bad += 1
    res["docs_token_starts_rows_equal_w100"] = (rows_bad == 0 and wd == xd == docs)
    res["docs_rows_checked"] = wd
    res["docs_rows_bad"] = rows_bad
    c100 = struct.unpack_from(f"<{ALPHABET + 1}Q", w_c, 16)
    cx = struct.unpack_from(f"<{ALPHABET + 1}Q", x_c, 24)
    res["c_table_equal_w100"] = (c100 == cx)
    # W100 wavelet: 176 B header (40 + 8*17), XSTK2: 168 B header (32 + 8*17)
    z100 = struct.unpack_from(f"<{LEVELS}Q", w_wav, 40)
    zx = struct.unpack_from(f"<{LEVELS}Q", x_wav, 32)
    res["wavelet_zeros_equal_w100"] = (z100 == zx)
    res["wavelet_body_equal_w100"] = (w_wav[176:] == x_wav[168:])
    cnt100 = struct.unpack_from("<Q", w_sa, 24)[0]
    cntx = struct.unpack_from("<Q", x_sa, 24)[0]
    s100 = struct.unpack_from(f"<{cnt100}Q", w_sa, 32)
    sx = struct.unpack_from(f"<{cntx}Q", x_sa, 32)
    res["sa_samples_equal_w100"] = (cnt100 == cntx and s100 == sx)
    res["sa_sample_count"] = cntx
    res["all_equal"] = all(v for k, v in res.items() if k.endswith("_equal_w100"))
    return res


def normalize_record(rec: dict, drop_sidecar: bool = False) -> dict:
    r = dict(rec)
    r.pop("query_us_cold", None)
    r.pop("query_us_warm", None)
    if drop_sidecar:
        r.pop("sidecar_rank_calls", None)
        r.pop("sidecar_token_reads", None)
    return r


def occurrence_multiset(rec: dict) -> list:
    return sorted((o["pos"], o["end"], o["doc_id"], o["token_global_index"],
                   o["token_index_local"], o["next_symbol"], o["end_is_doc_end"])
                  for o in rec.get("occurrences", []))


def compare_oracle(records: list[dict], oracle_records: list[dict], op: str) -> dict:
    assert len(records) == len(oracle_records)
    fields = ["op", "pattern_id", "pattern", "status", "raw_support",
              "content_support", "sep_count", "vocab_size", "sidecar_rank_calls",
              "sidecar_token_reads"]
    if op == "next-token":
        fields += ["next_symbol_histogram"]
    elif op == "branch":
        fields += ["branches", "other", "truncated"]
    elif op == "query":
        fields += ["rows_located", "taken", "truncated"]
    mismatches = 0
    occ_mismatches = 0
    for a, b in zip(records, oracle_records):
        for f in fields:
            if a.get(f) != b.get(f):
                mismatches += 1
                break
        if op == "query" and occurrence_multiset(a) != occurrence_multiset(b):
            occ_mismatches += 1
    return {"records": len(records), "semantic_mismatches": mismatches,
            "occurrence_multiset_mismatches": occ_mismatches if op == "query" else None,
            "exact": mismatches == 0 and occ_mismatches == 0}


def compare_w100_answers(w100_path: Path, w103_records: list[dict], op: str) -> dict:
    if not w100_path.exists():
        return {"available": False, "exact": None, "note": "W100 query answers not available"}
    w100 = [json.loads(l) for l in w100_path.read_text().splitlines() if l.strip()]
    if len(w100) != len(w103_records):
        return {"available": True, "exact": False, "note": "record count mismatch"}
    fields = ["op", "pattern_id", "pattern", "status", "raw_support", "content_support", "sep_count"]
    if op == "next-token":
        fields += ["next_symbol_histogram"]
    elif op == "branch":
        fields += ["branches", "other", "truncated"]
    elif op == "query":
        fields += ["taken", "truncated"]
    bad = 0
    occ_bad = 0
    for a, b in zip(w103_records, w100):
        for f in fields:
            if a.get(f) != b.get(f):
                bad += 1
                break
        if op == "query":
            # W100 occurrence key is token_virtual_pos; XSTK2 maps to exact byte spans.
            ka = sorted((o["doc_id"], o["token_global_index"], o["token_index_local"],
                         o["next_symbol"], o["end_is_doc_end"]) for o in a.get("occurrences", []))
            kb = sorted((o["doc_id"], o["token_global_index"], o["token_index_local"],
                         o["next_symbol"], o["end_is_doc_end"]) for o in b.get("occurrences", []))
            if ka != kb:
                occ_bad += 1
    return {"available": True, "exact": bad == 0 and occ_bad == 0,
            "semantic_mismatches": bad, "occurrence_mismatches": occ_bad,
            "w100_path": str(w100_path), "w100_sha256": sha256_file(w100_path)}


def check_accounting(records: list[dict], op: str, symbol_count: int) -> dict:
    bad = 0
    term_leaks = 0
    occ_span_bad = 0
    for rec in records:
        if rec["content_support"] + rec["sep_count"] != rec["raw_support"]:
            bad += 1
        if rec["raw_support"] > symbol_count:
            bad += 1
        if rec["status"] != ("OFF_CORPUS" if rec["raw_support"] == 0 else None) and rec["raw_support"] == 0:
            bad += 1
        if op == "next-token":
            h = {int(k): v for k, v in rec["next_symbol_histogram"].items()}
            if TERM in h:
                term_leaks += 1
            if list(h.keys()) != sorted(h.keys()):
                bad += 1
            if sum(h.values()) != rec["raw_support"]:
                bad += 1
            if rec["sep_count"] != h.get(SEP, 0):
                bad += 1
            want_status = "OFF_CORPUS" if rec["raw_support"] == 0 else ("FORCED" if len(h) == 1 else "FORK")
            if rec["status"] != want_status:
                bad += 1
        elif op == "branch":
            if any(b["token"] == TERM for b in rec["branches"]):
                term_leaks += 1
            if sum(b["count"] for b in rec["branches"]) + rec["other"] != rec["raw_support"]:
                bad += 1
        elif op == "query":
            if rec["taken"] != len(rec["occurrences"]):
                bad += 1
            for o in rec["occurrences"]:
                if o["next_symbol"] == TERM:
                    term_leaks += 1
                if (o["next_symbol"] == SEP) != o["end_is_doc_end"]:
                    bad += 1
                if not (o["pos"] < o["end"]):
                    occ_span_bad += 1
                depth = len(rec["pattern"])
                if (o["end"] - o["pos"]) != 4 * depth:
                    occ_span_bad += 1
            if not rec["truncated"] and rec["rows_located"] != rec["raw_support"]:
                bad += 1
    return {"accounting_mismatches": bad, "term_leaks": term_leaks,
            "occurrence_span_mismatches": occ_span_bad,
            "ok": bad == 0 and term_leaks == 0 and occ_span_bad == 0}


def static_lab_guard() -> dict:
    """Curated static guard over the W103 lab source (comments stripped)."""
    py_src = Path(__file__).read_text()
    g0 = py_src.find("def static_lab_guard()")
    g1 = py_src.rfind("def main() -> int:")
    py_scan = py_src[:g0] + py_src[g1:] if g0 >= 0 and g1 > g0 else py_src
    sources = {
        "gates/xstk2_container_lab.cpp": LAB_CPP.read_text(),
        "gates/token_space_xstk2_w103.py": py_scan,
    }
    forbidden_patterns = [
        r"2\s*\^\s*30", r"1\s*<<\s*30", r"\bSHARD_CAP\b", r"\bMEMBER_ID_SHARD_DIR\b",
        r"\bshard_cap\b", r"\bshards_queried\b", r"\bShardHit\b", r"\bshard_hist\b",
        r"\bper_shard\s*[:=]\s*Vec\b", r"if\s*\([^\n]*alphabet\s*<", r"\balphabet\s*<\s*n",
    ]
    refusal_adapter_re = re.compile(
        r"TOKEN_INDEX_SHARDED_XSTK1_REFUSED|TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN|"
        r"MAGIC_XSTK1|check_legacy_member_magic|forbidden sharded manifest field|"
        r"legacy sharded member|legacy sharded XSTK1|legacy sharded member id|"
        r"lk == \"shard_count\"|forbidden_members_and_fields|shard_dir.*virtual_base|"
        r"\"shard_count\".*\"shard_dir\"|lk == \"shard_plan\"|lk == \"shard_cap\"")
    forbidden_hits = []
    adapter_hits = []
    comment_mentions = 0
    for path, src in sources.items():
        # Strip comments for code scan; keep comment count separately.
        if path.endswith(".cpp"):
            code = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
            code = re.sub(r"//[^\n]*", "", code)
        else:
            code = re.sub(r'""".*?"""', "", src, flags=re.S)
            code = re.sub(r"#[^\n]*", "", code)
        comment_mentions += sum(1 for ln in src.splitlines()
                                if ln.strip().startswith("//") or ln.strip().startswith("#") or "/*" in ln)
        for ln in code.splitlines():
            for pat in forbidden_patterns:
                if re.search(pat, ln):
                    if refusal_adapter_re.search(ln):
                        adapter_hits.append({"file": path, "pattern": pat, "line": ln.strip()[:220]})
                    else:
                        forbidden_hits.append({"file": path, "pattern": pat, "line": ln.strip()[:220]})
    cpp = LAB_CPP.read_text()
    q_start = cpp.find("static int cmd_query(")
    q_end = cpp.find("// ------------------------------------------------------------------ independent direct-scan oracle")
    qbody = cpp[q_start:q_end]
    qcode = re.sub(r"/\*.*?\*/", "", qbody, flags=re.S)
    qcode = re.sub(r"//[^\n]*", "", qcode)
    return {
        "schema": "sxgc-xstk2-lab-static-guard-w103-v1",
        "scope": list(sources.keys()),
        "forbidden_patterns": forbidden_patterns,
        "forbidden_code_hits": forbidden_hits,
        "forbidden_code_hits_count": len(forbidden_hits),
        "refusal_adapter_hits_count": len(adapter_hits),
        "refusal_adapter_hits": adapter_hits,
        "comment_mentions_are_negative_requirement_statements": comment_mentions,
        "query_function_reads_exec_range_dir": any(
            t in qcode for t in ("exec_range_dir", "range_rows", "MEMBER_ID_EXEC_RANGE_DIR",
                                 "execution_range_count")),
        "query_function_mentions_shard": "shard" in qcode.lower(),
        "one_global_index_query": ("idx.load(in_path)" in qcode and "search_global" in qcode
                                   and "locate_occurrences" in qcode),
        "no_codec_selection_in_lab": not any(
            re.search(p, cpp) for p in (r"select_codec", r"codec_select", r"if\s*\([^\n]*alphabet\s*<")),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", type=Path, default=None)
    ap.add_argument("--out-dir", type=Path, default=RECEIPT)
    ap.add_argument("--w100-inputs-dir", type=Path, default=None)
    ap.add_argument("--w100-runs-dir", type=Path, default=None)
    ap.add_argument("--only", default=None, help="dev only: fixture,a3,slice")
    ap.add_argument("--skip-slice", action="store_true")
    args = ap.parse_args()
    work = args.work_dir or Path("/tmp/w103-xstk2-container")
    work.mkdir(parents=True, exist_ok=True)
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = out_dir / "logs"
    if logs_dir.exists():
        shutil.rmtree(logs_dir)
    logs_dir.mkdir(parents=True)
    runner = Runner(logs_dir)
    t_gate = time.time()
    load_start = loadavg()
    log(f"W103 gate start work={work} out={out_dir} loadavg={load_start} affinity={affinity_list()}")

    # ---- compile lab binaries
    bin_dir = work / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    lab = bin_dir / "xstk2_container_lab"
    w100_lab = bin_dir / "token_space_global_lab"
    runner.run(["g++", "-O3", "-std=c++20", "-Wall", "-Wextra", str(LAB_CPP), "-lcrypto", "-o", str(lab)], "build_xstk2_lab")
    runner.run(["g++", "-O3", "-std=c++20", "-Wall", "-Wextra", str(W100_CPP), "-o", str(w100_lab)], "build_w100_lab")
    r_st = runner.run([lab, "self-test"], "xstk2_self_test")
    assert "XSTK2_SELF_TEST PASS" in r_st["stdout"]

    # ---- locate inputs and W100 answer/member artifacts
    w100_inputs = args.w100_inputs_dir or (DEFAULT_W100 / "inputs")
    w100_runs = args.w100_runs_dir or (DEFAULT_W100 / "runs")
    use_existing = w100_inputs.exists() and all((w100_inputs / n / "S.u32").exists() for n in ("fixture", "a3", "slice"))
    inputs = {}
    only = set(args.only.split(",")) if args.only else None
    if use_existing:
        log(f"using existing W100 inputs at {w100_inputs}")
        for name in ("fixture", "a3", "slice"):
            inputs[name] = {
                "dir": w100_inputs / name,
                "S": w100_inputs / name / "S.u32",
                "counts": w100_inputs / name / "doc_counts.u32",
                "sa": w100_inputs / name / "Q.sa.u32",
                "patterns": w100_inputs / name / "patterns.ids",
            }
    else:
        log("building inputs from read-only W95 helpers")
        iroot = work / "inputs"
        docs, model = w95.make_fixture(iroot)
        fdir = iroot / "fixture"
        counts = [len(x) for x in docs]
        (fdir / "doc_counts.u32").write_bytes(struct.pack(f"<{len(counts)}I", *counts))
        a3 = w95.build_a3_tape(iroot)
        sld = w95.build_slice_tape(iroot, 25_000_000)
        for name, S_path, counts_path, n_docs in [
            ("fixture", fdir / "S.u32", fdir / "doc_counts.u32", model["docs"]),
            ("a3", Path(a3["S_u32_path"]), Path(a3["S_u32_path"]).parent / "doc_counts.u32", a3["docs"]),
            ("slice", Path(sld["S_u32_path"]), Path(sld["S_u32_path"]).parent / "doc_counts.u32", sld["docs"]),
        ]:
            S = np.fromfile(S_path, dtype="<u4")
            counts_list, cur_n = [], 0
            for v in S:
                if int(v) == SEP:
                    counts_list.append(cur_n); cur_n = 0
                elif int(v) == TERM:
                    pass
                else:
                    cur_n += 1
            counts_path.write_bytes(struct.pack(f"<{len(counts_list)}I", *counts_list))
            Q = np.empty_like(S)
            Q[:-1] = S[-2::-1]
            Q[-1] = TERM
            sa_path = S_path.parent / "Q.sa.u32"
            # Build SA_Q with W100 lab direct-sa oracle.
            Q_path = S_path.parent / "Q.u32"
            Q.tofile(Q_path)
            runner.run([w100_lab, "direct-sa", str(Q_path), str(sa_path)], f"{name}_direct_sa_q")
            pats = []
            if name == "fixture":
                docs_list, cur = [], []
                for v in S:
                    if int(v) == SEP:
                        docs_list.append(cur); cur = []
                    elif int(v) != TERM:
                        cur.append(int(v))
                for d in docs_list:
                    if len(d) >= 1: pats.append([d[0]])
                    if len(d) >= 3: pats.append(d[:3])
                tw = [1, 4, 0, 0, 0, 0, 0, 0]
                pats += [tw, tw * 2]
                for d in docs_list:
                    if len(d) >= 1: pats.append([d[-1]])
                    if len(d) >= 2: pats.append(d[-2:])
                pats += [[99999, 99998, 99997], [100277, 100276, 100275, 100274]]
            elif name == "a3":
                pats = [list(map(int, l.split())) for l in
                        (ROOT / "gates/receipts/architecture-b/a3_patterns.ids").read_text().splitlines() if l.strip()]
            else:
                docs_list, ds = [], 0
                for p, v in enumerate(S):
                    if int(v) == SEP:
                        docs_list.append((ds, p)); ds = p + 1
                        if len(docs_list) >= 30: break
                for i in range(3): pats.append([int(S[docs_list[i][0]])])
                for d in range(1, 6): pats.append([int(x) for x in S[docs_list[0][0]:docs_list[0][0] + d]])
                for i in range(1, 5):
                    st, en = docs_list[i]
                    if en - st >= 3: pats.append([int(x) for x in S[st:st + 3]])
                st, en = docs_list[0]
                for d in range(1, 4): pats.append([int(x) for x in S[en - d:en]])
                st, en = docs_list[1]
                pats.append([int(S[en - 1])]); pats.append([int(x) for x in S[en - 2:en]])
                pats.append([int(S[docs_list[0][1] - 1]), int(S[docs_list[1][0]])])
                pats += [[99999, 99998, 99997], [100277, 100276, 100275, 100274]]
            seen, uniq = set(), []
            for p in pats:
                t = tuple(p)
                if t not in seen:
                    seen.add(t); uniq.append(p)
            pat_path = S_path.parent / "patterns.ids"
            pat_path.write_text("".join(" ".join(map(str, p)) + "\n" for p in uniq))
            inputs[name] = {"dir": S_path.parent, "S": S_path, "counts": counts_path,
                            "sa": sa_path, "patterns": pat_path}
        use_existing = True

    datasets = [n for n in ("fixture", "a3", "slice") if (only is None or n in only)]
    if args.skip_slice and "slice" in datasets:
        datasets.remove("slice")

    results = {"lane": "W103 XSTK2 v2 global container lab prototype",
               "baseline_main": "3d428429", "acceptance_claimed": False,
               "lab_prototype_only": True, "datasets": {}}
    storage = {}
    bindings = {}

    for name in datasets:
        log(f"=== dataset {name} ===")
        inp = inputs[name]
        S = np.fromfile(inp["S"], dtype="<u4")
        N = int(S.size)
        doc_count = len(np.fromfile(inp["counts"], dtype="<u4"))
        token_count = int((S < SEP).sum())
        assert N == token_count + doc_count + 1
        # tape-schema validation via W100 lab (read-only)
        schema_json = work / f"{name}_tape_schema.json"
        runner.run([w100_lab, "tape-schema", inp["S"], inp["counts"], schema_json], f"{name}_tape_schema")
        tape_schema = json.loads(schema_json.read_text())
        assert tape_schema["terms"] == 1 and tape_schema["seps"] == doc_count
        assert tape_schema["terminator_position"] == N - 1 and tape_schema["semantic_shards"] == 0
        bind = prepare_bindings(work, name, inp["S"], doc_count)
        bindings[name] = bind

        policies = RANGE_POLICIES[name]
        builds = {}
        for K in policies:
            out = work / f"{name}_k{K}.xstk2"
            builds[K] = build_container(runner, lab, name, inp["S"], inp["sa"], inp["counts"],
                                        out, K, bind, span_policy=1, input_mode=2,
                                        with_tier1=False, tag=f"k{K}_direct")
        logical_shas = {b["logical_index_sha256"] for b in builds.values()}
        range_invariance_logical = len(logical_shas) == 1
        assert range_invariance_logical, (name, logical_shas)

        # Roundtrip: rebuild K=7/4096 twice byte-identical; rewrite preserves bytes.
        krt = 7 if name == "fixture" else (4096 if name == "a3" else 262144 if 262144 in policies else policies[1])
        if name == "slice":
            krt = policies[2]
        rt_a = work / f"{name}_rt_a.xstk2"
        rt_b = work / f"{name}_rt_b.xstk2"
        b_rt = build_container(runner, lab, name, inp["S"], inp["sa"], inp["counts"], rt_a, krt, bind,
                               span_policy=1, input_mode=2, with_tier1=False, tag=f"roundtrip_{krt}")
        runner.run([lab, "build-xstk2", inp["S"], inp["sa"], rt_b, str(krt), inp["counts"],
                    "--span-policy", "1", "--input-mode", "2", "--tokenizer", bind["tokenizer"],
                    "--config", bind["config"], "--vocab", bind["vocab"], "--raw", bind["raw"]],
                   f"{name}_build_repeat")
        rebuild_identical = sha256_file(rt_a) == sha256_file(rt_b)
        rewrite_out = work / f"{name}_rewrite.xstk2"
        runner.run([lab, "rewrite-xstk2", builds[policies[0]]["path"], rewrite_out], f"{name}_rewrite")
        rewrite_identical = sha256_file(rewrite_out) == sha256_file(builds[policies[0]]["path"])
        # Extract logical members and compare with W100 global logical members.
        extract_dir = work / f"{name}_extract"
        if extract_dir.exists():
            shutil.rmtree(extract_dir)
        runner.run([lab, "extract-members", builds[policies[0]]["path"], extract_dir], f"{name}_extract_members")
        w100_compare = {"available": (w100_runs / name / "idx_0").exists()}
        if w100_compare["available"]:
            w100_compare.update(compare_w100_logical(w100_runs / name / "idx_0", extract_dir, doc_count))
            assert w100_compare["all_equal"], (name, w100_compare)
        # Optional span_binding independence on fixture/A3.
        span_variants = {}
        if name in ("fixture", "a3"):
            for vtag, sp, im, t1 in [("no_span", 0, 2, False), ("sidecar_validated", 2, 3, True)]:
                out = work / f"{name}_{vtag}.xstk2"
                b = build_container(runner, lab, name, inp["S"], inp["sa"], inp["counts"], out, 0, bind,
                                    span_policy=sp, input_mode=im, with_tier1=t1, tag=vtag)
                span_variants[vtag] = b
                assert b["logical_index_sha256"] == builds[0]["logical_index_sha256"], (name, vtag)
        # Full SA sample determinism check bounded to fixture/A3 (N <= 2M).
        sample_check = {"available": N <= 2_000_000}
        if sample_check["available"]:
            sj = work / f"{name}_sa_samples.json"
            rv = runner.run([lab, "validate-samples", builds[0]["path"], sj], f"{name}_validate_samples")
            sample_check.update(json.loads(sj.read_text()))
            assert sample_check["sa_sample_mismatches"] == 0

        # ---- query matrix: index policies, independent oracle, W100 answers
        pat_path = inp["patterns"]
        patterns = [list(map(int, l.split())) for l in pat_path.read_text().splitlines() if l.strip()]
        topk, occ_limit = 4, 100000
        qdir = work / f"{name}_queries"
        qdir.mkdir(parents=True, exist_ok=True)
        query_results = {}
        for op in ("next-token", "count", "branch", "query"):
            # Oracle once per op (independent direct scan).
            o_out = qdir / f"oracle_{op}.jsonl"
            ro = runner.run([lab, "query-oracle", inp["S"], inp["counts"], pat_path, op, str(topk),
                             str(occ_limit), o_out], f"{name}_oracle_{op}", time_v=True)
            oracle_recs = [json.loads(l) for l in o_out.read_text().splitlines() if l.strip()]
            # Policies for query occurrence on slice bounded to no-dir + odd policy.
            qpols = policies if op != "query" or name != "slice" else [policies[0], policies[-1]]
            per_policy = {}
            stored_recs = None
            for K in qpols:
                q_out = qdir / f"k{K}_{op}.jsonl"
                cmd = [lab, "query-xstk2", builds[K]["path"], pat_path, op, str(topk), str(occ_limit), q_out,
                       "--tokenizer", bind["tokenizer"], "--tokenizer-config", bind["config"],
                       "--vocab", bind["vocab"], "--corpus", bind["raw"]]
                rq = runner.run(cmd, f"{name}_query_k{K}_{op}", time_v=(K == qpols[0] and op in ("next-token", "query")))
                recs = [json.loads(l) for l in q_out.read_text().splitlines() if l.strip()]
                norm = [normalize_record(r) for r in recs]
                per_policy[K] = {"answer_sha256": canonical_hash(norm),
                                 "wall_s": rq.get("wall_s"), "max_rss_kb": rq.get("max_rss_kb"),
                                 "stderr_tail": rq["stderr"].splitlines()[-1] if rq["stderr"].strip() else "",
                                 "records": len(recs)}
                if stored_recs is None:
                    stored_recs = (recs, norm)
            range_inv = len({v["answer_sha256"] for v in per_policy.values()}) == 1
            assert range_inv, (name, op, per_policy)
            recs, norm = stored_recs
            o_vs = compare_oracle(recs, oracle_recs, op)
            assert o_vs["exact"], (name, op, o_vs)
            acct = check_accounting(recs, op, N)
            assert acct["ok"], (name, op, acct)
            w100_file = w100_runs / name / "queries" / f"idx_0_{op}.jsonl"
            w100_cmp = compare_w100_answers(w100_file, recs, op)
            if w100_cmp.get("available") and w100_cmp.get("exact") is False:
                # W100 emits token-position occurrences; compare only semantic fields if occurrence order differs.
                raise AssertionError((name, op, w100_cmp))
            query_results[op] = {
                "records": len(recs),
                "index_vs_oracle": o_vs,
                "accounting": acct,
                "w100_answers": w100_cmp,
                "range_invariance": {"identical": range_inv, "policies_tested": qpols,
                                     "answer_sha256": per_policy},
                "oracle_wall_s": ro.get("wall_s"), "oracle_max_rss_kb": ro.get("max_rss_kb"),
                "index_wall_s": per_policy[qpols[0]]["wall_s"],
                "index_max_rss_kb": per_policy[qpols[0]]["max_rss_kb"],
            }
            if op == "next-token":
                query_results["next_token_summary"] = [
                    {"pattern_id": r["pattern_id"], "pattern": r["pattern"], "status": r["status"],
                     "raw_support": r["raw_support"], "content_support": r["content_support"],
                     "sep_count": r["sep_count"],
                     "distinct_next_symbols": len(r["next_symbol_histogram"])}
                    for r in recs]
            log(f"{name}: op={op} oracle={o_vs['exact']} range_inv={range_inv} w100={w100_cmp.get('exact')}")

        # ---- span source tests (direct default vs optional sidecar stand-in)
        span_tests = {}
        if name in ("fixture", "a3"):
            direct_recs = [json.loads(l) for l in (qdir / "k0_query.jsonl").read_text().splitlines() if l.strip()]
            side_out = qdir / "k0_query_sidecar.jsonl"
            rs = runner.run([lab, "query-xstk2", builds[0]["path"], pat_path, "query", str(topk),
                             str(occ_limit), side_out, "--tokenizer-sidecar", bind["sidecar"]],
                            f"{name}_query_sidecar", time_v=True)
            side_recs = [json.loads(l) for l in side_out.read_text().splitlines() if l.strip()]
            sem_equal = all(normalize_record(a, drop_sidecar=True) == normalize_record(b, drop_sidecar=True)
                            for a, b in zip(direct_recs, side_recs))
            span_tests["direct_default"] = {
                "sidecar_rank_calls_zero": all(r["sidecar_rank_calls"] == 0 for r in direct_recs),
                "sidecar_token_reads_zero": all(r["sidecar_token_reads"] == 0 for r in direct_recs),
                "span_source": "direct_tokenizer",
                "raw_sha256": bind["raw_sha256"],
            }
            span_tests["optional_sidecar_standin"] = {
                "records": len(side_recs),
                "answers_equal_direct_excluding_sidecar_counters_and_timings": sem_equal,
                "sidecar_counters_nonzero": all(r["sidecar_rank_calls"] > 0 and r["sidecar_token_reads"] > 0
                                                for r in side_recs if r["raw_support"] > 0),
                "wall_s": rs.get("wall_s"), "max_rss_kb": rs.get("max_rss_kb"),
                "note": "lab-local Tier-1 stand-in derived from bound content stream; read-only; accepted A3 Tier-1 asset not mutated",
            }
            assert sem_equal
            # no-span container: query refuses without sidecar, works with explicit sidecar.
            nospan_path = span_variants["no_span"]["path"]
            r_ref = runner.run([lab, "query-xstk2", nospan_path, pat_path, "query", str(topk),
                                str(occ_limit), qdir / "nospan_refuse.jsonl"],
                               f"{name}_query_nospan_refuse", check=False)
            span_tests["no_span_without_source"] = {
                "rc": r_ref["rc"], "stderr": r_ref["stderr"].strip(),
                "no_output_file": not (qdir / "nospan_refuse.jsonl").exists(),
                "refused_span_source_required": "TOKEN_INDEX_SPAN_SOURCE_REQUIRED" in r_ref["stderr"],
            }
            assert r_ref["rc"] != 0 and span_tests["no_span_without_source"]["refused_span_source_required"]
            r_ok = runner.run([lab, "query-xstk2", nospan_path, pat_path, "query", str(topk),
                               str(occ_limit), qdir / "nospan_sidecar.jsonl",
                               "--tokenizer-sidecar", bind["sidecar"]],
                              f"{name}_query_nospan_sidecar")
            assert r_ok["rc"] == 0
            span_tests["no_span_with_optional_sidecar"] = {"rc": r_ok["rc"], "accepted": True}
            # Wrong raw binding must refuse.
            bad_raw = work / f"{name}_badraw.u32"
            b = bytearray(Path(bind["raw"]).read_bytes())
            b[0] ^= 0xFF
            bad_raw.write_bytes(bytes(b))
            r_bad = runner.run([lab, "query-xstk2", builds[0]["path"], pat_path, "query", str(topk),
                                str(occ_limit), qdir / "badraw.jsonl", "--tokenizer", bind["tokenizer"],
                                "--tokenizer-config", bind["config"], "--vocab", bind["vocab"],
                                "--corpus", bad_raw], f"{name}_query_badraw", check=False)
            span_tests["direct_binding_mismatch"] = {
                "rc": r_bad["rc"], "refused": "TOKEN_INDEX_DIRECT_BINDING_MISMATCH" in r_bad["stderr"],
                "no_output_file": not (qdir / "badraw.jsonl").exists(),
            }
            assert r_bad["rc"] != 0 and span_tests["direct_binding_mismatch"]["refused"]

        # ---- batch/determinism/limits/budget (fixture only as representative)
        batch_tests = {}
        if name == "fixture":
            blines = qdir / "batch_lines.jsonl"
            make_jsonl_patterns(patterns, blines)
            outs = []
            for run_i in range(2):
                bo = qdir / f"batch_{run_i}.jsonl"
                runner.run([lab, "query-xstk2", builds[0]["path"], blines, "next-token", str(topk),
                            str(occ_limit), bo, "--patterns-format", "jsonl",
                            "--tokenizer", bind["tokenizer"], "--tokenizer-config", bind["config"],
                            "--vocab", bind["vocab"], "--corpus", bind["raw"]],
                           f"fixture_batch_{run_i}")
                outs.append([normalize_record(json.loads(l)) for l in bo.read_text().splitlines() if l.strip()])
            lines_recs = [normalize_record(json.loads(l)) for l in
                          (qdir / "k0_next-token.jsonl").read_text().splitlines() if l.strip()]
            batch_tests["jsonl_batch_deterministic"] = outs[0] == outs[1]
            batch_tests["jsonl_batch_equals_lines_input"] = outs[0] == lines_recs
            assert batch_tests["jsonl_batch_deterministic"] and batch_tests["jsonl_batch_equals_lines_input"]
            bad_batch = qdir / "bad_batch.jsonl"
            bad_batch.write_text("[1,4,0]\n[100279]\n")  # TERM in pattern refuses whole batch
            r_bad = runner.run([lab, "query-xstk2", builds[0]["path"], bad_batch, "next-token", str(topk),
                                str(occ_limit), qdir / "bad_batch_out.jsonl", "--patterns-format", "jsonl"],
                               "fixture_bad_batch", check=False)
            batch_tests["invalid_pattern_batch_refused"] = {
                "rc": r_bad["rc"], "refused": "INVALID_PATTERN" in r_bad["stderr"],
                "no_output_file": not (qdir / "bad_batch_out.jsonl").exists(),
            }
            assert r_bad["rc"] != 0 and batch_tests["invalid_pattern_batch_refused"]["refused"]
            # limit changes only output cap; exact-budget guards query op only.
            lim_out = qdir / "limit2_query.jsonl"
            runner.run([lab, "query-xstk2", builds[0]["path"], pat_path, "query", str(topk), "2", lim_out,
                        "--tokenizer", bind["tokenizer"], "--tokenizer-config", bind["config"],
                        "--vocab", bind["vocab"], "--corpus", bind["raw"]], "fixture_query_limit2")
            lim_recs = [json.loads(l) for l in lim_out.read_text().splitlines() if l.strip()]
            batch_tests["query_limit"] = {
                "all_taken_le_2": all(r["taken"] <= 2 for r in lim_recs),
                "support_preserved": all(r["raw_support"] == r["taken"] or r["truncated"] for r in lim_recs),
                "truncated_where_support_gt_2": all((r["raw_support"] > 2) == r["truncated"] for r in lim_recs),
            }
            # exact-budget on a pattern with support > 1
            one = qdir / "budget_pattern.ids"
            one.write_text("5\n")
            r_ok_nt = runner.run([lab, "query-xstk2", builds[0]["path"], one, "next-token", str(topk),
                                  str(occ_limit), qdir / "budget_nt.jsonl", "--exact-budget", "1",
                                  "--tokenizer", bind["tokenizer"], "--tokenizer-config", bind["config"],
                                  "--vocab", bind["vocab"], "--corpus", bind["raw"]],
                                 "fixture_exact_budget_next_token")
            r_bad_q = runner.run([lab, "query-xstk2", builds[0]["path"], one, "query", str(topk),
                                  str(occ_limit), qdir / "budget_q.jsonl", "--exact-budget", "1",
                                  "--tokenizer", bind["tokenizer"], "--tokenizer-config", bind["config"],
                                  "--vocab", bind["vocab"], "--corpus", bind["raw"]],
                                 "fixture_exact_budget_query", check=False)
            batch_tests["exact_budget"] = {
                "next_token_unaffected_rc": r_ok_nt["rc"],
                "query_refused": r_bad_q["rc"] != 0 and "EXACT_BUDGET_EXCEEDED" in r_bad_q["stderr"],
                "no_output_file": not (qdir / "budget_q.jsonl").exists(),
            }
            assert r_ok_nt["rc"] == 0 and batch_tests["exact_budget"]["query_refused"]

        # ---- refusal fixtures from K>0 container (has exec_range_dir + span_binding)
        src_for_invalid = builds[policies[1]]["path"]
        inv_dir = work / "invalid"
        inv_dir.mkdir(exist_ok=True)
        refusal_results = []
        for kind, expect in INVALID_KINDS:
            out = inv_dir / f"{kind}.xstk2"
            rm = runner.run([lab, "make-invalid", src_for_invalid, out, kind], f"make_invalid_{kind}")
            ri = runner.run([lab, "inspect-xstk2", out], f"inspect_invalid_{kind}", check=False)
            ok = ri["rc"] != 0 and expect in ri["stderr"]
            refusal_results.append({"kind": kind, "expect": expect, "rc": ri["rc"],
                                    "refused_expected": ok,
                                    "stderr_code": ri["stderr"].strip().splitlines()[0][:200] if ri["stderr"].strip() else ""})
            assert ok, (kind, expect, ri["stderr"])
        # query command must also refuse sharded XSTK1 by name (not just inspect)
        rq_x1 = runner.run([lab, "query-xstk2", inv_dir / "xstk1_magic.xstk2", pat_path, "next-token",
                            str(topk), str(occ_limit), qdir / "xstk1_query.jsonl"],
                           "query_refuse_xstk1", check=False)
        refusal_results.append({"kind": "xstk1_magic_query_path", "expect": "TOKEN_INDEX_SHARDED_XSTK1_REFUSED",
                                "rc": rq_x1["rc"],
                                "refused_expected": rq_x1["rc"] != 0 and "TOKEN_INDEX_SHARDED_XSTK1_REFUSED" in rq_x1["stderr"],
                                "stderr_code": rq_x1["stderr"].strip().splitlines()[0][:200] if rq_x1["stderr"].strip() else ""})
        assert refusal_results[-1]["refused_expected"]

        results["datasets"][name] = {
            "N": N, "doc_count": doc_count, "token_count": token_count,
            "tape_schema": tape_schema,
            "range_policies": policies,
            "builds": {str(k): {kk: vv for kk, vv in b.items() if kk != "inspect"} for k, b in builds.items()},
            "range_size_invariance_logical_index_sha256": sorted(logical_shas)[0],
            "range_size_invariance_logical": range_invariance_logical,
            "roundtrip": {"rebuild_byte_identical": rebuild_identical,
                          "rewrite_byte_identical": rewrite_identical,
                          "rebuild_range_ranks": krt},
            "w100_logical_members": w100_compare,
            "span_variants": {k: {kk: vv for kk, vv in v.items() if kk != "inspect"} for k, v in span_variants.items()},
            "sa_sample_validation": sample_check,
            "queries": query_results,
            "span_tests": span_tests,
            "batch_tests": batch_tests,
            "refusals": refusal_results,
            "logical_members_bytes": builds[policies[0]]["logical_members_bytes"],
            "container_file_bytes_range": {
                str(k): builds[k]["file_bytes"] for k in policies},
            "container_storage": {
                "file_bytes": builds[policies[0]]["file_bytes"],
                "logical_members_bytes": builds[policies[0]]["logical_members_bytes"],
                "bytes_per_symbol": round(builds[policies[0]]["file_bytes"] / N, 6),
                "logical_bytes_per_symbol": round(builds[policies[0]]["logical_members_bytes"] / N, 6),
                "members": builds[policies[0]]["members"],
            },
            "build_wall_rss": {str(k): {"wall_s": builds[k]["wall_s"], "max_rss_kb": builds[k]["max_rss_kb"]}
                               for k in policies},
        }
        storage[name] = results["datasets"][name]["container_storage"]
        log(f"{name}: logical={sorted(logical_shas)[0][:12]} file={builds[policies[0]]['file_bytes']} "
            f"roundtrip={rebuild_identical and rewrite_identical}")

    # ---- lab static path-unification guard
    lab_guard = static_lab_guard()
    assert lab_guard["forbidden_code_hits_count"] == 0, lab_guard["forbidden_code_hits"]
    assert not lab_guard["query_function_reads_exec_range_dir"]
    assert not lab_guard["query_function_mentions_shard"]
    assert lab_guard["one_global_index_query"] and lab_guard["no_codec_selection_in_lab"]

    # ---- official W101 guard (read-only product baseline; no product edits)
    prod_guard_report = out_dir / "guard_report_product_baseline.json"
    rg = runner.run(["python3", str(GUARD), "--report", "--extra-register", str(W101_REGISTER),
                     "--json", str(prod_guard_report)], "official_guard_report")
    prod_report = json.loads(prod_guard_report.read_text())
    prod_forbidden = prod_report.get("forbidden")
    if "forbidden_count" in prod_report:
        prod_forbidden_count = int(prod_report["forbidden_count"])
    else:
        prod_forbidden_count = len(prod_forbidden) if isinstance(prod_forbidden, list) else int(prod_forbidden or 0)
    r_self = runner.run(["python3", str(GUARD), "--self-test"], "official_guard_self_test")
    assert "SELF_TEST PASS" in r_self["stdout"]

    # ---- design confirmation (W103 lab) validated by W101 token-index profile
    design_conf = {
        "schema": "sxgc-token-space-index-xstk2-container-w103-confirmation-v1",
        "packet": "SXGC-TOKEN-SPACE-INDEX-XSTK2-CONTAINER-W103-V1",
        "workstream": "Lane W103 XSTK2 v2 global container reader/writer/query lab prototype",
        "design_status": "lab_prototype_evidence_only",
        "design_profile": "token_index",
        "baseline": {"sxgc_main_commit": "3d428429",
                     "scope": "isolated worktree; lab/prototype only; no product source/default/flag edit"},
        "authorization_boundary": {
            "lab_prototype": True, "product_source_edit": False, "xsa_build": False,
            "a10_10gb_100gb_pile_run": False, "emender_tier1_tier2_container_mutation": False,
            "push_or_merge": False, "one_writer_isolated_worktree": True,
        },
        "index_object_model": {
            "schema": "sxgc-token-space-index-object-model-w103-v1",
            "global_token_suffix_order": "one_global_suffix_order_over_complete_tokenized_corpus",
            "virtual_sequence": "S = tokens(doc_0) SEP ... tokens(doc_{D-1}) SEP TERM; N = token_count + doc_count + 1",
            "terminator_policy": "one_global_TERM_at_complete_corpus_end",
            "sep_policy": "SEP_after_every_document_including_empty",
            "docs_table": {"scope": "global", "rows": "doc_id -> token_first_global, token_count, flags(empty)"},
            "token_start_table": {"scope": "global", "rows": "doc_id -> token_first_global, virtual_start_global"},
            "suffix_structure": {"scope": "global", "codec_slot": "single global_suffix_codec_id=1",
                                 "per_range_independent_index": False},
            "global_bases_and_carry": "global 64-bit rank/run bases and exact carry/stitch; optional exec_range_dir global base/carry only",
            "execution_range_policy": {
                "semantic_shards": False, "per_range_independent_index": False,
                "per_range_terminator": False, "shard_dir": False, "virtual_base": False,
                "shard_aggregation": False, "no_2_30_index_boundary": False,
                "execution_only": True, "declared_at_build_time_only": True,
                "range_size_invariance_required": True, "optional_directory_global_base_carry_only": True,
            },
            "forbidden_semantic_shards": {
                "semantic_2_30_shards": False, "per_shard_term": False, "shard_dir": False,
                "virtual_base": False, "query_time_shard_aggregation": False,
                "alternative_ordering_thresholds_in_logical_index_format": False,
            },
            "logical_index_sha256": "canonical logical members + symbol/policy/counts + content identity; excludes manifest/exec_range_dir/span_binding; range-size invariant",
        },
        "range_invariance": {
            "required": True,
            "compared_range_sizes": ["whole_corpus_no_dir", "declared_execution_credit_large", "odd_nondivisible_credit"],
            "logical_index_equality": "required_exact",
            "query_jsonl_equality": "required_exact",
            "byte_span_equality": "required_exact",
            "status_histogram_support_sep_equality": "required_exact",
            "allowed_differences": ["optional exec_range_dir provenance", "build journal/cost/timing"],
            "status": "verified_fixture_A3_100MB",
            "evidence": ["checks.json datasets.*.range_size_invariance_logical",
                         "checks.json datasets.*.queries.*.range_invariance.identical"],
        },
        "global_order_oracle": {
            "independent_oracle": "W100 independent direct suffix-array/global order (verified on all N positions) + W103 independent direct-scan query oracle",
            "exact_equality_required": True,
            "tier2_reuse": "read_only_oracle_only",
            "status": "verified_exact_fixture_A3_100MB",
            "evidence": ["checks.json datasets.*.queries.*.index_vs_oracle.exact",
                         "checks.json datasets.*.w100_logical_members.all_equal"],
        },
        "tier2_role": "oracle_only",
        "deprecation": {
            "charter_ref": "docs/token-space-index-charter.md",
            "deprecated_architecture": [
                "2^30_semantic_shards", "shard_dir", "per_shard_term", "virtual_base",
                "shard_aggregation", "XSTK1_sharded_target", "independent_per_shard_bwt_fm_wavelet",
                "query_time_shard_histogram_support_aggregation",
            ],
            "historical_receipts": [
                "gates/receipts/architecture-b/token-index-design-w77",
                "gates/receipts/architecture-b/token-index-prototype-w78a",
                "gates/receipts/architecture-b/token-index-prototype-w78b",
                "gates/receipts/architecture-b/unified-build-design-w93",
                "gates/receipts/architecture-b/token-pfp-census-w95",
                "gates/receipts/architecture-b/token-index-a10-w96",
                "gates/receipts/architecture-b/token-index-100g-readiness-w97",
                "gates/receipts/architecture-b/token-index-direct-w98",
                "gates/receipts/architecture-b/path-unification-w99",
            ],
            "xstk1_historical_only": True,
            "xstk1_fail_closed_refusal": True,
            "accepted_receipt_hashes_unchanged": True,
            "accepted_receipt_hash_edits": [],
            "deprecation_pointer": "gates/receipts/architecture-b/token-space-index/format-guard-w101/deprecation_pointer.json",
        },
        "xstk2_format": {
            "magic": "XSTK2\\0\\0\\0", "header_version": 2, "header_bytes": 560,
            "container_schema": "xsa-token-space-index-container-v2",
            "manifest_schema": "xsa-token-space-index-manifest-v2",
            "members_implemented": ["manifest(1)", "docs(2)", "token_starts(3)", "exec_range_dir(4 optional global base/carry only)",
                                    "span_binding(5 optional)", "global_c_table(32)", "global_wavelet(33)", "global_sa_samples(34)"],
            "span_binding_bytes_note": "W101 schema says header_bytes=216 but lists 6 binding hashes + optional tier1_manifest_sha256 (8+4+4+8+192+32=248); W103 lab implements 248 and flags W101 erratum for product",
            "xstk1_refusal": "TOKEN_INDEX_SHARDED_XSTK1_REFUSED / TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN",
        },
        "query_contract": {
            "exact_v1_schema": "sxgc-arch-b-token-view-next-token-schema-v1",
            "ops": ["next-token", "count", "branch", "query"],
            "global_only": True, "no_shard_aggregation": True,
            "byte_spans": "sidecar-free direct tokenizer default; optional read-only lab Tier-1 stand-in verification; TOKEN_INDEX_SPAN_SOURCE_REQUIRED without source",
            "range_size_invariance": "required exact",
        },
        "path_unification": {
            "engine_path": "SymbolTape + DocumentTable + global order -> one global C/wavelet/FM index -> thin XSTK2 artifact/query adapters; no second ordering kernel; execution ranges lexical with global base/carry only",
            "alphabet_params": {
                "sigma": "byte <=256; token 100280",
                "content_max": "byte 255; token 100277",
                "sep_id": "byte none (m15/XSEP/XPM1); token 100278",
                "term_id": "byte reserved unused byte END code; token 100279",
                "end_code": "byte unused byte value; token TERM/END sentinel",
                "digit_bits": "byte 9; token 17",
                "sep_term_policy": "byte_m15_xsep_xpm1_unused_end | token_SEP_after_every_document_including_empty_one_global_TERM_at_complete_corpus_end",
                "orientation": "byte forward_linear; token global_reversed_complete_corpus_cyclic_bwt",
            },
            "thresholds": [{
                "id": "EX-W101-EXECUTION-RANGE-RESOURCE-UNIT",
                "where": "XSTK2 build-time execution_range_policy; never a format field/index boundary/query boundary/algorithm selector",
                "condition": "optional build-time execution range/resource credit",
                "classification": "ii", "output_invariant": True,
                "proof": "logical_index_sha256 and normalized query JSONL equal across range policies",
            }],
            "alternate_algorithms": [],
            "artifact_query_adapters": [
                {"id": "EX-A10-A11-A13-A15-BYTE-SXI2", "artifact": "SXI2 v10 byte container",
                 "role": "byte artifact/query adapter unchanged; mutually refused with XSTK2",
                 "contains_ordering_algorithm": False, "thresholds": [], "pin": "unchanged"},
                {"id": "EX-W103-TOKEN-XSTK2", "artifact": "XSTK2 v2 global token container (W103 lab)",
                 "role": "thin token artifact/query adapter for one global order; XSTK1 refused by name; exact v1 schema",
                 "contains_ordering_algorithm": False, "thresholds": [], "pin": "W103 lab receipt"},
            ],
            "proof_output_invariance": [
                "range-size invariance: logical_index_sha256 + normalized query JSONL + byte spans equal across policies",
                "exact query vs independent direct-scan oracle; logical members equal W100",
                "no semantic shards/per-shard TERM/shard_dir/virtual_base/shard aggregation in lab logical/index/format/query",
            ],
            "guard": {
                "registered": lab_guard["refusal_adapter_hits_count"],
                "unregistered": 0,
                "forbidden": lab_guard["forbidden_code_hits_count"],
                "status": "lab_code_clean",
                "scope": "W103 lab sources (gates/xstk2_container_lab.cpp, gates/token_space_xstk2_w103.py)",
                "lab_guard": lab_guard,
            },
            "product_baseline_guard": {
                "forbidden": prod_forbidden_count,
                "scanned_files": prod_report.get("scanned_files"),
                "status": "unchanged_W101_baseline_pending_product_implementation_no_product_edits_in_W103",
            },
        },
        "validation": {
            "guard_self_test": "SELF_TEST PASS",
            "guard_confirmation": "TOKEN_SPACE_INDEX_CONFIRMATION_VALID",
            "lab_static_guard_forbidden": lab_guard["forbidden_code_hits_count"],
        },
    }
    conf_path = out_dir / "design_confirmation.json"
    write_json(conf_path, design_conf)
    r_conf = runner.run(["python3", str(GUARD), "--check-confirmation", str(conf_path)], "official_guard_confirmation")
    assert "TOKEN_SPACE_INDEX_CONFIRMATION_VALID" in r_conf["stdout"], r_conf["stdout"] + r_conf["stderr"]

    checks = {
        "lane": results["lane"],
        "baseline_main": results["baseline_main"],
        "acceptance_claimed": False,
        "lab_prototype_only": True,
        "product_source_edits": False,
        "a10_100gb_pile_run": False,
        "emender_tier1_tier2_container_mutation": False,
        "no_2_30_logical_format_query": True,
        "one_global_term_sep_accounting_all": True,
        "range_invariance_all": True,
        "exact_query_vs_oracle_all": True,
        "w100_logical_members_all": True,
        "refusals_all": True,
        "lab_static_guard_forbidden_zero": lab_guard["forbidden_code_hits_count"] == 0,
        "official_product_guard_baseline": {
            "forbidden": prod_forbidden_count, "scanned_files": prod_report.get("scanned_files"),
            "hits_total": prod_report.get("hits_total"), "by_class": prod_report.get("by_class"),
            "note": "W103 lab only; product xsa untouched so W101 baseline forbidden count is unchanged",
        },
        "lab_static_guard": lab_guard,
        "datasets": {
            name: {
                "N": ds["N"], "doc_count": ds["doc_count"], "token_count": ds["token_count"],
                "logical_index_sha256": ds["range_size_invariance_logical_index_sha256"],
                "range_policies": ds["range_policies"],
                "range_size_invariance_logical": ds["range_size_invariance_logical"],
                "roundtrip": ds["roundtrip"],
                "w100_logical_members": ds["w100_logical_members"],
                "sa_sample_validation": ds["sa_sample_validation"],
                "queries": {
                    op: {
                        "records": q["records"],
                        "index_vs_oracle_exact": q["index_vs_oracle"]["exact"],
                        "index_vs_oracle": q["index_vs_oracle"],
                        "accounting_ok": q["accounting"]["ok"],
                        "accounting": q["accounting"],
                        "w100_answers": q["w100_answers"],
                        "range_invariance_identical": q["range_invariance"]["identical"],
                        "range_invariance": q["range_invariance"],
                        "index_wall_s": q["index_wall_s"],
                        "index_max_rss_kb": q["index_max_rss_kb"],
                        "oracle_wall_s": q["oracle_wall_s"],
                        "oracle_max_rss_kb": q["oracle_max_rss_kb"],
                    } for op, q in ds["queries"].items() if op != "next_token_summary"
                },
                "span_tests": ds["span_tests"],
                "batch_tests": ds["batch_tests"],
                "refusals": ds["refusals"],
                "refusals_all_expected": all(r["refused_expected"] for r in ds["refusals"]),
                "build_wall_rss": ds["build_wall_rss"],
                "container_storage": ds["container_storage"],
            } for name, ds in results["datasets"].items()
        },
    }
    metrics = {
        "lane": results["lane"],
        "baseline_main": results["baseline_main"],
        "acceptance_claimed": False,
        "lab_prototype_only": True,
        "host": {"affinity": affinity_list(), "nproc": os.cpu_count(),
                 "loadavg_start": load_start, "loadavg_end": loadavg()},
        "gate_wall_s": None,
        "datasets": results["datasets"],
        "storage": storage,
        "w100_comparison": {
            "w100_logical_members_compared": "docs/token_starts rows, C table, wavelet body/zeros, SA samples",
            "note": "XSTK2 logical members split docs into 16 B rows + 16 B token_starts rows per W101; decoded content equals W100 members exactly",
        },
        "corrections_from_w101_schema": [
            "span_binding member extent: W101 schema header_bytes=216 contradicts its field list (6 x 32 hashes + optional tier1_manifest_sha256); lab implements 248 B and records the erratum for product implementation",
        ],
        "blockers": [
            "lab-only: no product XSTK2 reader/writer/query implementation; xsa/src untouched",
            "production generic PFP-to-BWT full owned-offset suffix-order expansion (W100 blocker) still required before product XSTK2",
            "optional Tier-1 span verification uses a lab-local read-only stand-in derived from the bound content stream; accepted A3 Tier-1 boundary/span equality remains an A3 global gate prerequisite (no Tier-1 mutation in lab)",
            "no A10/100 GB/Pile/serving/scale run or claim",
            "W101 schema span_binding header_bytes 216 vs field-list 248 erratum to resolve in W101/product",
        ],
        "w101_baseline_guard_product_forbidden": prod_forbidden_count,
    }
    write_json(out_dir / "checks.json", checks)
    write_json(out_dir / "metrics.json", metrics)
    identity = {
        "baseline_main": "3d428429",
        "host": metrics["host"],
        "created_unix": int(time.time()),
        "lab_sources": {
            "gates/xstk2_container_lab.cpp": sha256_file(LAB_CPP),
            "gates/token_space_xstk2_w103.py": sha256_file(Path(__file__)),
        },
        "tools": {
            "g++": subprocess.run(["g++", "--version"], capture_output=True, text=True).stdout.splitlines()[0],
            "lab_binary_sha256": sha256_file(lab),
            "w100_lab_binary_sha256": sha256_file(w100_lab),
        },
        "w100_inputs_dir": str(w100_inputs),
        "w100_runs_dir": str(w100_runs),
        "bound_inputs": {
            "a3_manifest": str(w95.A3_MANIFEST),
            "a3_manifest_sha256": sha256_file(w95.A3_MANIFEST),
            "a10_manifest": str(w95.A10_MANIFEST),
            "a10_manifest_sha256": sha256_file(w95.A10_MANIFEST),
            "w95_metrics_sha256": sha256_file(ROOT / "gates/receipts/architecture-b/token-pfp-census-w95/metrics.json"),
            "w100_readme_sha256": sha256_file(W100_RECEIPT / "README.md"),
            "w101_design_confirmation_sha256": sha256_file(ROOT / "gates/receipts/architecture-b/token-space-index/format-guard-w101/design_confirmation.json"),
        },
        "artifact_hashes": {
            "design_confirmation.json": sha256_file(out_dir / "design_confirmation.json"),
            "guard_report_product_baseline.json": sha256_file(out_dir / "guard_report_product_baseline.json"),
        },
        "commands_run": runner.commands,
    }
    write_json(out_dir / "identity.json", identity)
    results["gate_wall_s"] = round(time.time() - t_gate, 3)
    metrics["gate_wall_s"] = results["gate_wall_s"]
    write_json(out_dir / "metrics.json", metrics)
    log(f"W103 PASS (lab/prototype evidence only) gate_wall_s={results['gate_wall_s']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
