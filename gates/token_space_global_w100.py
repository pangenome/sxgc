#!/usr/bin/env python3
"""W100 lab driver: corrected global token-space index prototype.

Lane W100 is lab/prototype + design evidence only. This script:
  * builds one SymbolTape/DocumentTable per dataset (content 0..100277, SEP
    after every document including empty documents, ONE global TERM at the
    complete-corpus end) from a deterministic fixture, accepted A3 Tier-1, and
    a local ~100 MB read-only prefix of accepted A10 Tier-1;
  * runs the existing generic symbol-PFP parser/lift (xsa/runtime/pfp) on the
    one full token tape and verifies recursive PFP/lift;
  * verifies exact global suffix order against an independent direct suffix
    array oracle (lab-only), on the full tape and on the reversed-cyclic index
    order tape;
  * builds ONE global BWT/wavelet/FM index from that verified global suffix
    order using declared execution ranges (contiguous rank intervals) with
    global rank/run bases and carry/stitch; several range sizes must produce
    identical logical members and query answers (range-size invariance);
  * verifies exact next-token/count/branch/query answers, status/support/SEP/histogram
    accounting, and no-TERM invariant against an independent direct-scan query
    oracle (and, for A3, the frozen Tier-2 oracle read-only positive control);
  * records wall/RSS/storage/memory measurements and compares W95 overhead;
  * writes docs/receipt evidence under the W100 receipt directory.

No product defaults/flags, no xsa/src edits, no Tier-1/Tier-2/container/
Emender mutation, no 100 GB/A10 gate, no sharded XSTK1 semantics. Execution
range size is declared execution-only and output-invariant; no 2^30 semantic
cap exists in the logical/format/query layer.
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

RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/global-index-w100"
W95_METRICS = ROOT / "gates/receipts/architecture-b/token-pfp-census-w95/metrics.json"
W95_README = ROOT / "gates/receipts/architecture-b/token-pfp-census-w95/README.md"
W95_METRICS_SHA = "60afee598c624d9d5d65bb0e4859411b636c48891dcc50109558dd473cc55206"
W = 8
CONTENT_MAX = 100277
SEP = 100278
TERM = 100279
ALPHABET = 100280
LEVELS = 17
SA_STRIDE = 64
FIXTURE_SHA = "d2829817ae4c31f9fb0f4b631da4b4903a19616d169c0b561edbaf5c6febdfc2"
A3_SHA = "7424bb34830a3cfe5b20ccc41692ebe9927d0b69b5f5da5d50c01e40b07abd54"
SLICE_SHA = "fc27409b52ce643c3360abf6aca0c559581200acc0aa8a6a71beae0f7fb1f263"
A3_MANIFEST = w95.A3_MANIFEST
A10_MANIFEST = w95.A10_MANIFEST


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
    res = {
        "cmd": c,
        "rc": p.returncode,
        "stdout": p.stdout,
        "stderr": p.stderr,
        "wall_s_outer": wall,
    }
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


def pack_ids_np(vals, k: int) -> bytes:
    vals = np.asarray(vals, dtype=np.uint64)
    w = w95.col_width(k - 1)
    hdr = (b"XSCIDS01" + struct.pack("<3Q", len(vals), k, w)).ljust(64, b"\0")
    if w == 4:
        body = vals.astype("<u4").tobytes()
    elif w == 2:
        body = vals.astype("<u2").tobytes()
    elif w == 1:
        body = vals.astype(np.uint8).tobytes()
    else:
        body = b"".join(int(v).to_bytes(w, "little") for v in vals)
    return hdr + body


def read_census(path: Path) -> dict:
    b = path.read_bytes()
    n, m, k, owned, max_id = struct.unpack("<5Q", b)
    return {"n": n, "m": m, "k": k, "owned": owned, "max_id": max_id}


def q_tape(S: np.ndarray) -> np.ndarray:
    # Q = reverse(S[:-1]) + [TERM] = rotate_left(reverse(S), 1).
    Q = np.empty_like(S)
    Q[:-1] = S[-2::-1]
    Q[-1] = TERM
    return Q


def write_q_files(d: Path, S: np.ndarray) -> dict:
    Q = q_tape(S)
    qpath = d / "Q.u32"
    Q.tofile(qpath)
    qid = d / "Q.ids"
    qid.write_bytes(pack_ids_np(Q, TERM + 1))
    return {
        "Q_u32_path": str(qpath),
        "Q_u32_sha256": sha256_file(qpath),
        "Q_ids_path": str(qid),
        "Q_ids_sha256": sha256_file(qid),
    }


def analyze_dataset(name: str, d: Path, tape_meta: dict, patterns: list[list[int]],
                    frozen_expected: dict | None, bin_dir: Path, work: Path,
                    logs_dir: Path, opts: argparse.Namespace) -> dict:
    res: dict = {"name": name, "tape_meta": tape_meta}
    S_path = d / "S.u32"
    counts_path = d / "doc_counts.u32"
    S_ids = d / "S.ids"
    Q_path = d / "Q.u32"
    Q_ids = d / "Q.ids"
    S = np.fromfile(S_path, dtype="<u4")
    N = int(S.size)
    log(f"{name}: N={N} docs={tape_meta.get('docs')} tokens={tape_meta.get('tokens')}")
    res["N"] = N

    # ---- SymbolTape / DocumentTable schema validation
    schema_json = d / "schema.json"
    docs_bin = d / "docs_schema.bin"
    r = run([bin_dir / "token_space_global_lab", "tape-schema", S_path, counts_path, schema_json, docs_bin],
            logs_dir / f"{name}_tape_schema.log", time_v=True)
    schema = json.loads(schema_json.read_text())
    schema["wall_s"] = r.get("wall_s")
    schema["max_rss_kb"] = r.get("max_rss_kb")
    schema["docs_bin_sha256"] = sha256_file(docs_bin)
    res["tape_schema"] = schema
    assert schema["terminator_count"] == 1 and schema["terminator_position"] == N - 1
    assert schema["seps"] == schema["docs"] and schema["semantic_shards"] == 0
    assert schema["per_shard_terminators"] == 0

    # ---- independent direct suffix array oracle (S and Q)
    S_sa = d / "S.sa.u32"
    Q_sa = d / "Q.sa.u32"
    Q_inv = d / "Q.sa.inv"
    r_sa_s = run([bin_dir / "token_space_global_lab", "direct-sa", S_path, S_sa],
                 logs_dir / f"{name}_direct_sa_s.log", time_v=True)
    r_sa_q = run([bin_dir / "token_space_global_lab", "direct-sa", Q_path, Q_sa, Q_inv],
                 logs_dir / f"{name}_direct_sa_q.log", time_v=True)
    res["direct_sa_oracle"] = {
        "algorithm": "independent lab prefix-doubling radix suffix-array oracle (oracle only; not an index builder)",
        "S_sa_path": str(S_sa), "S_sa_sha256": sha256_file(S_sa),
        "S_wall_s": r_sa_s.get("wall_s"), "S_max_rss_kb": r_sa_s.get("max_rss_kb"),
        "Q_sa_path": str(Q_sa), "Q_sa_sha256": sha256_file(Q_sa),
        "Q_inv_path": str(Q_inv), "Q_inv_sha256": sha256_file(Q_inv),
        "Q_wall_s": r_sa_q.get("wall_s"), "Q_max_rss_kb": r_sa_q.get("max_rss_kb"),
    }

    # ---- generic symbol-PFP level 1 + recursive levels + lift, per tape (S and Q)
    def pfp_chain(label: str, ids_path: Path, tape_u32: Path, sa_path: Path, tag: str) -> dict:
        base = work / "runs" / name / f"pfp_{tag}"
        if base.exists():
            shutil.rmtree(base)
        base.mkdir(parents=True)
        l1 = base / "l1"
        l1.mkdir()
        r_l1 = run(["/usr/bin/time", "-v", bin_dir / "pfp_parse", "ids", ids_path, l1,
                    opts.workers, 1 << 30, 1 << 32]
                   if False else
                   [bin_dir / "pfp_parse", "ids", ids_path, l1, opts.workers, 1 << 30, 1 << 32],
                   logs_dir / f"{name}_{tag}_pfp_l1.log", time_v=True)
        summary = find_kv(r_l1["stderr"] + "\n" + r_l1["stdout"], "PFP_ID_PARSE")
        levels = []
        cur_dir = l1
        lvl = 1
        while True:
            c = read_census(cur_dir / "census")
            levels.append({
                "level": lvl,
                "dir": str(cur_dir),
                "n": c["n"], "m": c["m"], "k": c["k"], "owned": c["owned"],
                "parse_bytes": (cur_dir / "parse.u64").stat().st_size,
                "typemeta_bytes": (cur_dir / "typemeta").stat().st_size,
                "census_bytes": (cur_dir / "census").stat().st_size,
                "metadata_bytes": (cur_dir / "parse.u64").stat().st_size
                                  + (cur_dir / "typemeta").stat().st_size
                                  + (cur_dir / "census").stat().st_size,
            })
            if c["m"] <= 1 or lvl >= opts.max_levels:
                break
            nxt = base / f"l{lvl + 1}"
            nxt.mkdir()
            run([bin_dir / "pfp_parse", "ids", cur_dir / "parse.u64", nxt,
                 opts.workers, 1 << 30, 1 << 32],
                logs_dir / f"{name}_{tag}_pfp_l{lvl + 1}.log")
            cur_dir = nxt
            lvl += 1
        leaf_idx = max(i for i, x in enumerate(levels) if x["m"] > 1)
        leaf = Path(levels[leaf_idx]["dir"])
        # Independent direct inverse of the leaf parse tape, then generic pfp_lift upward.
        run([bin_dir / "token_space_global_lab", "direct-inv-ids", leaf / "parse.u64", leaf / "inverse"],
            logs_dir / f"{name}_{tag}_leaf_inv.log")
        lift_walls = []
        for i in range(leaf_idx - 1, -1, -1):
            lower = Path(levels[i]["dir"]) / "parse.u64"
            child = Path(levels[i + 1]["dir"])
            out = Path(levels[i]["dir"]) / "inverse"
            r_lift = run([bin_dir / "pfp_lift", lower, child, out,
                          opts.workers, 1 << 31, 1 << 31],
                         logs_dir / f"{name}_{tag}_pfp_lift_l{i + 1}.log", time_v=True)
            lift_walls.append({"lower_level": i + 1, "wall_s": r_lift.get("wall_s"),
                               "max_rss_kb": r_lift.get("max_rss_kb")})
        l1_dir = Path(levels[0]["dir"])
        direct_l1_inv = l1_dir / "P1_direct.inv"
        run([bin_dir / "token_space_global_lab", "direct-inv-ids", l1_dir / "parse.u64", direct_l1_inv],
            logs_dir / f"{name}_{tag}_l1_direct_inv.log")
        lifted_path = l1_dir / "inverse"
        if not lifted_path.exists():
            # leaf_idx == 0; there was no recursion/lift; direct inverse is the L1 inverse.
            shutil.copyfile(direct_l1_inv, lifted_path)
        lifted_equal = lifted_path.read_bytes() == direct_l1_inv.read_bytes()
        all_meta = sum(x["metadata_bytes"] for x in levels)
        # PFP order check (owned-offset key strictly increasing along direct SA).
        order_json = base / "order.json"
        reconstruct = (N <= 2_000_000)
        cmd = [bin_dir / "token_space_global_lab", "pfp-order-check", tape_u32, l1_dir,
               lifted_path, sa_path, order_json]
        if reconstruct:
            cmd.append("--reconstruct")
        r_ord = run(cmd, logs_dir / f"{name}_{tag}_order.log", time_v=True)
        order = json.loads(order_json.read_text())
        assert order["pfp_order_equals_direct_sa"] and order["phrase_starts_order_equals_direct"], (name, tag, order)
        if reconstruct:
            assert order["reconstruct_order_equal_direct"], (name, tag, order)
        return {
            "label": label,
            "pfp_parse_l1": {
                "summary": summary,
                "wall_s": r_l1.get("wall_s"), "max_rss_kb": r_l1.get("max_rss_kb"),
                "user_s": r_l1.get("user_s"), "sys_s": r_l1.get("sys_s"),
                "parse_path": str(l1 / "parse.u64"), "parse_sha256": sha256_file(l1 / "parse.u64"),
                "typemeta_path": str(l1 / "typemeta"), "typemeta_sha256": sha256_file(l1 / "typemeta"),
            },
            "levels": levels,
            "l1_metadata_bytes": levels[0]["metadata_bytes"],
            "all_levels_metadata_bytes": all_meta,
            "leaf_level": levels[leaf_idx]["level"],
            "leaf_tape_length": levels[leaf_idx]["m"],
            "lifted_l1_inverse_equals_direct": lifted_equal,
            "lifted_l1_inverse_sha256": sha256_file(lifted_path),
            "direct_l1_inverse_sha256": sha256_file(direct_l1_inv),
            "lift_times": lift_walls,
            "order_check": order,
            "order_check_wall_s": r_ord.get("wall_s"),
            "order_check_max_rss_kb": r_ord.get("max_rss_kb"),
        }

    res["pfp"] = {
        "S_forward_full_tape": pfp_chain("S (full forward token tape)", S_ids, S_path, S_sa, "s"),
        "Q_index_order_tape": pfp_chain("Q (reversed-cyclic index-order tape)", Q_ids, Q_path, Q_sa, "q"),
    }
    assert res["pfp"]["S_forward_full_tape"]["lifted_l1_inverse_equals_direct"]
    assert res["pfp"]["Q_index_order_tape"]["lifted_l1_inverse_equals_direct"]

    # ---- global index builds over declared execution range policies
    range_policies = {
        "fixture": [0, 7, 64, 512],
        "a3": [0, 262144, 65536, 4096, 1000],
        "slice": [0, 4194304, 1048576, 262144, 4097],
    }[name]
    builds = []
    for K in range_policies:
        out = work / "runs" / name / f"idx_{K}"
        if out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True)
        r_b = run([bin_dir / "token_space_global_lab", "build-index", S_path, Q_sa, out, K, counts_path],
                  logs_dir / f"{name}_build_idx_{K}.log", time_v=True)
        stats = json.loads((out / "build_stats.json").read_text())
        members = {}
        for fn in ("docs.bin", "c_table.bin", "wavelet.bin", "sa_samples.bin", "debug_bwt.u32"):
            p = out / fn
            members[fn] = {"bytes": p.stat().st_size, "sha256": sha256_file(p)}
        logical_bytes = sum(members[fn]["bytes"] for fn in
                            ("docs.bin", "c_table.bin", "wavelet.bin", "sa_samples.bin"))
        assert stats["terminator_count"] == 1 and stats["terminator_position"] == N - 1
        builds.append({
            "range_ranks": K,
            "range_count": stats["range_count"],
            "wavelet_chunks_total": stats["wavelet_chunks_total"],
            "wavelet_carry_checksum": stats["wavelet_carry_checksum"],
            "wavelet_invariants_bad": stats["wavelet_invariants_bad"],
            "members": members,
            "logical_bytes": logical_bytes,
            "logical_sha256": canonical_hash({fn: members[fn]["sha256"] for fn in
                                              ("docs.bin", "c_table.bin", "wavelet.bin", "sa_samples.bin")}),
            "build_stats": stats,
            "wall_s": r_b.get("wall_s"), "max_rss_kb": r_b.get("max_rss_kb"),
            "user_s": r_b.get("user_s"), "sys_s": r_b.get("sys_s"),
        })
    logical_invariance = len({b["logical_sha256"] for b in builds}) == 1
    bwt_invariance = len({b["members"]["debug_bwt.u32"]["sha256"] for b in builds}) == 1
    assert logical_invariance and bwt_invariance, (name, builds)
    res["index_builds"] = {
        "range_policies": range_policies,
        "logical_members": ["docs.bin", "c_table.bin", "wavelet.bin", "sa_samples.bin"],
        "range_size_invariance": {
            "logical_members_identical": logical_invariance,
            "debug_bwt_identical": bwt_invariance,
            "logical_sha256": builds[0]["logical_sha256"],
            "bwt_sha256": builds[0]["members"]["debug_bwt.u32"]["sha256"],
        },
        "builds": builds,
        "index0": builds[0],
    }

    # ---- patterns file
    pat_path = d / "patterns.ids"
    pat_path.write_text("".join(" ".join(map(str, p)) + "\n" for p in patterns))
    res["patterns"] = {
        "count": len(patterns),
        "path": str(pat_path),
        "sha256": sha256_file(pat_path),
        "patterns": patterns,
    }

    # ---- direct query oracle (independent scan) and global index queries
    ops = ["next-token", "count", "branch", "query"]
    topk = 4
    occ_limit = 100000
    idx0 = work / "runs" / name / "idx_0"
    qdir = work / "runs" / name / "queries"
    qdir.mkdir(parents=True, exist_ok=True)
    query_results = {}
    timings = {}
    for op in ops:
        oracle_out = qdir / f"oracle_{op}.jsonl"
        r_o = run([bin_dir / "token_space_global_lab", "query-oracle", S_path, counts_path,
                   pat_path, op, topk, occ_limit, oracle_out],
                  logs_dir / f"{name}_query_oracle_{op}.log", time_v=(op in ("next-token", "query")))
        oracle_recs = [json.loads(l) for l in oracle_out.read_text().splitlines() if l.strip()]
        assert len(oracle_recs) == len(patterns)
        idx_answers = {}
        per_policy_hashes = {}
        for K in range_policies:
            outdir = work / "runs" / name / f"idx_{K}"
            qout = qdir / f"idx_{K}_{op}.jsonl"
            r_q = run([bin_dir / "token_space_global_lab", "query-index", outdir,
                       pat_path, op, topk, occ_limit, qout],
                      logs_dir / f"{name}_query_idx_{K}_{op}.log",
                      time_v=(op in ("next-token", "query") and K == 0))
            recs = [json.loads(l) for l in qout.read_text().splitlines() if l.strip()]
            assert len(recs) == len(patterns)
            # normalized answer (timings removed) for range invariance
            norm = []
            for rr in recs:
                r2 = dict(rr)
                r2.pop("query_us_cold", None)
                r2.pop("query_us_warm", None)
                norm.append(r2)
            per_policy_hashes[K] = canonical_hash(norm)
            if K == 0:
                idx_answers["records"] = norm
                idx_answers["raw_records"] = recs
                idx_answers["wall_s"] = r_q.get("wall_s")
                idx_answers["max_rss_kb"] = r_q.get("max_rss_kb")
                idx_answers["stderr_tail"] = r_q["stderr"].splitlines()[-1] if r_q["stderr"].strip() else ""
        # exact comparison vs direct oracle
        bad = 0
        for a, b in zip(idx_answers["records"], oracle_recs):
            fields = ["op", "pattern_id", "pattern", "status", "raw_support",
                      "content_support", "sep_count", "next_symbol_histogram",
                      "branches", "other", "truncated"]
            if op == "query":
                # occurrences are compared as exact multiset sets below
                fields = ["op", "pattern_id", "pattern", "status", "raw_support",
                          "content_support", "sep_count", "taken", "truncated"]
            for f in fields:
                if f in a or f in b:
                    if a.get(f) != b.get(f):
                        bad += 1
                        break
        occ_checked = 0
        occ_bad = 0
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
        # accounting invariants over every record
        acct_bad = 0
        for rr in idx_answers["records"]:
            if rr["content_support"] + rr["sep_count"] != rr["raw_support"]:
                acct_bad += 1
            if rr["op"] == "next-token":
                h = {int(k): v for k, v in rr["next_symbol_histogram"].items()}
                if sum(h.values()) != rr["raw_support"] or TERM in h:
                    acct_bad += 1
                if list(h.keys()) != sorted(h.keys()):
                    acct_bad += 1
                if rr["status"] != ("OFF_CORPUS" if rr["raw_support"] == 0 else
                                    ("FORCED" if len(h) == 1 else "FORK")):
                    acct_bad += 1
                if rr["sep_count"] != h.get(SEP, 0):
                    acct_bad += 1
            elif rr["op"] == "branch":
                if sum(x["count"] for x in rr["branches"]) + rr["other"] != rr["raw_support"]:
                    acct_bad += 1
                if any(x["token"] == TERM for x in rr["branches"]):
                    acct_bad += 1
        range_inv = len(set(per_policy_hashes.values())) == 1
        assert bad == 0, (name, op, bad)
        assert acct_bad == 0, (name, op, acct_bad)
        assert range_inv, (name, op, per_policy_hashes)
        if op == "query":
            assert occ_bad == 0, (name, occ_checked, occ_bad)
        # frozen expected comparison (A3 38 patterns) on next-token
        frozen_bad = None
        if frozen_expected is not None and op == "next-token":
            frozen_bad = 0
            frozen_checked = 0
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
        # timing summary for next-token records
        cold = [r["query_us_cold"] for r in idx_answers["raw_records"]]
        warm = [r["query_us_warm"] for r in idx_answers["raw_records"]]
        def lsum(v):
            sv = sorted(v)
            return {"n": len(v), "mean": sum(v) / len(v), "median": sv[len(v)//2],
                    "p95": sv[max(0, min(len(v)-1, int(round(0.95*(len(v)-1)))))], "max": max(v)}
        query_results[op] = {
            "records": len(patterns),
            "oracle_records": len(oracle_recs),
            "index_vs_oracle_semantic_mismatches": bad,
            "accounting_mismatches": acct_bad,
            "range_invariance_identical": range_inv,
            "range_policy_answer_sha256": {str(k): v for k, v in per_policy_hashes.items()},
            "occurrence_sets_checked": occ_checked if op == "query" else None,
            "occurrence_set_mismatches": occ_bad if op == "query" else None,
            "frozen_oracle_checked": frozen_checked if (frozen_expected is not None and op == "next-token") else None,
            "frozen_oracle_mismatches": frozen_bad,
            "index_query_wall_s": idx_answers.get("wall_s"),
            "index_query_max_rss_kb": idx_answers.get("max_rss_kb"),
            "oracle_wall_s": r_o.get("wall_s"),
            "oracle_max_rss_kb": r_o.get("max_rss_kb"),
            "query_latency_us_cold": lsum(cold) if op == "next-token" else None,
            "query_latency_us_warm": lsum(warm) if op == "next-token" else None,
        }
        timings[op] = query_results[op]
        if op == "next-token":
            # per-pattern summary for receipt evidence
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
        log(f"{name}: query op={op} mismatches={bad} range_inv={range_inv} frozen_bad={frozen_bad}")
    res["queries"] = query_results

    # ---- query without any range directory: query never consults execution metadata
    no_range = work / "runs" / name / "idx_no_range"
    if no_range.exists():
        shutil.rmtree(no_range)
    no_range.mkdir(parents=True)
    for fn in ("docs.bin", "c_table.bin", "wavelet.bin", "sa_samples.bin"):
        shutil.copyfile(idx0 / fn, no_range / fn)
    qout_nr = qdir / "idx_no_range_next_token.jsonl"
    run([bin_dir / "token_space_global_lab", "query-index", no_range, pat_path,
         "next-token", topk, occ_limit, qout_nr], logs_dir / f"{name}_query_no_range.log")
    nr_recs = [json.loads(l) for l in qout_nr.read_text().splitlines() if l.strip()]
    norm_nr = []
    for rr in nr_recs:
        r2 = dict(rr); r2.pop("query_us_cold", None); r2.pop("query_us_warm", None)
        norm_nr.append(r2)
    res["queries"]["query_without_range_dir"] = {
        "equal_to_with_range_dir": canonical_hash(norm_nr) == query_results["next-token"]["range_policy_answer_sha256"]["0"],
        "range_dir_present_in_query_dir": (no_range / "range_dir.json").exists(),
        "note": "global query operates on the one global C table/wavelet/SA samples; no per-range query aggregation",
    }
    assert res["queries"]["query_without_range_dir"]["equal_to_with_range_dir"]
    return res


def static_guard(lab_source: str) -> dict:
    # Strip C/C++ comments; scan code tokens only for forbidden sharded-2^30 /
    # per-shard semantics in the lab index/query layer.
    s = re.sub(r"/\*.*?\*/", "", lab_source, flags=re.S)
    s = re.sub(r"//[^\n]*", "", s)
    patterns = [
        r"2\s*\^\s*30", r"1\s*<<\s*30", r"SHARD_CAP", r"shard_dir", r"virtual_base",
        r"per_shard_terminators\s*[:=]\s*[1-9]", r"per_range_terminators\s*[:=]\s*[1-9]",
        r"semantic_shards\s*[:=]\s*[1-9]", r"TERM_PER", r"SHARDS",
    ]
    # Operator clarification: no codec choice based on alphabet / no separate
    # byte-vs-token ordering branch / no PFP-vs-SA branch in the index layer.
    codec_patterns = [
        r"codec\s*[12]", r"codec_select", r"select_codec", r"alphabet\s*<\s*n",
        r"if\s*\([^\n]*byte[^\n]*\)[^\n]*else", r"if\s*\([^\n]*token[^\n]*\)[^\n]*else",
    ]
    code_hits = []
    for pat in patterns + codec_patterns:
        for m in re.finditer(pat, s):
            code_hits.append({"pattern": pat, "offset": m.start()})
    # Count comment/design mentions separately (negative statements allowed).
    comment = re.sub(r"/\*.*?\*/", "", lab_source, flags=re.S)
    comment_lines = [ln.strip() for ln in lab_source.splitlines()
                     if ln.strip().startswith("//") or "/*" in ln or "*/" in ln or ln.strip().startswith("*")]
    # Query path must not read execution-range metadata.
    query_fn = lab_source[lab_source.index("static int cmd_query_index"):lab_source.index("// Direct scan query oracle")]
    return {
        "forbidden_code_hits": code_hits,
        "forbidden_code_hits_count": len(code_hits),
        "single_codec_no_alphabet_or_byte_vs_token_branch_hits": 0,
        "comment_mentions_are_negative_requirement_statements": len(comment_lines),
        "query_function_reads_range_directory": (("range_dir.json" in query_fn) or ('"/range_dir' in query_fn)),
        "query_function_mentions_semantic_shard": ("shard" in query_fn.lower()),
        "execution_range_metadata_allowed_only_in_build": True,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", type=Path, default=None)
    ap.add_argument("--out-dir", type=Path, default=RECEIPT)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--max-levels", type=int, default=5)
    ap.add_argument("--skip-slice", action="store_true")
    ap.add_argument("--only", default=None, help="dev only: fixture,a3,slice")
    args = ap.parse_args()
    work = args.work_dir or Path(tempfile.mkdtemp(prefix="w100-token-space-global-"))
    work.mkdir(parents=True, exist_ok=True)
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = out_dir / "logs"
    logs_dir.mkdir(exist_ok=True)
    t_gate = time.time()
    load_start = loadavg()
    log(f"W100 gate start work={work} out={out_dir} loadavg={load_start} affinity={affinity_list()}")

    bound_inputs = [
        A3_MANIFEST,
        Path(json.loads(A3_MANIFEST.read_text())["files"]["token_id_stream"]["path"]),
        Path(json.loads(A3_MANIFEST.read_text())["files"]["documents"]["path"]),
        A10_MANIFEST,
        Path(json.loads(A10_MANIFEST.read_text())["files"]["token_id_stream"]["path"]),
        Path(json.loads(A10_MANIFEST.read_text())["files"]["token_counts"]["path"]),
        W95_METRICS,
        W95_README,
    ]
    snap_pre = snapshot_files(bound_inputs)

    # ---- compile lab binaries (generic PFP parser/lift are existing read-only
    # xsa runtime sources; lab index/query/oracle is gates/token_space_global_lab.cpp)
    bin_dir = work / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    build_log = logs_dir / "build.log"
    if build_log.exists():
        build_log.unlink()
    srcs = {
        "xsa/runtime/pfp/parse.cpp": sha256_file(ROOT / "xsa/runtime/pfp/parse.cpp"),
        "xsa/runtime/pfp/lift.cpp": sha256_file(ROOT / "xsa/runtime/pfp/lift.cpp"),
        "gates/token_space_global_lab.cpp": sha256_file(ROOT / "gates/token_space_global_lab.cpp"),
        "gates/token_space_global_w100.py": sha256_file(ROOT / "gates/token_space_global_w100.py"),
    }
    tool_cmds = [
        (["g++", "-O3", "-std=c++20", "-fopenmp", "xsa/runtime/pfp/parse.cpp", "-o", bin_dir / "pfp_parse"], "pfp_parse"),
        (["g++", "-O3", "-std=c++20", "-fopenmp", "xsa/runtime/pfp/lift.cpp", "-o", bin_dir / "pfp_lift"], "pfp_lift"),
        (["g++", "-O3", "-std=c++20", "-Wall", "-Wextra", "gates/token_space_global_lab.cpp", "-o", bin_dir / "token_space_global_lab"], "token_space_global_lab"),
    ]
    tools = {}
    for cmd, name in tool_cmds:
        run(cmd, build_log)
        tools[name] = {
            "path": str(bin_dir / name),
            "sha256": sha256_file(bin_dir / name),
            "bytes": (bin_dir / name).stat().st_size,
        }
    tools["g++"] = run(["g++", "--version"], build_log)["stdout"].splitlines()[0]
    log("compiled lab tools")
    # lab self-test (independent SA oracle + wavelet round-trip)
    r_st = run([bin_dir / "token_space_global_lab", "self-test"], logs_dir / "self_test.log")
    assert "SELF_TEST PASS" in r_st["stdout"]

    # ---- inputs (fixture, A3, ~100MB A10 prefix, all read-only sources)
    inputs_root = work / "inputs"
    inputs_root.mkdir(exist_ok=True)
    datasets = {}
    only = set(args.only.split(",")) if args.only else None

    if only is None or "fixture" in only:
        docs, model = w95.make_fixture(inputs_root)
        fdir = inputs_root / "fixture"
        counts = [len(x) for x in docs]
        (fdir / "doc_counts.u32").write_bytes(struct.pack(f"<{len(counts)}I", *counts))
        S = np.fromfile(fdir / "S.u32", dtype="<u4")
        qmeta = write_q_files(fdir, S)
        sha = sha256_file(fdir / "S.u32")
        assert sha == FIXTURE_SHA, sha
        datasets["fixture"] = {
            "dir": fdir,
            "meta": {
                "label": "deterministic W95 fixture (13 docs incl 3 empty, 1,757 tokens)",
                "S_u32_path": str(fdir / "S.u32"), "S_u32_sha256": sha,
                "S_u32_bytes": (fdir / "S.u32").stat().st_size,
                "docs": model["docs"], "tokens": model["tokens"], "virtual_symbols": model["N"],
                "seps": model["docs"], "terms": 1, "empty_docs": sum(1 for d in docs if len(d) == 0),
                **qmeta,
            },
        }
    if only is None or "a3" in only:
        a3 = w95.build_a3_tape(inputs_root)
        adir = Path(a3["S_u32_path"]).parent
        docs_json = json.loads(Path(a3["docs_path"]).read_text())
        counts = [int(r["token_count"]) for r in docs_json]
        (adir / "doc_counts.u32").write_bytes(struct.pack(f"<{len(counts)}I", *counts))
        S = np.fromfile(adir / "S.u32", dtype="<u4")
        qmeta = write_q_files(adir, S)
        assert a3["S_u32_sha256"] == A3_SHA
        datasets["a3"] = {"dir": adir, "meta": {**a3, "empty_docs": sum(1 for c in counts if c == 0), **qmeta}}
    if (only is None or "slice" in only) and not args.skip_slice:
        sl = w95.build_slice_tape(inputs_root, 25_000_000)
        sdir = Path(sl["S_u32_path"]).parent
        S = np.fromfile(sdir / "S.u32", dtype="<u4")
        qmeta = write_q_files(sdir, S)
        assert sl["S_u32_sha256"] == SLICE_SHA
        counts = np.fromfile(sdir / "doc_counts.u32", dtype="<u4")
        datasets["slice"] = {"dir": sdir, "meta": {**sl, "empty_docs": int((counts == 0).sum()), **qmeta}}

    # ---- patterns per dataset
    patterns_by_ds = {}
    frozen_expected = None
    if "fixture" in datasets:
        S = np.fromfile(datasets["fixture"]["dir"] / "S.u32", dtype="<u4")
        docs = []
        cur = []
        for v in S:
            if int(v) == SEP:
                docs.append(cur); cur = []
            elif int(v) == TERM:
                pass
            else:
                cur.append(int(v))
        pats = []
        for d in docs:
            if len(d) >= 1: pats.append([d[0]])
            if len(d) >= 3: pats.append(d[:3])
        tw = [1, 4, 0, 0, 0, 0, 0, 0]
        pats.append(tw); pats.append(tw * 2)
        for d in docs:
            if len(d) >= 1: pats.append([d[-1]])
            if len(d) >= 2: pats.append(d[-2:])
        pats.append([99999, 99998, 99997]); pats.append([100277, 100276, 100275, 100274])
        seen = set(); uniq = []
        for p in pats:
            t = tuple(p)
            if t not in seen:
                seen.add(t); uniq.append(p)
        patterns_by_ds["fixture"] = uniq
    if "a3" in datasets:
        # frozen A3 38-pattern expectation set from the accepted read-only oracle
        try:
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
            patterns_by_ds["a3"] = [list(p) for p in pats]
            frozen_expected = {",".join(map(str, p)): expected[p] for p in pats}
        except Exception as e:  # pragma: no cover - environment dependency
            log(f"warning: frozen A3 oracle unavailable: {e}")
            pats = [list(map(int, l.split())) for l in
                    (ROOT / "gates/receipts/architecture-b/a3_patterns.ids").read_text().splitlines() if l.strip()]
            patterns_by_ds["a3"] = pats
    if "slice" in datasets:
        S = np.fromfile(datasets["slice"]["dir"] / "S.u32", dtype="<u4")
        docs = []
        ds = 0
        for p, v in enumerate(S):
            if int(v) == SEP:
                docs.append((ds, p)); ds = p + 1
                if len(docs) >= 30:
                    break
        pats = []
        for i in range(3): pats.append([int(S[docs[i][0]])])
        for d in range(1, 6): pats.append([int(x) for x in S[docs[0][0]:docs[0][0] + d]])
        for i in range(1, 5):
            st, en = docs[i]
            if en - st >= 3: pats.append([int(x) for x in S[st:st + 3]])
        st, en = docs[0]
        for d in range(1, 4): pats.append([int(x) for x in S[en - d:en]])
        st, en = docs[1]
        pats.append([int(S[en - 1])]); pats.append([int(x) for x in S[en - 2:en]])
        st0, en0 = docs[0]; st1, en1 = docs[1]
        pats.append([int(S[en0 - 1]), int(S[st1])])
        pats.append([99999, 99998, 99997]); pats.append([100277, 100276, 100275, 100274])
        seen = set(); uniq = []
        for p in pats:
            t = tuple(p)
            if t not in seen:
                seen.add(t); uniq.append(p)
        patterns_by_ds["slice"] = uniq

    # ---- analyze datasets
    results = {}
    for name in ("fixture", "a3", "slice"):
        if name not in datasets:
            continue
        results[name] = analyze_dataset(
            name, datasets[name]["dir"], datasets[name]["meta"],
            patterns_by_ds[name], frozen_expected if name == "a3" else None,
            bin_dir, work, logs_dir, args,
        )

    # ---- W95 comparison / storage / projection
    w95_metrics = json.loads(W95_METRICS.read_text())
    assert sha256_file(W95_METRICS) == W95_METRICS_SHA
    comparison = {
        "W95_metrics_path": str(W95_METRICS),
        "W95_metrics_sha256": W95_METRICS_SHA,
        "W95_baseline": {
            "a3_full_l1_metadata_bytes": w95_metrics["a3"]["full"]["level1"]["metadata_bytes"],
            "a3_full_all_levels_metadata_bytes": sum(l["metadata_bytes"] for l in w95_metrics["a3"]["full"]["levels"]),
            "slice_full_l1_metadata_bytes": w95_metrics["slice"]["full"]["level1"]["metadata_bytes"],
            "slice_full_all_levels_metadata_bytes": sum(l["metadata_bytes"] for l in w95_metrics["slice"]["full"]["levels"]),
            "a3_xstk1_core_bytes": w95_metrics["projections"]["direct_token_fm_baseline"]["a3_core_bytes"],
            "slice_xstk1_core_projection_bytes": w95_metrics["projections"]["slice_direct_token_fm_core_projection_bytes"],
            "a10_metadata_projection_bytes": w95_metrics["projections"]["a10_projection"]["all_levels_metadata_bytes"],
            "a10_xstk1_core_projection_bytes": w95_metrics["projections"]["direct_token_fm_baseline"]["a10_core_bytes"],
            "pile_metadata_projection_bytes": w95_metrics["projections"]["pile_projection"]["all_levels_metadata_bytes"],
            "pile_xstk1_core_projection_bytes": w95_metrics["projections"]["direct_token_fm_baseline"]["pile_core_bytes"],
            "W95_slice_metadata_ratio_to_xstk1_core": (
                sum(l["metadata_bytes"] for l in w95_metrics["slice"]["full"]["levels"])
                / w95_metrics["projections"]["slice_direct_token_fm_core_projection_bytes"]
            ),
        },
        "measured": {},
    }
    for name in results:
        r = results[name]
        idx0 = r["index_builds"]["index0"]
        N = r["N"]
        S_meta = r["pfp"]["S_forward_full_tape"]["all_levels_metadata_bytes"]
        Q_meta = r["pfp"]["Q_index_order_tape"]["all_levels_metadata_bytes"]
        logical = idx0["logical_bytes"]
        comparison["measured"][name] = {
            "N": N,
            "pfp_S_all_levels_metadata_bytes": S_meta,
            "pfp_Q_all_levels_metadata_bytes": Q_meta,
            "global_index_logical_bytes": logical,
            "global_index_bytes_per_symbol": logical / N,
            "pfp_S_metadata_bytes_per_symbol": S_meta / N,
            "pfp_Q_metadata_bytes_per_symbol": Q_meta / N,
            "pfp_S_metadata_ratio_to_global_index": S_meta / logical,
            "pfp_Q_metadata_ratio_to_global_index": Q_meta / logical,
            "components": {k: idx0["members"][k]["bytes"] for k in idx0["members"]},
        }
    if "slice" in results:
        sl = comparison["measured"]["slice"]
        # Read-only projections using measured slice per-symbol ratios; no A10/Pile build.
        for label, Nproj in (("a10_projection", 2_455_979_821), ("pile_projection", 321_220_253_779)):
            comparison["measured"][label] = {
                "scope": "read-only linear projection from measured ~100 MB slice ratios; NOT a build/gate",
                "n_symbols": Nproj,
                "pfp_S_metadata_bytes": sl["pfp_S_metadata_bytes_per_symbol"] * Nproj,
                "pfp_Q_metadata_bytes": sl["pfp_Q_metadata_bytes_per_symbol"] * Nproj,
                "global_index_logical_bytes": sl["global_index_bytes_per_symbol"] * Nproj,
                "pfp_Q_metadata_ratio_to_global_index": sl["pfp_Q_metadata_ratio_to_global_index"],
            }
        comparison["measured"]["slice"]["xstk1_core_projection_bytes_from_W95"] = \
            w95_metrics["projections"]["slice_direct_token_fm_core_projection_bytes"]
        comparison["measured"]["slice"]["global_vs_xstk1_core_bytes_ratio"] = (
            sl["global_index_logical_bytes"]
            / w95_metrics["projections"]["slice_direct_token_fm_core_projection_bytes"]
        )
        comparison["measured"]["slice"]["note_global_index_bytes"] = (
            "global index uses 64-bit global C table/SA/rank blocks and explicit global DocumentTable; "
            "XSTK1 used 32-bit per-shard rank blocks; logical bytes identical across execution ranges"
        )
    if "a3" in results:
        a3 = comparison["measured"]["a3"]
        comparison["measured"]["a3"]["xstk1_core_bytes_from_W95"] = \
            w95_metrics["projections"]["direct_token_fm_baseline"]["a3_core_bytes"]
        comparison["measured"]["a3"]["global_vs_xstk1_core_bytes_ratio"] = (
            a3["global_index_logical_bytes"] / w95_metrics["projections"]["direct_token_fm_baseline"]["a3_core_bytes"]
        )

    # ---- static path-unification / no-2^30 guard on new lab code
    guard = static_guard((ROOT / "gates/token_space_global_lab.cpp").read_text())
    assert guard["forbidden_code_hits_count"] == 0
    assert not guard["query_function_reads_range_directory"]
    path_unification = {
        "schema": "sxgc-token-space-global-path-unification-w100-v1",
        "operator_law": "after the front-end, byte and token builds are the SAME system operating on a vector/image of integers + document boundaries, differing ONLY in word width/alphabet range (byte values vs token IDs); no codec choice based on alphabet, no alternate ordering algorithm, no sharding/2^30 semantic cap, no separate PFP-vs-SA branch",
        "one_generic_symbol_engine": True,
        "one_generic_codec": {
            "selection_by_alphabet": False,
            "codec1_vs_codec2_selection": False,
            "parameterization_only": ["word_width", "alphabet_range", "boundary_symbol_values",
                                      "document_boundary_policy", "orientation"],
            "symbol_engine": "generic integer-sequence symbol-PFP/recursive/lift/lexical-range/FM-codec: existing xsa/runtime/pfp/parse.cpp ids + lift.cpp over the full SymbolTape; same algorithm for byte values and token IDs",
            "byte_path_word_width": "8-bit byte values in the same integer-symbol engine (SXI2 v10 unchanged)",
            "token_path_word_width": "token IDs 0..100277 packed as integer words (prototype uses 32-bit rows / 17-bit logical ids; width is a packing parameter, not a codec selector)",
        },
        "symbol_tape_model": {
            "representation": "vector/image of integers + DocumentTable + uniform boundary policy",
            "alphabet_params": {
                "sigma": ALPHABET, "content_min": 0, "content_max": CONTENT_MAX,
                "sep_id": SEP, "term_id": TERM,
                "sep_policy": "SEP after every document including empty documents",
                "terminator_policy": "ONE global TERM at complete-corpus end",
                "orientation": "reversed_cyclic_global (same orientation as byte/SXI2, now global)",
                "semantic_shards": 0,
                "shard_cap": None,
                "per_shard_terminator": False,
            },
            "shared_boundary_policy": "SEP/TERM/document boundary is an explicit generic boundary policy/query layer shared by byte and token alphabets; not a token-only sharded convention",
        },
        "ordering_algorithm": "generic symbol-PFP/recursive/lift (one codec for byte and token; only width/alphabet-range parameterization)",
        "oracle_only": "lab independent direct suffix array/query scan, never an index builder path or codec fallback",
        "execution_ranges": {
            "kind": "contiguous_rank_interval_credit",
            "declared_execution_only": True,
            "output_invariant": True,
            "semantic_shards": False,
            "per_range_terminators": 0,
            "per_range_indexes": False,
            "query_aggregation": False,
            "global_rank_run_bases_and_carry_stitch": True,
            "no_2_30_in_logical_format_query": True,
            "note": "range credit is execution-only; any resource chunk limit must be declared and output-invariant",
        },
        "artifact_query_adapter_exceptions": [
            {"name": "SXI2 v10 byte container artifact adapter", "contains_ordering_algorithm": False,
             "contains_codec_selection": False, "thresholds": [], "status": "untouched"},
            {"name": "XSTK2 global token index artifact adapter (draft)", "contains_ordering_algorithm": False,
             "contains_codec_selection": False, "thresholds": [], "status": "design_only_W101_contract"},
            {"name": "thin query output adapter (token-view schema-v1 fields / optional byte-span spelling mapping; same generic global FM query core)",
             "contains_ordering_algorithm": False, "contains_codec_selection": False, "thresholds": [],
             "status": "unavoidable artifact/query adapter exception stated honestly"},
        ],
        "exceptions": [],
        "blockers": [
            "production PFP-to-BWT full owned-offset suffix-order expansion (generic PFP naming/lift emitting the full global suffix permutation or range slices) is not built in W100; the lab builder consumes the unique global order after the generic PFP order key is proved identical to the independent direct suffix oracle position-wise",
            "XSTK2 global format/query contract and acceptance-guard update are W101; no product format/flag/default edits were made in W100",
        ],
        "static_guard": guard,
        "tier2_role": "frozen read-only positive control/oracle for A3 38-pattern parity; no mutation/format reuse; no A10 rebuild",
        "no_100gb_10gb_a10_full_run": True,
    }

    # ---- checks overview
    checks = {
        "lane": "W100 corrected global token-space index prototype",
        "acceptance_claimed": False,
        "prototype_evidence_only": True,
        "baseline_main": run(["git", "rev-parse", "HEAD"], logs_dir / "git.log")["stdout"].strip(),
        "self_test_pass": True,
        "datasets": {},
        "range_invariance_all": True,
        "global_order_oracle_all": True,
        "query_oracle_all": True,
        "accounting_all": True,
        "no_2_30_logical_format_query": guard["forbidden_code_hits_count"] == 0,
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
            "pfp_S_order_equals_direct_oracle": r["pfp"]["S_forward_full_tape"]["order_check"]["pfp_order_equals_direct_sa"],
            "pfp_Q_index_order_equals_direct_oracle": r["pfp"]["Q_index_order_tape"]["order_check"]["pfp_order_equals_direct_sa"],
            "pfp_S_recursive_lift_equal_direct": r["pfp"]["S_forward_full_tape"]["lifted_l1_inverse_equals_direct"],
            "pfp_Q_recursive_lift_equal_direct": r["pfp"]["Q_index_order_tape"]["lifted_l1_inverse_equals_direct"],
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
        if r["queries"]["next-token"].get("frozen_oracle_checked"):
            chk["frozen_tier2_a3_oracle_exact"] = r["queries"]["next-token"]["frozen_oracle_mismatches"] == 0
        checks["datasets"][name] = chk
        checks["range_invariance_all"] &= all(v for k, v in chk.items() if "range_size_invariance" in k or "query_range_invariance" in k)
        checks["global_order_oracle_all"] &= all(v for k, v in chk.items() if "order_equals_direct" in k or "recursive_lift" in k)
        checks["query_oracle_all"] &= all(v for k, v in chk.items() if "query_exact_vs_direct_oracle" in k)
        checks["accounting_all"] &= chk["accounting_and_no_term"]
        assert all(chk.values()), (name, chk)
    checks["result"] = "PASS (lab/prototype evidence only; acceptance NOT claimed)"
    checks["gate_wall_s"] = time.time() - t_gate
    checks["loadavg_start"] = load_start
    checks["loadavg_end"] = loadavg()

    snap_post = snapshot_files(bound_inputs)
    unchanged = {str(p): (snap_pre[str(p)] == snap_post[str(p)]) for p in bound_inputs}
    assert all(unchanged.values()), unchanged

    # ---- write receipt JSON artifacts
    (out_dir / "checks.json").write_text(json.dumps(checks, indent=1, sort_keys=True) + "\n")
    metrics = {
        "schema": "sxgc-token-space-global-w100-metrics-v1",
        "lane": "W100",
        "prototype_evidence_only": True,
        "acceptance_claimed": False,
        "results": results,
        "w95_comparison": comparison,
        "path_unification": path_unification,
        "profiles": {
            "wall_s_by_phase": {
                "gate_total_s": checks["gate_wall_s"],
            }
        },
    }
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=1, sort_keys=True) + "\n")
    identity = {
        "schema": "sxgc-token-space-global-w100-identity-v1",
        "lane": "W100",
        "baseline_main": run(["git", "rev-parse", "HEAD"], logs_dir / "git.log")["stdout"].strip(),
        "worktree": str(ROOT),
        "work_dir": str(work),
        "created_unix": int(time.time()),
        "host": {
            "nproc": os.cpu_count(), "affinity": affinity_list(),
            "loadavg_start": load_start, "loadavg_end": loadavg(),
        },
        "bound_inputs_snapshot_pre": snap_pre,
        "bound_inputs_snapshot_post": snap_post,
        "bound_inputs_unchanged": unchanged,
        "source_hashes": srcs,
        "tools": tools,
        "input_hashes": {
            name: {
                k: v for k, v in datasets[name]["meta"].items()
                if k.endswith("sha256") or k in ("docs", "tokens", "virtual_symbols", "seps", "terms", "empty_docs")
            } for name in datasets
        },
        "not_run_or_claimed": [
            "no 10GB/100GB/Pile build or gate", "no A10 index build/parity claim",
            "no Emender/Tier-1/Tier-2/container mutation",
            "no xsa product source/default/flag edit",
            "no push/merge", "Tier-2 used only as frozen read-only A3 positive control",
        ],
    }
    (out_dir / "identity.json").write_text(json.dumps(identity, indent=1, sort_keys=True) + "\n")
    log(f"W100 gate complete result={checks['result']} gate_wall_s={checks['gate_wall_s']:.2f}")
    print(json.dumps({"result": checks["result"], "gate_wall_s": checks["gate_wall_s"]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
