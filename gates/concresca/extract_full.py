#!/usr/bin/env python3
"""Extract a ~1 GB plain-text opinion slice for the sxgc index-build measurement.

Same reading rules as indexer/build_citation_index.py load_opinions:
plain_text when non-empty, else tag-stripped html_with_citations (plain_text
is filled only ~3% in this snapshot). Document separator 0x1E (the sxgc doc
boundary byte) between opinions. Stops at the target byte size.
"""
import bz2, sys, time, html as html_mod, re
import pandas as pd

TARGET = float("inf")  # full corpus: no size stop
SRC = "/home/dbmcco/full-build/opinions-full.csv.bz2"
OUT = sys.argv[1] if len(sys.argv) > 1 else "/home/dbmcco/full-build/corpus-full.txt"
SEP = b"\x1e"  # sxgc doc-boundary byte
MIN_LEN = 200  # chars; skip stub rows

tag = re.compile(r"<[^>]+>")
ws = re.compile(r"[ \t]+")

def text_of(pt, hwc):
    if isinstance(pt, str) and len(pt) > 0:
        return pt
    if isinstance(hwc, str) and len(hwc) > 0:
        return ws.sub(" ", html_mod.unescape(tag.sub(" ", hwc))).strip()
    return None

t0 = time.time()
written = 0
docs = 0
first = True
with bz2.open(SRC, "rb") as f, open(OUT, "wb") as out:
    reader = pd.read_csv(f, usecols=["plain_text", "html_with_citations"],
                         chunksize=2000, dtype=str, engine="c",
                         escapechar="\\", on_bad_lines="skip")
    for chunk in reader:
        for pt, hwc in zip(chunk["plain_text"], chunk["html_with_citations"]):
            t = text_of(pt, hwc)
            if not t or len(t) < MIN_LEN:
                continue
            b = t.encode("utf-8", "surrogatepass")[: 5_000_000]
            if not first:
                out.write(SEP)
            out.write(b)
            first = False
            written += len(b) + 1
            docs += 1
            if written >= TARGET:
                break
        if written >= TARGET:
            break
print(f"full-extract: {docs} docs, {written:,} bytes ({written/1e9:.2f} GB) in {time.time()-t0:.0f}s -> {OUT}", flush=True)
