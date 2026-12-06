#!/usr/bin/env python3
"""Build the CORPUS V2 docs-map sidecar pair (XCS2 .starts + XPM1 .docs)
for our 0x1E-separated corpus-200m.txt, by one sequential scan.

Framing contract (matches every prior build of this corpus): the extractor
wrote doc0, 0x1E, doc1, 0x1E, ... (separator BETWEEN docs, none trailing).
Each scanned separator closes one document; the separator byte itself is
counted as the trailing byte of the PRECEDING document span (V2 rows must
tile). Interior literal 0x1E inside opinion text would appear as extra
boundaries - counted and reported, matching how every earlier build framed
this file. Consecutive separators (a separator-only 1-byte span) are merged
into the preceding document: V2 has no zero-length docs and a bare
separator is not a document.
"""
import hashlib, json, os, sys, time
import numpy as np

SRC = "/srv/fast/concresca-index/rca-cal30/corpus-200m.txt"
OUT_DIR = "/home/dbmcco/cal30/v2-200m"
PREFIX = os.path.join(OUT_DIR, "corpus-200m")
SEP = 0x1E
ANCHOR_STRIDE = 64


def main():
    t0 = time.time()
    N = os.path.getsize(SRC)
    print(f"scan: {SRC} = {N:,} bytes", flush=True)
    os.makedirs(OUT_DIR, exist_ok=True)
    CHUNK = 1 << 28
    parts = []
    with open(SRC, "rb", buffering=0) as f:
        off = 0
        while off < N:
            n = min(CHUNK, N - off)
            buf = f.read(n)
            if len(buf) != n:
                sys.exit(f"short read at {off}: {len(buf)} of {n}")
            a = np.frombuffer(buf, dtype=np.uint8)
            parts.append(np.flatnonzero(a == SEP).astype(np.int64) + off)
            off += n
            if (off >> 30) % 8 == 0:
                print(f"  scanned {off/1e9:.1f} GB ({time.time()-t0:.0f}s)", flush=True)
    p = np.concatenate(parts) if parts else np.zeros(0, np.int64)
    del parts
    n_sep = len(p)
    print(f"separators found: {n_sep:,} ({time.time()-t0:.0f}s)", flush=True)

    # candidate spans: doc k = [start_k, start_{k+1}), separator inside span
    starts = np.empty(n_sep + 1, dtype=np.int64)
    starts[0] = 0
    starts[1:] = p + 1
    ends = np.empty(n_sep + 1, dtype=np.int64)
    ends[:-1] = p + 1
    ends[-1] = N
    lengths = ends - starts
    # separator-only spans: length 1 AND immediately followed by another
    # separator (consecutive seps)
    consec = np.flatnonzero(np.diff(p) == 1) + 1  # candidate span indices k>=1
    sep_only = consec[lengths[consec] == 1]
    n_merged = len(sep_only)
    print(f"separator-only spans merged into previous doc: {n_merged:,}",
          flush=True)
    if n_merged:
        keep = np.ones(len(lengths), dtype=bool)
        keep[sep_only] = False
        starts = starts[keep]
        ends = np.empty(len(starts), dtype=np.int64)
        ends[:-1] = starts[1:]
        ends[-1] = N
        lengths = ends - starts
    n_docs = len(starts)
    interior = n_sep - (n_docs - 1) - n_merged  # seps that SPLIT text
    print(f"docs: {n_docs:,} (extraction log said 9,513,106); "
          f"interior-0x1e extra splits: {interior:,}", flush=True)
    if int(starts[0]) != 0:
        sys.exit("doc 0 does not start at 0")
    if int(lengths[-1]) < 1 or int(lengths.min()) < 1:
        sys.exit("zero/negative length span survived merging")
    total = int(lengths.sum())
    if total != N:
        sys.exit(f"lengths sum {total:,} != file size {N:,}")

    # ---- .starts (XCS2 v1) ----
    if (lengths[:-1] > 0xFFFFFFFF).any():
        sys.exit("a document exceeds the u32 delta column")
    deltas = np.empty(n_docs, dtype="<u4")
    deltas[0] = 0
    deltas[1:] = lengths[:-1]  # d[k] = length of doc k-1
    anchor_count = (n_docs + ANCHOR_STRIDE - 1) // ANCHOR_STRIDE
    anchors = np.ascontiguousarray(starts[::ANCHOR_STRIDE], dtype="<u8")
    assert len(anchors) == anchor_count
    starts_path = PREFIX + ".starts"
    with open(starts_path, "wb") as f:
        f.write(b"XCS2")
        f.write((1).to_bytes(4, "little"))          # version
        f.write((0).to_bytes(4, "little"))          # flags: no separator
        f.write(ANCHOR_STRIDE.to_bytes(4, "little"))
        f.write(int(n_docs).to_bytes(8, "little"))
        f.write(int(N).to_bytes(8, "little"))       # corpus_bytes
        f.write(int(anchor_count).to_bytes(8, "little"))
        f.write((0).to_bytes(8, "little"))          # base
        f.write(deltas.tobytes())
        f.write(anchors.tobytes())

    # ---- .docs (XPM1 v1 shape) ----
    comp_name = b"courtlistener-opinions"
    shard_name = b"opinions-full.csv.bz2"
    header = (b"XPM1" + (1).to_bytes(4, "little")
              + int(n_docs).to_bytes(8, "little")
              + int(N).to_bytes(8, "little")
              + (1).to_bytes(8, "little")            # shard_count
              + (1).to_bytes(8, "little")            # name_count
              + len(comp_name).to_bytes(8, "little")
              + len(shard_name).to_bytes(8, "little")
              + (34).to_bytes(4, "little")
              + (0).to_bytes(8, "little"))           # partial_tail
    assert len(header) == 68
    rows = np.empty(n_docs, dtype=np.dtype([
        ("off", "<u8"), ("len", "<u8"), ("shard", "<u2"),
        ("comp", "<u4"), ("rec", "<u8"), ("rsv", "<u4")]))
    assert rows.dtype.itemsize == 34, rows.dtype.itemsize
    rows["off"] = starts
    rows["len"] = lengths
    rows["shard"] = 0
    rows["comp"] = 0
    rows["rec"] = np.arange(n_docs, dtype="<u8")
    rows["rsv"] = 0
    docs_path = PREFIX + ".docs"
    with open(docs_path, "wb") as f:
        f.write(header)
        f.write(comp_name)
        f.write((0).to_bytes(4, "little"))           # comp offset
        f.write(len(comp_name).to_bytes(2, "little"))
        f.write(shard_name)
        f.write((0).to_bytes(4, "little"))           # shard offset
        f.write(len(shard_name).to_bytes(2, "little"))
        f.write(rows.tobytes(order="C"))

    def sha(path):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 22), b""):
                h.update(chunk)
        return h.hexdigest()

    manifest = {
        "tool": "full-build/build_docs_map.py (one sequential 0x1E scan)",
        "manifest_version": 1,
        "kind": "corpus-v2",
        "name": "corpus-200m",
        "doc_count": int(n_docs),
        "corpus_bytes": int(N),
        "order": {"kind": "source"},
        "source_access": {"kind": "raw-file", "path": SRC, "bytes": int(N)},
        "construction": {
            "framing": "extractor wrote doc0,0x1E,doc1,... ; separator byte "
                       "counted as trailing byte of the preceding span so V2 "
                       "rows tile; consecutive separators merged",
            "extraction_log_docs": 30000000,
            "separators_scanned": int(n_sep),
            "separator_only_spans_merged": int(n_merged),
            "interior_0x1e_extra_splits": int(interior),
            "record_column": "extraction ordinal (CSV row order, MIN_LEN 200, 5 MB cap)",
        },
        "sidecars": {
            "starts": {"file": "corpus-200m.starts",
                        "bytes": os.path.getsize(starts_path),
                        "sha256": sha(starts_path), "format": "XCS2 v1"},
            "docs": {"file": "corpus-200m.docs",
                      "bytes": os.path.getsize(docs_path),
                      "sha256": sha(docs_path),
                      "format": "XPM1 v1 shape, corpus order, internal_0x1e reserved 0"},
        },
        "seconds": round(time.time() - t0, 1),
    }
    with open(os.path.join(OUT_DIR, "MANIFEST.json"), "w") as f:
        json.dump(manifest, f, indent=2)
    print(f"DONE in {time.time()-t0:.0f}s: {n_docs:,} docs, corpus_bytes={N:,}",
          flush=True)
    print(json.dumps(manifest["sidecars"], indent=2), flush=True)


main()
