#!/usr/bin/env python3
"""Exact systematic-position exposure for arbitrary byte contexts.

Usage: sample_rows.py PATH/TO/xsa
"""
import bisect
import hashlib
import json
from pathlib import Path
import subprocess as sp
import sys
import tempfile

xsa = Path(sys.argv[1]).resolve()
CTX = b"0123456789abcdef"  # 16 bytes: beyond an m20 depth-8 trie


def run(*args, ok=True, timeout=30):
    p = sp.run([xsa, *args], capture_output=True, timeout=timeout)
    assert (p.returncode == 0) == ok, (args, p.returncode, p.stdout, p.stderr)
    return p.stdout if ok else p.stderr


def records(stdout):
    rows = [json.loads(line) for line in stdout.splitlines()]
    header = rows[0]
    assert header["type"] == "header" and header["command"] == "sample-rows", header
    trailer = rows[-1]
    assert trailer["type"] == "trailer", trailer
    contexts = [r for r in rows if r["type"] == "context"]
    samples = [r for r in rows if r["type"] == "sample"]
    assert trailer["contexts"] == len(contexts)
    assert trailer["samples"] == len(samples)
    return header, contexts, samples


with tempfile.TemporaryDirectory() as scratch:
    root = Path(scratch)
    files = root / "files"
    files.mkdir()
    docs = [
        CTX + b"A" * 20 + CTX + b"Z" * 10,
        CTX + b"B" * 30,
        b"Q" * 30 + CTX + b"C" * 12 + CTX + b"D" * 5,
    ]
    for i, doc in enumerate(docs):
        (files / str(i)).write_bytes(doc)
    corpus = b"".join(docs)
    starts = [0]
    for doc in docs[:-1]:
        starts.append(starts[-1] + len(doc))
    index = root / "index.sxi2"
    run("build", "--input", files, "-o", index, "-j", "2", "-m", "256M", timeout=90)
    dataset, = root.glob(".xsa-dataset-*")
    assert (dataset / "corpus.bin").read_bytes() == corpus

    # Independent suffix-array oracle. Row order is exactly what sample-rows
    # must index; positions are the corresponding absolute corpus offsets.
    sa = sorted(range(len(corpus) + 1), key=lambda p: corpus[p:])
    matches = [row for row, pos in enumerate(sa) if corpus.startswith(CTX, pos)]
    lo, hi = matches[0], matches[-1] + 1
    assert matches == list(range(lo, hi))
    n = hi - lo
    assert n == 5, (n, matches)

    contexts = root / "contexts"
    contexts.write_bytes(CTX + b"\n")
    base_cmd = ["sample-rows", "--container", str(index), "--contexts", str(contexts)]
    corpus_file = dataset / "corpus.bin"

    # K=4: exact floor(i*N/4) schedule, absolute positions, doc ids and bytes.
    header, cx, samples = records(run(
        *base_cmd, "--k", "4", "--corpus", str(corpus_file), "--bytes", "7",
        "--docs-map", str(dataset), "--jsonl"))
    assert header["doc_source"] == "m15"
    assert header["schedule"] == "floor(i*N/K_eff)"
    assert len(cx) == 1
    c = cx[0]
    assert c["context_id"] == 0 and c["length"] == 16
    assert c["sha256"] == hashlib.sha256(CTX).hexdigest()
    assert (c["lo"], c["hi"], c["occurrences"], c["k_eff"]) == (lo, hi, n, 4)
    assert len(samples) == 4
    for i, s in enumerate(samples):
        expected_row = lo + (i * n // 4)
        pos = sa[expected_row]
        assert s["context_id"] == 0 and s["i"] == i
        assert s["row"] == expected_row, (i, s, expected_row)
        assert s["pos"] == pos, (i, s, pos)
        assert s["lf_steps"] >= 0
        assert s["docid"] == bisect.bisect_right(starts, pos) - 1
        assert s["start_in_doc"] == pos - starts[s["docid"]]
        at = pos + len(CTX)
        doc_next = starts[s["docid"] + 1] if s["docid"] + 1 < len(starts) else len(corpus)
        if at > doc_next:
            assert s["crossing_document_boundary"] is True
            want = b""
        else:
            end = at == doc_next or at == len(corpus)
            assert s["end_branch"] == end
            want = b"" if end else corpus[at:at + min(7, doc_next - at)]
        assert s["continuation_at"] == at
        assert s["continuation_bytes"] == len(want)
        assert s["continuation_hex"] == want.hex()

    # K>N clamps to every occurrence; output stays in exact row order.
    _, cx_all, all_samples = records(run(*base_cmd, "--k", "100"))
    assert cx_all[0]["k_eff"] == n
    assert [s["row"] for s in all_samples] == list(range(lo, hi))
    assert [s["pos"] for s in all_samples] == [sa[r] for r in range(lo, hi)]

    # The same command twice is byte-identical (no timing fields/randomness).
    first = run(*base_cmd, "--k", "4", "--corpus", str(corpus_file), "--bytes", "7")
    second = run(*base_cmd, "--k", "4", "--corpus", str(corpus_file), "--bytes", "7")
    assert first == second

    # A context that physically crosses the document seam is reported with its
    # absolute position but refuses to emit cross-boundary continuation bytes.
    crossing = docs[0][-8:] + docs[1][:8]
    contexts.write_bytes(crossing + b"\n")
    _, cx_cross, cross_samples = records(run(
        *base_cmd, "--k", "50", "--corpus", str(corpus_file), "--bytes", "16"))
    assert len(cross_samples) == cx_cross[0]["k_eff"] == 1
    s = cross_samples[0]
    assert s["pos"] == starts[1] - 8
    assert s["docid"] == 0 and s["start_in_doc"] == len(docs[0]) - 8
    assert s["crossing_document_boundary"] is True
    assert s["continuation_bytes"] == 0 and s["continuation_hex"] == ""

    # records format, absent context, and no-corpus positions-only mode.
    rec = root / "contexts.rec"
    rec.write_bytes(CTX + b"\x1e" + b"not-present" + b"\x1e")
    _, cx_rec, rec_samples = records(run(
        *base_cmd, "--contexts", str(rec), "--patterns-format", "records", "--k", "3"))
    assert [c["sha256"] for c in cx_rec] == [
        hashlib.sha256(CTX).hexdigest(), hashlib.sha256(b"not-present").hexdigest()]
    assert cx_rec[0]["occurrences"] == n and cx_rec[0]["k_eff"] == 3
    assert cx_rec[1]["occurrences"] == 0 and cx_rec[1]["k_eff"] == 0
    assert len(rec_samples) == 3
    assert all(isinstance(s["docid"], int) for s in rec_samples)
    assert all("continuation_hex" not in s for s in rec_samples)

    # Byte-producing options reject where the contract requires it.
    assert b"--bytes requires --corpus" in run(
        *base_cmd, "--k", "2", "--bytes", "4", ok=False)
    assert b"--k is required" in run(
        "sample-rows", "--container", str(index), "--contexts", str(contexts), ok=False)
    assert b"--k must be positive" in run(*base_cmd, "--k", "0", ok=False)


    # ---- serve protocol: one persistent process, multiple contexts per frame.
    import struct

    def serve_frames(frames, extra=()):
        proc = sp.Popen(
            [xsa, "sample-rows", "--serve", "--container", str(index), *extra],
            stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE)
        parsed = []
        for frame in frames:
            payload = struct.pack("<I", len(frame))
            for cid, k, cont, context in frame:
                payload += struct.pack("<QIII", cid, k, cont, len(context)) + context
            proc.stdin.write(struct.pack("<I", len(payload)) + payload)
            proc.stdin.flush()
            raw = proc.stdout.read(4)
            assert len(raw) == 4, raw
            size = struct.unpack("<I", raw)[0]
            data = proc.stdout.read(size)
            assert len(data) == size
            count = struct.unpack_from("<I", data, 0)[0]
            assert count != 0xffffffff, data
            off = 4
            contexts_out = []
            for _ in range(count):
                (cid, status, clen, lo, hi, occurrences, k_eff,
                 doc_source, sample_count) = struct.unpack_from("<QIIQQQQII", data, off)
                off += struct.calcsize("<QIIQQQQII")
                samples = []
                for _ in range(sample_count):
                    (i, offset, row, pos, lf_steps, docid, start_in_doc,
                     doc_next, flags, cont_len) = struct.unpack_from("<8QII", data, off)
                    off += struct.calcsize("<8QII")
                    cont_bytes = data[off:off + cont_len]
                    off += cont_len
                    samples.append(dict(
                        i=i, offset=offset, row=row, pos=pos, lf_steps=lf_steps,
                        docid=docid, start_in_doc=start_in_doc, doc_next=doc_next,
                        flags=flags, continuation=cont_bytes))
                contexts_out.append(dict(
                    id=cid, status=status, clen=clen, lo=lo, hi=hi,
                    occurrences=occurrences, k_eff=k_eff,
                    doc_source=doc_source, sample_count=sample_count,
                    samples=samples))
            assert off == len(data), (off, len(data))
            parsed.append(contexts_out)
        proc.stdin.close()
        assert proc.wait(timeout=30) == 0, proc.stderr.read()
        return parsed

    frames = [
        [(100, 4, 7, CTX), (101, 100, 0, CTX), (102, 2, 3, b"not-present"), (103, 2, 0, b"")],
        [(200, 3, 5, CTX)],
    ]
    served = serve_frames(frames, ("--corpus", str(corpus_file)))
    assert len(served) == 2
    first = {c["id"]: c for c in served[0]}
    c = first[100]
    assert (c["status"], c["occurrences"], c["k_eff"], c["sample_count"]) == (0, n, 4, 4)
    assert c["doc_source"] == 1  # embedded m15
    for i, sample in enumerate(c["samples"]):
        expected_row = lo + (i * n // 4)
        pos = sa[expected_row]
        assert sample["i"] == i and sample["offset"] == i * n // 4
        assert sample["row"] == expected_row and sample["pos"] == pos
        doc = bisect.bisect_right(starts, pos) - 1
        assert sample["docid"] == doc
        assert sample["start_in_doc"] == pos - starts[doc]
        assert sample["flags"] & 1
        at = pos + len(CTX)
        doc_next = starts[doc + 1] if doc + 1 < len(starts) else len(corpus)
        end = at == doc_next or at == len(corpus)
        want = b"" if end or at > doc_next else corpus[at:at + min(7, doc_next - at)]
        assert sample["continuation"] == want
    assert first[101]["k_eff"] == n == first[101]["sample_count"]
    assert first[102]["occurrences"] == 0 and first[102]["sample_count"] == 0
    assert first[103]["status"] == 1  # empty/invalid context, next frame still works
    assert served[1][0]["id"] == 200 and served[1][0]["k_eff"] == 3

    # No-corpus serve: positions remain valid, continuation is reported absent
    # instead of reading across an unknown document boundary.
    no_corpus = serve_frames([[(300, 3, 9, CTX)]])
    c = no_corpus[0][0]
    assert c["status"] == 3 and c["sample_count"] == 3
    assert all(s["continuation"] == b"" and not (s["flags"] & 16) for s in c["samples"])
    assert {s["pos"] for s in c["samples"]} == {sa[lo + (i * n // 3)] for i in range(3)}

print("sample-rows: exact systematic row positions, absolute offsets, doc ids, "
      "continuations, boundary refusal, format/errors passed")