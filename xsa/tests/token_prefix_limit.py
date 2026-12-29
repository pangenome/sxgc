#!/usr/bin/env python3
"""Token-build/token-view prefix no-copy tests (`--limit-bytes`).

Usage: token_prefix_limit.py PATH/TO/xsa

Proves that `xsa token-build --input-mode builtin-tokenizer --corpus FULL_RAW
--docs-map COVERING_MAP --limit-bytes N` produces the same XSTK3 logical token
index core (docs DocumentTable, C table, wavelet, SA samples, token stream/doc/
count digests; virtual-END tape with no stored SEP/TERM symbols and no
token_starts member) as staging an N-byte raw prefix with an exact prefix map,
for both a tiny synthetic XPM1 pair and the accepted A3 XSEP map. It also checks
prefix `direct_binding` fields, token-view prefix query/span parity,
mutation/truncation refusals and the named limit/coverage/tier1-extent
refusals. No accepted asset is modified; raw copies live only under the
temporary test directory.
"""
from __future__ import annotations

import hashlib
import json
import struct
import subprocess as sp
import sys
import tempfile
from pathlib import Path

xsa = Path(sys.argv[1]).resolve()

A3_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a3/manifest.json")
TOKENIZER = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json")
TOKENIZER_CONFIG = Path(
    "/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json")
SAFE_KEYS = ("query_us_cold", "query_us_warm")


def run(args, timeout=600):
    return sp.run([str(xsa)] + [str(a) for a in args], capture_output=True,
                  text=True, timeout=timeout)


def sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def write_xsep(path: Path, starts: list[int], corpus_bytes: int) -> None:
    n = len(starts)
    anchors = starts[::64]
    out = bytearray(struct.pack(
        "<4sIIIQQQQ", b"XSEP", 1, 1, 64, n, corpus_bytes, len(anchors), 0))
    prev = 0
    for s in starts:
        out += struct.pack("<I", s - prev)
        prev = s
    for a in anchors:
        out += struct.pack("<Q", a)
    path.write_bytes(bytes(out))


def write_xpm1(path: Path, rows: list[tuple[int, int]], corpus_bytes: int,
               partial_tail: bool) -> None:
    out = bytearray(b"XPM1" + struct.pack("<I", 1) + struct.pack("<Q", len(rows))
                    + struct.pack("<Q", corpus_bytes))
    out += struct.pack("<QQQQ", 0, 0, 0, 0)
    out += struct.pack("<I", 34) + struct.pack("<Q", int(partial_tail))
    assert len(out) == 68
    for off, length in rows:
        out += struct.pack("<QQ", off, length)
        out += struct.pack("<H", 0) + struct.pack("<I", 0)
        out += struct.pack("<Q", 0) + struct.pack("<I", 0)
    assert len(out) == 68 + 34 * len(rows)
    path.write_bytes(bytes(out))


def read_xsep_starts(path: Path) -> tuple[list[int], int]:
    b = path.read_bytes()
    assert b[:4] == b"XSEP"
    n = struct.unpack_from("<Q", b, 16)[0]
    corpus = struct.unpack_from("<Q", b, 24)[0]
    base = struct.unpack_from("<Q", b, 40)[0]
    cur = base
    starts = []
    for i in range(n):
        cur += struct.unpack_from("<I", b, 48 + 4 * i)[0]
        starts.append(cur)
    return starts, corpus


