#!/usr/bin/env python3
"""W98 direct built-in tokenizer token-index prototype gate (A3 + 100MB/1GB).

Prototype evidence ONLY: no acceptance claim; no 10GB/100GB full run; no
Emender/Tier-1/Tier-2/container mutation; no push/merge; no new ordering
algorithm or fallback. See the W98 receipt for the path-unification exception
register (byte PFP/Route/Emit vs token direct SA/BWT/FM is an unapproved
exception; W98 adds none).

Usage: token_index_direct_w98.py XSA [--skip-1g]
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
RECEIPT_DIR = HERE / "receipts" / "architecture-b" / "token-index-direct-w98"
LEGACY_GATE = HERE / "token_index_parity.py"
EMENDER_BYTE = Path("/home/erikg/emender/emender_byte")

A3_T1_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a3/manifest.json")
A10_T1_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a10/manifest.json")
A3_T2_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tier2_a3_reference/manifest.json")
A3_FRAMING_PROBE = HERE / "receipts" / "architecture-b" / "a3_framing_probe_v1.json"
A3_RAW = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/a3.bin")
A3_DOCS_MAP = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/docs_map")
CANONICAL_VECTORS = Path(
    "/home/erikg/emender/docs/paper/architecture_b/canonical_oracle_vectors_v1.json")
QUERY_EVAL_REPORT = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tier2_query_eval/tier2_query_eval_report.json")
TOKENIZER = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json")
TOKENIZER_CONFIG = Path(
    "/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json")
A10_DOCS = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a10/A10_tier1_documents.bin")
A10_STREAM = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a10/A10_tier1_token_ids_17bit.bin")
PILEMAP10_META = Path("/mnt/nvme2n1/erikg/emend/real/qa/pilemap10/meta.bin")
PILE_RAW = Path("/mnt/nvme2n1/erikg/pf-10gb.txt")

FROZEN_SHA = {
    str(A3_T1_MANIFEST): "db74eee6296bc7511d753141bee117252dedc2837c68e129fe9be6dba1a8e5ec",
    str(A10_T1_MANIFEST): "15cf7a5c5df4cb91af4180360f2be2d3cf5c9fd7333366fc330c1fea3f726534",
    str(A3_T2_MANIFEST): "9f36f27a27cfa08fb4b8e4df562fb7273dfa9b205a4938816dedc3cc30cb53a7",
    str(CANONICAL_VECTORS): "a6d67953bd8da8e361e9e16c9e4c6ef5fcb80ba07c9626929818ce09db11a460",
    str(QUERY_EVAL_REPORT): "9f0f1a0e8902b50eb1ef7c8e11ce492a938c2d5c57da8a805ab974fdef787884",
    str(TOKENIZER): "18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300",
    str(TOKENIZER_CONFIG): "61ee5d6512841da94f3a8efbea2865d9436d414efaabe900a389741ab2b2537a",
    str(A3_RAW): "a5def32e0f42d7af2ce80563021fb506c62a23f483e61c048fc5febb209ae1b7",
    str(A3_FRAMING_PROBE): "8d92945370f87c2ae576222e7f6a3c5c1284eff17e9a5781ebe74f417a1e86e3",
    str(A10_DOCS): "5329494db949dd9ce20d6b539c078bcad15529aa00e3c193b0ae76535806a250",
    str(A10_STREAM): "81c17b4a8c1496aec14594abc952ba60babe85ec8a5e322837f4852b3d0b9ffb",
    str(PILEMAP10_META): "ce640f17d91226c8df3638a5771bd0a6234f8f5397ec1bf768e03b5835a252ed",
    str(PILE_RAW): "178f411b196e6741c473b4bbf442086bc64e8c4ae102359fc3c0e3f17a12085d",
}

CORE_MEMBER_IDS = (2, 3, 16, 17, 18)
TASKSET = ["taskset", "-c", "0-7"] if shutil.which("taskset") else []


class GateError(RuntimeError):
    pass


def load_legacy():
    spec = importlib.util.spec_from_file_location("legacy_token_index_gate", LEGACY_GATE)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(chunk), b""):
            h.update(c)
    return h.hexdigest()


def verify_frozen() -> dict[str, str]:
    got = {}
    for p, want in FROZEN_SHA.items():
        path = Path(p)
        if not path.exists():
            raise GateError(f"frozen asset missing: {path}")
        actual = sha256_file(path)
        if actual != want:
            raise GateError(f"frozen asset sha mismatch: {path} got {actual} want {want}")
        got[p] = actual
    return got


def loadavg() -> list[float]:
    return [float(x) for x in Path("/proc/loadavg").read_text().split()[:3]]


def run_cmd(cmd: list, timeout: int = 1800) -> subprocess.CompletedProcess:
    full = TASKSET + [str(x) for x in cmd]
    return subprocess.run(full, capture_output=True, text=True, timeout=timeout)


def parse_journal(stderr: str, prefix: str) -> list[dict]:
    out = []
    for line in stderr.splitlines():
        if line.startswith(prefix):
            rec = {}
            for tok in line.split()[1:]:
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    rec[k] = v
            out.append(rec)
    return out


def parse_container(path: Path) -> dict:
    data = path.read_bytes()
    if data[:8] != b"XSTK1\x00\x00\x00":
        raise GateError(f"{path} is not XSTK1")
    dir_off = struct.unpack_from("<Q", data, 32)[0]
    mc = struct.unpack_from("<I", data, 40)[0]
    members = {}
    entries = []
    for i in range(mc):
        o = dir_off + i * 72
        mid, codec, flags, res = struct.unpack_from("<IIII", data, o)
        off, nbytes, count = struct.unpack_from("<QQQ", data, o + 16)
        members[mid] = data[off:off + nbytes]
        entries.append({
            "member_id": mid, "codec": codec, "bytes": nbytes,
            "count": count, "sha256": data[o + 40:o + 72].hex(),
        })
    return {"data": data, "members": members, "entries": entries,
            "manifest": json.loads(members[1])}


def parse_docs_member(member: bytes) -> tuple[list[dict], int]:
    if member[:7] != b"XSTD1\x00\x00":
        raise GateError("docs member bad magic")
    version, row_bytes = struct.unpack_from("<II", member, 7)
    doc_count, token_count = struct.unpack_from("<QQ", member, 15)
    if version != 1 or row_bytes != 16:
        raise GateError("docs member header mismatch")
    rows = []
    off = 31
    for i in range(doc_count):
        first, count, flags = struct.unpack_from("<QII", member, off + 16 * i)
        rows.append({"token_first_global": first, "token_count": count,
                     "empty": bool(flags & 1)})
    if len(member) != 31 + 16 * doc_count:
        raise GateError("docs member length mismatch")
    return rows, token_count


def write_slice(work: Path, name: str, target: int) -> dict:
    meta = PILEMAP10_META.read_bytes()
    doc_count, corpus_bytes, shard_count, name_count, name_payload, shard_payload = \
        struct.unpack_from("<QQQQQQ", meta, 8)
    rows_off = 68 + name_payload + 6 * name_count + shard_payload + 6 * shard_count
    k = None
    for d in range(doc_count):
        off, ln = struct.unpack_from("<QQ", meta, rows_off + 34 * d)
        if off + ln >= target and off < target:
            k = d
            break
    if k is None:
        raise GateError(f"no A10 document near {target} bytes")
    rows = []
    for d in range(k + 1):
        off, ln = struct.unpack_from("<QQ", meta, rows_off + 34 * d)
        rows.append((off, ln))
    cut = rows[-1][0] + rows[-1][1]
    in_dir = work / f"inputs_{name}"
    mdir = in_dir / "map"
    mdir.mkdir(parents=True, exist_ok=True)
    raw = in_dir / "raw.bin"
    with open(PILE_RAW, "rb") as f, open(raw, "wb") as o:
        left = cut
        while left:
            c = f.read(min(1 << 20, left))
            if not c:
                raise GateError("short read from pile raw")
            o.write(c)
            left -= len(c)
    starts = [r[0] for r in rows]
    deltas = [starts[0]] + [starts[i] - starts[i - 1] for i in range(1, len(starts))]
    stride = 64
    anchors = [starts[j * stride] for j in range((len(starts) + stride - 1) // stride)]
    seps = bytearray(b"XSEP")
    seps += struct.pack("<III", 1, 1, stride)
    seps += struct.pack("<QQQQ", len(starts), cut, len(anchors), 0)
    seps += struct.pack(f"<{len(deltas)}I", *deltas)
    seps += struct.pack(f"<{len(anchors)}Q", *anchors)
    (mdir / "seps.bin").write_bytes(seps)
    meta_out = bytearray(b"XPM1")
    meta_out += struct.pack("<I", 1)
    meta_out += struct.pack("<QQQQQQ", len(rows), cut, 0, 0, 0, 0)
    meta_out += struct.pack("<IQ", 34, 1)
    for off, ln in rows:
        meta_out += struct.pack("<QQHIQI", off, ln, 0, 0, 0, 0)
    (mdir / "meta.bin").write_bytes(meta_out)
    if len(meta_out) != 68 + 34 * len(rows):
        raise GateError("slice meta row packing mismatch")
    return {
        "name": name,
        "raw": raw,
        "map_dir": mdir,
        "cut_bytes": cut,
        "doc_count": len(rows),
        "last_doc_index": k,
        "raw_sha256": sha256_file(raw),
        "seps_sha256": sha256_file(mdir / "seps.bin"),
        "meta_sha256": sha256_file(mdir / "meta.bin"),
    }


def expected_prefix(k: int) -> dict:
    with open(A10_DOCS, "rb") as f:
        data = f.read(32 * (k + 1))
    counts = []
    token_first = []
    total = 0
    for i in range(k + 1):
        start, end, tfirst = struct.unpack_from("<QQQ", data, 32 * i)
        cnt, flags = struct.unpack_from("<IB", data, 32 * i + 24)
        token_first.append((tfirst, cnt, bool(flags & 1)))
        counts.append(cnt)
        total += cnt
    counts_sha = hashlib.sha256(b"".join(struct.pack("<I", c) for c in counts)).hexdigest()
    nbits = total * 17
    nbytes = (nbits + 7) // 8
    rem = nbits % 8
    h = hashlib.sha256()
    with open(A10_STREAM, "rb") as f:
        left = nbytes
        while left:
            c = f.read(min(1 << 20, left))
            if not c:
                raise GateError("short read from A10 token stream")
            if left <= len(c):
                # last chunk: mask trailing bits in the final byte when partial
                buf = bytearray(c)
                if rem:
                    buf[-1] &= (1 << rem) - 1
                h.update(bytes(buf))
            else:
                h.update(c)
            left -= len(c)
    return {
        "doc_count": k + 1,
        "token_count": total,
        "counts": counts,
        "token_first_flags": token_first,
        "token_counts_sha256": counts_sha,
        "token_id_stream_sha256": h.hexdigest(),
        "token_id_stream_bytes_prefix": nbytes,
    }


def decode_17bit_prefix(stream_path: Path, n_tokens: int) -> np.ndarray:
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


def brute_slice_queries(expected: dict, patterns: list[list[int]]) -> list[dict]:
    total = expected["token_count"]
    docs = expected["doc_count"]
    toks = decode_17bit_prefix(A10_STREAM, total)
    S = np.empty(total + docs + 1, dtype=np.uint32)
    pos = 0
    tpos = 0
    for c in expected["counts"]:
        if c:
            S[pos:pos + c] = toks[tpos:tpos + c]
        pos += c
        S[pos] = 100278
        pos += 1
        tpos += c
    S[pos] = 100279
    out = []
    for pat in patterns:
        p = [int(x) for x in pat]
        d = len(p)
        mask = np.ones(len(S) - d + 1, dtype=bool)
        for j, t in enumerate(p):
            mask &= (S[j:j + len(mask)] == t)
        idx = np.nonzero(mask)[0]
        nxt = S[idx + d]
        vals, cnts = np.unique(nxt, return_counts=True)
        hist = {int(v): int(c) for v, c in zip(vals, cnts)}
        hist.pop(100279, None)
        support = sum(hist.values())
        sep = hist.get(100278, 0)
        out.append({
            "pattern": p,
            "status": "OFF_CORPUS" if support == 0 else ("FORCED" if len(hist) == 1 else "FORK"),
            "raw_support": support,
            "content_support": support - sep,
            "sep_count": sep,
            "histogram": hist,
        })
    return out


def run_direct_build(xsa: Path, raw: Path, map_dir: Path, out: Path, scratch: Path,
                     extra: list[str] | None = None, timeout: int = 3600) -> tuple[subprocess.CompletedProcess, dict]:
    cmd = [xsa, "token-build", "--input-mode", "builtin-tokenizer",
           "--tokenizer", TOKENIZER, "--tokenizer-config", TOKENIZER_CONFIG,
           "--corpus", raw, "--docs-map", map_dir, "-o", out, "-T", scratch, "-j", "1"]
    if extra:
        cmd += extra
    r = run_cmd(cmd, timeout=timeout)
    if r.returncode != 0:
        raise GateError(f"direct build failed rc={r.returncode}\n{r.stderr[-4000:]}")
    stats = parse_journal(r.stderr, "TOKEN_BUILD_STATS ")
    if not stats:
        raise GateError("direct build emitted no TOKEN_BUILD_STATS")
    return r, stats[-1]


def latency(groups: list[list[float]]) -> dict:
    vals = [v for g in groups for v in g]
    if not vals:
        return {"n": 0, "mean": 0.0, "median": 0.0, "p95": 0.0, "max": 0.0}
    s = sorted(vals)
    k = max(0, min(len(s) - 1, int(round(0.95 * (len(s) - 1)))))
    return {"n": len(s), "mean": sum(s) / len(s), "median": s[len(s) // 2],
            "p95": s[k], "max": max(s)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("xsa", type=Path)
    ap.add_argument("--skip-1g", action="store_true")
    args = ap.parse_args()
    xsa = args.xsa.resolve()
    if not xsa.exists():
        raise GateError(f"xsa not found: {xsa}")
    RECEIPT_DIR.mkdir(parents=True, exist_ok=True)
    logs = RECEIPT_DIR / "logs"
    logs.mkdir(exist_ok=True)
    t_gate = time.time()
    load_start = loadavg()
    frozen = verify_frozen()
    legacy = load_legacy()
    oracle = legacy.load_oracle()
    a3m = json.loads(A3_T1_MANIFEST.read_text())
    expected, expected_notes = legacy.build_a3_expected(oracle)
    depth_expected, depth_info = legacy.build_a3_depth_and_sep_probes(oracle, a3m)
    for pat, exp in depth_expected.items():
        if pat in expected and expected[pat] != exp:
            raise GateError(f"A3 depth probe conflict {pat}")
        expected[pat] = exp
    patterns = sorted(expected.keys(), key=lambda t: (len(t), t))
    if len(patterns) != 38:
        raise GateError(f"expected 38 A3 exact patterns, got {len(patterns)}")
    oracle.close()

    work = Path(tempfile.mkdtemp(prefix="w98-direct-gate-"))
    out_dir = work / "outputs"
    out_dir.mkdir()

    # ---------------- legacy W78A A3 exact gate (38 patterns / 33 refusals)
    legacy_out = work / "legacy_a3"
    r_legacy = run_cmd([
        sys.executable, LEGACY_GATE, xsa, "--out", legacy_out, "--skip-byte-pins",
        "--byte-baseline", "4ed2488d042fcc634dda005b1b1dcf9788679140",
    ], timeout=1800)
    (logs / "a3_legacy_w78a_gate.log").write_text(
        f"rc={r_legacy.returncode}\n--- stderr ---\n{r_legacy.stderr}\n--- stdout ---\n{r_legacy.stdout}")
    if r_legacy.returncode != 0:
        raise GateError(f"legacy A3 gate failed: {r_legacy.stderr[-2000:]}")
    legacy_summary = json.loads((legacy_out / "gate_summary.json").read_text())
    legacy_refusals = json.loads((legacy_out / "refusals.json").read_text())
    legacy_parity = json.loads((legacy_out / "parity.json").read_text())
    legacy_metrics = json.loads((legacy_out / "metrics.json").read_text())
    if not legacy_parity.get("all_match") or legacy_summary.get("refusals_total") != 33:
        raise GateError("legacy A3 gate summary not 38/33 exact")

    # ---------------- A3 direct builds and core/query parity
    pat_file = out_dir / "a3_patterns.ids"
    pat_file.write_text("".join(" ".join(map(str, p)) + "\n" for p in patterns))
    out_b = out_dir / "a3_mode_b.xstk"
    r_b = run_cmd([
        xsa, "token-build", "--input-mode", "tier1-sidecar",
        "--tokenizer-sidecar", A3_T1_MANIFEST, "-o", out_b, "-T", out_dir / "sc_b", "-j", "1",
    ], timeout=600)
    if r_b.returncode != 0:
        raise GateError(f"A3 mode b build failed: {r_b.stderr[-2000:]}")
    stats_b = parse_journal(r_b.stderr, "TOKEN_BUILD_STATS ")[-1]
    out_d = out_dir / "a3_direct.xstk"
    r_d, stats_d = run_direct_build(xsa, A3_RAW, A3_DOCS_MAP, out_d, out_dir / "sc_d")
    out_v = out_dir / "a3_direct_validated.xstk"
    r_v, stats_v = run_direct_build(
        xsa, A3_RAW, A3_DOCS_MAP, out_v, out_dir / "sc_v",
        extra=["--validate-against-tier1", str(A3_T1_MANIFEST)])
    if "TOKEN_BUILD_MODE_A_EVIDENCE " not in r_v.stderr:
        raise GateError("direct validated build missing mode_a evidence")
    pb, pd, pv = parse_container(out_b), parse_container(out_d), parse_container(out_v)
    core_identity = {}
    for mid in CORE_MEMBER_IDS:
        shas = {
            "mode_b": hashlib.sha256(pb["members"][mid]).hexdigest(),
            "direct": hashlib.sha256(pd["members"][mid]).hexdigest(),
            "direct_validated": hashlib.sha256(pv["members"][mid]).hexdigest(),
        }
        if len(set(shas.values())) != 1:
            raise GateError(f"core member {mid} differs across A3 modes: {shas}")
        core_identity[str(mid)] = shas
    db = pd["manifest"]["direct_binding"]
    if pd["manifest"]["input_mode"] != "builtin_tokenizer_local_direct" or not db:
        raise GateError("direct A3 manifest mode/binding mismatch")
    if db["token_id_stream_sha256_recomputed"] != legacy_mod_sha(a3m, "token_id_stream"):
        raise GateError("direct A3 recomputed token stream sha mismatch")
    if db["token_counts_sha256_recomputed"] != \
            a3m["per_document"]["token_counts_sha256"]:
        raise GateError("direct A3 recomputed token counts sha mismatch")

    # A3 direct sidecar-free query exact (38 patterns, repeat=2)
    r_q = run_cmd([
        xsa, "token-view", "--token-index", out_d, "--patterns", pat_file,
        "--op", "next-token", "--repeat", "2",
    ], timeout=600)
    (logs / "a3_direct_query_next_token.log").write_text(r_q.stderr)
    if r_q.returncode != 0:
        raise GateError(f"A3 direct query failed: {r_q.stderr[-2000:]}")
    recs = [json.loads(l) for l in r_q.stdout.splitlines() if l.strip()]
    if len(recs) != 38:
        raise GateError(f"A3 direct query records {len(recs)} != 38")
    for pid, (rec, pat) in enumerate(zip(recs, patterns)):
        legacy.check_next_schema(rec, pid, list(pat), f"a3 direct pid {pid}")
        legacy.compare_record(rec, expected[pat], f"a3 direct pid {pid}")
    a3_query_cold = latency([[float(r["query_us_cold"]) / 1000.0] for r in recs])
    a3_query_warm = latency([[float(r["query_us_warm"]) / 1000.0] for r in recs])

    # A3 direct query byte spans sidecar-free vs optional sidecar.
    span_pat = [1884, 315, 279]
    span_file = out_dir / "span_pattern.ids"
    span_file.write_text(" ".join(map(str, span_pat)) + "\n")
    r_qd = run_cmd([
        xsa, "token-view", "--token-index", out_d, "--patterns", span_file,
        "--op", "query",
    ], timeout=300)
    r_qs = run_cmd([
        xsa, "token-view", "--token-index", out_d, "--patterns", span_file,
        "--op", "query", "--tokenizer-sidecar", A3_T1_MANIFEST,
    ], timeout=300)
    if r_qd.returncode != 0 or r_qs.returncode != 0:
        raise GateError(f"A3 direct span query failed: {r_qd.stderr[-500:]} / {r_qs.stderr[-500:]}")
    rec_qd = json.loads(r_qd.stdout.splitlines()[0])
    rec_qs = json.loads(r_qs.stdout.splitlines()[0])
    if rec_qd["occurrences"] != rec_qs["occurrences"] or rec_qd["sidecar_rank_calls"] != 0 \
            or rec_qd["sidecar_token_reads"] != 0:
        raise GateError("A3 direct span query disagrees with sidecar or leaked counters")

    # ---------------- A3 direct refusals
    refusals = []
    def expect_refusal(cmd: list, code: str, label: str, no_output: Path | None = None):
        r = run_cmd([xsa] + cmd, timeout=300)
        ok = r.returncode != 0 and code in (r.stderr + r.stdout)
        if no_output is not None and no_output.exists():
            ok = False
        if '"type":"token_view"' in r.stdout:
            ok = False
        refusals.append({"label": label, "code": code, "passed": ok,
                         "returncode": r.returncode, "stderr_tail": r.stderr[-400:]})
        if not ok:
            raise GateError(f"refusal {label} failed ({code}): {r.stderr[-800:]}")
    expect_refusal(["token-build", "--input-mode", "builtin-tokenizer",
                    "--tokenizer", TOKENIZER, "--tokenizer-config", TOKENIZER_CONFIG,
                    "--docs-map", A3_DOCS_MAP, "-o", out_dir / "no_raw.xstk"],
                   "TOKEN_INDEX_RAW_CORPUS_REQUIRED", "direct_missing_corpus",
                   out_dir / "no_raw.xstk")
    expect_refusal(["token-build", "--input-mode", "builtin-tokenizer",
                    "--tokenizer", TOKENIZER, "--tokenizer-config", TOKENIZER_CONFIG,
                    "--corpus", A3_RAW, "-o", out_dir / "no_map.xstk"],
                   "TOKEN_INDEX_DOCS_MAP_REQUIRED", "direct_missing_docs_map",
                   out_dir / "no_map.xstk")
    expect_refusal(["token-view", "--token-index", out_b, "--patterns", span_file,
                    "--op", "query"], "TOKEN_INDEX_SPAN_SOURCE_REQUIRED",
                   "query_span_source_required_mode_b")
    wrong_raw = work / "wrong_raw.bin"
    wrong_raw.write_bytes(b"not the bound corpus\n")
    expect_refusal(["token-view", "--token-index", out_d, "--corpus", wrong_raw,
                    "--patterns", span_file, "--op", "query"],
                   "TOKEN_INDEX_IDENTITY_MISMATCH", "direct_span_corpus_assertion_mismatch")
    bad_tok = work / "tokenizer_modified.json"
    bad_tok.write_bytes(TOKENIZER.read_bytes() + b"\n")
    expect_refusal(["token-build", "--input-mode", "builtin-tokenizer",
                    "--tokenizer", bad_tok, "--tokenizer-config", TOKENIZER_CONFIG,
                    "--corpus", A3_RAW, "--docs-map", A3_DOCS_MAP,
                    "--validate-against-tier1", A3_T1_MANIFEST,
                    "-o", out_dir / "bad_tok.xstk"],
                   "TOKEN_INDEX_TOKENIZER_HASH_MISMATCH", "validated_tokenizer_hash_mismatch",
                   out_dir / "bad_tok.xstk")
    bad_cfg = work / "bad_config.json"
    cfg = json.loads(TOKENIZER_CONFIG.read_text())
    cfg["add_prefix_space"] = True
    bad_cfg.write_text(json.dumps(cfg))
    expect_refusal(["token-build", "--input-mode", "builtin-tokenizer",
                    "--tokenizer", TOKENIZER, "--tokenizer-config", bad_cfg,
                    "--corpus", A3_RAW, "--docs-map", A3_DOCS_MAP,
                    "-o", out_dir / "bad_cfg.xstk"],
                   "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED", "direct_config_policy_refused",
                   out_dir / "bad_cfg.xstk")

    # ---------------- 100MB / 1GB direct slices exact vs A10 Tier-1 prefix
    slice_results = []
    slice_metrics = []
    for name, target, skip in (("100m", 100_000_000, False),
                               ("1g", 1_000_000_000, args.skip_1g)):
        if skip:
            slice_results.append({"name": name, "skipped": True})
            continue
        t0 = time.time()
        info = write_slice(work, name, target)
        exp = expected_prefix(info["last_doc_index"])
        out_s = out_dir / f"slice_{name}.xstk"
        r_s, stats_s = run_direct_build(
            xsa, info["raw"], info["map_dir"], out_s, out_dir / f"sc_{name}",
            timeout=3600)
        ps = parse_container(out_s)
        man = ps["manifest"]
        dbr = man["direct_binding"]
        docs_rows, docs_tokens = parse_docs_member(ps["members"][2])
        if docs_tokens != exp["token_count"] or len(docs_rows) != exp["doc_count"]:
            raise GateError(f"{name}: docs counts disagree with A10 prefix")
        if [r["token_count"] for r in docs_rows] != exp["counts"]:
            raise GateError(f"{name}: per-doc token counts disagree with A10 prefix")
        if [(r["token_first_global"], r["token_count"], r["empty"])
                for r in docs_rows] != exp["token_first_flags"]:
            raise GateError(f"{name}: docs table rows disagree with A10 prefix")
        if dbr["token_id_stream_sha256_recomputed"] != exp["token_id_stream_sha256"]:
            raise GateError(f"{name}: stream hash disagrees with A10 prefix")
        if dbr["token_counts_sha256_recomputed"] != exp["token_counts_sha256"]:
            raise GateError(f"{name}: counts hash disagrees with A10 prefix")
        if man["header_identity"]["raw_sha256"] != info["raw_sha256"] \
                or man["header_identity"]["seps_sha256"] != info["seps_sha256"] \
                or man["header_identity"]["meta_sha256"] != info["meta_sha256"]:
            raise GateError(f"{name}: direct raw/docs-map binding mismatch")
        # Query exact vs independent stream oracle (first 3 and first 5 tokens of doc 0).
        toks = decode_17bit_prefix(A10_STREAM, exp["token_count"])
        pats = [[int(toks[0]), int(toks[1]), int(toks[2])],
                [int(toks[0]), int(toks[1]), int(toks[2]), int(toks[3]), int(toks[4])]]
        del toks
        expected_q = brute_slice_queries(exp, pats)
        pat_s = out_dir / f"slice_{name}_patterns.ids"
        pat_s.write_text("".join(" ".join(map(str, p)) + "\n" for p in pats))
        t_q = time.time()
        r_sq = run_cmd([
            xsa, "token-view", "--token-index", out_s, "--patterns", pat_s,
            "--op", "next-token", "--repeat", "2",
        ], timeout=600)
        if r_sq.returncode != 0:
            raise GateError(f"{name}: query failed: {r_sq.stderr[-1000:]}")
        recs_s = [json.loads(l) for l in r_sq.stdout.splitlines() if l.strip()]
        if len(recs_s) != len(pats):
            raise GateError(f"{name}: query record count mismatch")
        for pid, (rec, pat, expq) in enumerate(zip(recs_s, pats, expected_q)):
            legacy.check_next_schema(rec, pid, pat, f"{name} pid {pid}")
            legacy.compare_record(rec, expq, f"{name} pid {pid}")
            if rec["raw_support"] != expq["raw_support"]:
                raise GateError(f"{name}: support mismatch")
        q_cold = latency([[float(r["query_us_cold"]) / 1000.0] for r in recs_s])
        q_warm = latency([[float(r["query_us_warm"]) / 1000.0] for r in recs_s])
        # Sidecar-free `--op query` span mapping evidence (limit 5).
        r_sqq = run_cmd([
            xsa, "token-view", "--token-index", out_s, "--patterns", pat_s,
            "--op", "query", "--limit", "5",
        ], timeout=600)
        if r_sqq.returncode != 0:
            raise GateError(f"{name}: query op failed: {r_sqq.stderr[-1000:]}")
        rec_qq = [json.loads(l) for l in r_sqq.stdout.splitlines() if l.strip()]
        if any(r["sidecar_rank_calls"] != 0 or r["sidecar_token_reads"] != 0 for r in rec_qq):
            raise GateError(f"{name}: direct query leaked sidecar counters")
        wall_s = time.time() - t0
        slice_results.append({
            "name": name,
            "slice": {k: (str(v) if isinstance(v, Path) else v) for k, v in info.items()},
            "exact_vs_a10_tier1_prefix": {
                "doc_count": exp["doc_count"],
                "token_count": exp["token_count"],
                "token_id_stream_sha256": exp["token_id_stream_sha256"],
                "token_counts_sha256": exp["token_counts_sha256"],
                "docs_table_rows_exact": True,
                "token_stream_prefix_bytes": exp["token_id_stream_bytes_prefix"],
                "verified_against": str(A10_T1_MANIFEST),
                "sidecar_dependency_used_by_direct_build": False,
            },
            "query_exact_vs_independent_stream_oracle": [
                {"pattern": pat, **expq, "queried": {
                    "status": rec["status"], "raw_support": rec["raw_support"],
                    "content_support": rec["content_support"],
                    "sep_count": rec["sep_count"],
                }} for pat, expq, rec in zip(pats, expected_q, recs_s)
            ],
            "query_op_span_evidence": {
                "taken": [r["taken"] for r in rec_qq],
                "truncated": [r["truncated"] for r in rec_qq],
                "sidecar_rank_calls": 0,
                "sidecar_token_reads": 0,
            },
            "build": {
                "out_bytes": out_s.stat().st_size,
                "out_sha256": sha256_file(out_s),
                "wall_s": float(stats_s.get("wall_s", 0.0)),
                "peak_rss_kb": int(stats_s.get("peak_rss_kb", 0)),
                "max_shard_symbols": int(stats_s.get("max_shard_symbols", 0)),
                "shards": int(stats_s.get("shards", 0)),
                "scratch_peak_bytes": int(stats_s.get("scratch_peak_bytes", 0)),
                "loadavg": stats_s.get("loadavg"),
                "streaming_per_shard": stats_s.get("streaming_per_shard"),
                "stage_wall_s": wall_s,
            },
            "query_latency_ms": {"cold": q_cold, "warm": q_warm},
        })
        slice_metrics.append({
            "name": name, "wall_s": float(stats_s.get("wall_s", 0.0)),
            "peak_rss_kb": int(stats_s.get("peak_rss_kb", 0)),
            "out_bytes": out_s.stat().st_size,
        })

    path_unification = {
        "operator_law": "After the front-end there must be exactly one build code path; only the symbol alphabet may be orthogonal; any exception must be named/approved in review.",
        "unapproved_exceptions": [
            {
                "id": "UNIFIED-PATH-EXC-TOKEN-ORDER-KERNEL",
                "description": "byte PFP/Route/Emit vs token direct SA/BWT/FM",
                "status": "unapproved exception (current architecture; W93/W99 audit)",
                "w98_note": "W98 only makes the token front-end direct and streaming per 2^30 shard; it does not add an ordering algorithm, threshold, fallback, or alternate builder.",
            }
        ],
        "new_exceptions_added_by_w98": [],
        "w98_scope": "token front-end (raw + docs map -> built-in tokenizer -> token-order shard core); direct sidecar-free mode is an input-front-end variant of the existing token-order SA/BWT/FM core, optional --validate-against-tier1 is verification-only, no fallback",
        "acceptance_claimed": False,
    }
    w99_remaining = {
        "gate": "W99 100GB raw prefix + local direct tokenizer full token-index shard build/gate",
        "raw_input": "/mnt/nvme2n1/erikg/pile.txt first 100GB prefix (hash to verify); local docs map must cover the 100GB prefix exactly",
        "no_a100_tier1_sidecar": True,
        "independent_oracle_required": "local direct tokenizer exactness must be checked against an independent oracle (e.g. locally emitted/accepted Tier1 or independent tokenizer/stream digest); no Tier1/Tier2 mutation",
        "projected_caps_from_design": {
            "docs": "~16-17M",
            "tokens": "~24.5B (10x A10 measured 2.45B)",
            "shards": "~23-27 (2^30 symbol cap)",
            "core_output": "~58.8 GB projection (A10 core 5.88 GB)",
            "scratch_per_shard": "<= ~24 GiB projection; hard 32 GiB/shard, 512 GiB total",
            "wall_target": "<= 4 h target (projection; must measure locally), hard 12 h per design",
            "disk": "raw ~100GB + docs map + output ~59GB + bounded scratch on same node",
        },
        "not_claimed": ["no G4/serving/scale claim", "no 100GB run in W98", "no Emender/Tier1/Tier2/container mutation"],
    }

    identity = {
        "schema": "sxgc-arch-b-token-index-direct-w98-identity-v1",
        "created_unix": int(time.time()),
        "lane": "W98 direct built-in tokenizer streaming/sidecar-free prototype evidence",
        "worktree_commit": subprocess.run(
            ["git", "-C", str(REPO), "rev-parse", "HEAD"],
            capture_output=True, text=True).stdout.strip(),
        "xsa_binary": str(xsa),
        "xsa_binary_sha256": sha256_file(xsa),
        "baseline_main": "4ed2488d042fcc634dda005b1b1dcf9788679140",
        "taskset": " ".join(TASKSET) if TASKSET else "none",
        "loadavg_start": load_start,
        "frozen_inputs_sha256": frozen,
        "input_paths": {
            "tokenizer": str(TOKENIZER),
            "tokenizer_config": str(TOKENIZER_CONFIG),
            "a3_raw": str(A3_RAW),
            "a3_docs_map": str(A3_DOCS_MAP),
            "slice_raw_prefix_source": str(PILE_RAW),
            "slice_docs_map_source": str(PILEMAP10_META),
            "a10_tier1_prefix_oracle": str(A10_T1_MANIFEST),
        },
        "prototype_evidence_only": True,
        "acceptance_claimed": False,
    }
    a3_direct = {
        "schema": "sxgc-arch-b-token-index-direct-w98-a3-v1",
        "legacy_w78a_gate": {
            "all_match": legacy_parity["all_match"],
            "patterns": legacy_parity["patterns"],
            "refusals_pass": legacy_refusals["passed"],
            "refusals_total": legacy_refusals["total"],
            "no_mutation": legacy_parity["no_mutation"],
            "byte_sxi2_unchanged": legacy_parity["byte_sxi2_unchanged"],
        },
        "direct_build_no_sidecar": {
            "out_bytes": out_d.stat().st_size,
            "out_sha256": sha256_file(out_d),
            "wall_s": float(stats_d.get("wall_s", 0.0)),
            "peak_rss_kb": int(stats_d.get("peak_rss_kb", 0)),
            "out_bytes_manifest_direct_binding": True,
            "header_identity": pd["manifest"]["header_identity"],
            "direct_binding_tokenizer": {
                "tokenizer_sha256": db["tokenizer"]["sha256"],
                "config_sha256": db["tokenizer"]["config_sha256"],
                "vocab_sha256": db["tokenizer"]["vocab_sha256"],
                "vocab_size": db["tokenizer"]["vocab_size"],
            },
        },
        "direct_build_optional_validation": {
            "out_bytes": out_v.stat().st_size,
            "out_sha256": sha256_file(out_v),
            "wall_s": float(stats_v.get("wall_s", 0.0)),
            "peak_rss_kb": int(stats_v.get("peak_rss_kb", 0)),
            "mode_a_validation_content_hashes_verified":
                pv["manifest"]["mode_a_validation"]["content_hashes_verified"],
            "mode_a_validation_boundary_rank_checks":
                pv["manifest"]["mode_a_validation"]["boundary_rank_checks"],
        },
        "core_members_equal_mode_b_direct_direct_validated": core_identity,
        "direct_sidecar_free_query_exact_38": True,
        "query_latency_ms": {"cold": a3_query_cold, "warm": a3_query_warm},
        "direct_query_byte_spans_equal_optional_sidecar": True,
        "direct_refusals": refusals,
        "expected_notes": expected_notes,
        "depth_coverage": depth_info.get("depth_sample_doc") is not None,
    }
    metrics = {
        "schema": "sxgc-arch-b-token-index-direct-w98-metrics-v1",
        "created_unix": int(time.time()),
        "a3": {
            "direct": a3_direct["direct_build_no_sidecar"],
            "direct_validated": a3_direct["direct_build_optional_validation"],
            "mode_b_wall_s": float(stats_b.get("wall_s", 0.0)),
            "mode_b_peak_rss_kb": int(stats_b.get("peak_rss_kb", 0)),
            "query_latency_ms": a3_direct["query_latency_ms"],
        },
        "slices": slice_results,
        "streaming_memory": {
            "design": "DirectShardStreamer greedily fills one document-disjoint 2^30 shard and builds/drops it before the next shard; only one S_s (4 B/symbol) is retained; no Vec<Vec<u32>> all-shard sequence retention.",
            "source_mode_a_sequences_removed": "mode_a_sequences" not in (REPO / "xsa/src/token_build.rs").read_text(),
            "a3_peak_rss_kb": int(stats_d.get("peak_rss_kb", 0)),
            "slice_1g_present": not args.skip_1g,
            "slice_metrics": slice_metrics,
        },
        "path_unification": path_unification,
        "w99_remaining": w99_remaining,
    }
    gate_summary = {
        "schema": "sxgc-arch-b-token-index-direct-w98-gate-v1",
        "created_unix": int(time.time()),
        "result": "PASS (prototype evidence only; acceptance NOT claimed)",
        "lane": "W98",
        "gate_wall_sec": time.time() - t_gate,
        "host_loadavg_start": load_start,
        "host_loadavg_end": loadavg(),
        "taskset": " ".join(TASKSET) if TASKSET else "none",
        "a3": {
            "legacy_patterns": legacy_parity["patterns"],
            "legacy_refusals": legacy_refusals["total"],
            "direct_no_sidecar_patterns_exact": 38,
            "core_members_equal": True,
            "direct_refusals": len(refusals),
        },
        "slices": [
            {"name": s.get("name"), "skipped": s.get("skipped", False),
             "exact": bool(s.get("exact_vs_a10_tier1_prefix")),
             "build": s.get("build")}
            for s in slice_results
        ],
        "path_unification_unapproved_exception_registered": True,
        "new_exceptions_added": 0,
        "acceptance_claimed": False,
        "no_100gb_10gb_full_run": True,
        "no_tier1_tier2_container_mutation": True,
    }
    post_frozen = verify_frozen()
    if post_frozen != frozen:
        raise GateError("frozen input changed during W98 gate")
    gate_summary["frozen_inputs_pre_post_equal"] = True
    (RECEIPT_DIR / "identity.json").write_text(json.dumps(identity, indent=2, sort_keys=True) + "\n")
    (RECEIPT_DIR / "a3_direct.json").write_text(json.dumps(a3_direct, indent=2, sort_keys=True) + "\n")
    (RECEIPT_DIR / "a3_legacy_gate_summary.json").write_text(
        json.dumps(legacy_summary, indent=2, sort_keys=True) + "\n")
    (RECEIPT_DIR / "a3_legacy_refusals.json").write_text(
        json.dumps(legacy_refusals, indent=2, sort_keys=True) + "\n")
    (RECEIPT_DIR / "metrics.json").write_text(json.dumps(metrics, indent=2, sort_keys=True) + "\n")
    (RECEIPT_DIR / "gate_summary.json").write_text(json.dumps(gate_summary, indent=2, sort_keys=True) + "\n")
    shutil.rmtree(work, ignore_errors=True)
    print(json.dumps(gate_summary, indent=2))
    return 0


def legacy_mod_sha(a3m: dict, key: str) -> str:
    return a3m["token_id_stream"]["sha256"]


if __name__ == "__main__":
    try:
        sys.exit(main())
    except GateError as e:
        print(f"GATE FAILED: {e}", file=sys.stderr)
        sys.exit(1)
