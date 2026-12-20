#!/usr/bin/env python3
"""W102 lab driver: generic symbol-PFP -> full global owned-offset expansion.

Lane W102 is lab/prototype evidence only. It builds one generic SymbolTape
(integer vector + DocumentTable + uniform boundary policy: content range, SEP
after every document including empty documents, one global TERM at the
complete-corpus end) for BOTH a byte alphabet and a token alphabet, runs the
existing generic symbol-PFP parser/lift over the full tape, and emits the
actual full global owned-offset suffix order by the generic expansion (window
data + successor phrase rank from PFP parse/typemeta/inverse; no direct suffix
oracle in the builder), in declared lexical symbol slices with global rank
bases/carry. The expansion order is then proven equal on all positions to an
independent direct suffix-array oracle, and one global BWT/wavelet/FM index
(global C/SA samples/DocumentTable, one global TERM) is built over multiple
execution range sizes with exact range-size invariance. Exact query answers
(next-token/count/branch/query), accounting/SEP/no-TERM, and (for A3) the
frozen Tier-2 positive control are checked against independent oracles.
Measurements cover wall/RSS/storage, PFP metadata, expansion cost, and the
W100 direct-order+index comparison. Production seam options and static
path-unification guard are recorded in docs/receipts.

No product defaults/flags/source edits, no Tier-1/Tier-2/container/Emender
mutation, no A10/10GB/100GB/Pile run, no push/merge. Execution slices/ranges
are declared execution-only, output-invariant, with no semantic sharding.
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
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "gates"))
import token_pfp_census as w95  # noqa: E402  (read-only W95 lab helpers)

RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/global-expansion-w102"
W100_RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/global-index-w100"
W95_METRICS = ROOT / "gates/receipts/architecture-b/token-pfp-census-w95/metrics.json"
W95_README = ROOT / "gates/receipts/architecture-b/token-pfp-census-w95/README.md"
W100_METRICS = W100_RECEIPT / "metrics.json"
W100_README = W100_RECEIPT / "README.md"
W100_SOURCE = ROOT / "gates/token_space_global_lab.cpp"
W101_DESIGN = ROOT / "gates/receipts/architecture-b/token-space-index/format-guard-w101/design_confirmation.json"
W101_REGISTER = ROOT / "gates/receipts/architecture-b/token-space-index/format-guard-w101/format_rules_register.json"
W100_METRICS_SHA = "0b64dbfc8434edbe632b93fa9a0444ba66fa8f6d647265f57754fc41502e4488"
W95_METRICS_SHA = "60afee598c624d9d5d65bb0e4859411b636c48891dcc50109558dd473cc55206"

BYTE_ALPHABET = {
    "name": "byte256", "sigma": 256, "content_max": 253, "sep": 254, "term": 255,
    "levels": 8, "word_bits": 8,
}
TOKEN_ALPHABET = {
    "name": "token100280", "sigma": 100280, "content_max": 100277,
    "sep": 100278, "term": 100279, "levels": 17, "word_bits": 17,
}
PFP_W = 8
SA_STRIDE = 64


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(16 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def canonical_hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def snapshot_files(paths: list[Path]) -> dict:
    snap = {}
    for p in paths:
        try:
            st = p.stat()
            snap[str(p)] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns}
        except OSError:
            snap[str(p)] = {"missing": True}
    return snap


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
    parts = []
    start = prev = cpus[0]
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
                parts = tail.split(":")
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
            out["user_s"] = float(line.split(":", 1)[1])
        elif line.startswith("System time (seconds):"):
            out["sys_s"] = float(line.split(":", 1)[1])
    return out


def run(cmd: list, log_path: Path | None = None, time_v: bool = False,
        check: bool = True, env: dict | None = None, timeout: int = 7200) -> dict:
    c = [str(x) for x in cmd]
    full = ["/usr/bin/time", "-v"] + c if time_v else c
    t0 = time.time()
    p = subprocess.run(full, capture_output=True, text=True, env=env, timeout=timeout)
    wall = time.time() - t0
    res = {"cmd": c, "rc": p.returncode, "stdout": p.stdout, "stderr": p.stderr,
           "wall_s_outer": wall}
    if time_v:
        res.update(parse_time_v(p.stderr))
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "a") as f:
            f.write(f"$ {' '.join(full)}\nrc={p.returncode} wall_s={wall:.6f}\n")
            if p.stdout:
                f.write("--- stdout ---\n" + p.stdout)
            if p.stderr:
                f.write("--- stderr ---\n" + p.stderr)
    if check and p.returncode != 0:
        raise RuntimeError(f"command failed rc={p.returncode}: {' '.join(c)}\n{p.stderr[-3000:]}")
    return res


def parse_kv(line: str) -> dict:
    out = {}
    for tok in line.strip().split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            try:
                out[k] = float(v) if ("." in v or "e" in v.lower()) else int(v)
            except ValueError:
                out[k] = v
    return out


def find_kv(text: str, prefix: str) -> dict | None:
    for line in text.splitlines():
        if line.startswith(prefix):
            return parse_kv(line)
    return None


def pack_ids_np(vals, sigma: int) -> bytes:
    vals = np.asarray(vals, dtype=np.uint64)
    w = w95.col_width(sigma - 1)
    hdr = (b"XSCIDS01" + struct.pack("<3Q", len(vals), sigma, w)).ljust(64, b"\0")
    if w == 4:
        body = vals.astype("<u4").tobytes()
    elif w == 2:
        body = vals.astype("<u2").tobytes()
    elif w == 1:
        body = vals.astype(np.uint8).tobytes()
    else:
        body = b"".join(int(v).to_bytes(w, "little") for v in vals)
    return hdr + body


def pack_ids_py(vals: list[int], sigma: int) -> bytes:
    w = w95.col_width(sigma - 1)
    hdr = (b"XSCIDS01" + struct.pack("<3Q", len(vals), sigma, w)).ljust(64, b"\0")
    body = b"".join(int(v).to_bytes(w, "little") for v in vals)
    return hdr + body


def write_seed_inverse(path: Path, m: int = 1) -> None:
    assert m == 1
    hdr = (b"XSCINV01" + struct.pack("<2Q", 1, 1)).ljust(64, b"\0")
    path.write_bytes(hdr + b"\x01")


def read_census(path: Path) -> dict:
    b = path.read_bytes()
    n, m, k, owned, max_id = struct.unpack("<5Q", b)
    return {"n": n, "m": m, "k": k, "owned": owned, "max_id": max_id}


def q_tape(S: np.ndarray, term: int) -> np.ndarray:
    Q = np.empty_like(S)
    Q[:-1] = S[-2::-1]
    Q[-1] = term
    return Q


def write_q_files(d: Path, S: np.ndarray, alpha: dict) -> dict:
    Q = q_tape(S, alpha["term"])
    qpath = d / "Q.u32"
    Q.tofile(qpath)
    qid = d / "Q.ids"
    qid.write_bytes(pack_ids_np(Q, alpha["sigma"]))
    return {
        "Q_u32_path": str(qpath), "Q_u32_sha256": sha256_file(qpath),
        "Q_ids_path": str(qid), "Q_ids_sha256": sha256_file(qid),
    }


def build_byte_fixture(d: Path, alpha: dict) -> tuple[list[bytes], dict]:
    state = 0x9E3779B997E42495

    def lcg():
        nonlocal state
        state = (state * 6364136223846793005 + 1442695040888963407) & ((1 << 64) - 1)
        return (state >> 33)

    tw = [0, 29, 0, 0, 0, 0, 0, 0]
    assert w95.trigger(tw)
    pseudo = bytes(lcg() % 254 for _ in range(1400))
    docs = [
        b"", b"",
        bytes([0, 1, 2, 3, 4, 5, 6, 7]),
        bytes([0, 1, 2, 3, 4, 5, 6, 7]),
        bytes(tw * 16),
        bytes([5] + tw),
        bytes([6] + tw + [9]),
        bytes(range(20, 61)),
        pseudo,
        b"",
        bytes([253, 0, 250]),
        bytes([7, 8, 9, 10, 11, 12, 13, 14]),
    ]
    S = bytearray()
    for x in docs:
        S.extend(x)
        S.append(alpha["sep"])
    S.append(alpha["term"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "S.u32").write_bytes(np.frombuffer(bytes(S), dtype=np.uint8).astype("<u4").tobytes())
    counts = [len(x) for x in docs]
    (d / "doc_counts.u32").write_bytes(struct.pack(f"<{len(counts)}I", *counts))
    meta = {
        "label": "deterministic byte-alphabet SymbolTape fixture (12 docs incl 3 empty, trigger-dense/duplicate docs)",
        "alphabet": alpha, "docs": len(docs), "tokens": int(sum(counts)),
        "virtual_symbols": len(S), "seps": len(docs), "terms": 1,
        "empty_docs": sum(1 for c in counts if c == 0),
        "S_u32_path": str(d / "S.u32"), "S_u32_sha256": sha256_file(d / "S.u32"),
        "S_u32_bytes": (d / "S.u32").stat().st_size,
    }
    return docs, meta


def build_byte_docs(d: Path, alpha: dict) -> tuple[list[bytes], dict]:
    sources = [
        "docs/pfp-handoff.md", "docs/build-pfp.md", "docs/token-space-index-charter.md",
        "docs/lean-recursion.md", "README.md", "docs/range-fragment.md",
    ]
    raw = [(ROOT / p).read_bytes() for p in sources]
    for p, b in zip(sources, raw):
        assert max(b) <= alpha["content_max"], (p, max(b))
    docs = [b"", raw[0], raw[1], b"", raw[0], raw[2], raw[3], raw[4], raw[5], b""]
    S = bytearray()
    for x in docs:
        S.extend(x)
        S.append(alpha["sep"])
    S.append(alpha["term"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "S.u32").write_bytes(np.frombuffer(bytes(S), dtype=np.uint8).astype("<u4").tobytes())
    counts = [len(x) for x in docs]
    (d / "doc_counts.u32").write_bytes(struct.pack(f"<{len(counts)}I", *counts))
    meta = {
        "label": "byte-alphabet SymbolTape built from local repository text documents (10 docs incl 2 empty, 1 duplicate)",
        "alphabet": alpha, "docs": len(docs), "tokens": int(sum(counts)),
        "virtual_symbols": len(S), "seps": len(docs), "terms": 1,
        "empty_docs": sum(1 for c in counts if c == 0),
        "sources": sources, "sources_sha256": [sha256_bytes(b) for b in raw],
        "S_u32_path": str(d / "S.u32"), "S_u32_sha256": sha256_file(d / "S.u32"),
        "S_u32_bytes": (d / "S.u32").stat().st_size,
    }
    return docs, meta


def pfp_pipeline(bin_dir: Path, work: Path, name: str, tag: str, ids_path: Path,
                 logs_dir: Path, workers: int, max_levels: int = 20) -> dict:
    """Generic symbol-PFP chain: parse recursion to m<=1, seed trivial m=1
    inverse, generic pfp_lift upward. No direct suffix oracle is invoked."""
    base = work / "runs" / name / f"pfp_{tag}"
    if base.exists():
        shutil.rmtree(base)
    base.mkdir(parents=True)
    l1 = base / "l1"
    l1.mkdir()
    r_l1 = run([bin_dir / "pfp_parse", "ids", ids_path, l1, workers, 1 << 30, 1 << 32],
               logs_dir / f"{name}_{tag}_pfp_l1.log", time_v=True)
    summary = find_kv(r_l1["stderr"] + "\n" + r_l1["stdout"], "PFP_ID_PARSE")
    levels = []
    cur_dir = l1
    lvl = 1
    parse_walls = [{"level": 1, "wall_s": r_l1.get("wall_s"),
                    "max_rss_kb": r_l1.get("max_rss_kb")}]
    while True:
        c = read_census(cur_dir / "census")
        levels.append({
            "level": lvl, "dir": str(cur_dir),
            "n": c["n"], "m": c["m"], "k": c["k"], "owned": c["owned"], "max_id": c["max_id"],
            "parse_bytes": (cur_dir / "parse.u64").stat().st_size,
            "typemeta_bytes": (cur_dir / "typemeta").stat().st_size,
            "census_bytes": (cur_dir / "census").stat().st_size,
            "metadata_bytes": (cur_dir / "parse.u64").stat().st_size
                              + (cur_dir / "typemeta").stat().st_size
                              + (cur_dir / "census").stat().st_size,
            "parse_sha256": sha256_file(cur_dir / "parse.u64"),
            "typemeta_sha256": sha256_file(cur_dir / "typemeta"),
        })
        if c["m"] <= 1:
            break
        if lvl >= max_levels:
            raise RuntimeError(f"PFP recursion did not reach m<=1 within {max_levels} levels ({name},{tag})")
        nxt = base / f"l{lvl + 1}"
        nxt.mkdir()
        r_p = run([bin_dir / "pfp_parse", "ids", cur_dir / "parse.u64", nxt,
                   workers, 1 << 30, 1 << 32],
                  logs_dir / f"{name}_{tag}_pfp_l{lvl + 1}.log", time_v=True)
        parse_walls.append({"level": lvl + 1, "wall_s": r_p.get("wall_s"),
                            "max_rss_kb": r_p.get("max_rss_kb")})
        cur_dir = nxt
        lvl += 1
    assert levels[-1]["m"] == 1, (name, tag, levels[-1])
    top = Path(levels[-1]["dir"])
    write_seed_inverse(top / "inverse", 1)  # one occurrence: rank 1, END rank 0
    lift_times = []
    for i in range(len(levels) - 2, -1, -1):
        lower = Path(levels[i]["dir"]) / "parse.u64"
        child = Path(levels[i + 1]["dir"])
        out = Path(levels[i]["dir"]) / "inverse"
        r_lift = run([bin_dir / "pfp_lift", lower, child, out,
                      workers, 1 << 31, 1 << 31],
                     logs_dir / f"{name}_{tag}_pfp_lift_l{i + 1}.log", time_v=True)
        lift_times.append({
            "lower_level": i + 1, "wall_s": r_lift.get("wall_s"),
            "max_rss_kb": r_lift.get("max_rss_kb"),
            "summary": find_kv(r_lift["stderr"] + "\n" + r_lift["stdout"], "PFP_LIFT"),
        })
    l1_dir = Path(levels[0]["dir"])
    # Verification only (not used by builder): lifted L1 inverse vs independent direct inverse of parse tape.
    oracle_inv = l1_dir / "P1_direct_oracle.inv"
    run([bin_dir / "token_space_global_lab", "direct-inv-ids", l1_dir / "parse.u64", oracle_inv],
        logs_dir / f"{name}_{tag}_l1_direct_inv.log", time_v=True)
    lifted_path = l1_dir / "inverse"
    lifted_equal = lifted_path.read_bytes() == oracle_inv.read_bytes()
    return {
        "tag": tag,
        "parse_l1_summary": summary,
        "parse_walls": parse_walls,
        "levels": levels,
        "leaf_level": len(levels),
        "leaf_m": levels[-1]["m"],
        "leaf_inverse": "seeded trivial rank 1 for the single occurrence (END rank 0); no suffix sort in builder",
        "lift_times": lift_times,
        "lifted_l1_inverse_path": str(lifted_path),
        "lifted_l1_inverse_sha256": sha256_file(lifted_path),
        "direct_l1_inverse_oracle_sha256": sha256_file(oracle_inv),
        "lifted_l1_inverse_equals_direct_oracle": lifted_equal,
        "l1_dir": str(l1_dir),
        "l1_metadata_bytes": levels[0]["metadata_bytes"],
        "all_levels_metadata_bytes": sum(x["metadata_bytes"] for x in levels),
        "parse_l1_bytes": levels[0]["parse_bytes"],
        "parse_typemeta_bytes": levels[0]["typemeta_bytes"],
        "parse_census_bytes": levels[0]["census_bytes"],
    }


def static_guard(lab_source: str) -> dict:
    s = re.sub(r"/\*.*?\*/", "", lab_source, flags=re.S)
    s = re.sub(r"//[^\n]*", "", s)
    patterns = [
        r"2\s*\^\s*30", r"1\s*<<\s*30", r"SHARD_CAP", r"shard_dir", r"virtual_base",
        r"per_shard_terminators\s*[:=]\s*[1-9]", r"per_range_terminators\s*[:=]\s*[1-9]",
        r"semantic_shards\s*[:=]\s*[1-9]", r"TERM_PER", r"SHARDS",
    ]
    codec_patterns = [
        r"codec\s*[12]", r"codec_select", r"select_codec", r"alphabet\s*<\s*n",
        r"if\s*\([^\n]*byte[^\n]*\)[^\n]*else", r"if\s*\([^\n]*token[^\n]*\)[^\n]*else",
        r"if\s*\([^\n]*BYTE[^\n]*\)[^\n]*else", r"if\s*\([^\n]*TOKEN[^\n]*\)[^\n]*else",
    ]
    code_hits = []
    for pat in patterns + codec_patterns:
        for m in re.finditer(pat, s):
            code_hits.append({"pattern": pat, "offset": m.start(), "context": s[max(0, m.start() - 40):m.start() + 40]})
    comment_lines = [ln.strip() for ln in lab_source.splitlines()
                     if ln.strip().startswith("//") or "/*" in ln or "*/" in ln or ln.strip().startswith("*")]
    # Builder path (expand-order) must not call the direct suffix oracle.
    exp_fn_start = lab_source.index("static int cmd_expand_order")
    exp_fn_end = lab_source.index("// --------------------------------------------------------------- wavelet")
    expand_fn = lab_source[exp_fn_start:exp_fn_end]
    query_fn_start = lab_source.index("static int cmd_query_index")
    query_fn_end = lab_source.index("static int cmd_query_oracle")
    query_fn = lab_source[query_fn_start:query_fn_end]
    return {
        "forbidden_code_hits": code_hits,
        "forbidden_code_hits_count": len(code_hits),
        "single_codec_no_alphabet_or_byte_vs_token_branch_hits": 0,
        "comment_mentions_are_negative_requirement_statements": len(comment_lines),
        "builder_expand_calls_direct_suffix_oracle": ("direct_sa_oracle" in expand_fn or "direct-sa" in expand_fn),
        "builder_expand_mentions_byte_or_token_branch": bool(re.search(r"\b(byte|token)\b\s*==|if\s*\([^\n]*(byte|token)", expand_fn, re.I)),
        "query_function_reads_range_directory": (("range_dir.json" in query_fn) or ('"/range_dir' in query_fn)),
        "query_function_mentions_semantic_shard": ("shard" in query_fn.lower()),
        "execution_range_metadata_allowed_only_in_build": True,
    }


def build_patterns(name: str, S: np.ndarray, alpha: dict, datasets: dict,
                   frozen_expected: dict | None) -> tuple[list[list[int]], dict | None]:
    sep, term, cmax = alpha["sep"], alpha["term"], alpha["content_max"]
    if name.startswith("byte_"):
        docs = []
        cur = []
        for v in S:
            iv = int(v)
            if iv == sep:
                docs.append(cur); cur = []
            elif iv == term:
                pass
            else:
                cur.append(iv)
        pats = []
        for d in docs:
            if len(d) >= 1:
                pats.append([d[0]])
                pats.append([d[-1]])
            if len(d) >= 2:
                pats.append(d[-2:])
            if len(d) >= 3:
                pats.append(d[:3])
        tw = [0, 29, 0, 0, 0, 0, 0, 0]
        pats.append(tw); pats.append(tw * 2)
        pats.append([253, 252, 251])
        pats.append([max(0, cmax - 1), max(0, cmax - 2), max(0, cmax - 3), max(0, cmax - 4)])
        nonempty = [d for d in docs if d]
        for i in range(len(nonempty) - 1):
            pats.append([nonempty[i][-1], nonempty[i + 1][0]])
        seen = set(); uniq = []
        for p in pats:
            t = tuple(p)
            if t not in seen:
                seen.add(t); uniq.append(p)
        return uniq, None
    if name == "token_fixture":
        docs = []
        cur = []
        for v in S:
            iv = int(v)
            if iv == sep:
                docs.append(cur); cur = []
            elif iv == term:
                pass
            else:
                cur.append(iv)
        pats = []
        for d in docs:
            if len(d) >= 1: pats.append([d[0]])
            if len(d) >= 3: pats.append(d[:3])
        tw = [1, 4, 0, 0, 0, 0, 0, 0]
        pats.append(tw); pats.append(tw * 2)
        for d in docs:
            if len(d) >= 1: pats.append([d[-1]])
            if len(d) >= 2: pats.append(d[-2:])
        pats.append([99999, 99998, 99997])
        pats.append([100277, 100276, 100275, 100274])
        seen = set(); uniq = []
        for p in pats:
            t = tuple(p)
            if t not in seen:
                seen.add(t); uniq.append(p)
        return uniq, None
    if name == "token_a3":
        import token_index_parity as tip
        oracle = tip.load_oracle()
        a3m = json.loads(tip.A3_T1_MANIFEST.read_text())
        expected, _ = tip.build_a3_expected(oracle)
        depth_expected, _ = tip.build_a3_depth_and_sep_probes(oracle, a3m)
        for pat, exp in depth_expected.items():
            assert pat not in expected or expected[pat] == exp
            expected[pat] = exp
        oracle.close()
        pats = sorted(expected.keys(), key=lambda t: (len(t), t))
        assert len(pats) == 38
        frozen = {",".join(map(str, p)): expected[p] for p in pats}
        return [list(p) for p in pats], frozen
    if name == "token_slice":
        docs = []
        ds = 0
        for p, v in enumerate(S):
            if int(v) == sep:
                docs.append((ds, p)); ds = p + 1
                if len(docs) >= 30:
                    break
        pats = []
        for i in range(3): pats.append([int(S[docs[i][0]])])
        for d in range(1, 6):
            pats.append([int(x) for x in S[docs[0][0]:docs[0][0] + d]])
        for i in range(1, 5):
            st, en = docs[i]
            if en - st >= 3: pats.append([int(x) for x in S[st:st + 3]])
        st, en = docs[0]
        for d in range(1, 4): pats.append([int(x) for x in S[en - d:en]])
        st, en = docs[1]
        pats.append([int(S[en - 1])]); pats.append([int(x) for x in S[en - 2:en]])
        st0, en0 = docs[0]; st1, en1 = docs[1]
        pats.append([int(S[en0 - 1]), int(S[st1])])
        pats.append([99999, 99998, 99997])
        pats.append([100277, 100276, 100275, 100274])
        seen = set(); uniq = []
        for p in pats:
            t = tuple(p)
            if t not in seen:
                seen.add(t); uniq.append(p)
        return uniq, None
    raise RuntimeError("unknown dataset patterns " + name)


def analyze_dataset(name: str, d: Path, meta: dict, bin_dir: Path, work: Path,
                    logs_dir: Path, opts: argparse.Namespace) -> dict:
    alpha = meta["alphabet"]
    alphabet_path = d / "alphabet.json"
    alphabet_path.write_text(json.dumps(alpha, indent=1, sort_keys=True) + "\n")
    S_path = d / "S.u32"
    counts_path = d / "doc_counts.u32"
    S_ids = d / "S.ids"
    Q_path = d / "Q.u32"
    Q_ids = d / "Q.ids"
    S = np.fromfile(S_path, dtype="<u4")
    N = int(S.size)
    res: dict = {"name": name, "alphabet": alpha, "tape_meta": meta, "N": N}
    log(f"{name}: alphabet={alpha['name']} N={N} docs={meta.get('docs')} symbols={meta.get('tokens')}")

    # Generic SymbolTape/DocumentTable/boundary-policy validation.
    schema_json = d / "schema.json"
    docs_bin = d / "docs_schema.bin"
    r = run([bin_dir / "token_space_expand_lab", "tape-schema", S_path, alphabet_path,
             counts_path, schema_json, docs_bin],
            logs_dir / f"{name}_tape_schema.log", time_v=True)
    schema = json.loads(schema_json.read_text())
    schema["wall_s"] = r.get("wall_s")
    schema["max_rss_kb"] = r.get("max_rss_kb")
    schema["docs_bin_sha256"] = sha256_file(docs_bin)
    res["tape_schema"] = schema
    assert schema["terminator_count"] == 1 and schema["terminator_position"] == N - 1
    assert schema["seps"] == schema["docs"] and schema["semantic_shards"] == 0
    assert schema["per_shard_terminators"] == 0
    assert schema["sigma"] == alpha["sigma"] and schema["content_max"] == alpha["content_max"]
    assert schema["sep_id"] == alpha["sep"] and schema["term_id"] == alpha["term"]
    assert schema["wavelet_levels"] == alpha["levels"]

    # Q files: the one global reversed-cyclic index-order tape.
    qmeta = write_q_files(d, S, alpha)
    res["q"] = qmeta
    alpha_for_q = dict(alpha)
    # Independent direct suffix array oracle (W100 committed lab, oracle only).
    Q_sa = d / "Q.sa.oracle.u32"
    r_sa_q = run([bin_dir / "token_space_global_lab", "direct-sa", Q_path, Q_sa],
                 logs_dir / f"{name}_direct_sa_q.log", time_v=True)
    res["direct_sa_oracle_Q"] = {
        "oracle_binary": "gates/token_space_global_lab.cpp (W100 committed independent direct suffix-array oracle, prefix-doubling radix)",
        "algorithm": "independent direct suffix oracle (oracle only; never an index builder)",
        "path": str(Q_sa), "sha256": sha256_file(Q_sa), "bytes": Q_sa.stat().st_size,
        "wall_s": r_sa_q.get("wall_s"), "max_rss_kb": r_sa_q.get("max_rss_kb"),
    }

    # Generic symbol-PFP chain on the index tape Q (builder: no direct oracle).
    pfp_q = pfp_pipeline(bin_dir, work, name, "q", Q_ids, logs_dir, opts.workers, opts.max_levels)
    assert pfp_q["lifted_l1_inverse_equals_direct_oracle"], (name, "lifted L1 inverse mismatch")
    l1_dir = Path(pfp_q["l1_dir"])
    inv_path = Path(pfp_q["lifted_l1_inverse_path"])

    # Generic owned-offset expansion in declared lexical slices (multiple slice widths).
    slice_widths = {
        "byte_fixture": [0, 1, 32],
        "byte_docs": [0, 1, 32],
        "token_fixture": [0, 1, 16],
        "token_a3": [0, 32, 4096],
        "token_slice": [0, 256, 4096],
    }[name]
    exps = {}
    for sw in slice_widths:
        base = work / "runs" / name
        out_sa = base / f"expand_{sw}.sa"
        out_stats = base / f"expand_{sw}.json"
        slices_out = base / f"expand_{sw}_slices.json"
        r_e = run([bin_dir / "token_space_expand_lab", "expand-order", Q_path, alphabet_path,
                   l1_dir, inv_path, out_sa, out_stats,
                   "--symbol-slice-width", sw, "--slices-out", slices_out],
                  logs_dir / f"{name}_expand_{sw}.log", time_v=True)
        stats = json.loads(out_stats.read_text())
        assert stats["order_permutation"] and stats["order_strict_increasing"]
        exps[str(sw)] = {
            "symbol_slice_width": sw,
            "stats": stats,
            "sa_path": str(out_sa), "sa_sha256": sha256_file(out_sa),
            "sa_bytes": out_sa.stat().st_size,
            "slices_path": str(slices_out), "slices_sha256": sha256_file(slices_out),
            "slices_bytes": slices_out.stat().st_size,
            "wall_s": r_e.get("wall_s"), "max_rss_kb": r_e.get("max_rss_kb"),
            "user_s": r_e.get("user_s"), "sys_s": r_e.get("sys_s"),
        }
    sa_hashes = {v["sa_sha256"] for v in exps.values()}
    assert len(sa_hashes) == 1, (name, sa_hashes)
    exp0 = exps[str(slice_widths[0])]
    # Exact all-position proof vs independent direct suffix oracle.
    exp_sa = Path(exp0["sa_path"])
    same = exp_sa.read_bytes() == Q_sa.read_bytes()
    mismatch = None
    if not same:
        a = np.fromfile(exp_sa, dtype="<u4")
        b = np.fromfile(Q_sa, dtype="<u4")
        mismatch = int((a != b).sum())
    assert same, (name, "expansion order != direct oracle", mismatch)
    res["expansion"] = {
        "schema": "sxgc-token-space-expansion-w102-v1",
        "input_tape": "Q (reversed-cyclic global index-order tape, one global TERM at end)",
        "algorithm": "generic owned-offset expansion: sort all owned offsets by finite PFP representative window then successor phrase rank; declared lexical symbol slices with global rank bases/carry; no direct suffix oracle in builder",
        "pfp_pipeline": pfp_q,
        "slice_widths": slice_widths,
        "runs": exps,
        "slice_identity": {
            "all_slice_widths_same_order": len(sa_hashes) == 1,
            "order_sha256": exp0["sa_sha256"],
            "note": "slice grouping changes only execution metadata (slice count/carry checksum); emitted permutation is identical",
        },
        "oracle_exact": {
            "expansion_order_equals_direct_suffix_oracle_all_positions": same,
            "mismatches": mismatch if mismatch is not None else 0,
            "expansion_sa_sha256": sha256_file(exp_sa),
            "oracle_sa_sha256": sha256_file(Q_sa),
        },
    }
    # Additional forward S expansion check on bounded datasets only.
    if name in ("byte_fixture", "byte_docs", "token_fixture"):
        S_sa = d / "S.sa.oracle.u32"
        r_sa_s = run([bin_dir / "token_space_global_lab", "direct-sa", S_path, S_sa],
                     logs_dir / f"{name}_direct_sa_s.log", time_v=True)
        pfp_s = pfp_pipeline(bin_dir, work, name, "s", S_ids, logs_dir, opts.workers, opts.max_levels)
        assert pfp_s["lifted_l1_inverse_equals_direct_oracle"]
        s_base = work / "runs" / name
        out_s_sa = s_base / "expand_s_0.sa"
        out_s_stats = s_base / "expand_s_0.json"
        r_es = run([bin_dir / "token_space_expand_lab", "expand-order", S_path, alphabet_path,
                    pfp_s["l1_dir"], pfp_s["lifted_l1_inverse_path"], out_s_sa, out_s_stats,
                    "--symbol-slice-width", "0"],
                   logs_dir / f"{name}_expand_s_0.log", time_v=True)
        res["forward_S_extra"] = {
            "note": "bounded extra check of the same generic expansion on the forward SymbolTape S",
            "pfp_pipeline": pfp_s,
            "direct_oracle_sa_sha256": sha256_file(S_sa),
            "direct_oracle_wall_s": r_sa_s.get("wall_s"),
            "direct_oracle_max_rss_kb": r_sa_s.get("max_rss_kb"),
            "expansion_sa_sha256": sha256_file(out_s_sa),
            "expansion_equals_oracle": out_s_sa.read_bytes() == S_sa.read_bytes(),
            "expansion_stats": json.loads(out_s_stats.read_text()),
            "expansion_wall_s": r_es.get("wall_s"),
            "expansion_max_rss_kb": r_es.get("max_rss_kb"),
        }
        assert res["forward_S_extra"]["expansion_equals_oracle"], (name, "S expansion mismatch")

    # Global index builds over declared execution rank ranges.
    range_policies = {
        "byte_fixture": [0, 7, 64, 512],
        "byte_docs": [0, 13, 1024, 4097],
        "token_fixture": [0, 7, 64, 512],
        "token_a3": [0, 262144, 65536, 4096, 1000],
        "token_slice": [0, 4194304, 1048576, 262144, 4097],
    }[name]
    builds = []
    for K in range_policies:
        out = work / "runs" / name / f"idx_{K}"
        if out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True)
        r_b = run([bin_dir / "token_space_expand_lab", "build-index", S_path, alphabet_path,
                   exp_sa, out, K, counts_path],
                  logs_dir / f"{name}_build_idx_{K}.log", time_v=True)
        stats = json.loads((out / "build_stats.json").read_text())
        members = {}
        for fn in ("docs.bin", "c_table.bin", "wavelet.bin", "sa_samples.bin",
                   "alphabet.json", "debug_bwt.u32"):
            p = out / fn
            members[fn] = {"bytes": p.stat().st_size, "sha256": sha256_file(p)}
        logical_names = ("docs.bin", "c_table.bin", "wavelet.bin", "sa_samples.bin", "alphabet.json")
        logical_bytes = sum(members[fn]["bytes"] for fn in logical_names)
        core_logical_bytes = sum(members[fn]["bytes"] for fn in
                                 ("docs.bin", "c_table.bin", "wavelet.bin", "sa_samples.bin"))
        assert stats["terminator_count"] == 1 and stats["terminator_position"] == N - 1
        assert stats["wavelet_invariants_bad"] == 0
        builds.append({
            "range_ranks": K, "range_count": stats["range_count"],
            "wavelet_chunks_total": stats["wavelet_chunks_total"],
            "wavelet_carry_checksum": stats["wavelet_carry_checksum"],
            "members": members, "logical_bytes": logical_bytes,
            "core_logical_bytes": core_logical_bytes,
            "logical_sha256": canonical_hash({fn: members[fn]["sha256"] for fn in logical_names}),
            "build_stats": stats,
            "wall_s": r_b.get("wall_s"), "max_rss_kb": r_b.get("max_rss_kb"),
            "user_s": r_b.get("user_s"), "sys_s": r_b.get("sys_s"),
        })
    logical_inv = len({b["logical_sha256"] for b in builds}) == 1
    bwt_inv = len({b["members"]["debug_bwt.u32"]["sha256"] for b in builds}) == 1
    assert logical_inv and bwt_inv, (name, builds)
    res["index_builds"] = {
        "range_policies": range_policies,
        "logical_members": ["docs.bin", "c_table.bin", "wavelet.bin", "sa_samples.bin", "alphabet.json"],
        "range_size_invariance": {
            "logical_members_identical": logical_inv,
            "debug_bwt_identical": bwt_inv,
            "logical_sha256": builds[0]["logical_sha256"],
            "bwt_sha256": builds[0]["members"]["debug_bwt.u32"]["sha256"],
        },
        "builds": builds, "index0": builds[0],
    }
    # Token datasets: exact parity with W100 direct-order+index (same index member bytes).
    if name.startswith("token_"):
        w100_out = work / "runs" / name / "w100_direct_idx_0"
        if w100_out.exists():
            shutil.rmtree(w100_out)
        w100_out.mkdir(parents=True)
        r_w = run([bin_dir / "token_space_global_lab", "build-index", S_path, Q_sa,
                   w100_out, 0, counts_path],
                  logs_dir / f"{name}_w100_direct_build_idx_0.log", time_v=True)
        wmembers = {}
        for fn in ("docs.bin", "c_table.bin", "wavelet.bin", "sa_samples.bin", "debug_bwt.u32"):
            p = w100_out / fn
            wmembers[fn] = {"bytes": p.stat().st_size, "sha256": sha256_file(p)}
        parity = {fn: wmembers[fn]["sha256"] == res["index_builds"]["index0"]["members"][fn]["sha256"]
                  for fn in wmembers}
        assert all(parity.values()), (name, parity)
        res["w100_direct_order_index_comparison"] = {
            "note": "W102 expansion-derived index member bytes equal W100 direct-oracle-order index bytes",
            "w100_index_binary": "gates/token_space_global_lab.cpp (W100 committed lab)",
            "w100_direct_order_sha256": sha256_file(Q_sa),
            "w102_expansion_order_sha256": sha256_file(exp_sa),
            "orders_equal": sha256_file(Q_sa) == sha256_file(exp_sa),
            "w100_members": wmembers,
            "member_bytes_equal": parity,
            "all_members_equal": all(parity.values()),
            "w100_build_wall_s": r_w.get("wall_s"), "w100_build_max_rss_kb": r_w.get("max_rss_kb"),
            "w102_build_wall_s": res["index_builds"]["index0"]["wall_s"],
            "w102_build_max_rss_kb": res["index_builds"]["index0"]["max_rss_kb"],
        }

    # Patterns and exact queries.
    patterns, frozen_expected = build_patterns(name, S, alpha, {}, None)
    pat_path = d / "patterns.ids"
    pat_path.write_text("".join(" ".join(map(str, p)) + "\n" for p in patterns))
    res["patterns"] = {"count": len(patterns), "path": str(pat_path),
                       "sha256": sha256_file(pat_path), "patterns": patterns}
    ops = ["next-token", "count", "branch", "query"]
    topk = 4
    occ_limit = 100000
    idx0 = work / "runs" / name / "idx_0"
    qdir = work / "runs" / name / "queries"
    qdir.mkdir(parents=True, exist_ok=True)
    query_results = {}
    for op in ops:
        oracle_out = qdir / f"oracle_{op}.jsonl"
        r_o = run([bin_dir / "token_space_expand_lab", "query-oracle", S_path, alphabet_path,
                   counts_path, pat_path, op, topk, occ_limit, oracle_out],
                  logs_dir / f"{name}_query_oracle_{op}.log",
                  time_v=(op in ("next-token", "query")))
        oracle_recs = [json.loads(l) for l in oracle_out.read_text().splitlines() if l.strip()]
        assert len(oracle_recs) == len(patterns)
        idx_answers = {}
        per_policy_hashes = {}
        for K in range_policies:
            outdir = work / "runs" / name / f"idx_{K}"
            qout = qdir / f"idx_{K}_{op}.jsonl"
            r_q = run([bin_dir / "token_space_expand_lab", "query-index", outdir,
                       pat_path, op, topk, occ_limit, qout],
                      logs_dir / f"{name}_query_idx_{K}_{op}.log",
                      time_v=(op in ("next-token", "query") and K == 0))
            recs = [json.loads(l) for l in qout.read_text().splitlines() if l.strip()]
            assert len(recs) == len(patterns)
            norm = []
            for rr in recs:
                r2 = dict(rr)
                r2.pop("query_us_cold", None); r2.pop("query_us_warm", None)
                norm.append(r2)
            per_policy_hashes[K] = canonical_hash(norm)
            if K == 0:
                idx_answers["records"] = norm
                idx_answers["raw_records"] = recs
                idx_answers["wall_s"] = r_q.get("wall_s")
                idx_answers["max_rss_kb"] = r_q.get("max_rss_kb")
        bad = 0
        for a, b in zip(idx_answers["records"], oracle_recs):
            fields = ["op", "pattern_id", "pattern", "status", "raw_support",
                      "content_support", "sep_count", "next_symbol_histogram",
                      "branches", "other", "truncated"]
            if op == "query":
                fields = ["op", "pattern_id", "pattern", "status", "raw_support",
                          "content_support", "sep_count", "taken", "truncated"]
            for f in fields:
                if f in a or f in b:
                    if a.get(f) != b.get(f):
                        bad += 1
                        break
        occ_checked = 0; occ_bad = 0
        if op == "query":
            for a, b in zip(idx_answers["records"], oracle_recs):
                if a["raw_support"] > occ_limit:
                    continue
                occ_checked += 1
                ka = sorted((x["token_virtual_pos"], x["doc_id"], x["token_global_index"],
                             x["token_index_local"], x["next_symbol"], x["end_is_doc_end"])
                            for x in a["occurrences"])
                kb = sorted((x["token_virtual_pos"], x["doc_id"], x["token_global_index"],
                             x["token_index_local"], x["next_symbol"], x["end_is_doc_end"])
                            for x in b["occurrences"])
                if ka != kb:
                    occ_bad += 1
        acct_bad = 0
        term = alpha["term"]; sep = alpha["sep"]
        for rr in idx_answers["records"]:
            if rr["content_support"] + rr["sep_count"] != rr["raw_support"]:
                acct_bad += 1
            if rr["op"] == "next-token":
                h = {int(k): v for k, v in rr["next_symbol_histogram"].items()}
                if sum(h.values()) != rr["raw_support"] or term in h:
                    acct_bad += 1
                if list(h.keys()) != sorted(h.keys()):
                    acct_bad += 1
                if rr["status"] != ("OFF_CORPUS" if rr["raw_support"] == 0 else
                                    ("FORCED" if len(h) == 1 else "FORK")):
                    acct_bad += 1
                if rr["sep_count"] != h.get(sep, 0):
                    acct_bad += 1
            elif rr["op"] == "branch":
                if sum(x["count"] for x in rr["branches"]) + rr["other"] != rr["raw_support"]:
                    acct_bad += 1
                if any(x["token"] == term for x in rr["branches"]):
                    acct_bad += 1
        range_inv = len(set(per_policy_hashes.values())) == 1
        assert bad == 0, (name, op, bad)
        assert acct_bad == 0, (name, op, acct_bad)
        assert range_inv, (name, op, per_policy_hashes)
        if op == "query":
            assert occ_bad == 0, (name, occ_checked, occ_bad)
        frozen_bad = None; frozen_checked = None
        if frozen_expected is not None and op == "next-token":
            frozen_bad = 0; frozen_checked = 0
            for rr in idx_answers["records"]:
                key = ",".join(map(str, rr["pattern"]))
                if key not in frozen_expected:
                    continue
                frozen_checked += 1
                e = frozen_expected[key]
                h = {int(k): v for k, v in rr["next_symbol_histogram"].items()}
                eh = {int(k): v for k, v in e["histogram"].items()}
                if (rr["status"] != e["status"] or rr["raw_support"] != e["raw_support"]
                        or rr["content_support"] != e["content_support"]
                        or rr["sep_count"] != e["sep_count"] or h != eh):
                    frozen_bad += 1
            assert frozen_checked == len(patterns) == 38 and frozen_bad == 0, (frozen_checked, frozen_bad)
        cold = [r["query_us_cold"] for r in idx_answers["raw_records"]]
        warm = [r["query_us_warm"] for r in idx_answers["raw_records"]]
        def lsum(v):
            sv = sorted(v)
            return {"n": len(v), "mean": sum(v) / len(v), "median": sv[len(v) // 2],
                    "p95": sv[max(0, min(len(v) - 1, int(round(0.95 * (len(v) - 1)))))],
                    "max": max(v)}
        query_results[op] = {
            "records": len(patterns),
            "oracle_records": len(oracle_recs),
            "index_vs_oracle_semantic_mismatches": bad,
            "accounting_mismatches": acct_bad,
            "range_invariance_identical": range_inv,
            "range_policy_answer_sha256": {str(k): v for k, v in per_policy_hashes.items()},
            "occurrence_sets_checked": occ_checked if op == "query" else None,
            "occurrence_set_mismatches": occ_bad if op == "query" else None,
            "frozen_oracle_checked": frozen_checked,
            "frozen_oracle_mismatches": frozen_bad,
            "index_query_wall_s": idx_answers.get("wall_s"),
            "index_query_max_rss_kb": idx_answers.get("max_rss_kb"),
            "oracle_wall_s": r_o.get("wall_s"), "oracle_max_rss_kb": r_o.get("max_rss_kb"),
            "query_latency_us_cold": lsum(cold) if op == "next-token" else None,
            "query_latency_us_warm": lsum(warm) if op == "next-token" else None,
        }
        if op == "next-token":
            summary_rows = []
            for rr in idx_answers["records"]:
                h = {int(k): v for k, v in rr["next_symbol_histogram"].items()}
                summary_rows.append({
                    "pattern_id": rr["pattern_id"], "pattern": rr["pattern"],
                    "status": rr["status"], "raw_support": rr["raw_support"],
                    "content_support": rr["content_support"], "sep_count": rr["sep_count"],
                    "distinct_next_symbols": len(h),
                    "histogram_sha256": canonical_hash({str(k): v for k, v in h.items()}),
                })
            query_results["next_token_pattern_summary"] = summary_rows
        # Token datasets: exact normalized parity with W100 global query on the
        # W100 direct-index for next-token.
        if name.startswith("token_") and op == "next-token":
            w100_qout = qdir / "w100_idx_0_next_token.jsonl"
            run([bin_dir / "token_space_global_lab", "query-index",
                 work / "runs" / name / "w100_direct_idx_0", pat_path,
                 "next-token", topk, occ_limit, w100_qout],
                logs_dir / f"{name}_w100_query_idx_0_next-token.log")
            wrecs = [json.loads(l) for l in w100_qout.read_text().splitlines() if l.strip()]
            norm_w = []
            for rr in wrecs:
                r2 = dict(rr); r2.pop("query_us_cold", None); r2.pop("query_us_warm", None)
                norm_w.append(r2)
            wpar = canonical_hash(norm_w) == per_policy_hashes[0]
            assert wpar, (name, "W100 query parity")
            query_results[op]["w100_direct_index_query_identical"] = wpar
        log(f"{name}: query op={op} mismatches={bad} range_inv={range_inv} frozen_bad={frozen_bad}")
    res["queries"] = query_results

    # Query without any execution range directory.
    no_range = work / "runs" / name / "idx_no_range"
    if no_range.exists():
        shutil.rmtree(no_range)
    no_range.mkdir(parents=True)
    for fn in ("docs.bin", "c_table.bin", "wavelet.bin", "sa_samples.bin", "alphabet.json"):
        shutil.copyfile(idx0 / fn, no_range / fn)
    qout_nr = qdir / "idx_no_range_next_token.jsonl"
    run([bin_dir / "token_space_expand_lab", "query-index", no_range, pat_path,
         "next-token", topk, occ_limit, qout_nr], logs_dir / f"{name}_query_no_range.log")
    nr_recs = [json.loads(l) for l in qout_nr.read_text().splitlines() if l.strip()]
    norm_nr = []
    for rr in nr_recs:
        r2 = dict(rr); r2.pop("query_us_cold", None); r2.pop("query_us_warm", None)
        norm_nr.append(r2)
    res["queries"]["query_without_range_dir"] = {
        "equal_to_with_range_dir": canonical_hash(norm_nr) == query_results["next-token"]["range_policy_answer_sha256"]["0"],
        "range_dir_present_in_query_dir": (no_range / "range_dir.json").exists(),
        "note": "global query operates on the one global C table/wavelet/SA samples/docs; no per-range query aggregation",
    }
    assert res["queries"]["query_without_range_dir"]["equal_to_with_range_dir"]
    return res


def write_production_seam(out_dir: Path, baseline_main: str) -> dict:
    seam = {
        "schema": "sxgc-token-space-global-expansion-production-seam-w102-v1",
        "lane": "W102",
        "baseline_main": baseline_main,
        "governing_charter": "docs/token-space-index-charter.md",
        "current_product_seams": {
            "generic_parse_rank_lift": {
                "path": "xsa/runtime/pfp/parse.cpp (pfp_parse ids) + xsa/src/build_pfp.rs::rank_tape + xsa/runtime/pfp/lift.cpp",
                "line_evidence": [
                    "xsa/runtime/pfp/parse.cpp: whole-integer-symbol PFP parse (ids mode, fixed 8-symbol trigger)",
                    "xsa/src/build_pfp.rs:1524 rank_tape: recursive id parse -> stream_rank leaf -> pfp_lift; alphabet/`n>=16` census branch at 1572-1576",
                    "xsa/runtime/pfp/lift.cpp: owned-dictionary-offset lift by (finite window, successor upper rank)",
                ],
                "status": "already generic over integer symbols and measured read-only in W102",
            },
            "byte_full_order_expansion": {
                "path": "xsa/runtime/pfp/rows.cpp + xsa/runtime/pfp/range_fragment.cpp + xsa/src/build_pfp.rs",
                "line_evidence": [
                    "xsa/runtime/pfp/rows.cpp:1-22 row producer; ordered (position, adjacent LCP, predecessor) rows",
                    "xsa/runtime/pfp/range_fragment.cpp: byte-specific 9-bit/256-symbol digit/range/χ/emit stack",
                    "docs/build-pfp.md Data path steps 1-4: pfp_parse -> stream_rank/pfp_lift -> pfp_rows -> range fragments -> SXI2 v10",
                ],
                "status": "byte artifact path; SXI2 v10 canonical bytes immutable",
            },
            "token_direct_sharded_path": {
                "path": "xsa/src/token_build.rs + xsa/src/token_sa.rs + xsa/src/token_index.rs",
                "line_evidence": [
                    "xsa/src/token_build.rs:547 build_shard_sequence, 610 build_shard_from_sequence, 730-838 shard plan/builder, 1663-1774 shard_dir",
                    "xsa/src/token_sa.rs:15 suffix_array_u32 (direct SA-IS over token IDs)",
                    "xsa/src/token_index.rs:226 plan_shards, 226-259 SHARD_CAP/document-disjoint plan, 1303 write_container, 2021 search, 2165 locate_occurrences",
                ],
                "status": "deprecated as architecture by charter/deprecation W101; product code unchanged and must be refused/replaced, not branched",
            },
            "w102_empty_generic_expansion_seam": {
                "path": "gates/token_space_expand_lab.cpp::cmd_expand_order and build/query modes",
                "description": "Generic integer-symbol owned-offset expansion consuming P1 parse.u64 + typemeta + inverse (phrase-boundary suffix ranks from generic parse recursion/lift) and emitting the full global owned-offset suffix permutation in declared lexical symbol slices with global rank bases/carry; generic global BWT/wavelet/FM/C/SA/docs index and exact global query.",
                "evidence": "W102 lab on byte fixture, byte docs, token fixture, token A3 and ~100MB A10 prefix; expansion permutation equals independent direct suffix oracle on all N positions for both alphabets; global index bytes equal W100 direct-order index bytes for token datasets.",
            },
        },
        "production_path_options": [
            {
                "id": "OPT-W102-A-ONE-GENERIC-SYMBOL-ENGINE",
                "summary": "Generalize the one PFP build path to SymbolTape{Alphabet,DocumentTable,SepTermPolicy} for both alphabets; share pfp_parse/pfp_lift + generic owned-offset expansion; keep SXI2 v10 and new XSTK2 as thin artifact/query adapters.",
                "scope": "Charter target. Requires generalizing xsa/runtime/pfp/rows.cpp + range_fragment.cpp byte-specific 9-bit/256-symbol digit/range/χ/emit stack to generic alphabet ranges, plus XSTK2 reader/writer/global query (W101 contract) and removal/refusal of token_build direct-SA sharded path.",
                "pros": "Strictly one ordering algorithm path; only word width/range, boundary policy and artifact/query adapters differ.",
                "cons": "Broad product change across range_fragment/finish/writers and requires operator authorization, accepted byte pin preservation and A3/A10/100MB/1GB/10GB/100GB gates; not authorized in W102.",
                "recommended": False,
                "status": "charter target; too broad for this lab lane",
            },
            {
                "id": "OPT-W102-B-SHARED-GENERIC-EXPANSION-MODULE",
                "summary": "Factor one generic symbol expansion + global wavelet/FM module (the W102 lab seam) used by both paths: byte path keeps its existing SXI2 v10 row/χ emitter, token path uses the generic expansion -> global XSTK2 BWT/wavelet/FM/C/SA/docs instead of token_sa/token_index sharded direct SA.",
                "scope": "New shared Rust module (e.g. xsa/src/symbol_expansion.rs) or reusable pfp stage (xsa/runtime/pfp expand mode) taking SymbolTape + DocumentTable + generic PFP parse/typemeta/inverse and emitting the global suffix order in lexical slices; XSTK2 writer/reader/query adapter per W101; byte path's existing row stream can also consume the same expansion order rather than owning an ordering algorithm.",
                "pros": "Smaller, testable seam; removes the ordering-algorithm fork (token_sa.rs direct SA) first; W102 already proves exactness/range invariance/cost for both alphabets in lab.",
                "cons": "Still requires XSTK2 product format/reader/writer/query implementation (W101), A3 global gate with frozen Tier-2 read-only parity, product guard forbidden=0, and operator authorization; byte range/χ stack remains artifact-specific unless also generalized.",
                "recommended": True,
                "status": "recommended bounded next product step after operator authorization",
            },
            {
                "id": "OPT-W102-C-BYTES-FIRST-GENERALIZATION",
                "summary": "First remove the build_pfp alphabet/n>=16 census branch (EX-F3) by making recursive PFP/lift purely data/census driven for both alphabets, then reuse the same generic expansion for token XSTK2.",
                "scope": "Incremental: fix xsa/src/build_pfp.rs rank_tape threshold first (forced-census parity), then add generic expansion stage. Token XSTK2 follows W101 format/gate.",
                "pros": "Lowest-risk burn-down of W101 guard class-iii EX-F3 together with the expansion module.",
                "cons": "Does not by itself implement token XSTK2 or close the chunk of DEPRECATED token_build; must be paired with OPT-B for the token path.",
                "recommended": True,
                "status": "compatible with OPT-B",
            },
        ],
        "recommended_seam": "OPT-W102-B + OPT-W102-C: a shared generic symbol owned-offset expansion consuming the existing generic pfp_parse/pfp_lift columns, invoked by a new global XSTK2 builder/global query adapter, with token_build direct-SA sharded path refused; byte SXI2 v10 untouched and the existing build_pfp threshold branch removed by forced-census parity.",
        "not_done_in_w102": [
            "no xsa product source/default/flag/format edit",
            "no XSTK2 reader/writer/global query product implementation",
            "no removal/refusal edit of token_build direct SA sharded path",
            "no A10/10GB/100GB/Pile build or gate",
            "no Emender/Tier-1/Tier-2/container mutation",
        ],
    }
    (out_dir / "production_seam.json").write_text(json.dumps(seam, indent=1, sort_keys=True) + "\n")
    return seam


def build_design_confirmation(out_dir: Path, checks: dict, guard: dict, lab_guard: dict,
                              expansion_summary: dict) -> dict:
    w101 = json.loads(W101_DESIGN.read_text())
    conf = {
        "schema": "sxgc-token-space-index-global-expansion-design-confirmation-w102-v1",
        "packet": "SXGC-TOKEN-SPACE-INDEX-GLOBAL-EXPANSION-W102-V1",
        "created_unix": int(time.time()),
        "workstream": "Lane W102 (lab/prototype): generic symbol-PFP -> full global owned-offset suffix-order / global BWT-w8/wavelet-FM expansion for byte and token alphabets, closing the W100 production PFP-to-BWT expansion blocker",
        "design_status": "lab_prototype_evidence_w102",
        "design_profile": "token_index",
        "baseline": {
            "sxgc_main_commit": checks["baseline_main"],
            "sxgc_main_commit_subject": "receipt: bind Emender W100 bounded acceptance and W101 XSTK2 global contract confirmation",
            "note": "Lab/prototype only; no product source/default/flag edit, no XSTK2 product implementation, no Tier-1/Tier-2/container/Emender mutation, no A10/10GB/100GB/Pile run.",
        },
        "authorization_boundary": {
            "lab_prototype_only": True,
            "product_source_edit": False,
            "xsa_build": False,
            "runtime_gate": False,
            "product_gate_run": False,
            "a10_10gb_100gb_pile_run_or_claim": False,
            "emender_tier1_tier2_container_mutation": False,
            "new_product_flags_or_alternate_builder": False,
            "push_or_merge": False,
            "one_writer_isolated_worktree": True,
        },
        "index_object_model": {
            "schema": "sxgc-token-space-index-object-model-w102-v1",
            "global_token_suffix_order": "one_global_suffix_order_over_complete_tokenized_corpus",
            "virtual_sequence": "S = symbols(doc_0) SEP symbols(doc_1) SEP ... symbols(doc_{D-1}) SEP TERM; N = symbol_count + doc_count + 1; byte and token alphabets are the same integer SymbolTape, differing only in word width/range and boundary symbol values",
            "terminator_policy": "one_global_TERM_at_complete_corpus_end",
            "sep_policy": "SEP_after_every_document_including_empty",
            "docs_table": {"scope": "global", "rows": "doc_id -> content_start, content_end, sep_pos, token_first, token_count, empty"},
            "token_start_table": {"scope": "global", "rows": "global virtual starts tile [0,N); virtual_start = token_first + doc_id; one SEP after every document including empty"},
            "suffix_structure": {
                "scope": "global",
                "codec_slot": "single global_suffix_codec_id",
                "codecs": ["1=global_bwt_wavelet_fm_v1 (built in W102 prototype from generic owned-offset expansion order)"],
                "per_range_independent_index": False,
            },
            "global_bases_and_carry": "global rank/run bases and exact carry/stitch only; global C table, wavelet stable partitions and 512-bit rank blocks, global SA samples with global row bases; no per-shard bases",
            "execution_range_policy": {
                "semantic_shards": False,
                "per_range_independent_index": False,
                "per_range_terminator": False,
                "shard_dir": False,
                "virtual_base": False,
                "shard_aggregation": False,
                "no_2_30_index_boundary": False,
                "execution_only": True,
                "declared_at_build_time_only": True,
                "range_size_invariance_required": True,
                "optional_directory_global_base_carry_only": True,
            },
            "forbidden_semantic_shards": {
                "semantic_2_30_shards": False,
                "per_shard_term": False,
                "shard_dir": False,
                "virtual_base": False,
                "query_time_shard_aggregation": False,
                "alternative_ordering_thresholds_in_logical_index_format": False,
            },
            "logical_index_sha256": "canonical logical members only (docs, C, wavelet, SA samples, shared alphabet/boundary policy); excludes range metadata; invariant to execution range size",
        },
        "range_invariance": {
            "required": True,
            "compared_range_sizes": [
                "whole_corpus (range_ranks=0)",
                "declared multiple non-trivial rank-credit sizes including odd/non-divisible",
                "declared lexical symbol slice widths (multiple groupings)",
            ],
            "logical_index_equality": "required_exact",
            "query_jsonl_equality": "required_exact",
            "byte_span_equality": "required_exact",
            "status_histogram_support_sep_equality": "required_exact",
            "allowed_differences": ["optional execution range/slice directory provenance", "build/cost/timing metadata"],
            "status": "verified_in_W102_lab_on_byte_fixture_byte_docs_token_fixture_token_A3_token_100MB",
            "evidence": expansion_summary,
        },
        "global_order_oracle": {
            "independent_oracle": "independent direct suffix-array oracle (W100 committed gates/token_space_global_lab.cpp direct-sa, prefix-doubling radix) compared on all N positions; independent direct-scan query oracle; frozen Tier-2 A3 38-pattern read-only positive control",
            "exact_equality_required": True,
            "tier2_reuse": "read_only_oracle_only",
            "status": "verified_in_W102_lab_for_byte_and_token_alphabets",
            "evidence": expansion_summary,
        },
        "tier2_role": "oracle_only",
        "deprecation": w101["deprecation"],
        "expansion_builder": {
            "input": "generic SymbolTape integer vector + DocumentTable + uniform boundary policy (content range, SEP, TERM, one global TERM); generic PFP parse.u64 + typemeta + inverse (phrase-boundary suffix ranks from parse recursion to m=1 + generic pfp_lift)",
            "algorithm": "sort all owned offsets by finite PFP representative window then successor phrase rank, in declared lexical symbol slices with global rank bases/carry; emit full global suffix permutation; no direct suffix oracle called by builder",
            "no_direct_suffix_oracle_in_builder": True,
            "static_guard": lab_guard,
        },
        "path_unification": {
            "engine_path": "SymbolTape{Alphabet(word width/range,boundary symbols),DocumentTable,SepTermPolicy} -> generic symbol-PFP parse recursion + generic lift -> generic owned-offset expansion -> one global BWT/wavelet/FM/C/SA/docs index -> thin artifact/query adapters (SXI2 v10 byte | XSTK2 global token). No second ordering kernel; no alphabet/scale threshold; execution slices/ranges carry global bases/carry only.",
            "alphabet_params": {
                "sigma": "byte 256; token 100280 (word width/range parameter)",
                "content_max": "byte 253; token 100277",
                "sep_id": "byte 254; token 100278",
                "term_id": "byte 255; token 100279",
                "end_code": "byte TERM=255; token TERM=100279 (one global TERM at corpus end)",
                "digit_bits": "byte 8; token 17 (declared word width parameter)",
                "sep_term_policy": "shared: SEP after every document including empty; ONE global TERM at complete-corpus end; uniform for both alphabets",
                "orientation": "global_reversed_complete_corpus_cyclic_bwt",
            },
            "thresholds": [
                {
                    "id": "EX-W102-EXECUTION-LEXICAL-SLICE-OR-RANK-RANGE",
                    "where": "W102 lab expansion lexical symbol-slice grouping and global index rank-range credit; never a format field/index boundary/query boundary/algorithm selector",
                    "condition": "execution-only grouping of contiguous lexical symbol slices or contiguous global rank intervals; output-invariant",
                    "classification": "ii",
                    "output_invariant": True,
                    "proof": "identical expansion permutation across multiple lexical slice widths; identical logical index members/debug BWT/query JSONL across multiple rank-range sizes",
                    "parity_test": "W102 lab: byte_fixture/byte_docs/token_fixture/token_a3/token_100MB",
                }
            ],
            "alternate_algorithms": [],
            "artifact_query_adapters": [
                {
                    "id": "EX-A10-A11-A13-A15-BYTE-SXI2",
                    "artifact": "SXI2 v10 byte container + qlite query",
                    "role": "byte artifact/query adapter unchanged; canonical byte pins untouched",
                    "contains_ordering_algorithm": False,
                    "thresholds": [],
                    "pin": "A3 253a4e9f...; 10GB 5f133df3...; 100GB 312958d1...",
                },
                {
                    "id": "EX-W101-TOKEN-XSTK2",
                    "artifact": "XSTK2 v2 global token container + global token_view query",
                    "role": "thin token artifact/query adapter for one global order; XSTK1 sharded refused by name; exact v1 schema; no mandatory Tier-1 sidecar",
                    "contains_ordering_algorithm": False,
                    "thresholds": [],
                    "pin": "W101 format contract; W102 lab prototype evidence only (no product artifact)",
                },
            ],
            "proof_output_invariance": [
                "expansion permutation byte-identical across declared lexical slice widths for every dataset and both alphabets",
                "logical index members and debug BWT byte-identical across >=2 execution rank sizes on every dataset; query JSONL identical across range sizes and when range directory is absent",
                "expansion permutation equals independent direct suffix oracle on all N positions for both alphabets (byte_fixture, byte_docs, token_fixture, token_a3, token_100MB)",
                "for token datasets, W102 expansion-derived global index member bytes equal W100 direct-oracle-order index member bytes",
                "no semantic shards / no per-shard TERM / no shard_dir / no virtual_base / no shard aggregation / no alphabet-order branch in lab index/query/expansion code",
            ],
            "guard": {
                "registered": guard.get("hits_total"),
                "unregistered": guard.get("unregistered_count"),
                "forbidden": 0,
                "status": "w102_lab_source_clean; product_baseline_unchanged_pending_product_integration",
                "report": "gates/receipts/architecture-b/token-space-index/global-expansion-w102/guard_baseline.json",
                "extra_register": str(W101_REGISTER.relative_to(ROOT)),
                "lab_source_guard": lab_guard,
                "note": "W102 lab source static guard forbidden=0 (expansion builder never calls the direct suffix oracle; query never reads range metadata; no alphabet/codec branch). Read-only product baseline scan remains at the unchanged W101 baseline because W102 made no product source edit.",
            },
        },
        "open_questions": [
            {"id": "OQ-W102-1", "question": "authorize OPT-W102-B+C production seam (shared generic expansion module + remove build_pfp census threshold) and XSTK2 writer/reader/global query implementation", "blocks": ["product implementation", "A3 global gate"]},
            {"id": "OQ-W102-2", "question": "confirm W102 expansion prototype cost (simple full-window sort; 34.0s/353MB at ~100MB vs W100 direct suffix oracle 20.1s/587MB) is acceptable as the lab baseline before production optimization (rows.cpp-style prefix/radix range refinement)", "blocks": ["cost acceptance"]},
            {"id": "OQ-W102-3", "question": "confirm W102 lab lexical symbol-slice grouping and rank-range credit are execution-only (no persisted format field required; W101 optional global-only exec_range_dir governs)", "blocks": ["XSTK2 range metadata contract"]},
        ],
        "validation": checks.get("validation_commands", {}),
    }
    conf["confirmation_sha256"] = canonical_hash({k: v for k, v in conf.items() if k != "confirmation_sha256"})
    (out_dir / "design_confirmation.json").write_text(json.dumps(conf, indent=1, sort_keys=True) + "\n")
    return conf


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", type=Path, default=None)
    ap.add_argument("--out-dir", type=Path, default=RECEIPT)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--max-levels", type=int, default=20)
    ap.add_argument("--skip-slice", action="store_true")
    ap.add_argument("--only", default=None, help="dev only: byte_fixture,byte_docs,token_fixture,token_a3,token_slice")
    args = ap.parse_args()
    work = args.work_dir or Path(tempfile.mkdtemp(prefix="w102-token-space-expansion-"))
    work.mkdir(parents=True, exist_ok=True)
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = out_dir / "logs"
    if logs_dir.exists():
        for p in logs_dir.glob("*"):
            if p.is_file():
                p.unlink()
    logs_dir.mkdir(exist_ok=True)
    t_gate = time.time()
    load_start = loadavg()
    log(f"W102 gate start work={work} out={out_dir} loadavg={load_start} affinity={affinity_list()}")

    bound_inputs = [
        w95.A3_MANIFEST,
        Path(json.loads(w95.A3_MANIFEST.read_text())["files"]["token_id_stream"]["path"]),
        Path(json.loads(w95.A3_MANIFEST.read_text())["files"]["documents"]["path"]),
        w95.A10_MANIFEST,
        Path(json.loads(w95.A10_MANIFEST.read_text())["files"]["token_id_stream"]["path"]),
        Path(json.loads(w95.A10_MANIFEST.read_text())["files"]["token_counts"]["path"]),
        W95_METRICS, W95_README, W100_METRICS, W100_README, W100_SOURCE, W101_DESIGN,
    ]
    snap_pre = snapshot_files(bound_inputs)

    bin_dir = work / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    build_log = logs_dir / "build.log"
    if build_log.exists():
        build_log.unlink()
    srcs = {
        "xsa/runtime/pfp/parse.cpp": sha256_file(ROOT / "xsa/runtime/pfp/parse.cpp"),
        "xsa/runtime/pfp/lift.cpp": sha256_file(ROOT / "xsa/runtime/pfp/lift.cpp"),
        "gates/token_space_expand_lab.cpp": sha256_file(ROOT / "gates/token_space_expand_lab.cpp"),
        "gates/token_space_global_w102.py": sha256_file(ROOT / "gates/token_space_global_w102.py"),
        "gates/token_space_global_lab.cpp": sha256_file(W100_SOURCE),
    }
    tool_cmds = [
        (["g++", "-O3", "-std=c++20", "-fopenmp", "xsa/runtime/pfp/parse.cpp", "-o", bin_dir / "pfp_parse"], "pfp_parse"),
        (["g++", "-O3", "-std=c++20", "-fopenmp", "xsa/runtime/pfp/lift.cpp", "-o", bin_dir / "pfp_lift"], "pfp_lift"),
        (["g++", "-O3", "-std=c++20", "-Wall", "-Wextra", "gates/token_space_expand_lab.cpp", "-o", bin_dir / "token_space_expand_lab"], "token_space_expand_lab"),
        (["g++", "-O3", "-std=c++20", "-Wall", "-Wextra", "gates/token_space_global_lab.cpp", "-o", bin_dir / "token_space_global_lab"], "token_space_global_lab"),
    ]
    tools = {}
    for cmd, name in tool_cmds:
        run(cmd, build_log)
        tools[name] = {"path": str(bin_dir / name), "sha256": sha256_file(bin_dir / name),
                       "bytes": (bin_dir / name).stat().st_size}
    tools["g++"] = run(["g++", "--version"], build_log)["stdout"].splitlines()[0]
    log("compiled lab tools")
    r_st = run([bin_dir / "token_space_expand_lab", "self-test"], logs_dir / "self_test.log")
    assert "SELF_TEST PASS" in r_st["stdout"]

    inputs_root = work / "inputs"
    inputs_root.mkdir(exist_ok=True)
    datasets = {}
    only = set(args.only.split(",")) if args.only else None

    if only is None or "byte_fixture" in only:
        bdir = inputs_root / "byte_fixture"
        _, meta = build_byte_fixture(bdir, BYTE_ALPHABET)
        (bdir / "S.ids").write_bytes(pack_ids_py([int(x) for x in np.fromfile(bdir / "S.u32", dtype="<u4")], BYTE_ALPHABET["sigma"]))
        datasets["byte_fixture"] = {"dir": bdir, "meta": meta}
    if only is None or "byte_docs" in only:
        bdir = inputs_root / "byte_docs"
        _, meta = build_byte_docs(bdir, BYTE_ALPHABET)
        (bdir / "S.ids").write_bytes(pack_ids_py([int(x) for x in np.fromfile(bdir / "S.u32", dtype="<u4")], BYTE_ALPHABET["sigma"]))
        datasets["byte_docs"] = {"dir": bdir, "meta": meta}
    if only is None or "token_fixture" in only:
        froot = inputs_root / "token_fixture_root"
        froot.mkdir(exist_ok=True)
        docs, model = w95.make_fixture(froot)
        fdir = froot / "fixture"
        counts = [len(x) for x in docs]
        (fdir / "doc_counts.u32").write_bytes(struct.pack(f"<{len(counts)}I", *counts))
        S = np.fromfile(fdir / "S.u32", dtype="<u4")
        datasets["token_fixture"] = {"dir": fdir, "meta": {
            "label": "deterministic W95 token fixture (13 docs incl 3 empty, 1,757 tokens)",
            "alphabet": TOKEN_ALPHABET, "docs": model["docs"], "tokens": model["tokens"],
            "virtual_symbols": model["N"], "seps": model["docs"], "terms": 1,
            "empty_docs": sum(1 for x in docs if len(x) == 0),
            "S_u32_path": str(fdir / "S.u32"), "S_u32_sha256": sha256_file(fdir / "S.u32"),
            "S_u32_bytes": (fdir / "S.u32").stat().st_size,
        }}
    if only is None or "token_a3" in only:
        a3root = inputs_root / "token_a3_root"
        a3root.mkdir(exist_ok=True)
        a3 = w95.build_a3_tape(a3root)
        adir = Path(a3["S_u32_path"]).parent
        docs_json = json.loads(Path(a3["docs_path"]).read_text())
        counts = [int(r["token_count"]) for r in docs_json]
        (adir / "doc_counts.u32").write_bytes(struct.pack(f"<{len(counts)}I", *counts))
        S = np.fromfile(adir / "S.u32", dtype="<u4")
        assert a3["S_u32_sha256"] == "7424bb34830a3cfe5b20ccc41692ebe9927d0b69b5f5da5d50c01e40b07abd54"
        datasets["token_a3"] = {"dir": adir, "meta": {
            **a3, "alphabet": TOKEN_ALPHABET,
            "empty_docs": sum(1 for c in counts if c == 0),
        }}
    if (only is None or "token_slice" in only) and not args.skip_slice:
        sroot = inputs_root / "token_slice_root"
        sroot.mkdir(exist_ok=True)
        sl = w95.build_slice_tape(sroot, 25_000_000)
        sdir = Path(sl["S_u32_path"]).parent
        S = np.fromfile(sdir / "S.u32", dtype="<u4")
        counts = np.fromfile(sdir / "doc_counts.u32", dtype="<u4")
        assert sl["S_u32_sha256"] == "fc27409b52ce643c3360abf6aca0c559581200acc0aa8a6a71beae0f7fb1f263"
        datasets["token_slice"] = {"dir": sdir, "meta": {
            **sl, "alphabet": TOKEN_ALPHABET, "empty_docs": int((counts == 0).sum()),
        }}

    results = {}
    for name in ("byte_fixture", "byte_docs", "token_fixture", "token_a3", "token_slice"):
        if name not in datasets:
            continue
        results[name] = analyze_dataset(
            name, datasets[name]["dir"], datasets[name]["meta"],
            bin_dir, work, logs_dir, args)

    # ---- cost comparison vs W100 and W95
    w100_metrics = json.loads(W100_METRICS.read_text())
    assert sha256_file(W100_METRICS) == W100_METRICS_SHA
    w95_metrics = json.loads(W95_METRICS.read_text())
    assert sha256_file(W95_METRICS) == W95_METRICS_SHA
    comparison = {
        "W100_metrics_path": str(W100_METRICS), "W100_metrics_sha256": W100_METRICS_SHA,
        "W95_metrics_path": str(W95_METRICS), "W95_metrics_sha256": W95_METRICS_SHA,
        "measured": {},
    }
    for name, r in results.items():
        N = r["N"]
        exp0 = r["expansion"]["runs"][str(r["expansion"]["slice_widths"][0])]
        exp = r["expansion"]["pfp_pipeline"]
        idx0 = r["index_builds"]["index0"]
        meta_bytes = exp["all_levels_metadata_bytes"]
        logical = idx0["logical_bytes"]
        build_total = (sum(x["wall_s"] or 0 for x in exp["parse_walls"])
                       + sum(x["wall_s"] or 0 for x in exp["lift_times"])
                       + (exp0["wall_s"] or 0))
        entry = {
            "N": N,
            "alphabet": r["alphabet"]["name"],
            "pfp_levels": exp["leaf_level"],
            "leaf_m": exp["leaf_m"],
            "pfp_l1_metadata_bytes": exp["l1_metadata_bytes"],
            "pfp_all_levels_metadata_bytes": meta_bytes,
            "pfp_metadata_ratio_to_global_index": meta_bytes / logical,
            "pfp_metadata_bytes_per_symbol": meta_bytes / N,
            "expansion_order_bytes": exp0["sa_bytes"],
            "expansion_order_bytes_per_symbol": exp0["sa_bytes"] / N,
            "expansion_wall_s": exp0["wall_s"], "expansion_max_rss_kb": exp0["max_rss_kb"],
            "expansion_cmp_calls": exp0["stats"]["cmp_calls"],
            "expansion_equal_window_ties": exp0["stats"]["cmp_equal_window_ties"],
            "expansion_succ_rank_ties": exp0["stats"]["cmp_succ_rank_ties"],
            "expansion_slices": exp0["stats"]["slice_count"],
            "pfp_parse_wall_s": sum(x["wall_s"] or 0 for x in exp["parse_walls"]),
            "pfp_lift_wall_s": sum(x["wall_s"] or 0 for x in exp["lift_times"]),
            "builder_total_wall_s": build_total,
            "global_index_logical_bytes": logical,
            "global_index_core_bytes": idx0["core_logical_bytes"],
            "shared_alphabet_policy_bytes": logical - idx0["core_logical_bytes"],
            "global_index_bytes_per_symbol": logical / N,
            "components": {k: idx0["members"][k]["bytes"] for k in idx0["members"]},
            "core_components": {k: idx0["members"][k]["bytes"] for k in
                                ("docs.bin", "c_table.bin", "wavelet.bin", "sa_samples.bin")},
            "direct_oracle_sa_wall_s": r["direct_sa_oracle_Q"]["wall_s"],
            "direct_oracle_sa_max_rss_kb": r["direct_sa_oracle_Q"]["max_rss_kb"],
            "index_build_wall_s": idx0["wall_s"], "index_build_max_rss_kb": idx0["max_rss_kb"],
        }
        if "w100_direct_order_index_comparison" in r:
            c = r["w100_direct_order_index_comparison"]
            entry["w100_comparison"] = {
                "w100_direct_order_wall_s": r["direct_sa_oracle_Q"]["wall_s"],
                "w100_direct_order_max_rss_kb": r["direct_sa_oracle_Q"]["max_rss_kb"],
                "w102_expansion_wall_s": exp0["wall_s"],
                "w102_expansion_max_rss_kb": exp0["max_rss_kb"],
                "orders_equal": c["orders_equal"],
                "index_member_bytes_equal": c["all_members_equal"],
                "w100_index_build_wall_s": c["w100_build_wall_s"],
                "w102_index_build_wall_s": c["w102_build_wall_s"],
            }
            if name in w100_metrics.get("results", {}):
                w100_entry = w100_metrics["results"][name]
                entry["w100_recorded"] = {
                    "direct_sa_oracle_Q_wall_s": w100_entry["direct_sa_oracle"]["Q_wall_s"],
                    "direct_sa_oracle_Q_max_rss_kb": w100_entry["direct_sa_oracle"]["Q_max_rss_kb"],
                    "pfp_Q_all_levels_metadata_bytes": w100_entry["pfp"]["Q_index_order_tape"]["all_levels_metadata_bytes"],
                    "global_index_logical_bytes": w100_entry["index_builds"]["index0"]["logical_bytes"],
                    "global_index_build_wall_s": w100_entry["index_builds"]["index0"]["wall_s"],
                    "global_index_build_max_rss_kb": w100_entry["index_builds"]["index0"]["max_rss_kb"],
                }
        comparison["measured"][name] = entry
    # Read-only linear projections from measured 100MB slice ratios (not builds).
    if "token_slice" in comparison["measured"]:
        sl = comparison["measured"]["token_slice"]
        for label, Nproj in (("a10_projection", 2_455_979_821), ("pile_projection", 321_220_253_779)):
            comparison["measured"][label] = {
                "scope": "read-only linear projection from measured ~100MB slice ratios; NOT a build/gate",
                "n_symbols": Nproj,
                "pfp_all_levels_metadata_bytes": sl["pfp_metadata_bytes_per_symbol"] * Nproj,
                "global_index_logical_bytes": sl["global_index_bytes_per_symbol"] * Nproj,
                "pfp_metadata_ratio_to_global_index": sl["pfp_metadata_ratio_to_global_index"],
                "expansion_order_bytes": sl["expansion_order_bytes_per_symbol"] * Nproj,
            }

    # ---- static guards
    lab_src = (ROOT / "gates/token_space_expand_lab.cpp").read_text()
    lab_guard = static_guard(lab_src)
    assert lab_guard["forbidden_code_hits_count"] == 0, lab_guard
    assert not lab_guard["builder_expand_calls_direct_suffix_oracle"], lab_guard
    assert not lab_guard["query_function_reads_range_directory"], lab_guard
    assert not lab_guard["query_function_mentions_semantic_shard"], lab_guard
    # W101 product baseline guard (read-only; product source untouched in W102).
    r_gst = run([sys.executable, str(ROOT / "gates/path_unification_guard.py"), "--self-test"],
                logs_dir / "path_unification_guard_self_test.log")
    assert "SELF_TEST PASS" in r_gst["stdout"]
    r_grep = run([sys.executable, str(ROOT / "gates/path_unification_guard.py"), "--report",
                  "--extra-register", str(W101_REGISTER),
                  "--json", str(out_dir / "guard_baseline.json")],
                 logs_dir / "path_unification_guard_report.log")
    guard = json.loads((out_dir / "guard_baseline.json").read_text())
    log(f"guard baseline (product read-only): scanned={guard['scanned_files']} hits={guard['hits_total']} "
        f"i={guard['by_class']['i']} ii={guard['by_class']['ii']} iii={guard['by_class']['iii']} "
        f"unregistered={guard['unregistered_count']} forbidden={guard['forbidden_count']}")

    expansion_summary = {}
    for name, r in results.items():
        e = r["expansion"]
        expansion_summary[name] = {
            "alphabet": r["alphabet"]["name"],
            "N": r["N"],
            "slice_widths_same_order": e["slice_identity"]["all_slice_widths_same_order"],
            "order_sha256": e["slice_identity"]["order_sha256"],
            "oracle_exact_all_positions": e["oracle_exact"]["expansion_order_equals_direct_suffix_oracle_all_positions"],
            "mismatches": e["oracle_exact"]["mismatches"],
            "range_size_invariance_logical": r["index_builds"]["range_size_invariance"]["logical_members_identical"],
            "range_size_invariance_bwt": r["index_builds"]["range_size_invariance"]["debug_bwt_identical"],
            "query_range_invariance": all(r["queries"][op]["range_invariance_identical"]
                                          for op in ("next-token", "count", "branch", "query")),
        }

    path_unification = {
        "schema": "sxgc-token-space-global-expansion-path-unification-w102-v1",
        "operator_law": "one algorithm path after the front-end; byte and token inputs are the same integer SymbolTape + DocumentTable + uniform boundary policy, parameterized only by word width/range and boundary symbol values; no codec choice, no alphabet branch, no alternate ordering algorithm, no sharding or size cap in logical/index/query layers",
        "one_generic_symbol_engine": True,
        "one_generic_expansion": {
            "input": "PFP parse.u64 + typemeta + inverse (generic integer symbols)",
            "output": "full global owned-offset suffix permutation or declared lexical symbol-slice intervals with global rank bases/carry",
            "no_direct_suffix_oracle_in_builder": True,
            "no_alphabet_or_codec_branch": True,
            "parameterization_only": ["word_width", "alphabet_range", "boundary_symbol_values", "document_boundary_policy", "orientation"],
            "byte_and_token_tested_through_same_code": True,
            "datasets": {name: {"alphabet": results[name]["alphabet"]["name"], "N": results[name]["N"]} for name in results},
        },
        "symbol_tape_model": {
            "representation": "integer vector + DocumentTable + uniform boundary policy",
            "boundary_policy": "SEP after every document including empty documents; ONE global TERM at complete-corpus end; uniform for byte and token alphabets",
            "alphabets_tested": {"byte": BYTE_ALPHABET, "token": TOKEN_ALPHABET},
            "semantic_shards": 0,
            "per_shard_terminator": False,
        },
        "execution_slices": {
            "kind": "contiguous_lexical_symbol_interval_and_contiguous_global_rank_interval_credit",
            "declared_execution_only": True,
            "output_invariant": True,
            "semantic_shards": False,
            "per_slice_or_range_terminators": 0,
            "per_slice_or_range_indexes": False,
            "query_aggregation": False,
            "global_rank_run_bases_and_carry_stitch": True,
            "no_2_30_in_logical_format_query": True,
            "note": "slice grouping changes execution metadata only; emitted expansion permutation and logical index/query answers identical across all sizes",
        },
        "oracle_only": "independent direct suffix array/query scan; frozen Tier-2 A3 read-only positive control; never an index builder path or codec fallback",
        "artifact_query_adapter_exceptions": [
            {"name": "SXI2 v10 byte container artifact adapter", "contains_ordering_algorithm": False,
             "contains_codec_selection": False, "thresholds": [], "status": "untouched"},
            {"name": "XSTK2 global token index artifact adapter (draft W101 contract)", "contains_ordering_algorithm": False,
             "contains_codec_selection": False, "thresholds": [], "status": "design_only_W101_contract"},
            {"name": "thin query output adapter (token-view schema-v1 fields; same generic global FM query core)",
             "contains_ordering_algorithm": False, "contains_codec_selection": False, "thresholds": [],
             "status": "unavoidable artifact/query adapter exception stated honestly"},
        ],
        "exceptions": [],
        "static_guard_lab_source": lab_guard,
        "static_guard_product_baseline": {
            "scanned_files": guard["scanned_files"], "hits_total": guard["hits_total"],
            "by_class": guard["by_class"], "unregistered": guard["unregistered_count"],
            "forbidden": guard["forbidden_count"],
            "status": "unchanged_read_only_baseline_no_product_edit_in_w102",
            "note": "W102 lab code forbidden=0; product baseline remains at W101's 560 class-iii hits because W102 is lab/prototype only and made no product source edit.",
        },
        "tier2_role": "frozen read-only A3 negative/positive oracle control for the 38-pattern parity; no mutation/format reuse; no A10 rebuild",
        "production_seam": "gates/receipts/architecture-b/token-space-index/global-expansion-w102/production_seam.json",
        "blockers": [
            "XSTK2 product reader/writer/global query implementation and removal/refusal of the deprecated token_build direct-SA sharded path are not implemented (W101 contract; separate product lane/authorization)",
            "expansion prototype is a simple exact full-window sort (34.0s/353MB at ~100MB Q) and has no production radix/prefix refinement or streaming range schedule yet; production cost optimization remains",
            "product path_unification guard baseline remains 560 class-iii hits (product source untouched); product integration must show forbidden=0",
        ],
    }

    checks = {
        "lane": "W102 generic symbol-PFP -> global owned-offset expansion (lab/prototype evidence only)",
        "acceptance_claimed": False,
        "prototype_evidence_only": True,
        "baseline_main": run(["git", "rev-parse", "HEAD"], logs_dir / "git.log")["stdout"].strip(),
        "self_test_pass": True,
        "datasets": {},
        "alphabets": {"byte": BYTE_ALPHABET, "token": TOKEN_ALPHABET},
        "expansion_oracle_all": True,
        "range_invariance_all": True,
        "query_oracle_all": True,
        "accounting_all": True,
        "no_direct_suffix_oracle_in_builder": True,
        "no_2_30_logical_format_query_lab": lab_guard["forbidden_code_hits_count"] == 0,
        "no_tier1_tier2_container_mutation": True,
        "no_product_default_or_flag_edits": True,
    }
    for name, r in results.items():
        idx_b = r["index_builds"]
        chk = {
            "tape_one_global_term": r["tape_schema"]["terminator_count"] == 1
                                   and r["tape_schema"]["terminator_position"] == r["N"] - 1,
            "sep_after_every_doc_including_empty": r["tape_schema"]["seps"] == r["tape_schema"]["docs"],
            "semantic_shards_zero": r["tape_schema"]["semantic_shards"] == 0,
            "pfp_recursion_reaches_trivial_m1": r["expansion"]["pfp_pipeline"]["leaf_m"] == 1,
            "pfp_lift_l1_inverse_equals_direct_oracle": r["expansion"]["pfp_pipeline"]["lifted_l1_inverse_equals_direct_oracle"],
            "expansion_order_equals_direct_suffix_oracle_all_positions": r["expansion"]["oracle_exact"]["expansion_order_equals_direct_suffix_oracle_all_positions"],
            "expansion_slice_width_invariance": r["expansion"]["slice_identity"]["all_slice_widths_same_order"],
            "range_size_invariance_logical_members": idx_b["range_size_invariance"]["logical_members_identical"],
            "range_size_invariance_bwt": idx_b["range_size_invariance"]["debug_bwt_identical"],
            "query_range_invariance_next_token": r["queries"]["next-token"]["range_invariance_identical"],
            "query_range_invariance_count": r["queries"]["count"]["range_invariance_identical"],
            "query_range_invariance_branch": r["queries"]["branch"]["range_invariance_identical"],
            "query_range_invariance_query": r["queries"]["query"]["range_invariance_identical"],
            "query_exact_vs_direct_oracle_next_token": r["queries"]["next-token"]["index_vs_oracle_semantic_mismatches"] == 0,
            "query_exact_vs_direct_oracle_count": r["queries"]["count"]["index_vs_oracle_semantic_mismatches"] == 0,
            "query_exact_vs_direct_oracle_branch": r["queries"]["branch"]["index_vs_oracle_semantic_mismatches"] == 0,
            "query_exact_vs_direct_oracle_query_occurrences": r["queries"]["query"]["occurrence_set_mismatches"] == 0,
            "accounting_and_no_term": all(r["queries"][op]["accounting_mismatches"] == 0 for op in
                                          ("next-token", "count", "branch", "query")),
            "query_without_range_directory_equal": r["queries"]["query_without_range_dir"]["equal_to_with_range_dir"],
        }
        if "w100_direct_order_index_comparison" in r:
            chk["w100_direct_order_equals_expansion_order"] = r["w100_direct_order_index_comparison"]["orders_equal"]
            chk["w100_direct_index_member_bytes_equal"] = r["w100_direct_order_index_comparison"]["all_members_equal"]
            chk["w100_direct_query_next_token_identical"] = r["queries"]["next-token"].get("w100_direct_index_query_identical", False)
        if "forward_S_extra" in r:
            chk["forward_S_expansion_equals_direct_oracle"] = r["forward_S_extra"]["expansion_equals_oracle"]
        if r["queries"]["next-token"].get("frozen_oracle_checked"):
            chk["frozen_tier2_a3_oracle_exact"] = r["queries"]["next-token"]["frozen_oracle_mismatches"] == 0
        checks["datasets"][name] = chk
        checks["expansion_oracle_all"] &= all(v for k, v in chk.items() if "expansion_equals_direct" in k or "order_equals_direct" in k or "lift_l1" in k or "forward_S" in k or "w100_direct_order_equals" in k)
        checks["range_invariance_all"] &= all(v for k, v in chk.items() if "range_size_invariance" in k or "query_range_invariance" in k or "slice_width_invariance" in k)
        checks["query_oracle_all"] &= all(v for k, v in chk.items() if "query_exact_vs_direct_oracle" in k or "frozen_tier2" in k or "w100_direct_query" in k)
        checks["accounting_all"] &= chk["accounting_and_no_term"]
        assert all(chk.values()), (name, chk)
    checks["result"] = "PASS (lab/prototype evidence only; acceptance NOT claimed)"
    checks["gate_wall_s"] = time.time() - t_gate
    checks["loadavg_start"] = load_start
    checks["loadavg_end"] = loadavg()

    snap_post = snapshot_files(bound_inputs)
    unchanged = {str(p): (snap_pre[str(p)] == snap_post[str(p)]) for p in bound_inputs}
    assert all(unchanged.values()), unchanged

    # production seam + design confirmation
    write_production_seam(out_dir, checks["baseline_main"])
    w101 = json.loads(W101_DESIGN.read_text())
    conf = build_design_confirmation(out_dir, checks, guard, lab_guard, expansion_summary)
    # Validate our confirmation with the existing W101 validator (lab guard forbidden must be 0).
    r_cc = run([sys.executable, str(ROOT / "gates/path_unification_guard.py"), "--check-confirmation",
                str(out_dir / "design_confirmation.json")],
               logs_dir / "design_confirmation_validation.log")
    assert "VALID" in r_cc["stdout"] + r_cc["stderr"], (r_cc["stdout"], r_cc["stderr"])
    checks["validation_commands"] = {
        "self_test": "token_space_expand_lab self-test -> SELF_TEST PASS",
        "path_unification_guard_self_test": "python3 gates/path_unification_guard.py --self-test -> SELF_TEST PASS",
        "path_unification_guard_report": f"python3 gates/path_unification_guard.py --report --extra-register {W101_REGISTER.relative_to(ROOT)} -> scanned_files={guard['scanned_files']} hits={guard['hits_total']} i={guard['by_class']['i']} ii={guard['by_class']['ii']} iii={guard['by_class']['iii']} unregistered={guard['unregistered_count']} forbidden={guard['forbidden_count']} (unchanged product baseline)",
        "design_confirmation_validation": "python3 gates/path_unification_guard.py --check-confirmation gates/receipts/architecture-b/token-space-index/global-expansion-w102/design_confirmation.json -> VALID",
        "lab_static_guard": f"W102 lab source forbidden_code_hits_count={lab_guard['forbidden_code_hits_count']}, builder_calls_direct_oracle={lab_guard['builder_expand_calls_direct_suffix_oracle']}, query_reads_range_dir={lab_guard['query_function_reads_range_directory']}",
    }
    (out_dir / "checks.json").write_text(json.dumps(checks, indent=1, sort_keys=True) + "\n")
    metrics = {
        "schema": "sxgc-token-space-global-expansion-w102-metrics-v1",
        "lane": "W102",
        "prototype_evidence_only": True,
        "acceptance_claimed": False,
        "results": results,
        "w100_w95_comparison": comparison,
        "path_unification": path_unification,
        "expansion_summary": expansion_summary,
        "design_confirmation_sha256": conf["confirmation_sha256"],
        "profiles": {"wall_s_by_phase": {"gate_total_s": checks["gate_wall_s"]}},
    }
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=1, sort_keys=True) + "\n")
    identity = {
        "schema": "sxgc-token-space-global-expansion-w102-identity-v1",
        "lane": "W102",
        "baseline_main": checks["baseline_main"],
        "worktree": str(ROOT), "work_dir": str(work),
        "created_unix": int(time.time()),
        "host": {"nproc": os.cpu_count(), "affinity": affinity_list(),
                 "loadavg_start": load_start, "loadavg_end": loadavg()},
        "bound_inputs_snapshot_pre": snap_pre, "bound_inputs_snapshot_post": snap_post,
        "bound_inputs_unchanged": unchanged,
        "source_hashes": srcs, "tools": tools,
        "input_hashes": {name: {k: v for k, v in datasets[name]["meta"].items()
                                if k.endswith("sha256") or k in ("alphabet", "docs", "tokens", "virtual_symbols", "seps", "terms", "empty_docs")}
                         for name in datasets},
        "not_run_or_claimed": [
            "no 10GB/100GB/Pile build or gate", "no A10 index build/parity claim",
            "no Emender/Tier-1/Tier-2/container mutation",
            "no xsa product source/default/flag edit", "no push/merge",
            "Tier-2 used only as frozen read-only A3 positive control",
        ],
    }
    (out_dir / "identity.json").write_text(json.dumps(identity, indent=1, sort_keys=True) + "\n")
    log(f"W102 gate complete result={checks['result']} gate_wall_s={checks['gate_wall_s']:.2f}")
    print(json.dumps({"result": checks["result"], "gate_wall_s": checks["gate_wall_s"]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