def parse_xstk3(path: Path) -> dict:
    data = path.read_bytes()
    assert len(data) >= 560 and data[:8] == b"XSTK3\x00\x00\x00", data[:8]
    u32 = lambda o: struct.unpack_from("<I", data, o)[0]
    u64 = lambda o: struct.unpack_from("<Q", data, o)[0]
    assert u32(8) == 3 and u32(12) == 0
    assert u32(16) == 560 and u32(20) == 72
    dir_off = u64(32)
    mc = u32(40)
    assert u64(24) == len(data) and mc >= 5
    dir_bytes = mc * 72
    assert dir_off + dir_bytes + 72 == len(data)
    foot = data[-72:]
    assert foot[:8] == b"XSTK3\x00\x00\x00"
    assert struct.unpack_from("<QQII", foot, 8) == (dir_off, dir_bytes, mc, 0)
    members = {}
    for i in range(mc):
        o = dir_off + i * 72
        mid, _codec, _flags, _res = struct.unpack_from("<IIII", data, o)
        off, nbytes, _count = struct.unpack_from("<QQQ", data, o + 16)
        sha = data[o + 40:o + 72]
        assert mid != 3, "XSTK3 has no token_starts member"
        assert sha == hashlib.sha256(data[off:off + nbytes]).digest(), mid
        members[mid] = data[off:off + nbytes]
    assert members[2][:8] == b"XSTD3\x00\x00\x00", members[2][:8]
    assert members[32][:8] == b"XGTC3\x00\x00\x00", members[32][:8]
    assert members[33][:8] == b"XGWV3\x00\x00\x00", members[33][:8]
    assert members[34][:8] == b"XGSA3\x00\x00\x00", members[34][:8]
    header = {
        "format_version": u32(8),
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
        "word_bits": u32(556),
    }
    for i, name in enumerate([
        "tier1_manifest_sha256", "tokenizer_sha256", "container_sha256",
        "raw_sha256", "m15_sha256", "seps_sha256", "meta_sha256",
        "token_id_stream_sha256", "docs_sha256", "token_counts_sha256",
        "logical_index_sha256",
    ]):
        header[name] = data[156 + 32 * i:156 + 32 * (i + 1)].hex()
    manifest = json.loads(members[1])
    assert manifest["logical_index_sha256"] == header["logical_index_sha256"]
    assert manifest["stored_separators"] == 0 and manifest["stored_terminators"] == 0
    assert header["virtual_end_count"] == 1
    assert header["symbol_count"] == header["token_count"] + 1
    assert header["internal_end_code"] == 0 and header["internal_symbol_bias"] == 1
    assert header["internal_sigma"] == 100279 and header["internal_content_max"] == 100278
    assert header["orientation_id"] == 3 and header["boundary_policy_id"] == 1
    c = members[32]
    c_sigma, c_n = struct.unpack_from("<IQ", c, 12)
    assert (c_sigma, c_n) == (100279, header["symbol_count"])
    assert len(c) == 24 + 8 * (c_sigma + 1)
    c_vals = struct.unpack_from("<%dQ" % (c_sigma + 1), c, 24)
    assert c_vals[0] == 0 and c_vals[1] - c_vals[0] == 1
    assert c_vals[c_sigma] == header["symbol_count"]
    return {"members": members, "manifest": manifest, "header": header}


def assert_core_equal(cover: dict, exact: dict) -> None:
    for mid in (2, 32, 33, 34):
        assert cover["members"][mid] == exact["members"][mid], f"member {mid} differs"
    for key in ("doc_count", "token_count", "symbol_count", "virtual_end_count",
                "raw_sha256", "token_id_stream_sha256", "docs_sha256",
                "token_counts_sha256", "tokenizer_sha256"):
        assert cover["header"][key] == exact["header"][key], key
    span = cover["members"][5]
    assert len(span) == 248 and span[120:152].hex() == cover["header"]["raw_sha256"]


def query_records(index: Path, patterns: Path, op: str) -> list[dict]:
    r = run(["token-view", "--token-index", index, "--patterns", patterns,
             "--op", op])
    assert r.returncode == 0, r.stderr[-3000:]
    return [json.loads(line) for line in r.stdout.splitlines() if line.strip()]


def strip_timing(records: list[dict]) -> list[dict]:
    return [{k: v for k, v in rec.items() if k not in SAFE_KEYS}
            for rec in records]


def find_interior_n(raw: bytes, starts: list[int], target: int) -> tuple[int, list[int]]:
    for cand in range(min(target, len(raw) - 2), 0, -1):
        try:
            raw[:cand].decode("utf-8")
        except UnicodeDecodeError:
            continue
        below = [s for s in starts if s < cand]
        if not below:
            continue
        idx = len(below)
        next_start = starts[idx] if idx < len(starts) else len(raw)
        if below[-1] < cand < next_start - 1:
            return cand, below
    raise AssertionError("no interior UTF-8 prefix N found")


