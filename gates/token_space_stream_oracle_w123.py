#!/usr/bin/env python3
"""W123 sidecar-free independent streaming exact global oracle (preflight).

This is a gate/preflight-only oracle, NOT product code and NOT a builder.  It
computes exact global token-space query answers for a predeclared pattern set
directly from the raw corpus + documents map + bound tokenizer/config, with no
A100 Tier-1 sidecar, no XSTK2/XSTK1 index, no PFP and no Tier-2 shard data in
the read path.

Semantics (charter `docs/token-space-index-charter.md`, XSTK2 W101 contract):

  S = tokens(doc_0) SEP tokens(doc_1) SEP ... tokens(doc_{D-1}) SEP TERM
  SEP = 100278 after every document including empty documents, one global
  TERM = 100279 at the complete-corpus end and never in a pattern/histogram.

  For every predeclared content-token pattern p (depth 1..16):
    * an occurrence is a position i in some document with
      tokens[i:i+len(p)] == p; a pattern never crosses a document boundary;
    * the occurrence's next symbol is tokens[i+len(p)] when it stays inside the
      document, else SEP;
    * support = occurrences; content_support = occurrences whose next symbol is
      content; sep_count = occurrences whose next symbol is SEP;
    * status = OFF_CORPUS when support == 0, FORCED when the next-symbol
      histogram has one distinct symbol, else FORK.

The oracle streams documents in m15 ordinal order (parallel over disjoint
contiguous document chunks; each worker reads its own chunk sequentially) and
keeps only bounded per-worker state:
  * the bound tokenizer + per-token byte spelling table (~constant),
  * one document buffer (<= max_doc_bytes) and its token IDs,
  * per-pattern counters/histograms (O(pattern_count * sigma_next)),
  * a bounded chunk packed-stream buffer for the exact 17-bit token-stream
    digest (token_id_stream_sha256 semantics) and per-doc u32 token counts.
No global token stream or index is materialised in memory or on disk.

Exactness checks performed by the oracle itself:
  * XSEP v1 seps.bin + optional XPM1 v1 meta.bin header/shape/tiling validated
    exactly like the product `DirectDocsMap` (boundaries are never inferred
    from 0x1e content scans);
  * every non-last document's declared framing byte must be 0x1e;
  * every token id must be a content id 0..=100277 (SEP/TERM refused);
  * every document must be valid UTF-8;
  * every document's token byte spellings must concatenate to the exact
    document bytes (byte-roundtrip tiling);
  * token counts are u32-bounded and the exact per-doc count digest
    (sha256 over u32 LE counts in document order) and 17-bit packed token
    stream digest (sha256 over LSB-first 17-bit packed content ids) are
    recomputed and reported for read-only comparison against accepted Tier-1
    hashes.

Bounded cost at 100 GB (projection; see the W123 design doc):
  memory = workers * (tokenizer + max_doc_bytes + ids + spellings)
           + 4 * doc_count bytes for the ordered counts array
           + patterns * (1 + sigma) counters
  disk   = none (no spool, no persistent token stream)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing as mp
import os
import struct
import sys
import time
from pathlib import Path

SEP_ID = 100278
TERM_ID = 100279
VOCAB_SIZE = 100278
CONTENT_MAX_ID = 100277
SEPARATOR_BYTE = 0x1E
XSEP_HEADER = 48
XPM1_HEADER = 68
XPM1_ROW = 34
A3_POLICY = "xsep_v1_flags1_last_partial_tail"
A10_POLICY = "xpm1_pile_seps_meta_v1"

ORACLE_SCHEMA = "sxgc-w123-streaming-global-oracle-v1"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _u32(b: bytes, o: int) -> int:
    return struct.unpack_from("<I", b, o)[0]


def _u64(b: bytes, o: int) -> int:
    return struct.unpack_from("<Q", b, o)[0]


def byte_level_decoder() -> dict[str, int]:
    """The canonical GPT-2/tokenizers ByteLevel alphabet inverted char -> byte."""
    dec: dict[str, int] = {}
    n = 0
    for b in range(256):
        if (33 <= b <= 126) or (161 <= b <= 172) or (174 <= b <= 255):
            c = chr(b)
        else:
            c = chr(256 + n)
            n += 1
        dec[c] = b
    return dec


def load_docs_map(raw_path: Path, docs_map_dir: Path) -> dict:
    """Validate and load XSEP v1 + optional XPM1 v1 boundaries (read-only)."""
    raw_len = raw_path.stat().st_size
    seps_path = docs_map_dir / "seps.bin"
    meta_path = docs_map_dir / "meta.bin"
    seps = seps_path.read_bytes()
    if len(seps) < XSEP_HEADER or seps[:4] != b"XSEP":
        raise SystemExit("TOKEN_INDEX_DOCS_MAP_REQUIRED: seps.bin is not XSEP v1")
    version = _u32(seps, 4)
    flags = _u32(seps, 8)
    stride = _u32(seps, 12)
    doc_count = _u64(seps, 16)
    corpus_bytes = _u64(seps, 24)
    anchor_count = _u64(seps, 32)
    base = _u64(seps, 40)
    if version != 1 or flags != 1 or stride != 64:
        raise SystemExit(
            "TOKEN_INDEX_DOCS_MAP_REQUIRED: XSEP version/flags/stride refused"
        )
    if doc_count == 0 or anchor_count != (doc_count + stride - 1) // stride:
        raise SystemExit("TOKEN_INDEX_DOCS_MAP_REQUIRED: XSEP doc/anchor shape refused")
    need = XSEP_HEADER + 4 * doc_count + 8 * anchor_count
    if len(seps) != need:
        raise SystemExit(
            f"TOKEN_INDEX_DOCS_MAP_REQUIRED: XSEP length {len(seps)} != {need}"
        )
    if corpus_bytes != raw_len:
        raise SystemExit(
            f"TOKEN_INDEX_DOCS_MAP_REQUIRED: XSEP corpus_bytes {corpus_bytes} != raw {raw_len}"
        )
    if base != 0:
        raise SystemExit("TOKEN_INDEX_DOCS_MAP_REQUIRED: XSEP base must be 0")
    n = doc_count
    starts = [0] * n
    cur = 0
    for i in range(n):
        delta = _u32(seps, XSEP_HEADER + 4 * i)
        if i > 0 and delta == 0:
            raise SystemExit(f"TOKEN_INDEX_DOCS_MAP_REQUIRED: XSEP doc {i} zero delta")
        cur += delta
        if cur >= raw_len and not (i + 1 == n and cur == raw_len):
            raise SystemExit(
                f"TOKEN_INDEX_DOCS_MAP_REQUIRED: XSEP doc {i} start outside raw"
            )
        starts[i] = cur
    anchors_off = XSEP_HEADER + 4 * n
    for j in range(anchor_count):
        if _u64(seps, anchors_off + 8 * j) != starts[j * stride]:
            raise SystemExit(
                f"TOKEN_INDEX_DOCS_MAP_REQUIRED: XSEP anchor {j} mismatch"
            )

    if meta_path.exists():
        meta = meta_path.read_bytes()
        if len(meta) < XPM1_HEADER or meta[:4] != b"XPM1":
            raise SystemExit("TOKEN_INDEX_DOCS_MAP_REQUIRED: meta.bin is not XPM1 v1")
        m_ver = _u32(meta, 4)
        m_docs = _u64(meta, 8)
        m_corpus = _u64(meta, 16)
        m_shards = _u64(meta, 24)
        m_names = _u64(meta, 32)
        name_payload = _u64(meta, 40)
        shard_payload = _u64(meta, 48)
        row_bytes = _u32(meta, 56)
        partial_tail = _u64(meta, 60) != 0
        if (
            m_ver != 1
            or m_docs != doc_count
            or m_corpus != raw_len
            or row_bytes != XPM1_ROW
            or not partial_tail
        ):
            raise SystemExit("TOKEN_INDEX_DOCS_MAP_REQUIRED: XPM1 header refused")
        rows_off = (
            XPM1_HEADER
            + name_payload
            + 6 * m_names
            + shard_payload
            + 6 * m_shards
        )
        expect_len = rows_off + XPM1_ROW * m_docs
        if len(meta) != expect_len:
            raise SystemExit("TOKEN_INDEX_DOCS_MAP_REQUIRED: XPM1 length refused")
        content_end = [0] * n
        for i in range(n):
            row = rows_off + XPM1_ROW * i
            off = _u64(meta, row)
            ln = _u64(meta, row + 8)
            if off != starts[i]:
                raise SystemExit(
                    f"TOKEN_INDEX_DOCS_MAP_REQUIRED: XPM1 row {i} offset != XSEP start"
                )
            end = off + ln
            if i + 1 < n:
                if end + 1 != starts[i + 1]:
                    raise SystemExit(
                        f"TOKEN_INDEX_DOCS_MAP_REQUIRED: XPM1 row {i} framing tiling"
                    )
            elif end != raw_len:
                raise SystemExit(
                    "TOKEN_INDEX_DOCS_MAP_REQUIRED: XPM1 last doc end != raw bytes"
                )
            content_end[i] = end
        policy = A10_POLICY
        meta_sha = sha256_file(meta_path)
        meta_bytes = len(meta)
        separator_count = doc_count - 1
    else:
        content_end = [0] * n
        for i in range(n):
            end = starts[i + 1] - 1 if i + 1 < n else raw_len
            if end < starts[i] or (i + 1 < n and end + 1 != starts[i + 1]):
                raise SystemExit(
                    f"TOKEN_INDEX_DOCS_MAP_REQUIRED: A3 doc {i} tiling mismatch"
                )
            if i + 1 == n and end != raw_len:
                raise SystemExit(
                    "TOKEN_INDEX_DOCS_MAP_REQUIRED: A3 last doc end != raw bytes"
                )
            content_end[i] = end
        policy = A3_POLICY
        meta_sha = None
        meta_bytes = None
        separator_count = doc_count - 1

    return {
        "raw_len": raw_len,
        "doc_count": doc_count,
        "starts": starts,
        "content_end": content_end,
        "policy": policy,
        "seps_sha256": sha256_file(seps_path),
        "seps_bytes": len(seps),
        "meta_sha256": meta_sha,
        "meta_bytes": meta_bytes,
        "separator_count": separator_count,
        "stride": stride,
        "anchor_count": anchor_count,
    }


def build_token_tables(tokenizer_json: Path) -> tuple[list[bytes], str]:
    from tokenizers import Tokenizer

    tok = Tokenizer.from_file(str(tokenizer_json))
    vocab = tok.get_vocab(with_added_tokens=True)
    if len(vocab) != VOCAB_SIZE:
        raise SystemExit(
            f"TOKEN_INDEX_TOKENIZER_POLICY_REFUSED: vocab has {len(vocab)} entries"
        )
    seen = [False] * VOCAB_SIZE
    for spelling, i in vocab.items():
        if i >= VOCAB_SIZE:
            raise SystemExit("TOKEN_INDEX_INVALID_TOKEN_ID: vocab id >= vocab_size")
        if seen[i]:
            raise SystemExit("TOKEN_INDEX_TOKENIZER_POLICY_REFUSED: duplicate vocab id")
        seen[i] = True
    if not all(seen):
        raise SystemExit("TOKEN_INDEX_TOKENIZER_POLICY_REFUSED: vocab id gap")
    dec = byte_level_decoder()
    table: list[bytes] = [b""] * VOCAB_SIZE
    for i in range(VOCAB_SIZE):
        spelling = tok.id_to_token(i)
        if spelling is None:
            raise SystemExit(f"TOKEN_INDEX_TOKENIZER_POLICY_REFUSED: missing id {i}")
        out = bytearray()
        for c in spelling:
            if c not in dec:
                raise SystemExit(
                    f"TOKEN_INDEX_TOKENIZER_POLICY_REFUSED: non-byte-level char in id {i}"
                )
            out.append(dec[c])
        if not out:
            raise SystemExit(
                f"TOKEN_INDEX_TOKENIZER_POLICY_REFUSED: zero-byte token id {i}"
            )
        table[i] = bytes(out)
    vocab_sha = hashlib.sha256(
        json.dumps(vocab, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return table, vocab_sha


# ---------------------------------------------------------------- worker state

_G: dict = {}


def _worker_init(raw_path: str, tokenizer_json: str) -> None:
    from tokenizers import Tokenizer

    # Pattern tables and token spellings are inherited copy-on-write from the
    # parent through fork; only the tokenizer and raw fd are per-worker state.
    _G["fd"] = os.open(raw_path, os.O_RDONLY)
    _G["tok"] = Tokenizer.from_file(tokenizer_json)


def _pread_exact(fd: int, off: int, ln: int) -> bytes:
    buf = bytearray()
    pos = off
    remaining = ln
    while remaining > 0:
        chunk = os.pread(fd, min(remaining, 1 << 22), pos)
        if not chunk:
            raise SystemExit(
                f"TOKEN_INDEX_RAW_CORPUS_REQUIRED: short read at {pos}"
            )
        buf.extend(chunk)
        pos += len(chunk)
        remaining -= len(chunk)
    return bytes(buf)


def _worker_chunk(task: tuple[int, int, list[int], list[int], int]) -> dict:
    """Process contiguous docs [doc_lo, doc_hi) of one chunk."""
    import numpy as np

    doc_lo, doc_hi, starts, ends, raw_len = task
    doc_count = len(starts)
    fd = _G["fd"]
    tok = _G["tok"]
    table = _G["token_bytes"]
    patterns = _G["patterns"]
    by_first = _G["by_first"]
    first_arr = _G["first_arr"]

    npat = len(patterns)
    support = [0] * npat
    hist: list[dict[int, int]] = [dict() for _ in range(npat)]
    counts = bytearray()
    packed = bytearray()
    total_tokens = 0
    max_doc_bytes = 0
    framing_checked = 0
    tiling_checked = 0

    acc = 0
    bits = 0

    for doc_id in range(doc_lo, doc_hi):
        s = starts[doc_id]
        e = ends[doc_id]
        has_framing = doc_id + 1 < doc_count
        blob = _pread_exact(fd, s, e - s + (1 if has_framing else 0))
        if has_framing:
            if blob[-1] != SEPARATOR_BYTE:
                raise SystemExit(
                    f"TOKEN_INDEX_TOKENIZER_POLICY_REFUSED: doc {doc_id} framing byte "
                    f"{blob[-1]:#04x} != 0x1e"
                )
            framing_checked += 1
            doc = blob[:-1]
        else:
            doc = blob
        dlen = len(doc)
        if dlen > max_doc_bytes:
            max_doc_bytes = dlen
        text = doc.decode("utf-8")
        enc = tok.encode(text, add_special_tokens=False)
        ids = enc.ids
        for tid in ids:
            if tid > CONTENT_MAX_ID or tid < 0:
                raise SystemExit(
                    f"TOKEN_INDEX_INVALID_TOKEN_ID: doc {doc_id} id {tid} outside content range"
                )
        counts += struct.pack("<I", len(ids))
        total_tokens += len(ids)
        if b"".join(table[tid] for tid in ids) != doc:
            raise SystemExit(
                f"TOKEN_INDEX_TOKENIZER_POLICY_REFUSED: doc {doc_id} token spellings do not tile bytes"
            )
        tiling_checked += 1
        # Exact 17-bit LSB-first packed token-stream digest bytes.
        for tid in ids:
            acc |= (tid & 0x1FFFF) << bits
            bits += 17
            while bits >= 8:
                packed.append(acc & 0xFF)
                acc >>= 8
                bits -= 8
        n = len(ids)
        if n == 0:
            continue
        arr = np.asarray(ids, dtype=np.int32)
        cand = np.flatnonzero(np.isin(arr, first_arr))
        for i in cand.tolist():
            t = ids[i]
            for pid, pat in by_first[t]:
                L = len(pat)
                if i + L > n:
                    continue
                ok = True
                for j in range(1, L):
                    if ids[i + j] != pat[j]:
                        ok = False
                        break
                if not ok:
                    continue
                nxt = SEP_ID if i + L == n else ids[i + L]
                support[pid] += 1
                h = hist[pid]
                h[nxt] = h.get(nxt, 0) + 1
    if bits:
        packed.append(acc & 0xFF)
    return {
        "support": support,
        "hist": hist,
        "counts": bytes(counts),
        "packed17": bytes(packed),
        "total_tokens": total_tokens,
        "max_doc_bytes": max_doc_bytes,
        "framing_checked": framing_checked,
        "tiling_checked": tiling_checked,
    }


def status_for(support: int, distinct_next: int) -> str:
    if support == 0:
        return "OFF_CORPUS"
    return "FORCED" if distinct_next <= 1 else "FORK"


def run_oracle(args: argparse.Namespace) -> dict:
    t0 = time.time()
    raw_path = Path(args.corpus)
    docs_map_dir = Path(args.docs_map)
    tok_json = Path(args.tokenizer)
    tok_cfg = Path(args.tokenizer_config)
    pattern_path = Path(args.patterns)

    dm = load_docs_map(raw_path, docs_map_dir)
    token_bytes, vocab_sha = build_token_tables(tok_json)
    patterns = []
    for line in pattern_path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        pat = [int(x) for x in line.split()]
        if not pat or len(pat) > 16:
            raise SystemExit(f"INVALID_PATTERN: {pat}")
        for tid in pat:
            if tid < 0 or tid > CONTENT_MAX_ID:
                raise SystemExit(f"INVALID_PATTERN: {pat}")
        patterns.append(pat)
    if not patterns:
        raise SystemExit("INVALID_PATTERN: empty predeclared pattern set")
    n = dm["doc_count"]
    doc_lo = 0
    doc_hi = n
    if args.doc_window:
        lo_s, hi_s = args.doc_window.split(":")
        doc_lo = int(lo_s) if lo_s else 0
        doc_hi = int(hi_s) if hi_s else n
        if not (0 <= doc_lo < doc_hi <= n):
            raise SystemExit("--doc-window out of range")
    if args.doc_limit:
        doc_hi = min(doc_hi, doc_lo + args.doc_limit)
    workers = args.workers
    n_chunks = max(workers, args.chunks)
    span = doc_hi - doc_lo
    bounds = [doc_lo + (span * k) // n_chunks for k in range(n_chunks + 1)]
    tasks = [
        (bounds[k], bounds[k + 1], dm["starts"], dm["content_end"], dm["raw_len"])
        for k in range(n_chunks)
        if bounds[k] < bounds[k + 1]
    ]

    npat = len(patterns)
    first_by_pat: dict[int, list[tuple[int, tuple[int, ...]]]] = {}
    for pid, pat in enumerate(patterns):
        first_by_pat.setdefault(pat[0], []).append((pid, tuple(pat)))
    # Inherited copy-on-write by forked workers.
    import numpy as np

    _G["token_bytes"] = token_bytes
    _G["patterns"] = [tuple(p) for p in patterns]
    _G["by_first"] = first_by_pat
    _G["first_arr"] = np.asarray(sorted(first_by_pat.keys()), dtype=np.int32)
    total_support = [0] * npat
    total_hist: list[dict[int, int]] = [dict() for _ in range(npat)]
    counts_hasher = hashlib.sha256()
    stream_hasher = hashlib.sha256()
    # The 17-bit packed token-stream digest is over the concatenated bit stream
    # across document order; each chunk returns its byte-padded bits and the
    # parent stitches the <8-bit carry across chunk boundaries exactly.
    stream_carry = 0
    stream_carry_bits = 0
    total_tokens = 0
    max_doc_bytes = 0
    framing_checked = 0
    tiling_checked = 0
    chunk_wall = []

    ctx = mp.get_context("fork")
    with ctx.Pool(
        processes=workers,
        initializer=_worker_init,
        initargs=(str(raw_path), str(tok_json)),
    ) as pool:
        for res in pool.imap(_worker_chunk, tasks, chunksize=1):
            for pid in range(npat):
                total_support[pid] += res["support"][pid]
                th = total_hist[pid]
                for sym, cnt in res["hist"][pid].items():
                    th[sym] = th.get(sym, 0) + cnt
            counts_hasher.update(res["counts"])
            bits = 17 * res["total_tokens"]
            if bits:
                v = int.from_bytes(res["packed17"], "little")
                combined = stream_carry | (v << stream_carry_bits)
                new_bits = stream_carry_bits + bits
                full = new_bits // 8
                out = combined.to_bytes((new_bits + 7) // 8, "little")
                stream_hasher.update(out[:full])
                stream_carry = combined >> (8 * full)
                stream_carry_bits = new_bits % 8
            total_tokens += res["total_tokens"]
            max_doc_bytes = max(max_doc_bytes, res["max_doc_bytes"])
            framing_checked += res["framing_checked"]
            tiling_checked += res["tiling_checked"]
            chunk_wall.append(res["total_tokens"])

    if stream_carry_bits:
        stream_hasher.update(bytes([stream_carry & 0xFF]))
        stream_carry = 0
        stream_carry_bits = 0
    wall = time.time() - t0
    records = []
    for pid, pat in enumerate(patterns):
        hist = dict(sorted(total_hist[pid].items()))
        sep_count = hist.get(SEP_ID, 0)
        support = total_support[pid]
        if TERM_ID in hist:
            raise SystemExit("ORACLE_INCONSISTENT: TERM appeared in histogram")
        records.append(
            {
                "pattern_id": pid,
                "pattern": pat,
                "status": status_for(support, len(hist)),
                "raw_support": support,
                "content_support": support - sep_count,
                "sep_count": sep_count,
                "histogram": hist,
            }
        )
    docs_processed = doc_hi - doc_lo
    summary = {
        "schema": ORACLE_SCHEMA,
        "lane": "W123",
        "role": "sidecar_free_independent_streaming_exact_global_oracle",
        "corpus": {
            "path": str(raw_path),
            "bytes": dm["raw_len"],
            "sha256": sha256_file(raw_path) if args.hash_raw else None,
        },
        "docs_map": {
            "path": str(docs_map_dir),
            "policy": dm["policy"],
            "doc_count": n,
            "seps_sha256": dm["seps_sha256"],
            "seps_bytes": dm["seps_bytes"],
            "meta_sha256": dm["meta_sha256"],
            "meta_bytes": dm["meta_bytes"],
            "separator_count": dm["separator_count"],
            "anchor_stride": dm["stride"],
            "anchor_count": dm["anchor_count"],
        },
        "tokenizer": {
            "path": str(tok_json),
            "sha256": sha256_file(tok_json),
            "config_path": str(tok_cfg),
            "config_sha256": sha256_file(tok_cfg),
            "vocab_sha256": vocab_sha,
            "vocab_size": VOCAB_SIZE,
        },
        "patterns": {
            "path": str(pattern_path),
            "sha256": sha256_file(pattern_path),
            "count": npat,
        },
        "doc_window": [doc_lo, doc_hi],
        "docs_processed": docs_processed,
        "token_count": total_tokens,
        "token_counts_sha256": counts_hasher.hexdigest(),
        "token_id_stream_sha256": stream_hasher.hexdigest(),
        "max_doc_bytes": max_doc_bytes,
        "framing_bytes_checked": framing_checked,
        "tiling_docs_checked": tiling_checked,
        "workers": workers,
        "chunks": len(tasks),
        "wall_s": round(wall, 3),
        "parent_max_rss_kb": _self_maxrss_kb(),
        "child_max_rss_kb": _children_maxrss_kb(),
        "memory_formula": (
            "workers*(tokenizer + max_doc_bytes + ids + spellings) "
            "+ 4*doc_count (ordered counts streaming digest) + patterns*(1+sigma_next) counters; "
            "no global token stream, no index, no spool"
        ),
        "loadavg_end": Path("/proc/loadavg").read_text().split()[:3],
        "no_sidecar": True,
        "no_index_read": True,
        "no_tier2_shard_read": True,
    }
    return {"summary": summary, "records": records}


def _children_maxrss_kb() -> int:
    try:
        import resource

        return int(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
    except Exception:
        return 0


def _self_maxrss_kb() -> int:
    try:
        import resource

        return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    except Exception:
        return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--docs-map", required=True)
    ap.add_argument("--tokenizer", required=True)
    ap.add_argument("--tokenizer-config", required=True)
    ap.add_argument("--patterns", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--meta-out", default=None)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--chunks", type=int, default=0)
    ap.add_argument("--doc-window", default=None)
    ap.add_argument("--doc-limit", type=int, default=0)
    ap.add_argument("--hash-raw", action="store_true")
    args = ap.parse_args()
    res = run_oracle(args)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w") as f:
        for rec in res["records"]:
            f.write(json.dumps(rec, sort_keys=True) + "\n")
    if args.meta_out:
        Path(args.meta_out).write_text(
            json.dumps(res["summary"], indent=1, sort_keys=True) + "\n"
        )
    s = res["summary"]
    print(
        f"STREAM_ORACLE docs={s['docs_processed']} tokens={s['token_count']} "
        f"patterns={s['patterns']['count']} wall_s={s['wall_s']} "
        f"counts_sha={s['token_counts_sha256'][:12]} stream_sha={s['token_id_stream_sha256'][:12]}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
