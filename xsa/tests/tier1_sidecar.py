#!/usr/bin/env python3
"""Tier-1 tokenizer-sidecar wiring tests for `xsa sample-rows`.

Usage: tier1_sidecar.py PATH/TO/xsa

Exercises the A3 join acceptance vector (serve + one-shot parity), no-flag
identity, and fail-closed startup refusals. A10 full startup is run only when
XSA_TEST_A10=1 (it hashes the 10 GB sidecar/container); A10 policy refusals are
always exercised when the A10 manifest is present.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess as sp
import sys
import tempfile

xsa = Path(sys.argv[1]).resolve()

A3_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a3/manifest.json")
A3_JOIN = A3_MANIFEST.parent / "tier1_join_acceptance"
A3_VECTOR = A3_JOIN / "A3_tier1_join_acceptance_vector.json"
A10_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a10/manifest.json")

U32_SENTINEL = 0xFFFFFFFF
U64_SENTINEL = 0xFFFFFFFFFFFFFFFF
CONTEXT_HEAD = struct.Struct("<QIIQQQQII")
SAMPLE_HEAD = struct.Struct("<8QII")
TIER1_TAIL = struct.Struct("<IIQQQ")


def canonical_files_checksum(files):
    return hashlib.sha256(
        json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def read_ready_line(args, timeout=60):
    proc = sp.Popen(args, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE)
    line = proc.stderr.readline()
    proc.stdin.close()
    try:
        rc = proc.wait(timeout=timeout)
    except sp.TimeoutExpired:
        proc.kill()
        rc = proc.wait()
    return line.decode("utf-8", "replace").strip(), rc


def run_refusal(manifest_path, container, corpus=None, docs_map=None,
                timeout=30):
    args = [str(xsa), "sample-rows", "--serve", "--container",
            str(container), "--tier1-manifest", str(manifest_path)]
    if corpus:
        args += ["--corpus", str(corpus)]
    if docs_map:
        args += ["--docs-map", str(docs_map)]
    r = sp.run(args, stdin=sp.DEVNULL, capture_output=True, timeout=timeout)
    assert r.returncode != 0, (args, r.returncode, r.stderr[:300])
    assert b"ready=1" not in r.stderr, r.stderr[:300]
    return r.stderr.decode("utf-8", "replace")


def decode_response(payload, tier1):
    count, = struct.unpack_from("<I", payload, 0)
    assert count != 0xFFFFFFFF, payload[:80]
    at = 4
    contexts = []
    for _ in range(count):
        (cid, status, clen, lo, hi, occurrences, k_eff, doc_source,
         sample_count) = CONTEXT_HEAD.unpack_from(payload, at)
        at += CONTEXT_HEAD.size
        samples = []
        for _ in range(sample_count):
            (i, offset, row, pos, lf_steps, docid, start_in_doc, doc_next,
             flags, cont_len) = SAMPLE_HEAD.unpack_from(payload, at)
            at += SAMPLE_HEAD.size
            cont = payload[at:at + cont_len]
            at += cont_len
            tail = None
            if tier1:
                code, tid, local, glob, cnt = TIER1_TAIL.unpack_from(payload, at)
                at += TIER1_TAIL.size
                if code != 0:
                    assert (tid, local, glob, cnt) == (
                        U32_SENTINEL, U64_SENTINEL, U64_SENTINEL, U64_SENTINEL)
                tail = (code, tid, local, glob, cnt)
            samples.append(dict(
                i=i, offset=offset, row=row, pos=pos, lf_steps=lf_steps,
                docid=docid, start_in_doc=start_in_doc, doc_next=doc_next,
                flags=flags, continuation=cont, tail=tail))
        contexts.append(dict(
            id=cid, status=status, clen=clen, lo=lo, hi=hi,
            occurrences=occurrences, k_eff=k_eff, doc_source=doc_source,
            samples=samples))
    assert at == len(payload), (at, len(payload))
    return contexts


def serve_once(container, requests, *, tier1_manifest=None, corpus=None,
               timeout=60):
    args = [str(xsa), "sample-rows", "--serve", "--container",
            str(container)]
    if corpus:
        args += ["--corpus", str(corpus)]
    if tier1_manifest:
        args += ["--tier1-manifest", str(tier1_manifest)]
    proc = sp.Popen(args, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE)
    ready = proc.stderr.readline().decode("utf-8", "replace").strip()
    payload = bytearray(struct.pack("<I", len(requests)))
    for cid, k, cont, context in requests:
        payload += struct.pack("<QIII", cid, k, cont, len(context))
        payload += context
    proc.stdin.write(struct.pack("<I", len(payload)) + payload)
    proc.stdin.flush()
    size = struct.unpack("<I", proc.stdout.read(4))[0]
    data = proc.stdout.read(size)
    assert len(data) == size
    proc.stdin.close()
    assert proc.wait(timeout=timeout) == 0, proc.stderr.read()
    return ready, decode_response(data, tier1_manifest is not None)


def existing_fields(rec):
    return (
        int(rec["i"]), int(rec["offset"]), int(rec["row"]), int(rec["pos"]),
        int(rec["lf_steps"]), int(rec["docid"]), int(rec["start_in_doc"]),
        int(rec["doc_next"]), rec["continuation_hex"],
    )


def row_existing_fields(row):
    return (
        row["i"], row["offset"], row["row"], row["pos"], row["lf_steps"],
        row["docid"], row["start_in_doc"], row["doc_next"],
        row["continuation"].hex(),
    )


def run_one_shot(container, corpus, context, k, separator, fmt, manifest=None):
    with tempfile.TemporaryDirectory() as td:
        cf = Path(td) / "ctx"
        cf.write_bytes(context + separator)
        args = [str(xsa), "sample-rows", "--container", str(container),
                "--contexts", str(cf), "--k", str(k), "--corpus", str(corpus),
                "--bytes", "16", "--jsonl"]
        if fmt == "records":
            args += ["--patterns-format", "records"]
        if manifest:
            args += ["--tier1-manifest", str(manifest)]
        r = sp.run(args, capture_output=True, timeout=120)
    assert r.returncode == 0, r.stderr[-1000:]
    return [json.loads(line) for line in r.stdout.splitlines() if line.strip()]


def test_a3_parity(vector):
    manifest = A3_MANIFEST
    container = vector["container"]["path"]
    raw = vector["raw_corpus"]["path"]
    requests = []
    for ctx in vector["contexts"]:
        requests.append((ctx["context_id"], ctx["k"], 16,
                         bytes.fromhex(ctx["context_hex"])))

    # No-flag serve identity: existing fields only, no tail, no ready suffix.
    ready_plain, served_plain = serve_once(container, requests, corpus=raw)
    assert "tier1=" not in ready_plain and "tier1_manifest_sha256" not in ready_plain
    for ctx, got in zip(vector["contexts"], served_plain):
        assert got["occurrences"] == ctx["occurrences"]
        assert got["k_eff"] == ctx["k_eff"]
        for exp, row in zip(ctx["samples"], got["samples"]):
            assert existing_fields(exp) == row_existing_fields(row)
            assert row["tail"] is None

    # Sidecar-enabled serve parity: all 261 rows, tails, token metadata,
    # existing fields/flags/continuations preserved.
    ready_t1, served_t1 = serve_once(
        container, requests, tier1_manifest=manifest, corpus=raw)
    assert ready_t1.endswith(
        "frame=u32le tier1=1 tier1_manifest_sha256="
        + vector["sidecar_manifest_sha256"]), ready_t1
    status_codes = vector["status_codes"]
    nrows = 0
    for ctx, got in zip(vector["contexts"], served_t1):
        assert len(got["samples"]) == len(ctx["samples"])
        for exp, row in zip(ctx["samples"], got["samples"]):
            assert existing_fields(exp) == row_existing_fields(row)
            assert exp["flags"] == row["flags"]
            code, tid, local, glob, cnt = row["tail"]
            assert code == status_codes[exp["expected_tier1_status"]]
            j = exp["expected_tier1"]
            if exp["expected_tier1_status"] == "BOUNDARY":
                assert (tid, local, glob, cnt) == (
                    j["token_id"], j["token_index_local"],
                    j["token_global_index"], j["doc_token_count"])
            else:
                assert (tid, local, glob, cnt) == (
                    U32_SENTINEL, U64_SENTINEL, U64_SENTINEL, U64_SENTINEL)
            tail = TIER1_TAIL.pack(code, tid, local, glob, cnt)
            assert tail.hex() == exp["expected_serve_tail_hex"]
            nrows += 1
    assert nrows == 261, nrows

    # One-shot parity on representable contexts (260 rows; the cross-framing
    # context contains both LF and 0x1e and cannot be a one-shot record).
    oneshot_rows = 0
    for ctx in vector["contexts"]:
        cb = bytes.fromhex(ctx["context_hex"])
        if b"\n" not in cb and b"\r" not in cb:
            sep, fmt = b"\n", "lines"
        elif b"\x1e" not in cb:
            sep, fmt = b"\x1e", "records"
        else:
            continue
        plain = run_one_shot(container, raw, cb, ctx["k"], sep, fmt)
        t1 = run_one_shot(container, raw, cb, ctx["k"], sep, fmt, manifest)
        assert "tier1_bound" not in plain[0]
        assert plain[0].get("tier1_manifest_sha256") is None
        assert t1[0]["tier1_bound"] is True
        assert t1[0]["tier1_manifest_sha256"] == vector["sidecar_manifest_sha256"]
        assert t1[-1]["tier1_bound"] is True
        assert t1[-1]["tier1_manifest_sha256"] == vector["sidecar_manifest_sha256"]
        ps = [r for r in plain if r["type"] == "sample"]
        ts = [r for r in t1 if r["type"] == "sample"]
        assert len(ps) == len(ts) == len(ctx["samples"])
        for exp, p, t in zip(ctx["samples"], ps, ts):
            eo = exp["expected_oneshot_sample"]
            for key in ("i", "offset", "row", "pos", "lf_steps", "docid",
                        "start_in_doc", "doc_next", "continuation_bytes",
                        "continuation_hex"):
                if key in eo:
                    assert p.get(key) == eo[key]
                    assert t.get(key) == eo[key]
            if "crossing_document_boundary" in eo:
                assert p.get("crossing_document_boundary") is True
                assert t.get("crossing_document_boundary") is True
            if "end_branch" in eo:
                assert p.get("end_branch") is True
                assert t.get("end_branch") is True
            assert "tier1_status" not in p
            assert t["tier1_status"] == eo["tier1_status"]
            if eo["tier1_status"] == "BOUNDARY":
                for key in ("token_id", "token_index_local",
                            "token_global_index", "doc_token_count"):
                    assert t[key] == eo[key]
            else:
                for key in ("token_id", "token_index_local",
                            "token_global_index", "doc_token_count"):
                    assert key not in t
            oneshot_rows += 1
    assert oneshot_rows == 260, oneshot_rows


def test_a3_refusals():
    m = json.loads(A3_MANIFEST.read_text())
    container = m["container"]["path"]
    corpus = m["raw_corpus"]["path"]
    muts = {
        "bad_checksum": lambda d: d["checksum"].__setitem__("value", "0" * 64),
        "container_sha": lambda d: d["container"].__setitem__("sha256", "0" * 64),
        "container_bytes": lambda d: d["container"].__setitem__("bytes", 1),
        "container_version": lambda d: d["container"].__setitem__("version", 9),
        "container_flags": lambda d: d["container"].__setitem__("flags", 0),
        "m15_sha": lambda d: d["m15"].__setitem__("raw_member_sha256", "0" * 64),
        "m15_crc": lambda d: d["m15"].__setitem__("crc32", 0),
        "m15_doc_count": lambda d: d["m15"].__setitem__("doc_count", 2208),
        "m15_text_len": lambda d: d["m15"].__setitem__("text_len", 3956452),
        "raw_bytes": lambda d: d["raw_corpus"].__setitem__("bytes", 1),
        "tokenizer_sha": lambda d: d["tokenizer"].__setitem__("sha256", "0" * 64),
        "tokenizer_path": lambda d: d["tokenizer"].__setitem__("path", "/tmp/nope-tokenizer.json"),
        "vocab_size": lambda d: d.__setitem__("vocab_size", 100279),
        "seps_sha": lambda d: d["map"].__setitem__("sha256", "0" * 64),
        "seps_flags": lambda d: d["map"].__setitem__("flags", 2),
        "seps_stride": lambda d: d["map"].__setitem__("anchor_stride", 32),
        "seps_doc_count": lambda d: d["map"].__setitem__("doc_count", 2208),
        "policy_unknown": lambda d: d["framing_policy"].__setitem__("name", "nope"),
        "policy_missing": lambda d: d["framing_policy"].pop("name"),
        "a3_last_partial_false": lambda d: d["framing_policy"].__setitem__("last_partial_tail", False),
        "a3_meta_sha_nonnull": lambda d: d["document_structure"].__setitem__("meta_sha256", "0" * 64),
        "a3_map_meta": lambda d: d["map"].__setitem__("meta", {"path": "x"}),
        "docs_bytes": lambda d: d["per_document"].__setitem__("bytes", 1),
        "docs_sha": lambda d: d["per_document"].__setitem__("sha256", "0" * 64),
        "docs_missing": lambda d: d["per_document"].__setitem__("file", "/tmp/nope-docs.json"),
        "token_counts_sha": lambda d: d["per_document"].__setitem__("token_counts_sha256", "0" * 64),
        "docs_format_unknown": lambda d: d["per_document"].__setitem__("format", "nope"),
        "bits_bits_length": lambda d: d["boundary_bitvector"].__setitem__("bits_length", 3956450),
        "bits_ones": lambda d: d["boundary_bitvector"].__setitem__("ones", 833593),
        "bits_sha": lambda d: d["boundary_bitvector"].__setitem__("sha256", "0" * 64),
        "stream_width": lambda d: d["token_id_stream"].__setitem__("width_bits", 16),
        "stream_tokens": lambda d: d["token_id_stream"].__setitem__("tokens", 833593),
        "stream_bytes": lambda d: d["token_id_stream"].__setitem__("bytes", 1),
        "stream_sha": lambda d: d["token_id_stream"].__setitem__("sha256", "0" * 64),
    }
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        for name, fn in muts.items():
            d = copy.deepcopy(m)
            fn(d)
            p = tdir / f"{name}.json"
            p.write_text(json.dumps(d))
            run_refusal(p, container, corpus)
        # malformed manifest
        bad = tdir / "bad.json"
        bad.write_bytes(b"{not json")
        run_refusal(bad, container, corpus)
        # missing / truncated / trailing top-level stream file
        stream = Path(m["token_id_stream"]["path"])
        for name, data in (
            ("trunc", stream.read_bytes()[:100]),
            ("trail", stream.read_bytes() + b"X"),
        ):
            fp = tdir / f"{name}.bin"
            fp.write_bytes(data)
            d = copy.deepcopy(m)
            d["token_id_stream"]["path"] = str(fp)
            p = tdir / f"stream_{name}.json"
            p.write_text(json.dumps(d))
            run_refusal(p, container, corpus)
        # document-policy mutation with a self-consistent temp docs copy
        docs = json.loads(Path(m["per_document"]["file"]).read_text())
        docs[0]["framing_offset"] = None
        dp = tdir / "docs_bad.json"
        dp.write_text(json.dumps(docs))
        d = copy.deepcopy(m)
        d["per_document"]["file"] = str(dp)
        d["per_document"]["bytes"] = dp.stat().st_size
        d["per_document"]["sha256"] = hashlib.sha256(dp.read_bytes()).hexdigest()
        p = tdir / "docs_policy.json"
        p.write_text(json.dumps(d))
        run_refusal(p, container, corpus)
        # boundary tail-pad bits with self-consistent hashes/receipt/checksum
        bits = bytearray(Path(m["boundary_bitvector"]["path"]).read_bytes())
        bits[-1] |= 0x80
        bp = tdir / "bits_bad_tail.bin"
        bp.write_bytes(bits)
        d = copy.deepcopy(m)
        d["boundary_bitvector"]["path"] = str(bp)
        d["boundary_bitvector"]["sha256"] = hashlib.sha256(bits).hexdigest()
        d["files"]["boundary_bitvector"]["path"] = str(bp)
        d["files"]["boundary_bitvector"]["sha256"] = hashlib.sha256(bits).hexdigest()
        d["checksum"]["value"] = canonical_files_checksum(d["files"])
        p = tdir / "bits_tail.json"
        p.write_text(json.dumps(d))
        run_refusal(p, container, corpus)
        # --docs-map mismatch refused; matching docs-map accepted
        map_dir = tdir / "mapdir"
        map_dir.mkdir()
        (map_dir / "seps.bin").write_bytes(b"X" * 9164)
        r = sp.run(
            [str(xsa), "sample-rows", "--serve", "--container", container,
             "--corpus", corpus, "--docs-map", str(map_dir),
             "--tier1-manifest", str(A3_MANIFEST)],
            stdin=sp.DEVNULL, capture_output=True, timeout=30)
        assert r.returncode != 0 and b"ready=1" not in r.stderr
        ready, _rc = read_ready_line(
            [str(xsa), "sample-rows", "--serve", "--container", container,
             "--corpus", corpus, "--docs-map", str(Path(m["map"]["path"]).parent),
             "--tier1-manifest", str(A3_MANIFEST)], timeout=30)
        assert "tier1=1" in ready


def test_a10_policy_refusals():
    if not A10_MANIFEST.exists():
        return
    m = json.loads(A10_MANIFEST.read_text())
    container = m["container"]["path"]
    muts = {
        "a3_downgrade": lambda d: d["framing_policy"].__setitem__(
            "name", "xsep_v1_flags1_last_partial_tail"),
        "meta_sha_null": lambda d: d["document_structure"].__setitem__(
            "meta_sha256", None),
        "meta_partial_tail": lambda d: d["map"]["meta"].__setitem__(
            "partial_tail", False),
        "policy_meta_partial_tail": lambda d: d["framing_policy"].__setitem__(
            "meta_partial_tail", False),
        "a3_policy_reused": lambda d: d["framing_policy"].__setitem__(
            "a3_flags_only_policy_reused", True),
        "missing_map_meta": lambda d: d["map"].pop("meta"),
        "seps_flags": lambda d: d["map"]["seps"].__setitem__("flags", 2),
        "seps_stride": lambda d: d["map"]["seps"].__setitem__("stride", 32),
        "meta_row_bytes": lambda d: d["map"]["meta"].__setitem__("row_bytes", 33),
        "meta_sha": lambda d: d["map"]["meta"].__setitem__("sha256", "0" * 64),
        "seps_sha": lambda d: d["map"]["seps"].__setitem__("sha256", "0" * 64),
        "m15_sha": lambda d: d["m15"].__setitem__("raw_member_sha256", "0" * 64),
        "tokenizer_sha": lambda d: d["tokenizer"].__setitem__("sha256", "0" * 64),
        "vocab_size": lambda d: d["tokenizer"].__setitem__("vocab_size", 100279),
        "token_counts_sha": lambda d: d["per_document"].__setitem__(
            "token_counts_sha256", "0" * 64),
        "container_version": lambda d: d["container"].__setitem__("version", 9),
    }
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        for name, fn in muts.items():
            d = copy.deepcopy(m)
            fn(d)
            p = tdir / f"{name}.json"
            p.write_text(json.dumps(d))
            run_refusal(p, container, None)


def test_a10_full_smoke():
    if os.environ.get("XSA_TEST_A10") != "1":
        return
    if not A10_MANIFEST.exists():
        return
    m = json.loads(A10_MANIFEST.read_text())
    raw_path = Path(m["raw_corpus"]["path"])
    with open(raw_path, "rb") as f:
        ctx = f.read(24)
    ready, contexts = serve_once(
        m["container"]["path"], [(0, 8, 0, ctx)],
        tier1_manifest=A10_MANIFEST, timeout=300)
    assert ready.endswith(
        "frame=u32le tier1=1 tier1_manifest_sha256="
        + hashlib.sha256(A10_MANIFEST.read_bytes()).hexdigest()), ready
    assert contexts[0]["samples"], contexts
    first = contexts[0]["samples"][0]
    code, tid, local, glob, cnt = first["tail"]
    assert code == 0 and (local, glob) == (0, 0)
    with open(m["boundary_bitvector"]["path"], "rb") as f:
        bit0 = f.read(1)[0]
    assert bit0 & 1 == 1
    with open(m["token_id_stream"]["path"], "rb") as f:
        ids = f.read(3)
    val = int.from_bytes(ids, "little") & ((1 << 17) - 1)
    assert tid == val and val < 100278
    assert cnt == 2952


def main():
    if not A3_VECTOR.exists():
        print("tier1_sidecar: A3 vector absent, skipping")
        return
    vector = json.loads(A3_VECTOR.read_text())
    test_a3_parity(vector)
    test_a3_refusals()
    test_a10_policy_refusals()
    test_a10_full_smoke()
    print("tier1_sidecar: A3 serve/one-shot parity, no-flag identity, "
          "A3/A10 fail-closed refusals passed")


if __name__ == "__main__":
    main()