def synthetic_xpm1_case(td: Path) -> None:
    docs = [
        b"The quick brown fox jumps over the lazy dog.\n",
        b"Alpha beta gamma delta epsilon zeta eta theta iota kappa lambda.\n",
        b"One two three four five six seven eight nine ten.\n",
        b"Short tail document text without trailing separator",
    ]
    raw = bytearray()
    starts, rows = [], []
    for d in docs:
        starts.append(len(raw))
        rows.append((len(raw), len(d)))
        raw += d + b"\x1e"
    raw = bytes(raw)
    indir = td / "syn_in"
    indir.mkdir()
    (indir / "raw").write_bytes(raw)
    fullmap = indir / "fullmap"
    fullmap.mkdir()
    write_xsep(fullmap / "seps.bin", starts, len(raw))
    write_xpm1(fullmap / "meta.bin", rows, len(raw), False)
    n = starts[2] + 10
    assert starts[2] < n < starts[3] - 1
    below = [s for s in starts if s < n]
    xrows = rows[:len(below) - 1] + [(below[-1], n - below[-1])]
    xmap = indir / "xmap"
    xmap.mkdir()
    write_xsep(xmap / "seps.bin", below, n)
    write_xpm1(xmap / "meta.bin", xrows, n, True)
    (indir / "rawprefix").write_bytes(raw[:n])

    out = td / "syn_out"
    out.mkdir()
    r = run(["token-build", "--input-mode", "builtin-tokenizer",
             "--tokenizer", TOKENIZER, "--tokenizer-config", TOKENIZER_CONFIG,
             "--corpus", indir / "raw", "--docs-map", fullmap,
             "--limit-bytes", n, "-o", out / "cover.xstk3",
             "-T", out / "sc_cover", "-j", "1"])
    assert r.returncode == 0, r.stderr[-3000:]
    r = run(["token-build", "--input-mode", "builtin-tokenizer",
             "--tokenizer", TOKENIZER, "--tokenizer-config", TOKENIZER_CONFIG,
             "--corpus", indir / "rawprefix", "--docs-map", xmap,
             "-o", out / "exact.xstk3", "-T", out / "sc_exact", "-j", "1"])
    assert r.returncode == 0, r.stderr[-3000:]
    cover = parse_xstk3(out / "cover.xstk3")
    exact = parse_xstk3(out / "exact.xstk3")
    assert_core_equal(cover, exact)
    assert cover["header"]["doc_count"] == 3
    assert cover["header"]["raw_sha256"] == sha_bytes(raw[:n])
    dbc = cover["manifest"]["direct_binding"]
    dbe = exact["manifest"]["direct_binding"]
    assert dbc["raw_corpus"]["bytes"] == n
    assert dbc["raw_corpus"]["prefix_bytes"] == n
    assert dbc["raw_corpus"]["file_bytes"] == len(raw)
    assert dbc["raw_corpus"]["sha256"] == sha_bytes(raw[:n])
    assert dbc["docs_map"]["doc_count"] == 3
    assert dbc["docs_map"]["text_len"] == n
    assert dbc["docs_map"]["map_doc_count"] == 4
    assert dbc["docs_map"]["map_corpus_bytes"] == len(raw)
    assert dbc["docs_map"]["corpus_bytes"] == len(raw)
    assert dbc["docs_map"]["last_partial_tail"] is True
    assert dbc["docs_policy"]["last_partial_tail"] is True
    # Legacy exact build (no --limit-bytes) keeps the original manifest shape:
    # no prefix-only fields are added.
    assert "file_bytes" not in dbe["raw_corpus"]
    assert "prefix_bytes" not in dbe["raw_corpus"]
    assert "map_doc_count" not in dbe["docs_map"]
    assert "map_corpus_bytes" not in dbe["docs_map"]
    assert "text_len" not in dbe["docs_map"]
    assert dbe["raw_corpus"]["bytes"] == n
    assert dbe["docs_map"]["corpus_bytes"] == n

    # Named limit / coverage refusals (no output published).
    for bad, code in [("0", "TOKEN_INDEX_LIMIT_BYTES_REFUSED"),
                      (str(len(raw) + 1), "TOKEN_INDEX_LIMIT_BYTES_REFUSED"),
                      ("200", "TOKEN_INDEX_DOCS_MAP_COVERAGE_REFUSED")]:
        mdir = fullmap
        if code == "TOKEN_INDEX_DOCS_MAP_COVERAGE_REFUSED":
            mdir = indir / "shortmap"
            mdir.mkdir()
            write_xsep(mdir / "seps.bin", [0, 46, 112], 150)
        r = run(["token-build", "--input-mode", "builtin-tokenizer",
                 "--tokenizer", TOKENIZER, "--tokenizer-config", TOKENIZER_CONFIG,
                 "--corpus", indir / "raw", "--docs-map", mdir,
                 "--limit-bytes", bad, "-o", out / f"bad_{bad}.xstk3",
                 "-T", out / f"sc_bad_{bad}", "-j", "1"])
        assert r.returncode != 0 and code in r.stderr, (bad, r.stderr[-2000:])
        assert not (out / f"bad_{bad}.xstk3").exists()


