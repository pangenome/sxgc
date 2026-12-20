#!/usr/bin/env python3
"""W95 token-PFP / recursive-PFP census lab driver (design/lab only).

This script is deliberately outside the xsa product tree and not called by any
build or product gate. It builds a bounded lab prototype over token-ID tapes:
  * exact generic symbol-PFP rules (W=8 whole-token FNV-1a mod 31 trigger,
    overlapping phrases, deterministic lexical token-phrase IDs, equal-phrase
    successor-rank tie key, terminal flag),
  * full-tape SEP-as-symbol and strict doc-local no-cross-doc variants,
  * A3 accepted token stream and a local ~100 MB tokenized A10-prefix slice
    (read-only source inputs), plus a deterministic synthetic fixture,
  * exact order checks against direct token suffix ranks, recursive
    parse/census levels and recursive lift equality checks,
  * metrics/projections for W95 decision support.

Product-tree files are never modified. All scratch/output lives below
--work-dir; only the receipt directory selected by --out receives JSON/logs.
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
W = 8
SEP = 100278
TERM = 100279
CONTENT_MAX = 100277
HEADER = 64
A3_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a3/manifest.json"
)
A10_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a10/manifest.json"
)
A3_MANIFEST_SHA = "db74eee6296bc7511d753141bee117252dedc2837c68e129fe9be6dba1a8e5ec"
A3_STREAM_SHA = "90aa05fe59104a73282a5f4f37547d4d31fccc4e08598a40f497eda6e8e47672"
A3_DOCS_SHA = "81c715137f24f42fce95029b87bdcea5b6d3d8cfb867c54ed188cc5215f3f0f1"
A3_SEQUENCE_SHA = "7424bb34830a3cfe5b20ccc41692ebe9927d0b69b5f5da5d50c01e40b07abd54"
A10_MANIFEST_SHA = "15cf7a5c5df4cb91af4180360f2be2d3cf5c9fd7333366fc330c1fea3f726534"
A10_COUNTS_SHA = "5c8c4f4bdeca008d8d971cd42b8a52e1dd9d0e8659216a5d9031ad775a90d9b1"
A10_STREAM_SHA = "81c17b4a8c1496aec14594abc952ba60babe85ec8a5e322837f4852b3d0b9ffb"
# Accepted W77/W78/W93 baseline constants (used for comparison / projection).
A3_DIRECT_CORE_BYTES = 2834128
A3_DIRECT_CORE_MEMBERS_BYTES = 2829587
A3_DIRECT_BUILD_WALL_S = 0.339
A3_DIRECT_BUILD_RSS_KB = 48532
A10_DIRECT_CORE_BYTES = 5880252293
A10_DIRECT_CORE_BUILD_HOURS = "0.3-0.6 (W77 projection)"
PILE_DIRECT_CORE_BYTES = 769_000_000_000
PILE_N_SYMBOLS = 321_220_253_779
PILE_SHARDS = 300
A10_N_SYMBOLS = 2_455_979_821
A10_SHARDS = 3
SHARD_CAP = 1 << 30

LOG_LINES: list[str] = []


def log(msg: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    LOG_LINES.append(line)


def sha256_file(path: Path, limit: int | None = None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        left = limit
        while True:
            take = 1 << 20 if left is None else min(1 << 20, left)
            if take <= 0:
                break
            b = f.read(take)
            if not b:
                break
            h.update(b)
            if left is not None:
                left -= len(b)
    return h.hexdigest()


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
    # compact runs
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



def time_v_fields(stderr_text: str) -> dict:
    """Extract wall seconds, RSS KiB, user/sys CPU from `/usr/bin/time -v`."""
    out: dict = {}
    for raw_line in stderr_text.splitlines():
        line = raw_line.strip()
        if "Elapsed (wall clock) time" in line:
            tail = line.split("):", 1)[-1].strip()
            parts = tail.split(":")
            try:
                if len(parts) == 3:
                    h, m, s = parts
                    out["wall_s"] = int(h) * 3600 + int(m) * 60 + float(s)
                elif len(parts) == 2:
                    m, s = parts
                    out["wall_s"] = int(m) * 60 + float(s)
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


def parse_kv_line(text: str, prefix: str) -> dict:
    for line in text.splitlines():
        if line.startswith(prefix):
            return stats_from_lab_line(line)
    return {}


def snapshot_files(paths: list[Path]) -> dict[str, dict]:
    snap = {}
    for p in paths:
        try:
            st = p.stat()
            snap[str(p)] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns}
        except OSError:
            snap[str(p)] = {"missing": True}
    return snap


def col_width(maxv: int) -> int:
    if maxv <= 0xFF:
        return 1
    if maxv <= 0xFFFF:
        return 2
    if maxv <= 0xFFFFFFFF:
        return 4
    if maxv <= (1 << 40) - 1:
        return 5
    return 8


def pack_ids(ids: list[int], k: int) -> bytes:
    w = col_width(k - 1)
    hdr = (b"XSCIDS01" + struct.pack("<3Q", len(ids), k, w)).ljust(HEADER, b"\0")
    body = b"".join(int(v).to_bytes(w, "little") for v in ids)
    return hdr + body


def unpack_ids(data: bytes) -> tuple[int, int, list[int]]:
    if data[:8] != b"XSCIDS01" or len(data) < HEADER:
        raise ValueError("bad XSCIDS01")
    m, k, w = struct.unpack_from("<3Q", data, 8)
    if w != col_width(k - 1) or len(data) != HEADER + m * w:
        raise ValueError("bad XSCIDS01 extent")
    return m, k, [
        int.from_bytes(data[HEADER + i * w : HEADER + (i + 1) * w], "little")
        for i in range(m)
    ]


def pack_type(
    k: int, m: int, n: int, terminal: int, strides: list[int], freqs: list[int]
) -> bytes:
    fw, sw = col_width(m), col_width(n)
    hdr = (
        b"XSCTYP01" + struct.pack("<6Q", k, m, n, terminal, fw, sw)
    ).ljust(HEADER, b"\0")
    body = b"".join(int(v).to_bytes(fw, "little") for v in freqs)
    body += b"".join(int(v).to_bytes(sw, "little") for v in strides)
    return hdr + body


def unpack_type(data: bytes) -> dict:
    if data[:8] != b"XSCTYP01" or len(data) < HEADER:
        raise ValueError("bad XSCTYP01")
    k, m, n, terminal, fw, sw = struct.unpack_from("<6Q", data, 8)
    if fw != col_width(m) or sw != col_width(n) or len(data) != HEADER + k * (fw + sw):
        raise ValueError("bad XSCTYP01 extent")
    off = HEADER
    freqs = [int.from_bytes(data[off + i * fw : off + (i + 1) * fw], "little") for i in range(k)]
    off += k * fw
    strides = [int.from_bytes(data[off + i * sw : off + (i + 1) * sw], "little") for i in range(k)]
    return {
        "k": k, "m": m, "n": n, "terminal": terminal,
        "freqs": freqs, "strides": strides,
    }


def unpack_inv(data: bytes) -> list[int]:
    if data[:8] != b"XSCINV01" or len(data) < HEADER:
        raise ValueError("bad XSCINV01")
    m, w = struct.unpack_from("<2Q", data, 8)
    if w != col_width(m) or len(data) != HEADER + m * w:
        raise ValueError("bad XSCINV01 extent")
    return [
        int.from_bytes(data[HEADER + i * w : HEADER + (i + 1) * w], "little")
        for i in range(m)
    ]


def read_census(path: Path) -> dict:
    b = path.read_bytes()
    if len(b) != 40:
        raise ValueError(f"bad census size {len(b)}")
    n, m, k, owned, max_id = struct.unpack("<5Q", b)
    return {"n": n, "m": m, "k": k, "owned": owned, "max_id": max_id}


def run(
    cmd: list[str | Path],
    log_path: Path | None = None,
    check: bool = True,
    env: dict | None = None,
) -> subprocess.CompletedProcess:
    cmd_s = [str(c) for c in cmd]
    started = time.time()
    p = subprocess.run(cmd_s, capture_output=True, text=True, env=env)
    elapsed = time.time() - started
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "a") as f:
            f.write(f"$ {' '.join(cmd_s)}\n")
            f.write(f"rc={p.returncode} wall_s={elapsed:.6f}\n")
            if p.stdout:
                f.write("--- stdout ---\n" + p.stdout)
            if p.stderr:
                f.write("--- stderr ---\n" + p.stderr)
    if check and p.returncode != 0:
        raise RuntimeError(f"command failed rc={p.returncode}: {' '.join(cmd_s)}\n{p.stderr[-2000:]}")
    return p


def trigger(word: list[int]) -> bool:
    h = 1469598103934665603
    for x in word:
        h = ((h ^ x) * 1099511628211) & ((1 << 64) - 1)
    return h % 31 == 0


# ---------------------------------------------------------------------------
# Exact Python reference model (fixtures only)
# ---------------------------------------------------------------------------

def fixture_occurrences_full(S: list[int]) -> list[dict]:
    starts = [0] + [p for p in range(1, len(S) - W + 1) if trigger(S[p : p + W])]
    occ = []
    for i, a in enumerate(starts):
        if i + 1 < len(starts):
            b = starts[i + 1]
            occ.append({"start": a, "stride": b - a, "rep_start": a, "rep_len": b - a + W, "terminal": False})
        else:
            occ.append({"start": a, "stride": len(S) - a, "rep_start": a, "rep_len": len(S) - a, "terminal": True})
    return occ


def fixture_occurrences_doclocal(S: list[int]) -> list[dict]:
    occ = []
    ds = 0
    saw_term = False
    for p, v in enumerate(S):
        if v == SEP:
            de = p
            L = de - ds
            starts_rel = [0] + [q for q in range(1, L - W + 1) if trigger(S[ds + q : ds + q + W])]
            for i, r in enumerate(starts_rel):
                a = ds + r
                if i + 1 < len(starts_rel):
                    b = ds + starts_rel[i + 1]
                    occ.append({"start": a, "stride": b - a, "rep_start": a, "rep_len": b - a + W, "terminal": False})
                else:
                    stride = (de + 1) - a
                    occ.append({"start": a, "stride": stride, "rep_start": a, "rep_len": stride, "terminal": False})
            ds = de + 1
        elif v == TERM:
            if p != len(S) - 1 or saw_term:
                raise ValueError("bad TERM placement")
            saw_term = True
            occ.append({"start": len(S) - 1, "stride": 1, "rep_start": len(S) - 1, "rep_len": 1, "terminal": True})
        elif v > CONTENT_MAX:
            raise ValueError(f"invalid token {v}")
    if not saw_term:
        raise ValueError("no TERM")
    return occ


def fixture_assign(S: list[int], occ: list[dict]) -> dict:
    m = len(occ)
    # Validate owned coverage.
    pos = 0
    for o in occ:
        assert o["start"] == pos, (o["start"], pos)
        pos += o["stride"]
    assert pos == len(S)
    # Sort by finite phrase content (numeric token order, shorter-is-smaller),
    # then terminal flag (false < true) only on exact content equality.
    def word(o: dict) -> tuple[tuple[int, ...], bool]:
        return (tuple(S[o["rep_start"] : o["rep_start"] + o["rep_len"]]), o["terminal"])

    order = sorted(range(m), key=lambda i: word(occ[i]))
    ids = [0] * m
    types: list[dict] = []
    k = 0
    i = 0
    while i < m:
        j = i + 1
        while j < m and word(occ[order[i]]) == word(occ[order[j]]):
            j += 1
        head = occ[order[i]]
        rep = list(S[head["rep_start"] : head["rep_start"] + head["rep_len"]])
        for q in range(i, j):
            o = occ[order[q]]
            assert o["stride"] == head["stride"]
            assert o["rep_len"] == head["rep_len"]
            assert o["terminal"] == head["terminal"]
            ids[order[q]] = k
        types.append({
            "id": k, "rep": rep, "stride": head["stride"], "freq": j - i,
            "terminal": head["terminal"], "rep_start": head["rep_start"],
            "rep_len": head["rep_len"],
        })
        k += 1
        i = j
    terminal_id = next(t["id"] for t in types if t["terminal"])
    owned = sum(t["stride"] for t in types)
    assert sum(t["freq"] for t in types) == m
    assert sum(t["stride"] * t["freq"] for t in types) == len(S)
    # prefix-free content words
    prefix_bad = 0
    for a, b in zip(types, types[1:]):
        wa, wb = a["rep"], b["rep"]
        if len(wa) < len(wb) and wb[: len(wa)] == wa:
            prefix_bad += 1
    sep_types = sum(1 for t in types if SEP in t["rep"])
    sep_occ = sum(t["freq"] for t in types if SEP in t["rep"])
    term_types = sum(1 for t in types if TERM in t["rep"])
    term_occ = sum(t["freq"] for t in types if TERM in t["rep"])
    return {
        "m": m, "k": k, "owned": owned, "terminal_id": terminal_id,
        "parse": ids, "types": types, "prefix_bad": prefix_bad,
        "sep_types": sep_types, "sep_occ": sep_occ,
        "term_types": term_types, "term_occ": term_occ,
        "parse_bytes": HEADER + m * col_width(k - 1),
        "typemeta_bytes": HEADER + k * (col_width(m) + col_width(len(S))),
        "metadata_bytes": HEADER + m * col_width(k - 1) + HEADER + k * (col_width(m) + col_width(len(S))) + 40,
    }


def fixture_order_verify(S: list[int], occ: list[dict], model: dict) -> dict:
    N = len(S)
    m = model["m"]
    p1 = model["parse"]
    # Direct suffix order of S (small fixture only).
    sa_s = sorted(range(N), key=lambda i: S[i:])
    rank_s = {p: r + 1 for r, p in enumerate(sa_s)}
    # Direct suffix ranks of P1 (1-based; shorter suffix smaller by Python list order).
    sa_p1 = sorted(range(m), key=lambda i: p1[i:])
    rank_p1 = {i: r + 1 for r, i in enumerate(sa_p1)}
    # Phrase-start order must match direct S order at phrase starts.
    starts = [o["start"] for o in occ]
    starts_by_p1 = [starts[i] for i in sa_p1]
    starts_by_direct = sorted(starts, key=lambda p: rank_s[p])
    starts_equal = starts_by_p1 == starts_by_direct
    # Owned-offset PFP key: rep suffix lex shorter-is-smaller; successor rank
    # only on exact equality.
    items = []
    for i, o in enumerate(occ):
        succ = 0 if i + 1 == m else rank_p1[i + 1]
        rep = S[o["rep_start"] : o["rep_start"] + o["rep_len"]]
        for j in range(o["stride"]):
            pos = o["start"] + j
            items.append((tuple(rep[j:]), succ, pos))
    order_pfp = [it[2] for it in sorted(items, key=lambda x: (x[0], x[1]))]
    order_equal = order_pfp == sa_s
    max_lcp = 0
    sum_lcp = 0
    for a, b in zip(sa_s, sa_s[1:]):
        l = 0
        while a + l < N and b + l < N and S[a + l] == S[b + l]:
            l += 1
        max_lcp = max(max_lcp, l)
        sum_lcp += l
    return {
        "starts_order_equal": starts_equal,
        "owned_order_equal": order_equal,
        "max_adjacent_token_lcp": max_lcp,
        "mean_adjacent_token_lcp": (sum_lcp / (N - 1)) if N > 1 else 0.0,
    }


def fixture_model(docs: list[list[int]]) -> dict:
    S: list[int] = []
    for d in docs:
        assert all(0 <= x <= CONTENT_MAX for x in d)
        S.extend(d)
        S.append(SEP)
    S.append(TERM)
    result = {"docs": len(docs), "tokens": sum(len(d) for d in docs), "N": len(S), "S": S}
    for mode, gen in (("full", fixture_occurrences_full), ("doclocal", fixture_occurrences_doclocal)):
        occ = gen(S)
        model = fixture_assign(S, occ)
        order = fixture_order_verify(S, occ, model)
        # recursive generic PFP chain on the produced phrase-ID tape
        chain = []
        cur = model["parse"]
        for lvl in range(2, 6):
            if len(cur) <= 1:
                break
            occ2 = fixture_occurrences_full(cur)
            m2 = fixture_assign(cur, occ2)
            o2 = fixture_order_verify(cur, occ2, m2)
            chain.append({
                "level": lvl, "n": len(cur), "m": m2["m"], "k": m2["k"],
                "owned": m2["owned"], "order": o2,
                "parse_bytes": m2["parse_bytes"], "typemeta_bytes": m2["typemeta_bytes"],
            })
            cur = m2["parse"]
        result[mode] = {"stats": {k: v for k, v in model.items() if k not in ("parse", "types")},
                        "order": order, "recursive": chain}
    return result


def make_fixture(work: Path) -> tuple[list[list[int]], dict]:
    trig_word = [1, 4, 0, 0, 0, 0, 0, 0]  # FNV-mod31 trigger word
    assert trigger(trig_word)
    # deterministic pseudo-random content to exercise recursive levels
    state = 0x9E3779B997E42495
    pseudo = []
    for _ in range(1536):
        state = (state * 6364136223846793005 + 1442695040888963407) & ((1 << 64) - 1)
        pseudo.append((state >> 33) % 101)
    docs = [
        [],                         # empty
        [],                         # adjacent empty
        [100257, 100277],           # EOS/PAD ordinary content
        [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
        [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],  # duplicate doc
        trig_word * 16,             # repeated trigger-dense content
        [5] + trig_word,            # trigger at last possible content window
        [6] + trig_word + [9],
        list(range(20, 61)),
        pseudo,
        [],
        [100277, 0, 100257],        # short doc < W
        [7, 8, 9, 10, 11, 12, 13, 14],  # exactly W tokens (no trigger >0 allowed in doclocal)
    ]
    S: list[int] = []
    for d in docs:
        S.extend(d)
        S.append(SEP)
    S.append(TERM)
    fdir = work / "fixture"
    fdir.mkdir(parents=True, exist_ok=True)
    (fdir / "S.u32").write_bytes(struct.pack(f"<{len(S)}I", *S))
    (fdir / "S.ids").write_bytes(pack_ids(S, TERM + 1))
    (fdir / "docs.json").write_text(json.dumps(docs, indent=1) + "\n")
    model = fixture_model(docs)
    # verify S matches
    assert model["S"] == S
    return docs, model


# ---------------------------------------------------------------------------
# Input tape builders (read-only accepted inputs)
# ---------------------------------------------------------------------------

def decode_17bit_prefix(stream_path: Path, n_tokens: int) -> np.ndarray:
    """Decode first n_tokens of the 17-bit LSB-first token stream, read-only."""
    need_bits = 17 * n_tokens
    need_bytes = (need_bits + 7) // 8 + 4
    with open(stream_path, "rb") as f:
        raw = f.read(need_bytes)
    if len(raw) < need_bytes:
        raw = raw + b"\0" * (need_bytes - len(raw))
    buf = np.frombuffer(raw, dtype=np.uint8)
    out = np.empty(n_tokens, dtype="<u4")
    chunk = 2_000_000
    for start in range(0, n_tokens, chunk):
        end = min(n_tokens, start + chunk)
        idx = np.arange(end - start, dtype=np.uint64) + np.uint64(start)
        bits = idx * 17
        byte = (bits >> 3).astype(np.int64)
        off = (bits & 7).astype(np.uint8)
        b0 = buf[byte].astype(np.uint32)
        b1 = buf[byte + 1].astype(np.uint32)
        b2 = buf[byte + 2].astype(np.uint32)
        b3 = buf[byte + 3].astype(np.uint32)
        acc = b0 | (b1 << 8) | (b2 << 16) | (b3 << 24)
        out[start:end] = ((acc >> off) & 0x1FFFF).astype(np.uint32)
    return out


def build_a3_tape(work: Path) -> dict:
    base = A3_MANIFEST.parent
    manifest_sha = sha256_file(A3_MANIFEST)
    if manifest_sha != A3_MANIFEST_SHA:
        raise RuntimeError(f"A3 manifest hash {manifest_sha} != {A3_MANIFEST_SHA}")
    m = json.loads(A3_MANIFEST.read_text())
    stream_path = Path(m["files"]["token_id_stream"]["path"])
    docs_path = Path(m["files"]["documents"]["path"])
    if sha256_file(stream_path) != A3_STREAM_SHA:
        raise RuntimeError("A3 token stream hash mismatch")
    if sha256_file(docs_path) != A3_DOCS_SHA:
        raise RuntimeError("A3 docs hash mismatch")
    docs = json.loads(docs_path.read_text())
    tokens = int(m["token_id_stream"]["tokens"])
    assert tokens == 833594 and len(docs) == 2209
    toks = decode_17bit_prefix(stream_path, tokens)
    S = np.empty(tokens + len(docs) + 1, dtype="<u4")
    pos = 0
    tok_pos = 0
    for row in docs:
        c = int(row["token_count"])
        first = int(row["token_index_first"])
        if first != tok_pos:
            raise RuntimeError("A3 docs token_index_first gap")
        S[pos : pos + c] = toks[first : first + c]
        pos += c
        S[pos] = SEP
        pos += 1
        tok_pos += c
    assert tok_pos == tokens
    S[pos] = TERM
    pos += 1
    assert pos == len(S)
    out = work / "a3"
    out.mkdir(parents=True, exist_ok=True)
    S.tofile(out / "S.u32")
    u32_sha = sha256_file(out / "S.u32")
    if u32_sha != A3_SEQUENCE_SHA:
        raise RuntimeError(f"A3 sequence sha {u32_sha} != {A3_SEQUENCE_SHA}")
    (out / "S.ids").write_bytes(pack_ids([int(x) for x in S], TERM + 1))
    return {
        "label": "A3 accepted Tier-1 token tape",
        "manifest_path": str(A3_MANIFEST),
        "manifest_sha256": manifest_sha,
        "token_stream_path": str(stream_path),
        "token_stream_sha256": A3_STREAM_SHA,
        "docs_path": str(docs_path),
        "docs_sha256": A3_DOCS_SHA,
        "docs": len(docs),
        "tokens": tokens,
        "virtual_symbols": int(len(S)),
        "seps": len(docs),
        "terms": 1,
        "S_u32_path": str(out / "S.u32"),
        "S_u32_sha256": u32_sha,
        "S_ids_path": str(out / "S.ids"),
        "S_ids_sha256": sha256_file(out / "S.ids"),
    }


def build_slice_tape(work: Path, target_tokens: int = 25_000_000) -> dict:
    manifest_sha = sha256_file(A10_MANIFEST)
    if manifest_sha != A10_MANIFEST_SHA:
        raise RuntimeError(f"A10 manifest hash {manifest_sha} != {A10_MANIFEST_SHA}")
    m = json.loads(A10_MANIFEST.read_text())
    stream_path = Path(m["files"]["token_id_stream"]["path"])
    counts_path = Path(m["files"]["token_counts"]["path"])
    if sha256_file(counts_path) != A10_COUNTS_SHA:
        raise RuntimeError("A10 token counts hash mismatch")
    counts = np.fromfile(counts_path, dtype="<u4")
    cs = np.cumsum(counts, dtype=np.uint64)
    K = int(np.searchsorted(cs, target_tokens) + 1)
    tokens = int(cs[K - 1])
    docs_counts = counts[:K]
    decoded = decode_17bit_prefix(stream_path, tokens)
    N = tokens + K + 1
    S = np.empty(N, dtype="<u4")
    pos = 0
    tok_pos = 0
    for c in docs_counts:
        c = int(c)
        S[pos : pos + c] = decoded[tok_pos : tok_pos + c]
        pos += c
        S[pos] = SEP
        pos += 1
        tok_pos += c
    assert tok_pos == tokens
    S[pos] = TERM
    assert pos + 1 == N
    out = work / "slice"
    out.mkdir(parents=True, exist_ok=True)
    S.tofile(out / "S.u32")
    (out / "S.ids").write_bytes(pack_ids([int(x) for x in S], TERM + 1))
    docs_counts.tofile(out / "doc_counts.u32")
    meta = {
        "label": "local tokenized ~100MB slice (read-only A10 Tier-1 prefix)",
        "source_manifest_path": str(A10_MANIFEST),
        "source_manifest_sha256": manifest_sha,
        "source_stream_path": str(stream_path),
        "source_stream_manifest_sha256": A10_STREAM_SHA,
        "source_stream_prefix_bytes_read": (17 * tokens + 7) // 8 + 4,
        "source_doc_counts_path": str(counts_path),
        "source_doc_counts_sha256": A10_COUNTS_SHA,
        "docs": K,
        "tokens": tokens,
        "virtual_symbols": N,
        "seps": K,
        "terms": 1,
        "decoded_content_tokens_sha256": hashlib.sha256(decoded.tobytes()).hexdigest(),
        "S_u32_path": str(out / "S.u32"),
        "S_u32_sha256": sha256_file(out / "S.u32"),
        "S_u32_bytes": (out / "S.u32").stat().st_size,
        "S_ids_path": str(out / "S.ids"),
        "S_ids_sha256": sha256_file(out / "S.ids"),
        "scope_note": "Read-only prefix of accepted A10 Tier-1 token stream for a bounded local ~100MB tokenized slice; not an A10 index build or A10 parity/gate claim.",
    }
    (out / "slice_meta.json").write_text(json.dumps(meta, indent=1, sort_keys=True) + "\n")
    return meta


# ---------------------------------------------------------------------------
# Lab runner pieces
# ---------------------------------------------------------------------------

def stats_from_lab_line(line: str) -> dict:
    out = {}
    for tok in line.strip().split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            try:
                out[k] = float(v) if "." in v or "e" in v.lower() else int(v)
            except ValueError:
                out[k] = v
    return out


def run_pfp_levels(
    work: Path,
    label: str,
    start_dir: Path,
    tool_pfp_parse: Path,
    log_path: Path,
    workers: int,
    memory: int,
    scratch: int,
    max_levels: int = 5,
) -> list[dict]:
    """Run recursive pfp_parse ids levels starting from a level-1 output dir."""
    levels = []
    for lvl in range(1, max_levels + 1):
        d = start_dir if lvl == 1 else work / label / f"l{lvl}"
        if lvl > 1:
            if d.exists():
                shutil.rmtree(d)
            d.mkdir(parents=True)
            prev = levels[-1]["dir"]
            run(
                [tool_pfp_parse, "ids", prev + "/parse.u64", d, workers, memory, scratch],
                log_path=log_path,
            )
        parse_path = Path(d) / "parse.u64"
        typemeta_path = Path(d) / "typemeta"
        census_path = Path(d) / "census"
        census = read_census(census_path)
        level = {
            "level": lvl,
            "dir": str(d),
            "n": census["n"],
            "m": census["m"],
            "k": census["k"],
            "owned": census["owned"],
            "max_id": census["max_id"],
            "parse_bytes": parse_path.stat().st_size,
            "typemeta_bytes": typemeta_path.stat().st_size,
            "metadata_bytes": parse_path.stat().st_size + typemeta_path.stat().st_size + census_path.stat().st_size,
            "expansion_n_per_m": (census["n"] / census["m"]) if census["m"] else 0.0,
            "types_per_occurrence": (census["k"] / census["m"]) if census["m"] else 0.0,
            "owned_ratio": (census["owned"] / census["n"]) if census["n"] else 0.0,
        }
        levels.append(level)
        if census["m"] <= 1:
            break
    return levels


def rank_and_lift_verify(
    levels: list[dict],
    tool_stream_rank: Path,
    tool_pfp_lift: Path,
    work: Path,
    log_path: Path,
    workers: int,
) -> dict:
    """Rank the deepest non-trivial level directly, lift upward to L1, and
    compare with direct ranks of L1 parse tape."""
    # `m` of level l is the length of that level's output parse tape. Pick the
    # deepest non-trivial produced tape as the leaf and sort it directly; all
    # shallower levels are induced by pfp_lift from the child dir's inverse.
    leaf_idx = max(i for i, lvl in enumerate(levels) if lvl["m"] > 1)
    leaf_tape = Path(levels[leaf_idx]["dir"]) / "parse.u64"
    leaf_inv = Path(levels[leaf_idx]["dir"]) / "inverse"
    if leaf_inv.exists():
        leaf_inv.unlink()
    run(
        [tool_stream_rank, "inverse", leaf_tape, leaf_inv, workers, 1 << 31],
        log_path=log_path,
    )
    # Lift from leaves upward: lower tape = levels[i].parse.u64, child dir = levels[i+1] dir
    for i in range(leaf_idx - 1, -1, -1):
        lower = Path(levels[i]["dir"]) / "parse.u64"
        child = Path(levels[i + 1]["dir"])
        out = Path(levels[i]["dir"]) / "inverse"
        if out.exists():
            out.unlink()
        run(
            [tool_pfp_lift, lower, child, out, workers, 1 << 31, 1 << 31],
            log_path=log_path,
        )
    # Compare L1 lifted inverse to direct stream_rank inverse of L1 parse tape.
    l1_dir = Path(levels[0]["dir"])
    direct_inv = l1_dir / "inverse_direct"
    if direct_inv.exists():
        direct_inv.unlink()
    run(
        [tool_stream_rank, "inverse", l1_dir / "parse.u64", direct_inv, workers, 1 << 31],
        log_path=log_path,
    )
    lifted_bytes = (l1_dir / "inverse").read_bytes() if (l1_dir / "inverse").exists() else b""
    direct_bytes = direct_inv.read_bytes()
    equal = lifted_bytes == direct_bytes
    return {
        "leaf_level": levels[leaf_idx]["level"],
        "leaf_tape_length": levels[leaf_idx]["m"],
        "lifted_l1_inverse_equals_direct": equal,
        "l1_parse_bytes": direct_bytes.__len__(),
    }


def run_order_verify(
    tape_path: Path,
    parse_dir: Path,
    s_inv_path: Path,
    parse_inv_path: Path,
    tool_order: Path,
    log_path: Path,
) -> dict:
    p = run([tool_order, tape_path, parse_dir, s_inv_path, parse_inv_path, W], log_path=log_path)
    line = p.stdout.strip().splitlines()[-1] if p.stdout.strip() else ""
    d = stats_from_lab_line(line)
    d["raw_line"] = line
    return d


def run_stream_rank_measured(
    tool_stream_rank: Path,
    input_tape: Path,
    out_inv: Path,
    workers: int,
    grant: int,
    log_path: Path,
) -> dict:
    if out_inv.exists():
        out_inv.unlink()
    # use /usr/bin/time -v for max RSS and wall
    p = run(
        ["/usr/bin/time", "-v", tool_stream_rank, "inverse", input_tape, out_inv, workers, grant],
        log_path=log_path,
    )
    fields = time_v_fields(p.stderr)
    fields["out_bytes"] = out_inv.stat().st_size if out_inv.exists() else 0
    return fields


def parse_file_sizes(d: Path) -> dict:
    return {
        "parse_bytes": (d / "parse.u64").stat().st_size,
        "typemeta_bytes": (d / "typemeta").stat().st_size,
        "census_bytes": (d / "census").stat().st_size,
    }


# ---------------------------------------------------------------------------
# Projections
# ---------------------------------------------------------------------------

def project_metrics(levels: list[dict], N_slice: int, slice_docs: int) -> dict:
    l1 = levels[0]
    l2 = levels[1] if len(levels) > 1 else None
    l3 = levels[2] if len(levels) > 2 else None
    l4 = levels[3] if len(levels) > 3 else None

    def per_sym(level: dict) -> dict:
        return {
            "m_per_symbol": level["m"] / N_slice,
            "k_per_symbol": level["k"] / N_slice,
            "owned_per_symbol": level["owned"] / N_slice,
            "metadata_bytes_per_symbol": level["metadata_bytes"] / N_slice,
            "parse_bytes_per_symbol": level["parse_bytes"] / N_slice,
            "typemeta_bytes_per_symbol": level["typemeta_bytes"] / N_slice,
        }

    r1 = per_sym(l1)
    # A10/Pile projections from slice level-1 per-symbol ratios; multiply for
    # L1 metadata by full N, and L2-L4 metadata by level-1 occurrence ratio
    # (their scale inputs are P1 lengths, i.e. level-1 m).
    def scale_proj(N: int, shards: int, docs_est: float | None = None, label: str = "") -> dict:
        if docs_est is None:
            docs_est = N * (slice_docs / N_slice)
        m1 = r1["m_per_symbol"] * N
        k1 = r1["k_per_symbol"] * N
        owned1 = r1["owned_per_symbol"] * N
        l1_meta = r1["metadata_bytes_per_symbol"] * N
        meta_total = l1_meta
        extra = {}
        if l2:
            r2 = per_sym(l2)  # denominators N_slice, but level2 input is m1; approximate via ratio to m1
            # level2 metadata scales with m1; use slice l2 metadata / slice l1 m.
            l2_meta = l2["metadata_bytes"] * (m1 / l1["m"])
            meta_total += l2_meta
            extra["l2_m"] = l2["m"] * (m1 / l1["m"])
            extra["l2_k"] = l2["k"] * (m1 / l1["m"])
            extra["l2_owned"] = l2["owned"] * (m1 / l1["m"])
            extra["l2_metadata_bytes"] = l2_meta
            r2 = None
        if l3:
            m2 = extra.get("l2_m", l2["m"] * (m1 / l1["m"])) if l2 else 0
            l3_meta = l3["metadata_bytes"] * (m2 / l2["m"]) if l2 and l2["m"] else 0
            meta_total += l3_meta
            extra["l3_m"] = l3["m"] * (m2 / l2["m"]) if l2 and l2["m"] else 0
            extra["l3_metadata_bytes"] = l3_meta
        if l4 and l2 and l3:
            m3 = extra.get("l3_m", 0)
            l4_meta = l4["metadata_bytes"] * (m3 / l3["m"]) if l3["m"] else 0
            meta_total += l4_meta
            extra["l4_metadata_bytes"] = l4_meta
        # Approximate level-1 parse scratch/RSS from measured slice per-symbol
        # (filled by caller? kept simple and documented as slice-ratio).
        return {
            "label": label,
            "n_symbols": N,
            "shards": shards,
            "l1_occurrences": m1,
            "l1_types": k1,
            "l1_owned_offsets": owned1,
            "l1_metadata_bytes": l1_meta,
            "all_levels_metadata_bytes": meta_total,
            **extra,
        }

    return {
        "slice_per_symbol": r1,
        "a10_projection": scale_proj(A10_N_SYMBOLS, A10_SHARDS, docs_est=1_606_585, label="A10 (read-only projection)"),
        "pile_projection": scale_proj(PILE_N_SYMBOLS, PILE_SHARDS, docs_est=None, label="Pile full (NOT AUTHORIZED projection)"),
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", default="/tmp/w95-token-pfp-census")
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--cpus", default="0-7")
    ap.add_argument("--target-tokens", type=int, default=25_000_000)
    ap.add_argument("--skip-slice", action="store_true")
    ap.add_argument("--reuse-tape", action="store_true")
    args = ap.parse_args()

    out_dir = Path(args.out)
    logs_dir = out_dir / "logs"
    work = Path(args.work_dir)
    if work.exists() and not args.reuse_tape:
        # keep it cheap; do not delete an existing accepted-free work dir? It is /tmp lab only.
        pass
    work.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)

    # Affinity and host environment
    try:
        if args.cpus:
            cpus = set()
            for part in args.cpus.split(","):
                if "-" in part:
                    a, b = part.split("-", 1)
                    cpus.update(range(int(a), int(b) + 1))
                else:
                    cpus.add(int(part))
            os.sched_setaffinity(0, cpus)
    except Exception as e:
        log(f"affinity set failed: {e}")
    host = {
        "nproc": os.cpu_count(),
        "affinity": affinity_list(),
        "model": "unknown",
        "loadavg_start": loadavg(),
    }
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                host["model"] = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    log(f"W95 lab start host={host}")
    bound_input_paths = [
        A3_MANIFEST,
        Path(json.loads(A3_MANIFEST.read_text())["files"]["token_id_stream"]["path"]),
        Path(json.loads(A3_MANIFEST.read_text())["files"]["documents"]["path"]),
        A10_MANIFEST,
        Path(json.loads(A10_MANIFEST.read_text())["files"]["token_id_stream"]["path"]),
        Path(json.loads(A10_MANIFEST.read_text())["files"]["token_counts"]["path"]),
    ]
    input_snapshot_pre = snapshot_files(bound_input_paths)

    # Build/compile lab binaries from current source into work/bin.
    bin_dir = work / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    gxx = shutil.which("g++")
    if not gxx:
        raise RuntimeError("g++ required")
    compile_log = logs_dir / "build.log"
    if compile_log.exists():
        compile_log.unlink()
    tool_cmds = [
        (["g++", "-O3", "-std=c++20", "-fopenmp", "xsa/runtime/pfp/parse.cpp", "-o", bin_dir / "pfp_parse"], "pfp_parse"),
        (["g++", "-O3", "-std=c++20", "-fopenmp", "xsa/runtime/pfp/lift.cpp", "-o", bin_dir / "pfp_lift"], "pfp_lift"),
        (["g++", "-O3", "-std=c++20", "-fopenmp", "xsa/runtime/rolling/parse64.cpp", "-o", bin_dir / "stream_rank"], "stream_rank"),
        (["g++", "-O3", "-std=c++20", "gates/token_pfp_lab.cpp", "-o", bin_dir / "token_pfp_lab"], "token_pfp_lab"),
        (["g++", "-O3", "-std=c++20", "gates/token_pfp_order_verify.cpp", "-o", bin_dir / "token_pfp_order_verify"], "token_pfp_order_verify"),
    ]
    tools = {}
    for cmd, name in tool_cmds:
        p = run(cmd, log_path=compile_log)
        tools[name] = {
            "path": str(bin_dir / name),
            "sha256": sha256_file(bin_dir / name),
            "bytes": (bin_dir / name).stat().st_size,
        }
    log("compiled lab tools")
    gxx_version = run(["g++", "--version"], log_path=compile_log).stdout.splitlines()[0]
    tools["g++"] = gxx_version
    for src_name, src_rel in (
        ("token_pfp_census.py", "gates/token_pfp_census.py"),
        ("token_pfp_lab.cpp", "gates/token_pfp_lab.cpp"),
        ("token_pfp_order_verify.cpp", "gates/token_pfp_order_verify.cpp"),
    ):
        sp = ROOT / src_rel
        tools[src_name] = {"path": src_rel, "sha256": sha256_file(sp), "bytes": sp.stat().st_size}

    # ------------------------------------------------------------------ fixture
    docs, fixture_mod = make_fixture(work)
    fix_dir = work / "fixture"
    fixture_checks = {}
    for mode in ("full", "doclocal"):
        d = fix_dir / f"lab_{mode}"
        if d.exists():
            shutil.rmtree(d)
        p = run([bin_dir / "token_pfp_lab", mode, fix_dir / "S.u32", d], log_path=logs_dir / "fixture.log")
        lab_stats = stats_from_lab_line(p.stdout.strip().splitlines()[-1])
        m, k, ids = unpack_ids((d / "parse.u64").read_bytes())
        typ = unpack_type((d / "typemeta").read_bytes())
        rep_len = list(struct.unpack(f"<{k}I", (d / "rep_len.bin").read_bytes()))
        # reconstruct Python type arrays for exact compare
        S = fixture_mod["S"]
        occ = fixture_occurrences_full(S) if mode == "full" else fixture_occurrences_doclocal(S)
        model = fixture_assign(S, occ)
        py_ids = model["parse"]
        py_strides = [t["stride"] for t in model["types"]]
        py_freqs = [t["freq"] for t in model["types"]]
        py_rep_len = [t["rep_len"] for t in model["types"]]
        checks = {
            "lab_parse_equal_python": ids == py_ids,
            "lab_typemeta_equal_python": (
                typ["k"] == model["k"] and typ["m"] == model["m"] and typ["n"] == len(S)
                and typ["terminal"] == model["terminal_id"]
                and typ["strides"] == py_strides and typ["freqs"] == py_freqs
            ),
            "lab_rep_len_equal_python": rep_len == py_rep_len,
            "prefix_free": model["prefix_bad"] == 0 and lab_stats.get("prefix_bad", 1) == 0,
            "starts_order_equal_direct": fixture_mod[mode]["order"]["starts_order_equal"],
            "owned_order_equal_direct": fixture_mod[mode]["order"]["owned_order_equal"],
            "recursive_levels_order_exact": all(
                r["order"]["owned_order_equal"] and r["order"]["starts_order_equal"]
                for r in fixture_mod[mode].get("recursive", [])
            ),
            "sep_terms_no_cross_doc": (
                (mode == "doclocal" and lab_stats["sep_occ"] == len(docs) and lab_stats["sep_types"] <= len(docs))
                or (mode == "full" and lab_stats["sep_occ"] >= 1)
            ) and lab_stats["term_occ"] == 1,
        }
        fixture_checks[mode] = {
            "lab_stats": lab_stats,
            "python_stats": {"m": model["m"], "k": model["k"], "owned": model["owned"],
                             "prefix_bad": model["prefix_bad"], "sep_occ": model["sep_occ"],
                             "sep_types": model["sep_types"], "term_occ": model["term_occ"],
                             "parse_bytes": model["parse_bytes"], "typemeta_bytes": model["typemeta_bytes"],
                             "metadata_bytes": model["metadata_bytes"]},
            "order": fixture_mod[mode]["order"],
            "recursive": fixture_mod[mode].get("recursive", []),
            "checks": checks,
        }
    log("fixture checks complete")

    # ------------------------------------------------------------- A3 input/build
    a3_meta = build_a3_tape(work / "inputs")
    (work / "inputs" / "a3" / "a3_meta.json").write_text(json.dumps(a3_meta, indent=1, sort_keys=True) + "\n")
    log("A3 tape ready")

    # --------------------------------------------------------- slice input/build
    slice_meta = None
    if not args.skip_slice:
        slice_meta = build_slice_tape(work / "inputs", args.target_tokens)
        log(f"slice tape ready: {slice_meta['virtual_symbols']} symbols, {slice_meta['S_u32_bytes']} bytes")

    # Helper to run full/doclocal pipeline on one dataset
    def analyze_dataset(label: str, tape_meta: dict, logs_prefix: str) -> dict:
        base = work / "runs" / label
        base.mkdir(parents=True, exist_ok=True)
        logpath = logs_dir / f"{logs_prefix}.log"
        if logpath.exists():
            logpath.unlink()
        tape_u32 = Path(tape_meta["S_u32_path"])
        tape_ids = Path(tape_meta["S_ids_path"])
        res = {}

        # --- full level 1 with pfp_parse ids (+ time -v measured)
        full_l1 = base / "full_l1"
        if full_l1.exists():
            shutil.rmtree(full_l1)
        full_l1.mkdir(parents=True)
        p = run(
            ["/usr/bin/time", "-v", bin_dir / "pfp_parse", "ids", tape_ids, full_l1,
             args.workers, 1 << 30, 1 << 32],
            log_path=logpath,
        )
        full_l1_measured = time_v_fields(p.stderr)
        full_l1_measured["parse_summary"] = parse_kv_line(p.stderr, "PFP_ID_PARSE")
        # lab full cross-check
        lab_full = base / "full_lab"
        if lab_full.exists():
            shutil.rmtree(lab_full)
        lab_p = run([bin_dir / "token_pfp_lab", "full", tape_u32, lab_full], log_path=logpath)
        lab_full_stats = stats_from_lab_line(lab_p.stdout.strip().splitlines()[-1])
        full_l1_parse_equal = (full_l1 / "parse.u64").read_bytes() == (lab_full / "parse.u64").read_bytes()
        full_l1_type_equal = (full_l1 / "typemeta").read_bytes() == (lab_full / "typemeta").read_bytes()
        full_lab_stats = lab_full_stats
        # copy lab rep_len for verification (full rep_len equals stride+W/terminal by typemeta)
        # recursive levels for full mode (levels dirs: full_l1 is level1)
        full_levels = run_pfp_levels(
            work, f"runs/{label}/full_levels", full_l1, bin_dir / "pfp_parse", logpath,
            args.workers, 1 << 30, 1 << 32,
        )
        # Direct token suffix ranks
        s_inv = base / "S.inv"
        direct = run_stream_rank_measured(
            bin_dir / "stream_rank", tape_ids, s_inv, args.workers, 1 << 33, logpath
        )
        # Full recursive lift verify (also creates full_l1/inverse direct)
        full_lift = rank_and_lift_verify(
            full_levels, bin_dir / "stream_rank", bin_dir / "pfp_lift", work, logpath, args.workers
        )
        # Full order verify
        full_order = run_order_verify(
            tape_u32, full_l1, s_inv, full_l1 / "inverse", bin_dir / "token_pfp_order_verify", logpath
        )
        res["full"] = {
            "level1": full_levels[0],
            "level1_measured": full_l1_measured,
            "levels": full_levels,
            "lab_full_crosscheck": {
                "parse_equal_pfp_parse": full_l1_parse_equal,
                "typemeta_equal_pfp_parse": full_l1_type_equal,
                "lab_stats": full_lab_stats,
            },
            "direct_suffix_rank": direct,
            "recursive_lift": full_lift,
            "order_verify": full_order,
        }

        # --- doclocal level 1 with lab parser
        doc_dir = base / "doclocal_l1"
        if doc_dir.exists():
            shutil.rmtree(doc_dir)
        p = run(
            ["/usr/bin/time", "-v", bin_dir / "token_pfp_lab", "doclocal", tape_u32, doc_dir],
            log_path=logpath,
        )
        doc_stats = stats_from_lab_line(p.stdout.strip().splitlines()[-1])
        doc_l1_measured = time_v_fields(p.stderr)
        doc_levels = run_pfp_levels(
            work, f"runs/{label}/doclocal_levels", doc_dir, bin_dir / "pfp_parse", logpath,
            args.workers, 1 << 30, 1 << 32,
        )
        doc_lift = rank_and_lift_verify(
            doc_levels, bin_dir / "stream_rank", bin_dir / "pfp_lift", work, logpath, args.workers
        )
        doc_order = run_order_verify(
            tape_u32, doc_dir, s_inv, doc_dir / "inverse", bin_dir / "token_pfp_order_verify", logpath
        )
        res["doclocal"] = {
            "level1": doc_levels[0],
            "level1_measured": doc_l1_measured,
            "lab_stats": doc_stats,
            "levels": doc_levels,
            "recursive_lift": doc_lift,
            "order_verify": doc_order,
        }
        # structural no-cross check from tape counts
        res["tape_checks"] = {
            "N": tape_meta["virtual_symbols"],
            "seps": tape_meta["seps"],
            "terms": tape_meta["terms"],
            "content_max": CONTENT_MAX,
            "sep_id": SEP,
            "term_id": TERM,
            "full_l1_sep_occ": full_lab_stats.get("sep_occ"),
            "full_l1_sep_types": full_lab_stats.get("sep_types"),
            "doclocal_sep_occ": doc_stats.get("sep_occ"),
            "doclocal_sep_types": doc_stats.get("sep_types"),
            "doclocal_sep_occ_equals_docs": doc_stats.get("sep_occ") == tape_meta["seps"],
        }
        return res

    a3_res = analyze_dataset("a3", a3_meta, "a3")
    log("A3 pipeline complete")
    slice_res = None
    if slice_meta is not None:
        slice_res = analyze_dataset("slice", slice_meta, "slice")
        log("slice pipeline complete")

    # ------------------------------------------------------------- projections
    projections = None
    if slice_res is not None:
        projections = project_metrics(slice_res["full"]["levels"], slice_meta["virtual_symbols"], slice_meta["docs"])
        # add direct token FM baseline comparison
        N_slice = slice_meta["virtual_symbols"]
        core_bps = 2.383
        slice_core_proj = int(N_slice * core_bps) + (100280 + 1) * 8 + 16 * slice_meta["docs"]
        projections["slice_direct_token_fm_core_projection_bytes"] = slice_core_proj
        projections["direct_token_fm_baseline"] = {
            "a3_core_bytes": A3_DIRECT_CORE_BYTES,
            "a3_core_members_bytes": A3_DIRECT_CORE_MEMBERS_BYTES,
            "a3_build_wall_s": A3_DIRECT_BUILD_WALL_S,
            "a3_build_rss_kb": A3_DIRECT_BUILD_RSS_KB,
            "a10_core_bytes": A10_DIRECT_CORE_BYTES,
            "a10_core_build_hours": A10_DIRECT_CORE_BUILD_HOURS,
            "pile_core_bytes": PILE_DIRECT_CORE_BYTES,
            "core_bytes_per_symbol_projection": core_bps,
            "a10_projection_note": "W77 accepted projection: core payload 5,852,140,189 + docs/C 28,112,104 = 5,880,252,293 B; A10 read-only projection, no A10 run in W95.",
            "pile_projection_note": "W77 projection ~769 GB; Pile NOT AUTHORIZED and not run.",
        }
        # decide use_lift census criteria per level using current build_pfp rule
        for key in ("full", "doclocal"):
            lv = slice_res[key]["levels"]
            crit = []
            for i in range(len(lv) - 1):
                lower = lv[i]["n"] if i == 0 else lv[i]["n"]  # level i n is input length
                # rank_tape for level i+1 uses census of parsing tape at i+1? For L1 rank decision:
                # lower tape = lv[0] P1 length = lv[0]["m"]; census from lv[1] (m=lv[1]["m"], owned=lv[1]["owned"])
                # For each step i (rank tape at level i+1?):
                if i + 1 < len(lv):
                    pass
            # explicit per-tape census: tape P1 length = lv[0]['m']; parse P1 -> lv[1];
            entries = []
            for i in range(len(lv) - 1):
                n_tape = lv[i]["m"]  # length of P_i tape (level i+1)
                child = lv[i + 1]
                entries.append({
                    "rank_level": i + 1,
                    "tape_symbols": n_tape,
                    "next_occurrences": child["m"],
                    "next_owned": child["owned"],
                    "owned_plus_m_lt_n": (child["owned"] + child["m"]) < n_tape,
                    "two_m_le_n": 2 * child["m"] <= n_tape,
                })
            slice_res[key]["lift_census_criteria"] = entries
        projections["lift_criterion_slice"] = {
            "full": slice_res["full"]["lift_census_criteria"],
            "doclocal": slice_res["doclocal"]["lift_census_criteria"],
        }

    host["loadavg_end"] = loadavg()
    input_snapshot_post = snapshot_files(bound_input_paths)
    input_unchanged = {
        str(p): (input_snapshot_pre[str(p)] == input_snapshot_post[str(p)])
        for p in bound_input_paths
    }

    # --------------------------------------------------------- write receipts
    checks = {
        "bound_inputs_unchanged": input_unchanged,
        "fixture": fixture_checks,
        "a3": {
            "full_order_bad": a3_res["full"]["order_verify"].get("rep_order_bad"),
            "full_order_exact": a3_res["full"]["order_verify"].get("rep_order_bad") == 0,
            "full_parse_lab_equal_pfp": a3_res["full"]["lab_full_crosscheck"]["parse_equal_pfp_parse"],
            "full_typemeta_lab_equal_pfp": a3_res["full"]["lab_full_crosscheck"]["typemeta_equal_pfp_parse"],
            "full_recursive_lift_equal_direct": a3_res["full"]["recursive_lift"]["lifted_l1_inverse_equals_direct"],
            "doclocal_order_bad": a3_res["doclocal"]["order_verify"].get("rep_order_bad"),
            "doclocal_order_exact": a3_res["doclocal"]["order_verify"].get("rep_order_bad") == 0,
            "doclocal_recursive_lift_equal_direct": a3_res["doclocal"]["recursive_lift"]["lifted_l1_inverse_equals_direct"],
            "doclocal_prefix_free": a3_res["doclocal"]["lab_stats"].get("prefix_bad") == 0,
            "doclocal_no_cross_doc_phrases": a3_res["tape_checks"]["doclocal_sep_occ_equals_docs"],
            "tape_checks": a3_res["tape_checks"],
        },
    }
    if slice_res is not None:
        checks["slice"] = {
            "full_order_bad": slice_res["full"]["order_verify"].get("rep_order_bad"),
            "full_order_exact": slice_res["full"]["order_verify"].get("rep_order_bad") == 0,
            "full_parse_lab_equal_pfp": slice_res["full"]["lab_full_crosscheck"]["parse_equal_pfp_parse"],
            "full_typemeta_lab_equal_pfp": slice_res["full"]["lab_full_crosscheck"]["typemeta_equal_pfp_parse"],
            "full_recursive_lift_equal_direct": slice_res["full"]["recursive_lift"]["lifted_l1_inverse_equals_direct"],
            "doclocal_order_bad": slice_res["doclocal"]["order_verify"].get("rep_order_bad"),
            "doclocal_order_exact": slice_res["doclocal"]["order_verify"].get("rep_order_bad") == 0,
            "doclocal_recursive_lift_equal_direct": slice_res["doclocal"]["recursive_lift"]["lifted_l1_inverse_equals_direct"],
            "doclocal_prefix_free": slice_res["doclocal"]["lab_stats"].get("prefix_bad") == 0,
            "doclocal_no_cross_doc_phrases": slice_res["tape_checks"]["doclocal_sep_occ_equals_docs"],
            "tape_checks": slice_res["tape_checks"],
        }
    else:
        checks["slice"] = {"skipped": True}

    identity = {
        "lane": "W95",
        "baseline_commit": run(["git", "rev-parse", "HEAD"], log_path=None).stdout.strip(),
        "worktree": str(ROOT),
        "host": host,
        "tools": tools,
        "bound_input_snapshot_pre": input_snapshot_pre,
        "bound_input_snapshot_post": input_snapshot_post,
        "bound_inputs_unchanged": input_unchanged,
        "inputs": {
            "a3": a3_meta,
            "slice": slice_meta,
            "fixture": {
                "docs": fixture_mod["docs"],
                "tokens": fixture_mod["tokens"],
                "N": fixture_mod["N"],
                "S_u32_sha256": sha256_file(work / "fixture" / "S.u32"),
            },
        },
    }
    metrics = {
        "lane": "W95",
        "rules": {
            "symbol_tape": "per shard: content tokens 0..100277, SEP=100278 after every doc incl empty, TERM=100279 at shard end; no content pattern can cross SEP",
            "trigger": "W=8 whole-token numeric IDs; FNV-1a h0=1469598103934665603; h=(h XOR token)*1099511628211 mod 2^64; trigger iff h mod 31 == 0; implicit start 0",
            "phrase_order": "distinct phrase rep sequences lexicographic numeric token order, shorter-is-smaller on prefixes; exact equality by terminal flag (false<true); equal phrase occurrences share ID",
            "tie_break": "phrase-start suffix order = phrase rep content order then successor parse rank (END rank 0 on terminal); recursive lift induces lower ranks from upper ranks",
            "full_variant": "standard generic symbol-PFP over full virtual tape S_s; SEP/TERM are ordinary tape symbols; content-only query patterns still cannot cross SEP; this matches existing pfp_parse ids",
            "doclocal_variant": "strict no-cross-doc phrase variant: triggers only inside document content windows; doc-final phrase ends at SEP (rep includes SEP); TERM is own terminal phrase; no phrase contains content from two documents",
        },
        "fixture": fixture_checks,
        "a3": a3_res,
        "slice": slice_res,
        "projections": projections,
    }
    (out_dir / "identity.json").write_text(json.dumps(identity, indent=1, sort_keys=True) + "\n")
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=1, sort_keys=True) + "\n")
    (out_dir / "checks.json").write_text(json.dumps(checks, indent=1, sort_keys=True) + "\n")

    # Save raw driver log
    (logs_dir / "driver.log").write_text("\n".join(LOG_LINES) + "\n")
    log("receipts written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