def a3_prefix_case(td: Path, a3m: dict) -> None:
    a3_raw = Path(a3m["raw_corpus"]["path"])
    a3_map_dir = Path(a3m["map"]["path"]).parent
    raw_all = a3_raw.read_bytes()
    starts, corpus = read_xsep_starts(a3_map_dir / "seps.bin")
    assert corpus == len(raw_all)
    n, below = find_interior_n(raw_all, starts, 1_000_000)
    indir = td / "a3_in"
    indir.mkdir()
    full = indir / "raw_full"
    full.write_bytes(raw_all)
    out = td / "a3_out"
    out.mkdir()

    r = run(["token-build", "--input-mode", "builtin-tokenizer",
             "--tokenizer", TOKENIZER, "--tokenizer-config", TOKENIZER_CONFIG,
             "--corpus", full, "--docs-map", a3_map_dir,
             "--limit-bytes", n, "-o", out / "cover.xstk3",
             "-T", out / "sc_cover", "-j", "1"])
    assert r.returncode == 0, r.stderr[-3000:]
    xmap = indir / "xmap"
    xmap.mkdir()
    write_xsep(xmap / "seps.bin", below, n)
    (indir / "rawprefix").write_bytes(raw_all[:n])
    r = run(["token-build", "--input-mode", "builtin-tokenizer",
             "--tokenizer", TOKENIZER, "--tokenizer-config", TOKENIZER_CONFIG,
             "--corpus", indir / "rawprefix", "--docs-map", xmap,
             "-o", out / "exact.xstk3", "-T", out / "sc_exact", "-j", "1"])
    assert r.returncode == 0, r.stderr[-3000:]
    cover = parse_xstk3(out / "cover.xstk3")
    exact = parse_xstk3(out / "exact.xstk3")
    assert_core_equal(cover, exact)
    dbc = cover["manifest"]["direct_binding"]
    assert dbc["raw_corpus"]["bytes"] == n
    assert dbc["raw_corpus"]["prefix_bytes"] == n
    assert dbc["raw_corpus"]["file_bytes"] == len(raw_all)
    assert dbc["raw_corpus"]["sha256"] == sha_bytes(raw_all[:n])
    assert dbc["docs_map"]["doc_count"] == len(below)
    assert dbc["docs_map"]["text_len"] == n
    assert dbc["docs_map"]["map_doc_count"] == len(starts)
    assert dbc["docs_map"]["map_corpus_bytes"] == len(raw_all)

    patterns = out / "patterns.ids"
    patterns.write_text("1\n3\n2 2672 1413\n")
    cov_q = query_records(out / "cover.xstk3", patterns, "query")
    exact_q = query_records(out / "exact.xstk3", patterns, "query")
    assert strip_timing(cov_q) == strip_timing(exact_q)
    assert any(rec["raw_support"] > 0 for rec in cov_q)
    cov_n = query_records(out / "cover.xstk3", patterns, "next-token")
    exact_n = query_records(out / "exact.xstk3", patterns, "next-token")
    assert strip_timing(cov_n) == strip_timing(exact_n)

    # Prefix-index query validation: beyond-N mutation is outside the bound
    # extent; inside-prefix mutation and truncation below N refuse.
    beyond = bytearray(full.read_bytes())
    beyond[n + 17] ^= 1
    full.write_bytes(beyond)
    assert strip_timing(query_records(out / "cover.xstk3", patterns, "query")) == strip_timing(cov_q)
    inside = bytearray(full.read_bytes())
    inside[10] ^= 1
    full.write_bytes(inside)
    r = run(["token-view", "--token-index", out / "cover.xstk3",
             "--patterns", patterns, "--op", "query"])
    assert r.returncode != 0 and "TOKEN_INDEX_IDENTITY_MISMATCH" in r.stderr, r.stderr[-2000:]
    full.write_bytes(raw_all[:n - 10])
    r = run(["token-view", "--token-index", out / "cover.xstk3",
             "--patterns", patterns, "--op", "query"])
    assert r.returncode != 0 and "TOKEN_INDEX_IDENTITY_MISMATCH" in r.stderr, r.stderr[-2000:]

    # --validate-against-tier1 refuses a different (prefix) extent by name.
    r = run(["token-build", "--input-mode", "builtin-tokenizer",
             "--tokenizer", TOKENIZER, "--tokenizer-config", TOKENIZER_CONFIG,
             "--corpus", a3_raw, "--docs-map", a3_map_dir,
             "--limit-bytes", 1000, "--validate-against-tier1", A3_MANIFEST,
             "-o", out / "tier1.xstk3", "-T", out / "sc_tier1", "-j", "1"])
    assert r.returncode != 0 and "TOKEN_INDEX_LIMIT_BYTES_REFUSED" in r.stderr, r.stderr[-2000:]
    assert not (out / "tier1.xstk3").exists()


def main() -> int:
    if not (A3_MANIFEST.exists() and TOKENIZER.exists() and TOKENIZER_CONFIG.exists()):
        print("SKIP: accepted A3/tokenizer assets not present")
        return 0
    a3m = json.loads(A3_MANIFEST.read_text())
    with tempfile.TemporaryDirectory(prefix="token-prefix-limit-") as td_s:
        td = Path(td_s)
        synthetic_xpm1_case(td)
        a3_prefix_case(td, a3m)
    print("token prefix limit tests PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
