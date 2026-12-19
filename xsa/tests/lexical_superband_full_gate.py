#!/usr/bin/env python3
"""Private W33 full-corpus multi-superband gate.

Proves the complete complete-finite-key interval [empty, empty) is partitioned
into ordered closed lexical superbands on the 100 MB fixture (1 GB when given
--profile 1g) using the W30 shape-radix directory census, selected once in a
shared streaming pass, emitted sequentially through W28 local View/Route/Emit,
W29 carry/end_boundary/group writer, N-way exact m1/m11/m12/m13 stitch, chi
raw/chunks union, tail-v2 fold, and the production --assemble path to the exact
canonical container pin.

The labs are private (`-DPFP_LEXICAL_SUPERBAND`, `-DPFP_SHAPE_RADIX_DIRECTORY`,
`-DPFP_LEXICAL_SUPERBAND_FULL`; runtime gates refuse otherwise with exit 75).
No default product path, pins, journal v4, chi-only writer or tail-v2 contract
is changed.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess as sp
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "xsa" / "tests"))
import lexical_superband_stitch as stitch  # noqa: E402

DEFAULT_INPUTS = "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs"
DEFAULT_COLUMNS = "/tmp/range-summary-100m/columns"
DEFAULT_XSA = "/tmp/w27-target-opt/release/xsa"
DEFAULT_FINISH = "/home/erikg/.cache/xsa/247450338ea4e8071eaf4e7623d7ffd9036d0481eab3f72abcbffeb2ab8e4a9d/xsa_finish"
PROFILES = {
    "100m": {
        "raw": DEFAULT_INPUTS + "/raw",
        "map": DEFAULT_INPUTS + "/map",
        "columns": DEFAULT_COLUMNS,
        "pin": "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c",
        "bytes": 91598584,
        "target": 10000000,
        "workers": 8,
        "grant": 4 << 30,
    },
    "1g": {
        "raw": "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw",
        "map": "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/map",
        "columns": "/tmp/rowadm-parallel-16/columns",
        "pin": "5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b",
        "bytes": 846903896,
        "target": 50000000,
        "workers": 16,
        "grant": 8 << 30,
    },
}
FORBIDDEN = ("rows.*", "sideband.*", "*.transport", "*.runs")
CANONICAL_MEMBERS = (1, 4, 5, 7, 10, 11, 12, 13, 15, 20)
STITCH_MEMBERS = (1, 4, 7, 10, 11, 12, 13)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fields(line):
    out = {}
    for t in line.split()[1:]:
        if "=" in t:
            k, v = t.split("=", 1)
            out[k] = v
    return out


def key_hex_matches(full_hex, boundary, name):
    """State files store full key hex; manifest boundary hex caps at 128 bytes."""
    if name + "_hex" not in boundary or name + "_len" not in boundary:
        return False
    mh = boundary[name + "_hex"]
    if len(full_hex) != 2 * int(boundary[name + "_len"]):
        return False
    return full_hex[:len(mh)] == mh

def find_line(stderr, prefix):
    lines = [s for s in stderr.splitlines() if s.startswith(prefix + " ")]
    assert lines, f"missing {prefix} line in stderr:\n{stderr[-4000:]}"
    return fields(lines[-1])


def run(cmd, env, inp=None, timeout=7200, stdout_path=None, cwd=None):
    if stdout_path is not None:
        with open(stdout_path, "wb") as f:
            return sp.run([str(x) for x in cmd], input=inp, stdout=f,
                          stderr=sp.PIPE, timeout=timeout, env=env, cwd=cwd)
    return sp.run([str(x) for x in cmd], input=inp, capture_output=True,
                  timeout=timeout, env=env, cwd=cwd)


def run_timed(cmd, env, inp=None, timeout=7200, rss_path=None):
    cmd = list(map(str, cmd))
    if rss_path is not None:
        tcmd = ["/usr/bin/time", "-f", "MAXRSS_KB=%M", "-o", str(rss_path)] + cmd
    else:
        tcmd = cmd
    p = sp.run(tcmd, input=inp, capture_output=True, timeout=timeout, env=env)
    rss = None
    if rss_path is not None and Path(rss_path).exists():
        txt = Path(rss_path).read_text(errors="replace")
        vals = [l.split("=", 1)[1] for l in txt.splitlines() if l.startswith("MAXRSS_KB=")]
        if vals:
            rss = int(vals[-1])
    return p, rss


def parse_sxi2_members_bytes(b):
    assert b[:4] == b"SXI2", b[:4]
    version = struct.unpack_from("<I", b, 4)[0]
    n, k, r = struct.unpack_from("<QQQ", b, 8)
    count, hs = struct.unpack_from("<II", b, 32)
    length, flags = struct.unpack_from("<QQ", b, 40)
    assert version == 10, version
    assert hs == 64 + 40 * count, (hs, count)
    assert length == len(b), (length, len(b))
    dir_at = len(b) - 40 * count
    members = {}
    for i in range(count):
        mid, codec, off, nbytes, ncount = struct.unpack_from("<IIQQQ", b, dir_at + 40 * i)
        assert off + nbytes <= len(b), (mid, off, nbytes)
        payload = b[off:off + nbytes]
        members[mid] = {"codec": codec, "offset": off, "bytes": nbytes,
                        "count": ncount, "payload": payload, "sha256": sha(payload)}
    return {"n": n, "k": k, "r": r, "flags": flags, "members": members, "bytes": len(b)}


def parse_sxi2_members(path):
    return parse_sxi2_members_bytes(Path(path).read_bytes())


def parse_carry(path):
    b = Path(path).read_bytes()
    w = struct.unpack(f"<{len(b)//8}Q", b)
    assert w[0] == stitch.ROWGRP_MAGIC and w[1] == stitch.ROWGRP_VERSION, (w[0], w[1])
    fixes = w[19]
    assert len(w) == 21 + 8 * 256 + 4 * fixes, (len(w), fixes)
    return {
        "bytes": len(b), "n": w[2], "row_base": w[3], "run_base": w[4], "prev": w[5],
        "open": w[6], "c": w[7], "len": w[8], "h": w[9], "t": w[10], "top": w[11],
        "interior": w[12], "first": w[13], "m": w[14], "p": w[15],
        "p_sa_last": w[16], "previous_interior": w[17], "idx_row": w[18],
        "fixes": fixes, "boundary_fresh": w[20],
    }


def write_plan_bin(path, n, m, k, descriptors, terminal_type, target, bands):
    with open(path, "wb") as f:
        f.write(b"XSBPLAN1")
        for v in (1, n, m, k, descriptors, terminal_type, target, len(bands)):
            f.write(struct.pack("<Q", v))
        for lo, hi in bands:
            lob, hib = bytes.fromhex(lo), bytes.fromhex(hi)
            f.write(struct.pack("<Q", len(lob))); f.write(lob)
            f.write(struct.pack("<Q", len(hib))); f.write(hib)
            f.write(struct.pack("<Q", 0)); f.write(struct.pack("<Q", 0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", choices=("100m", "1g"), default="100m")
    ap.add_argument("--raw", type=Path)
    ap.add_argument("--map", dest="docs_map", type=Path)
    ap.add_argument("--columns", type=Path)
    ap.add_argument("--directory", type=Path)
    ap.add_argument("--target-rows", type=int)
    ap.add_argument("--workers", type=int)
    ap.add_argument("--grant", type=int)
    ap.add_argument("--xsa", type=Path, default=Path(DEFAULT_XSA))
    ap.add_argument("--xsa-finish", type=Path, default=Path(DEFAULT_FINISH))
    ap.add_argument("--work", type=Path)
    ap.add_argument("--evidence", type=Path)
    ap.add_argument("--expected-pin")
    ap.add_argument("--expected-bytes", type=int)
    ap.add_argument("--w30-parity-bands", default="sample", choices=("all", "sample", "none"))
    ap.add_argument("--skip-oracle-writer", action="store_true")
    ap.add_argument("--skip-chi-only", action="store_true")
    ap.add_argument("--no-equal-key-probe", action="store_true")
    ap.add_argument("--no-refusals", action="store_true")
    ap.add_argument("--compact-selection", action="store_true")
    ap.add_argument("--shared-rank-cache", action="store_true")
    ap.add_argument("--timeout", type=int, default=14400)
    a = ap.parse_args()
    prof = PROFILES[a.profile]
    raw = a.raw or Path(prof["raw"])
    docs_map = a.docs_map or Path(prof["map"])
    columns = a.columns or Path(prof["columns"])
    target_rows = a.target_rows or prof["target"]
    workers = a.workers or prof["workers"]
    grant = a.grant or prof["grant"]
    expected_pin = a.expected_pin or prof["pin"]
    expected_bytes = a.expected_bytes or prof["bytes"]
    raw_size = raw.stat().st_size
    n_rows = raw_size + 1
    hist = columns / "histogram"
    if a.work:
        work = a.work
        if work.exists():
            shutil.rmtree(work)
    else:
        work = Path("/tmp") / f"xsa-superband-full-{os.getpid()}"
    work.mkdir(parents=True, exist_ok=True)
    ev = a.evidence
    if ev:
        ev.mkdir(parents=True, exist_ok=True)
    commands = []

    def log_ev(name, data):
        if ev:
            p = ev / name
            p.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(data, bytes):
                p.write_bytes(data)
            else:
                p.write_text(data)

    def rec(cmd):
        commands.append(" ".join(map(str, cmd)))

    env_base = dict(os.environ)
    for k in ("PFP_COMPRESSED_CHI_CHUNKS", "XSA_CTX_TAIL", "XSA_CTX_ROWS", "XSA_M20_LOOKUPS",
              "XSA_CTX_SIDEBAND", "XSA_CTX_SIDEBAND_FD", "PFP_LEXICAL_SUPERBAND",
              "PFP_SHAPE_RADIX_DIRECTORY", "XSA_PFP_FRAGMENT_WRITER", "XSA_SA_STRIDE",
              "PFP_PAGED_ROUTE_DIRECTORY", "PFP_PARALLEL_ROUTE_REFINE",
              "PFP_RANK_METADATA_CACHE", "PFP_RANK_CACHE_PAGES", "PFP_RANK_CACHE_CREDIT",
              "PFP_RANK_CACHE_VERIFY", "PFP_RANK_CACHE_CAP"):
        env_base.pop(k, None)
    env_lab = dict(env_base, PFP_LEXICAL_SUPERBAND="1")
    env_full = dict(env_base, PFP_LEXICAL_SUPERBAND="1", PFP_SHAPE_RADIX_DIRECTORY="1")
    if a.shared_rank_cache:
        env_lab["PFP_RANK_METADATA_CACHE"] = "1"
        env_full["PFP_RANK_METADATA_CACHE"] = "1"
    env_srdir = dict(env_base, PFP_SHAPE_RADIX_DIRECTORY="1")
    env_finish = dict(env_base, XSA_PFP_FRAGMENT_WRITER="1", XSA_SA_STRIDE="6")
    env_chi_writer = dict(env_finish, PFP_COMPRESSED_CHI_CHUNKS="1")
    env_ctx = dict(env_base, XSA_CTX_TAIL="xsa-range-tail-v2", XSA_M20_LOOKUPS="direct")

    summary = {
        "lane": "W33 full-corpus multi-superband partition + carry/stitch/assembly",
        "profile": a.profile,
        "schema": {"manifest_magic": "XSBANDM2", "manifest_version": 2,
                   "boundary_schema_version": 2, "state_magic": "XSBANDB2",
                   "state_version": 2, "carry_magic": "ROWGRP01", "carry_version": 2,
                   "selection_magic": "XSBANDS1", "selection_version": 1,
                   "plan_magic": "XSBPLAN1", "plan_version": 1},
        "fixture": {"raw": str(raw), "raw_bytes": raw_size, "raw_sha256": None,
                    "columns": str(columns), "map": str(docs_map), "n_rows": n_rows},
        "target_rows": target_rows, "bands": [], "refusals": [], "forbidden_spools": [],
    }
    summary["fixture"]["raw_sha256"] = sha_file(raw)

    # ---- compile private labs / helper tools ----
    lab_full = work / "lexical_superband_full_lab"
    lab = work / "lexical_superband_lab"
    srdir_lab = work / "shape_radix_directory_lab"
    chi_test = work / "chi_witness_chunks_test"
    compile_log = []
    def compile_one(out, cmd):
        rec(cmd)
        p = sp.run([str(x) for x in cmd], capture_output=True, timeout=600)
        compile_log.append((str(out), p.returncode, p.stdout + p.stderr))
        assert p.returncode == 0, (out, p.stderr.decode(errors="replace")[-4000:])
    cache_flags = ["-DPFP_RANK_METADATA_CACHE"] if a.shared_rank_cache else []
    compile_one(lab, ["g++", "-O2", "-std=c++20", "-fopenmp", "-pthread",
                      "-DPFP_LEXICAL_SUPERBAND"] + cache_flags +
                      ["-I", ROOT / "xsa" / "runtime",
                       ROOT / "xsa" / "tests" / "lexical_superband_lab.cpp", "-o", lab])
    compile_one(lab_full, ["g++", "-O2", "-std=c++20", "-fopenmp", "-pthread",
                           "-DPFP_LEXICAL_SUPERBAND", "-DPFP_SHAPE_RADIX_DIRECTORY",
                           "-DPFP_LEXICAL_SUPERBAND_FULL"] + cache_flags +
                           ["-I", ROOT / "xsa" / "runtime",
                            "-I", ROOT / "xsa" / "runtime" / "bit6",
                            ROOT / "xsa" / "tests" / "lexical_superband_full_lab.cpp",
                            "-o", lab_full])
    compile_one(srdir_lab, ["g++", "-O2", "-std=c++20", "-DPFP_SHAPE_RADIX_DIRECTORY",
                            "-I", ROOT / "xsa" / "runtime",
                            ROOT / "xsa" / "tests" / "shape_radix_directory_lab.cpp",
                            "-o", srdir_lab])
    compile_one(chi_test, ["g++", "-std=c++17", "-O2", "-DPFP_COMPRESSED_CHI_CHUNKS",
                           "-I", ROOT / "xsa" / "runtime" / "bit6",
                           ROOT / "xsa" / "tests" / "chi_witness_chunks_test.cpp",
                           "-o", chi_test])
    log_ev("compile.log", "\n".join(f"{o} rc={rc}\n{log.decode(errors='replace')}"
                                     for o, rc, log in compile_log))

    # ---- runtime gate refusals ----
    p = run([lab_full, "plan", raw, columns, "--directory", "/nonexistent",
             "--target-rows", "1"], env_base, timeout=60)
    assert p.returncode == 75 and b"runtime gate PFP_LEXICAL_SUPERBAND=1 required" in p.stderr, p.stderr
    summary["refusals"].append({"name": "runtime_gate_lexical", "rc": p.returncode, "named": True,
                                "excerpt": p.stderr.decode(errors="replace").strip().splitlines()[-1]})
    p = run([lab_full, "plan", raw, columns, "--directory", "/nonexistent",
             "--target-rows", "1"], env_lab, timeout=60)
    assert p.returncode == 75 and b"runtime gate PFP_SHAPE_RADIX_DIRECTORY=1 required" in p.stderr, p.stderr
    summary["refusals"].append({"name": "runtime_gate_shape_radix", "rc": p.returncode, "named": True,
                                "excerpt": p.stderr.decode(errors="replace").strip().splitlines()[-1]})

    # ---- W30 directory build (or reuse supplied) and verify ----
    if a.directory and a.directory.exists():
        dir_path = a.directory
        summary["directory"] = {"path": str(dir_path), "reused": True,
                                "bytes": dir_path.stat().st_size, "sha256": sha_file(dir_path)}
    else:
        dir_path = work / "shape-radix.bin"
        cmd = [srdir_lab, "build", columns, dir_path, "--n", raw_size, "--temp", work]
        rec(cmd)
        p = run(cmd, env_srdir, timeout=a.timeout)
        log_ev("srdir-build.stderr", p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        bs = find_line(p.stderr.decode(errors="replace"), "SRDIR_BUILD")
        summary["directory"] = {"path": str(dir_path), "reused": False,
                                "bytes": dir_path.stat().st_size, "sha256": sha_file(dir_path),
                                "build": bs}
    cmd = [srdir_lab, "verify", dir_path]
    rec(cmd)
    p = run(cmd, env_srdir, timeout=a.timeout)
    log_ev("srdir-verify.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    summary["directory"]["verify"] = find_line(p.stderr.decode(errors="replace"), "SRDIR_VERIFY")

    # ---- partition plan from W30 census ----
    plan_json = work / "plan.json"
    plan_bin = work / "plan.bin"
    cmd = [lab_full, "plan", raw, columns, "--directory", dir_path,
           "--target-rows", target_rows, "--out", plan_json, "--plan-bin", plan_bin]
    rec(cmd)
    p = run(cmd, env_full, timeout=a.timeout)
    log_ev("plan.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    plan_line = find_line(p.stderr.decode(errors="replace"), "XSBPLAN")
    plan = json.loads(plan_json.read_text())
    summary["plan"] = {"line": plan_line, "bands": plan["bands"],
                       "trace": plan["trace"], "count": len(plan["bands"])}
    log_ev("plan.json", plan_json.read_bytes())
    bands = plan["bands"]
    assert sum(b["planned_rows"] for b in bands) == raw_size
    assert sum(b["planned_descriptors"] for b in bands) == int(plan["descriptors"])
    assert bands[0]["lo_hex"] == "" and bands[-1]["hi_hex"] == ""
    for i, b in enumerate(bands):
        assert b["planned_rows"] > 0 and b["planned_descriptors"] > 0
        if i + 1 < len(bands):
            assert b["hi_hex"] == bands[i + 1]["lo_hex"], (i, b["hi_hex"], bands[i + 1]["lo_hex"])
        assert b["lo_hex"] == "" or b["hi_hex"] == "" or bytes.fromhex(b["lo_hex"]) < bytes.fromhex(b["hi_hex"])
    summary["partition_checks"] = {"row_sum_equals_n": True, "descriptor_sum_equals_D": True,
                                   "ordered_adjacent_bounds": True, "first_lo_empty": True,
                                   "last_hi_empty": True}

    # ---- shared multi-band exact selection pass ----
    sel_dir = work / "selection"
    sel_dir.mkdir(parents=True, exist_ok=True)
    sel_sum = work / "selection-summary.json"
    cmd = [lab_full, "select-all", raw, columns, "--plan-bin", plan_bin,
           "--outdir", sel_dir, "--directory", dir_path, "--summary", sel_sum]
    if a.compact_selection:
        cmd += ["--compact-selection"]
    rec(cmd)
    p = run(cmd, env_full, timeout=a.timeout)
    log_ev("select-all.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    sel_line = find_line(p.stderr.decode(errors="replace"), "XSB_SELECT_ALL")
    summary["selection"] = {"line": sel_line, "summary": json.loads(sel_sum.read_text())}
    log_ev("selection-summary.json", sel_sum.read_bytes())
    assert summary["selection"]["summary"]["bands"] == len(bands)
    B = len(bands)
    shared_cache_path = None
    if a.shared_rank_cache:
        shared_cache_path = work / "shared-rank-cache.bin"
        cache_sels = [sel_dir / f"selection-{i}.bin" for i in range(B)]
        cmd = [lab_full, "build-rank-cache-from-selection", raw, columns,
               shared_cache_path] + cache_sels + ["--verify-cache"]
        rec(cmd)
        p = run(cmd, env_full, timeout=a.timeout)
        log_ev("shared-rank-cache-build.stderr", p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        ctxt = p.stderr.decode(errors="replace")
        cbuild = find_line(ctxt, "SUPERBAND_RANK_CACHE_BUILD")
        cverify = find_line(ctxt, "SUPERBAND_RANK_CACHE_VERIFY_PASS")
        summary["shared_rank_cache"] = {
            "path": str(shared_cache_path),
            "bytes": shared_cache_path.stat().st_size,
            "sha256": sha_file(shared_cache_path),
            "build": cbuild, "verify": cverify,
        }
    man_paths = [work / f"manifest-{i}.json" for i in range(B)]
    state_paths = [work / f"state-{i}.txt" for i in range(B)]
    art_dirs = [work / f"art-{i}" for i in range(B)]
    emit_dirs = [work / f"emit-{i}" for i in range(B)]
    chi_dirs = [work / f"chi-{i}" for i in range(B)]
    tail_paths = [work / f"tail-{i}.bin" for i in range(B)]
    local_row_hashes = []
    local_total_hasher = hashlib.sha256()
    local_bands = []
    local_rows_total = 0
    local_total_runs = None
    continued_boundary_tested = False
    forced_fresh_carry = None
    forced_fresh_state = None
    forced_fresh_next_band = None

    def lab_manifest(tag, i, lo_hex, hi_hex, sel_path, prev_state=None, carry_in=None,
                     out_json=None, out_state=None, probe=False, expect_ok=True):
        cmd = [lab, "manifest", raw, columns, hi_hex]
        if lo_hex:
            cmd += ["--key-lo", lo_hex]
        if sel_path:
            cmd += ["--selection", sel_path]
        if prev_state:
            cmd += ["--prev-state", prev_state]
        if carry_in:
            cmd += ["--carry-in", carry_in]
        if out_json:
            cmd += ["--out", out_json]
        if out_state:
            cmd += ["--state-out", out_state]
        if probe:
            cmd += ["--probe"]
        if shared_cache_path is not None and not probe:
            cmd += ["--rank-cache", shared_cache_path]
        rec(cmd)
        p = run(cmd, env_lab, timeout=a.timeout)
        if expect_ok:
            log_ev(f"manifest-{tag}.stderr", p.stderr)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        return p

    def check_manifest(tag, path, state=None, expect_ok=True):
        cmd = [lab, "check-manifest", path]
        if state:
            cmd += ["--state", state]
        rec(cmd)
        p = run(cmd, env_lab, timeout=180)
        if expect_ok:
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        return p

    def carry_check(tag, state_path, carry_path, role, expect_ok=True):
        cmd = [lab, "carry-check", "--state", state_path, "--carry", carry_path,
               "--role", role, "--histogram", hist]
        rec(cmd)
        p = run(cmd, env_lab, timeout=180)
        if expect_ok:
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
            return find_line(p.stderr.decode(errors="replace"), "SUPERBAND_CARRY_CHECK_PASS")
        return p

    def emit_local(tag, i, lo_hex, hi_hex, sel_path, workdir, prev_state=None,
                   carry_in=None, expect_ok=True):
        workdir.mkdir(parents=True, exist_ok=True)
        cmd = [lab, "emit-local", raw, columns, hi_hex]
        if lo_hex:
            cmd += ["--key-lo", lo_hex]
        if sel_path:
            cmd += ["--selection", sel_path]
        if prev_state:
            cmd += ["--prev-state", prev_state]
        if carry_in:
            cmd += ["--carry-in", carry_in]
        cmd += ["--workers", str(workers), "--grant", str(grant), "--work", workdir]
        if shared_cache_path is not None:
            cmd += ["--rank-cache", shared_cache_path]
        rec(cmd)
        rss_path = work / f"rss-emit-{tag}.txt"
        p, rss = run_timed(cmd, env_lab, timeout=a.timeout, rss_path=rss_path)
        if expect_ok:
            log_ev(f"emit-{tag}.stderr", p.stderr)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
            txt = p.stderr.decode(errors="replace")
            el = find_line(txt, "SUPERBAND_EMIT_LOCAL")
            assert "PFP_VIEW_PHASES" not in txt
            rc = find_line(txt, "PFP_SUPERBAND_RANK_CACHE") if shared_cache_path else None
            return p.stdout, el, rss, rc
        return p, None, rss, None

    def run_writer(tag, rows_bytes, row_base, row_end, outdir, end_boundary,
                   carry_in=None, chi_only=False, expect_ok=True):
        if outdir.exists():
            shutil.rmtree(outdir)
        (outdir / "scratch").mkdir(parents=True, exist_ok=True)
        group = "" if chi_only else str(outdir / "group")
        cmd = [a.xsa_finish, "--from-rows", hist, outdir / "scratch", group,
               "--rows", f"{row_base}:{row_end}"]
        if carry_in:
            cmd += ["--carry-in", str(carry_in)]
        cmd += ["--carry-out", outdir / "carry", "--chi-fragment", outdir / "chi"]
        if chi_only:
            cmd += ["--chi-only"]
        if end_boundary in ("fresh", "continue"):
            cmd += ["--end-boundary", end_boundary]
        rec(cmd)
        env = env_chi_writer if chi_only else env_finish
        p = run(cmd, env, inp=rows_bytes, timeout=a.timeout)
        if expect_ok:
            log_ev(f"writer-{tag}.stderr", p.stderr)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
            assert (outdir / "carry").is_file() and (outdir / "chi").is_file()
            if not chi_only:
                assert (outdir / "group").is_file()
                return find_line(p.stderr.decode(errors="replace"), "XSA_FINISH_ROW_CARRY")
        return p

    def convert_chi(raw_path, out_path):
        cmd = [chi_test, "convert", raw_path, out_path, str(n_rows)]
        rec(cmd)
        pp = run(cmd, env_base, timeout=a.timeout)
        assert pp.returncode == 0, (cmd, pp.stdout[-1000:], pp.stderr[-4000:])
        return Path(out_path).read_bytes()

    # ---- sequential local superband chain ----
    for i, b in enumerate(bands):
        lo_hex, hi_hex = b["lo_hex"], b["hi_hex"]
        sel_path = sel_dir / f"selection-{i}.bin"
        prev_state = state_paths[i - 1] if i > 0 else None
        prev_carry = art_dirs[i - 1] / "carry" if i > 0 else None
        # manifest
        mp_run = lab_manifest(f"{i}", i, lo_hex, hi_hex, sel_path, prev_state, prev_carry,
                              man_paths[i], state_paths[i])
        man_cache = find_line(mp_run.stderr.decode(errors="replace"),
                              "PFP_SUPERBAND_RANK_CACHE") if shared_cache_path else None
        check_manifest(f"{i}", man_paths[i], state_paths[i])
        man = json.loads(man_paths[i].read_text())
        log_ev(f"manifest-{i}.json", man_paths[i].read_bytes())
        log_ev(f"state-{i}.txt", state_paths[i].read_bytes())
        assert man["magic"] == "XSBANDM2" and man["version"] == 2
        assert man["boundary"]["closure_ok"] is True and man["boundary"]["equal_split"] is False
        assert man["descriptor_rows"] == b["planned_rows"], (i, man["descriptor_rows"], b["planned_rows"])
        assert man["descriptor_count"] == b["planned_descriptors"]
        if i == 0:
            assert man["row_base"] == 0 and man["row0_included"] is True and man["run_base"] == 0
        else:
            assert man["row0_included"] is False
            prev_man = json.loads(man_paths[i - 1].read_text())
            assert man["row_base"] == prev_man["row_end"]
            assert man["row_base"] == local_bands[-1]["row_end"]
            prev_state_kv = {}
            for line in state_paths[i - 1].read_text().splitlines():
                k, v = line.split("=", 1); prev_state_kv[k] = v
            assert prev_state_kv["key_hi_hex"] == lo_hex
            assert key_hex_matches(prev_state_kv["first_excluded_key_hex"],
                                   man["boundary"], "first_included_key")
            assert key_hex_matches(prev_state_kv["last_included_key_hex"],
                                   man["boundary"], "last_excluded_left_key")
            assert prev_state_kv["last_included_type"] == str(man["boundary"]["last_excluded_left_type"])
            assert prev_state_kv["last_included_off"] == str(man["boundary"]["last_excluded_left_off"])
            assert man["entry"]["prev_magic"] == "XSBANDB2" and man["entry"]["prev_version"] == 2
            assert man["entry"]["carry_in_consumed"] is True
            assert man["entry"]["carry_in_row_base"] == man["row_base"]
            assert man["entry"]["carry_in_run_base"] == man["run_base"]
            assert man["entry"]["carry_in_n"] == n_rows
        # emit local rows
        rows, el, rss, rc_emit = emit_local(f"{i}", i, lo_hex, hi_hex, sel_path, emit_dirs[i],
                                            prev_state, prev_carry)
        assert len(rows) == int(man["rows"]) * 12, (i, len(rows), man["rows"])
        row_sha = sha(rows)
        local_row_hashes.append(row_sha)
        local_total_hasher.update(rows)
        local_rows_total += int(man["rows"])
        last_p, _, tag = struct.unpack("<III", rows[-12:])
        last_pos = last_p | (((tag >> 9) & 2047) << 32)
        first_p, _, ftag = struct.unpack("<III", rows[:12])
        first_pos = first_p | (((ftag >> 9) & 2047) << 32)
        # group writer
        rc = run_writer(f"{i}", rows, int(man["row_base"]), int(man["row_end"]),
                        art_dirs[i], man["exit"]["end_boundary"], carry_in=prev_carry)
        assert int(rc["next_row"]) == int(man["row_end"]), (i, rc["next_row"], man["row_end"])
        assert int(rc["row_base"]) == int(man["row_base"]), (i, rc["row_base"], man["row_base"])
        carry_info = parse_carry(art_dirs[i] / "carry")
        assert carry_info["prev"] == last_pos, (i, carry_info["prev"], last_pos)
        assert carry_info["row_base"] == int(man["row_end"])
        assert carry_info["n"] == n_rows
        # carry check on this band's exit carry
        cc = carry_check(f"{i}", state_paths[i], art_dirs[i] / "carry", "out")
        # runs / partial block boundary accounting
        runs_i = int(rc["runs"])
        # chi-only production chunk writer chain
        chi_only_chunks_ok = None
        if not a.skip_chi_only:
            chi_prev = chi_dirs[i - 1] / "carry" if i > 0 else None
            run_writer(f"{i}-chi", rows, int(man["row_base"]), int(man["row_end"]),
                       chi_dirs[i], man["exit"]["end_boundary"], carry_in=chi_prev, chi_only=True)
            conv = convert_chi(art_dirs[i] / "chi", work / f"conv-raw-{i}.chi")
            chunks_i = (chi_dirs[i] / "chi").read_bytes()
            assert chunks_i == conv, f"band {i} production chi chunks differ from canonical conversion"
            chi_only_chunks_ok = True
        # stream-context tail-v2 partial
        ctx_env = dict(env_ctx, XSA_CTX_ROWS=f"{man['row_base']}:{man['row_end']}")
        cmd = [a.xsa, "stream-context", raw, docs_map]
        rec(cmd)
        p = run(cmd, ctx_env, inp=rows, timeout=a.timeout)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        assert p.stdout[:8] == b"XSAFRGT2" and len(p.stdout) > 16
        tail_paths[i].write_bytes(p.stdout)
        # forced-fresh refusal at the first continued boundary
        if (not continued_boundary_tested and man["exit"]["end_boundary"] == "continue"
                and i + 1 < B):
            bad_dir = work / f"art-{i}-forced-fresh"
            bad_rc = run_writer(f"{i}-forced-fresh", rows, int(man["row_base"]),
                                int(man["row_end"]), bad_dir, "fresh", carry_in=prev_carry)
            bp = carry_check(f"{i}-forced-fresh", state_paths[i], bad_dir / "carry", "out",
                             expect_ok=False)
            txt = bp.stderr.decode(errors="replace")
            ok = bp.returncode == 75 and "end_boundary continue" in txt
            summary["refusals"].append({"name": "forced-fresh-continued-carry-check",
                                        "rc": bp.returncode, "named": ok,
                                        "excerpt": txt.strip().splitlines()[-1] if txt.strip() else ""})
            assert ok, txt[-2000:]
            forced_fresh_carry = bad_dir / "carry"
            forced_fresh_state = state_paths[i]
            forced_fresh_next_band = i + 1
            continued_boundary_tested = True
        local_bands.append({
            "index": i, "lo_hex": lo_hex, "hi_hex": hi_hex,
            "row_base": man["row_base"], "row_end": man["row_end"], "rows": man["rows"],
            "descriptor_count": man["descriptor_count"], "descriptor_rows": man["descriptor_rows"],
            "type_count": man["type_count"], "rank_count": man["rank_count"],
            "run_base": man["run_base"], "end_boundary": man["exit"]["end_boundary"],
            "first_descriptor_row_pred": man["exit"]["first_descriptor_row_pred"],
            "last_row_pred": man["exit"]["last_row_pred"],
            "next_first_pred": man["exit"]["next_first_pred"],
            "row_sha256": row_sha, "first_row_pos": first_pos, "last_row_pos": last_pos,
            "emit": el, "emit_maxrss_kb": rss, "carry": rc,
            "rank_cache_manifest": man_cache, "rank_cache_emit": rc_emit,
            "carry_file": carry_info,
            "carry_check": cc,
            "runs": runs_i, "runs_mod_1024": runs_i % 1024,
            "chi_raw_bytes": (art_dirs[i] / "chi").stat().st_size,
            "chi_only_chunks_verified": chi_only_chunks_ok,
            "chi_chunks_bytes": (chi_dirs[i] / "chi").stat().st_size if not a.skip_chi_only else None,
            "tail_bytes": len(p.stdout),
            "group_bytes": (art_dirs[i] / "group").stat().st_size,
        })
        local_total_runs = int(rc["run_base"])
        del rows

    # closure / coverage checks over the whole partition
    assert local_rows_total == n_rows, (local_rows_total, n_rows)
    assert local_bands[-1]["row_end"] == n_rows
    assert local_bands[-1]["end_boundary"] == "terminal"
    assert local_bands[-1]["carry_file"]["row_base"] == n_rows
    assert local_total_runs == local_bands[-1]["carry_file"]["run_base"]
    for i in range(1, B):
        assert local_bands[i]["row_base"] == local_bands[i - 1]["row_end"]
        assert local_bands[i]["run_base"] == local_bands[i - 1]["carry_file"]["run_base"]
        assert local_bands[i]["carry_file"]["run_base"] > local_bands[i - 1]["carry_file"]["run_base"]
        assert local_bands[i - 1]["end_boundary"] in ("fresh", "continue", "terminal")
        if local_bands[i - 1]["end_boundary"] == "terminal":
            raise AssertionError("terminal boundary before the last band")
    summary["coverage"] = {
        "rows_total": local_rows_total, "n_plus_one": n_rows,
        "run_total": local_total_runs,
        "row_gaps_or_overlaps": False,
        "continued_boundaries": sum(1 for b in local_bands if b["end_boundary"] == "continue"),
        "fresh_boundaries": sum(1 for b in local_bands if b["end_boundary"] == "fresh"),
        "terminal_boundaries": sum(1 for b in local_bands if b["end_boundary"] == "terminal"),
        "partial_m1_boundary_blocks": sum(1 for b in local_bands[:-1] if b["runs_mod_1024"] != 0),
    }
    summary["local_bands"] = local_bands
    summary["local_total_row_sha256"] = local_total_hasher.hexdigest()
    assert summary["coverage"]["continued_boundaries"] + summary["coverage"]["fresh_boundaries"] == B - 1

    # forced-fresh next-band refusal (carry open disagrees with previous end_boundary)
    if forced_fresh_next_band is not None:
        j = forced_fresh_next_band
        b = bands[j]
        p = lab_manifest("forced-fresh-next", j, b["lo_hex"], b["hi_hex"],
                         sel_dir / f"selection-{j}.bin", forced_fresh_state,
                         forced_fresh_carry, probe=True, expect_ok=False)
        txt = p.stderr.decode(errors="replace")
        ok = p.returncode == 75 and ("carry open=" in txt or "disagrees with previous end_boundary" in txt)
        summary["refusals"].append({"name": "forced-fresh-next-manifest", "rc": p.returncode,
                                    "named": ok, "excerpt": txt.strip().splitlines()[-1] if txt.strip() else ""})
        assert ok, txt[-2000:]

    # ---- continued-boundary probe (known mid-run boundary from W29) ----
    cont_split = "0a10" if a.profile == "100m" else "0920"
    cont_hi = "0a20" if a.profile == "100m" else "0940"
    cdir = work / "continue-probe"
    cdir.mkdir(parents=True, exist_ok=True)
    manA = cdir / "manifest-a.json"; stateA = cdir / "state-a.txt"
    cmd = [lab, "manifest", raw, columns, cont_split, "--out", manA, "--state-out", stateA]
    rec(cmd)
    p = run(cmd, env_lab, timeout=a.timeout)
    log_ev("continue-manifest-a.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    mA = json.loads(manA.read_text())
    assert mA["exit"]["end_boundary"] == "continue", mA["exit"]
    rowsA, elA, _, _ = emit_local("continue-a", 0, "", cont_split, None, cdir / "emit-a")
    assert len(rowsA) == int(mA["rows"]) * 12
    rcA = run_writer("continue-a", rowsA, 0, int(mA["row_end"]), cdir / "art-a",
                     "continue", carry_in=None)
    cA = parse_carry(cdir / "art-a" / "carry")
    assert cA["open"] == 1 and cA["boundary_fresh"] == 0
    ccA = carry_check("continue-a", stateA, cdir / "art-a" / "carry", "out")
    # forcing fresh at this continued boundary must be refused twice
    run_writer("continue-a-forced-fresh", rowsA, 0, int(mA["row_end"]),
               cdir / "art-a-ff", "fresh", carry_in=None)
    pff = carry_check("continue-a-forced-fresh", stateA, cdir / "art-a-ff" / "carry",
                      "out", expect_ok=False)
    txt = pff.stderr.decode(errors="replace")
    ok = pff.returncode == 75 and "end_boundary continue" in txt
    summary["refusals"].append({"name": "continue-probe-forced-fresh-carry-check",
                                "rc": pff.returncode, "named": ok,
                                "excerpt": txt.strip().splitlines()[-1] if txt.strip() else ""})
    assert ok, txt[-2000:]
    manB = cdir / "manifest-b.json"; stateB = cdir / "state-b.txt"
    cmd = [lab, "manifest", raw, columns, cont_hi, "--key-lo", cont_split,
           "--prev-state", stateA, "--carry-in", cdir / "art-a" / "carry",
           "--out", manB, "--state-out", stateB]
    rec(cmd)
    p = run(cmd, env_lab, timeout=a.timeout)
    log_ev("continue-manifest-b.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    mB = json.loads(manB.read_text())
    assert mB["row_base"] == mA["row_end"] and mB["run_base"] == cA["run_base"]
    assert mB["entry"]["carry_in_open"] is True
    pff2 = lab_manifest("continue-b-forced-fresh", 1, cont_split, cont_hi, None,
                        stateA, cdir / "art-a-ff" / "carry", probe=True, expect_ok=False)
    txt = pff2.stderr.decode(errors="replace")
    ok = pff2.returncode == 75 and ("carry open=" in txt or
                                    "disagrees with previous end_boundary" in txt)
    summary["refusals"].append({"name": "continue-probe-forced-fresh-next-manifest",
                                "rc": pff2.returncode, "named": ok,
                                "excerpt": txt.strip().splitlines()[-1] if txt.strip() else ""})
    assert ok, txt[-2000:]
    summary["continue_probe"] = {
        "split_hex": cont_split, "hi_hex": cont_hi,
        "band_a_rows": mA["rows"], "band_a_end_boundary": mA["exit"]["end_boundary"],
        "carry_a_open": cA["open"], "carry_a_boundary_fresh": cA["boundary_fresh"],
        "carry_a_run_base": cA["run_base"],
        "band_b_row_base": mB["row_base"], "band_b_run_base": mB["run_base"],
        "band_b_entry_carry_open": mB["entry"]["carry_in_open"],
        "band_b_end_boundary": mB["exit"]["end_boundary"],
        "forced_fresh_refused_twice": True,
        "emit_a": elA, "carry_check": ccA,
    }
    del rowsA

    # ---- W30 selector parity on sample/all bands ----
    if a.w30_parity_bands != "none":
        if a.w30_parity_bands == "all":
            idxs = list(range(B))
        else:
            min_i = min(range(B), key=lambda i: int(bands[i]["planned_rows"]))
            idxs = sorted(set([0, min_i, B - 1]))
        parity = []
        col_total_bytes = (columns / "vocab").stat().st_size + (columns / "phrases.ref").stat().st_size
        # dispatch-mode exactness on the W30-proven narrow prefix [empty,0a)
        cmd = [srdir_lab, "select", columns, dir_path, "", "0a"]
        rec(cmd)
        p = run(cmd, env_srdir, timeout=a.timeout)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        st0 = find_line(p.stderr.decode(errors="replace"), "SRDIR_SELECT")
        pref_man = work / "w30prefix-manifest.json"
        cmd = [lab, "manifest", raw, columns, "0a", "--probe", "--out", pref_man]
        rec(cmd)
        p = run(cmd, env_lab, timeout=a.timeout)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        pm = json.loads(pref_man.read_text())
        pref_checks = {
            "descriptors": int(st0["descriptors"]) == pm["descriptor_count"],
            "rows": int(st0["rows"]) == pm["descriptor_rows"],
            "type_count": int(st0["type_count"]) == pm["type_count"],
            "type_lo": int(st0["type_lo"]) == pm["type_lo"],
            "type_hi": int(st0["type_hi"]) == pm["type_hi"],
            "rank_lo": int(st0["rank_lo"]) == pm["rank_lo"],
            "rank_hi": int(st0["rank_hi"]) == pm["rank_hi"],
            "rank_count": int(st0["rank_count"]) == pm["rank_count"],
            "last_included_key_hex": st0["last_included_key_hex"] == pm["boundary"]["last_included_key_hex"],
        }
        assert all(pref_checks.values()) and st0["mode"] == "dispatch", (pref_checks, st0["mode"])
        summary["w30_dispatch_prefix_parity"] = {
            "interval": ["", "0a"], "mode": st0["mode"], "checks": pref_checks,
            "descriptors": int(st0["descriptors"]), "rows": int(st0["rows"]),
            "total_col_bytes": int(st0["total_col_bytes"]),
        }
        for i in idxs:
            b = bands[i]
            cmd = [srdir_lab, "select", columns, dir_path, b["lo_hex"], b["hi_hex"]]
            rec(cmd)
            p = run(cmd, env_srdir, timeout=a.timeout)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
            st = find_line(p.stderr.decode(errors="replace"), "SRDIR_SELECT")
            man = json.loads(man_paths[i].read_text())
            checks = {
                "descriptors": int(st["descriptors"]) == man["descriptor_count"],
                "rows": int(st["rows"]) == man["descriptor_rows"],
                "type_count": int(st["type_count"]) == man["type_count"],
                "type_lo": int(st["type_lo"]) == man["type_lo"],
                "type_hi": int(st["type_hi"]) == man["type_hi"],
                "rank_lo": int(st["rank_lo"]) == man["rank_lo"],
                "rank_hi": int(st["rank_hi"]) == man["rank_hi"],
                "rank_count": int(st["rank_count"]) == man["rank_count"],
                "last_included_key_hex": st["last_included_key_hex"] == man["boundary"]["last_included_key_hex"],
            }
            assert all(checks.values()), (i, checks, st, man["boundary"]["last_included_key_hex"])
            parity.append({"band": i, "mode": st["mode"], "checks": checks,
                           "broad_fallback": st.get("broad_fallback"),
                           "col_bytes_ratio": int(st["total_col_bytes"]) / max(1, col_total_bytes)})
        summary["w30_selector_parity"] = parity

    # ---- global full-corpus oracle pass: rows hash + single-group writer + tail ----
    n_bands = B
    band_bytes = [int(b["rows"]) * 12 for b in local_bands]
    oracle_dir = work / "oracle"
    oracle_dir.mkdir(parents=True, exist_ok=True)
    (oracle_dir / "scratch").mkdir(exist_ok=True)
    gwork = work / "global_work"
    gwork.mkdir(parents=True, exist_ok=True)
    oracle_rows_hashes = []
    oracle_total_hasher = hashlib.sha256()
    oracle_bytes_seen = 0
    oracle_tail_path = work / "oracle-tail.bin"
    eg_rss_file = work / "rss-emit-global.txt"
    ow_rss_file = work / "rss-oracle-writer.txt"
    eg_err = open(work / "emit-global.stderr", "wb")
    ow_err = open(work / "oracle-writer.stderr", "wb")
    ctx_err = open(work / "oracle-context.stderr", "wb")
    ctx_out_f = open(oracle_tail_path, "wb")
    eg_cmd = ["/usr/bin/time", "-f", "MAXRSS_KB=%M", "-o", str(eg_rss_file),
              lab, "emit-global", raw, columns, "0a", str(n_rows),
              "--workers", str(workers), "--grant", str(grant), "--work", gwork]
    rec(eg_cmd)
    eg = sp.Popen(eg_cmd, stdout=sp.PIPE, stderr=eg_err, env=env_lab)
    ow_cmd = [a.xsa_finish, "--from-rows", hist, oracle_dir / "scratch", oracle_dir / "group",
              "--rows", f"0:{n_rows}", "--carry-out", oracle_dir / "carry",
              "--chi-fragment", oracle_dir / "chi"]
    rec(ow_cmd)
    ow = sp.Popen(list(map(str, ow_cmd)), stdin=sp.PIPE, stdout=sp.DEVNULL,
                  stderr=ow_err, env=env_finish)
    ctx_cmd = [a.xsa, "stream-context", raw, docs_map]
    rec(ctx_cmd)
    ctx_env = dict(env_ctx, XSA_CTX_ROWS=f"0:{n_rows}")
    ctx = sp.Popen(list(map(str, ctx_cmd)), stdin=sp.PIPE, stdout=ctx_out_f,
                   stderr=ctx_err, env=ctx_env)
    band_hashers = [hashlib.sha256() for _ in range(n_bands)]
    bi = 0
    remaining = band_bytes[0]
    try:
        while True:
            chunk = eg.stdout.read(1 << 20)
            if not chunk:
                break
            oracle_total_hasher.update(chunk)
            oracle_bytes_seen += len(chunk)
            view = chunk
            while view:
                take = min(remaining, len(view))
                band_hashers[bi].update(view[:take])
                view = view[take:]
                remaining -= take
                if remaining == 0:
                    bi += 1
                    remaining = band_bytes[bi] if bi < n_bands else 0
            ow.stdin.write(chunk)
            ctx.stdin.write(chunk)
    finally:
        if ow.stdin:
            ow.stdin.close()
        if ctx.stdin:
            ctx.stdin.close()
    eg_rc = eg.wait(); ow_rc = ow.wait(); ctx_rc = ctx.wait()
    eg_err.close(); ow_err.close(); ctx_err.close(); ctx_out_f.close()
    assert eg_rc == 0, Path(work / "emit-global.stderr").read_text(errors="replace")[-4000:]
    assert ow_rc == 0, Path(work / "oracle-writer.stderr").read_text(errors="replace")[-4000:]
    assert ctx_rc == 0, Path(work / "oracle-context.stderr").read_text(errors="replace")[-4000:]
    oracle_rows_hashes = [h.hexdigest() for h in band_hashers]
    assert bi == n_bands and oracle_bytes_seen == n_rows * 12, (bi, oracle_bytes_seen, n_rows * 12)
    assert local_row_hashes == oracle_rows_hashes, "local band row streams differ from global oracle slices"
    assert oracle_total_hasher.hexdigest() == summary["local_total_row_sha256"]
    eg_line = find_line(Path(work / "emit-global.stderr").read_text(errors="replace"),
                        "SUPERBAND_EMIT_GLOBAL")
    ow_line = find_line(Path(work / "oracle-writer.stderr").read_text(errors="replace"),
                        "XSA_FINISH_ROW_CARRY")
    eg_rss = int([l.split("=")[1] for l in eg_rss_file.read_text().splitlines()
                  if l.startswith("MAXRSS_KB=")][-1])
    summary["oracle"] = {
        "emit_global": eg_line, "emit_global_maxrss_kb": eg_rss,
        "writer": ow_line, "band_row_hashes_equal": True,
        "total_row_sha256": oracle_total_hasher.hexdigest(),
        "chi_raw_bytes": (oracle_dir / "chi").stat().st_size,
        "group_bytes": (oracle_dir / "group").stat().st_size,
        "tail_bytes": oracle_tail_path.stat().st_size if oracle_tail_path.exists() else 0,
    }
    log_ev("emit-global.stderr", Path(work / "emit-global.stderr").read_bytes())
    log_ev("oracle-writer.stderr", Path(work / "oracle-writer.stderr").read_bytes())
    log_ev("oracle-context.stderr", Path(work / "oracle-context.stderr").read_bytes())

    # ---- N-way exact group stitch and comparison vs single-group oracle ----
    groups_arg = [art_dirs[i] / "group" for i in range(B)]
    combined_group = work / "combined.group"
    combined_emptycarry = work / "combined.emptycarry"
    final_local_carry = art_dirs[-1] / "carry"
    cmd = [lab_full, "stitch-groups", combined_group, *groups_arg,
           "--carry-final", final_local_carry, "--rows", n_rows,
           "--carry-out", combined_emptycarry]
    rec(cmd)
    p = run(cmd, env_full, timeout=a.timeout)
    log_ev("stitch-groups.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    stitch_line = find_line(p.stderr.decode(errors="replace"), "XSB_STITCH")
    local_members = parse_sxi2_members(combined_group)
    oracle_members = parse_sxi2_members(oracle_dir / "group")
    member_cmp = {}
    for mid in STITCH_MEMBERS:
        lm = local_members["members"][mid]
        om = oracle_members["members"][mid]
        eq = lm["payload"] == om["payload"] and lm["count"] == om["count"]
        assert eq, f"stitched m{mid} differs from single-group oracle"
        member_cmp[f"m{mid}"] = {"bytes": lm["bytes"], "count": lm["count"],
                                 "sha256": lm["sha256"], "oracle_equals": True}
    # final carry state fields vs oracle single-group carry (fix lists intentionally differ)
    lc = parse_carry(final_local_carry)
    oc = parse_carry(oracle_dir / "carry")
    carry_fields = ["n", "row_base", "run_base", "prev", "open", "c", "len", "h", "t",
                    "top", "interior", "idx_row", "boundary_fresh"]
    carry_mismatch = [f for f in carry_fields if lc[f] != oc[f]]
    assert not carry_mismatch, carry_mismatch
    summary["stitch"] = {
        "line": stitch_line, "members": member_cmp,
        "oracle_members": {f"m{mid}": {"bytes": oracle_members["members"][mid]["bytes"],
                                       "count": oracle_members["members"][mid]["count"],
                                       "sha256": oracle_members["members"][mid]["sha256"]}
                           for mid in STITCH_MEMBERS},
        "final_carry_fields_equal": True,
        "final_carry_fixes": lc["fixes"], "oracle_fixes": oc["fixes"],
    }

    # ---- chi raw union, chunk conversion, production chi-only chunks ----
    local_chi = work / "local.chi"
    with open(local_chi, "wb") as out:
        for b in local_bands:
            with open(art_dirs[b["index"]] / "chi", "rb") as f:
                shutil.copyfileobj(f, out, 1 << 20)
    oracle_chi = oracle_dir / "chi"
    la = np.fromfile(local_chi, dtype="<u8")
    oa = np.fromfile(oracle_chi, dtype="<u8")
    order_equal = bool(la.size == oa.size and np.array_equal(la, oa))
    multiset_equal = bool(la.size == oa.size and np.array_equal(np.sort(la), np.sort(oa)))
    assert multiset_equal, "chi witness multiset union differs from oracle"
    conv_local = work / "local.chunks"
    conv_oracle = work / "oracle.chunks"
    cl = convert_chi(local_chi, conv_local)
    co = convert_chi(oracle_chi, conv_oracle)
    assert cl == co, "compressed chi chunk union differs from oracle"
    # per-band production chi-only chunk files already compared to convert(raw_i)
    summary["chi"] = {
        "raw_entries_local": int(la.size), "raw_entries_oracle": int(oa.size),
        "raw_local_bytes": local_chi.stat().st_size,
        "raw_oracle_bytes": oracle_chi.stat().st_size,
        "raw_order_equals": order_equal, "raw_multiset_equals": multiset_equal,
        "raw_union_sha256": sha_file(local_chi),
        "sorted_multiset_sha256": sha(np.sort(la).astype("<u8").tobytes()),
        "chunks_local_bytes": len(cl), "chunks_oracle_bytes": len(co),
        "chunks_sha256": sha(cl), "chunks_union_equals_oracle": True,
        "per_band_production_chunks_equal_convert": (not a.skip_chi_only),
    }
    del la, oa

    # ---- tail-v2 fold: per-band partials == oracle single partial trailer ----
    folded_local = work / "folded.local.trailer"
    folded_oracle = work / "folded.oracle.trailer"
    cmd = [a.xsa, "range-fold", "--map", docs_map, "--text-len", str(raw_size),
           folded_local, *tail_paths]
    rec(cmd)
    p = run(cmd, env_base, timeout=a.timeout)
    log_ev("range-fold-local.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    cmd = [a.xsa, "range-fold", "--map", docs_map, "--text-len", str(raw_size),
           folded_oracle, oracle_tail_path]
    rec(cmd)
    p = run(cmd, env_base, timeout=a.timeout)
    log_ev("range-fold-oracle.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    fl = folded_local.read_bytes(); fo = folded_oracle.read_bytes()
    assert fl == fo, "folded per-band tail-v2 trailer differs from oracle"
    summary["tail"] = {
        "partial_bytes_sum": sum(b["tail_bytes"] for b in local_bands),
        "oracle_partial_bytes": oracle_tail_path.stat().st_size,
        "folded_bytes": len(fl), "folded_sha256": sha(fl),
        "folded_equals_oracle": True,
    }

    # ---- canonical container assembly via production --assemble ----
    final_index = work / "final.index"
    for stale in (final_index, Path(str(final_index) + ".partial")):
        if stale.exists():
            stale.unlink()
    chi_union = work / "chi-union"
    cmd = [a.xsa_finish, "--assemble", final_index, combined_group,
           "--carry", combined_emptycarry, "--chi", local_chi,
           "--chi-union", chi_union, "--trailer", folded_local, "--grant", str(grant)]
    rec(cmd)
    p = run(cmd, env_base, timeout=a.timeout)
    log_ev("assemble.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    assemble_line = find_line(p.stderr.decode(errors="replace"), "XSA_ASSEMBLE")
    final_sha = sha_file(final_index)
    final_bytes = final_index.stat().st_size
    assert final_sha == expected_pin, (final_sha, expected_pin)
    assert final_bytes == expected_bytes, (final_bytes, expected_bytes)
    final_members = parse_sxi2_members(final_index)
    assert sorted(final_members["members"]) == list(CANONICAL_MEMBERS)
    for mid in STITCH_MEMBERS:
        assert final_members["members"][mid]["payload"] == local_members["members"][mid]["payload"]
    summary["container"] = {
        "assemble_line": assemble_line,
        "sha256": final_sha, "bytes": final_bytes,
        "expected_pin": expected_pin, "expected_bytes": expected_bytes,
        "pin_exact": True,
        "members": {f"m{mid}": {"bytes": final_members["members"][mid]["bytes"],
                                "count": final_members["members"][mid]["count"],
                                "sha256": final_members["members"][mid]["sha256"]}
                    for mid in CANONICAL_MEMBERS},
        "stitched_members_equal_final": True,
    }
    # optional canonical reference comparison if present
    canonical_ref = None
    if a.profile == "100m":
        cand = Path("/tmp/range-summary-100m/assembled.index")
        if cand.exists() and sha_file(cand) == expected_pin:
            canonical_ref = str(cand)
            assert Path(cand).read_bytes() == final_index.read_bytes()
            summary["container"]["canonical_reference_cmp"] = canonical_ref

    # ---- working-set measurements ----
    def du_bytes(paths):
        total = 0
        for pth in paths:
            if pth.is_file():
                total += pth.stat().st_size
            elif pth.is_dir():
                for p in pth.rglob("*"):
                    if p.is_file():
                        total += p.stat().st_size
        return total

    local_meta = sum(int(b["emit"]["local_metadata_bytes"]) for b in local_bands)
    local_post = sum(int(b["emit"]["posting_extent"]) for b in local_bands)
    local_pages = sum(int(b["emit"]["pages_bytes"]) for b in local_bands)
    local_arena = sum(int(b["emit"]["arena_bytes"]) for b in local_bands)
    local_wall = sum(float(b["emit"]["total_s"]) for b in local_bands)
    local_view = sum(float(b["emit"]["view_s"]) for b in local_bands)
    local_rank = sum(float(b["emit"]["rank_map_s"]) for b in local_bands)
    local_route = sum(float(b["emit"]["route_s"]) for b in local_bands)
    local_expand = sum(float(b["emit"]["expand_s"]) for b in local_bands)
    carry_bytes = sum(b["carry_file"]["bytes"] for b in local_bands)
    chi_raw_sum = sum(b["chi_raw_bytes"] for b in local_bands)
    selection_bytes = int(summary["selection"]["summary"]["selection_file_bytes"])
    groups_bytes = sum(b["group_bytes"] for b in local_bands)
    tails_bytes = sum(b["tail_bytes"] for b in local_bands)
    g_view = int(eg_line["view_scratch_bytes"])
    g_post = int(eg_line["posting_extent"])
    g_wall = float(eg_line["total_s"])
    cache_agg = None
    if shared_cache_path is not None:
        cache_agg = {
            "bands": B,
            "cache_file_bytes": shared_cache_path.stat().st_size,
            "manifest_page_loads_sum": sum(int(b["rank_cache_manifest"]["page_loads"]) for b in local_bands),
            "manifest_page_bytes_sum": sum(int(b["rank_cache_manifest"]["page_bytes"]) for b in local_bands),
            "emit_page_loads_sum": sum(int(b["rank_cache_emit"]["page_loads"]) for b in local_bands),
            "emit_page_bytes_sum": sum(int(b["rank_cache_emit"]["page_bytes"]) for b in local_bands),
            "emit_hits_sum": sum(int(b["rank_cache_emit"]["hits"]) for b in local_bands),
            "emit_misses_sum": sum(int(b["rank_cache_emit"]["misses"]) for b in local_bands),
            "emit_records_cached_sum": sum(int(b["rank_cache_emit"]["records_cached"]) for b in local_bands),
            "emit_records_computed_sum": sum(int(b["rank_cache_emit"]["records_computed"]) for b in local_bands),
            "emit_groups_cached_sum": sum(int(b["rank_cache_emit"]["groups_cached"]) for b in local_bands),
            "emit_maxrss_kb_max": max((b["emit_maxrss_kb"] or 0) for b in local_bands),
            "build": summary["shared_rank_cache"]["build"],
            "verify": summary["shared_rank_cache"]["verify"],
        }
    summary["working_set"] = {
        "selection_files_bytes": selection_bytes,
        "selection_compact": bool(a.compact_selection),
        "rank_cache": cache_agg,
        "selection_dir_bytes": du_bytes([sel_dir]),
        "local_groups_bytes": groups_bytes,
        "carry_bytes_total": carry_bytes,
        "chi_raw_fragments_bytes": chi_raw_sum,
        "chi_chunks_bytes": sum((chi_dirs[i] / "chi").stat().st_size for i in range(B))
                            if not a.skip_chi_only else 0,
        "tail_partials_bytes": tails_bytes,
        "oracle_group_bytes": (oracle_dir / "group").stat().st_size,
        "oracle_chi_bytes": oracle_chi.stat().st_size,
        "combined_group_bytes": combined_group.stat().st_size,
        "final_container_bytes": final_bytes,
        "work_total_bytes_before_final": du_bytes([work]) - final_bytes,
        "local_metadata_bytes_sum": local_meta,
        "global_view_scratch_bytes": g_view,
        "metadata_ratio_vs_global_view": local_meta / max(1, g_view),
        "local_postings_bytes_sum": local_post,
        "global_posting_extent_bytes": g_post,
        "posting_ratio_vs_global": local_post / max(1, g_post),
        "local_pages_bytes_sum": local_pages,
        "local_arena_bytes_sum": local_arena,
        "local_emit_wall_s_sum": local_wall,
        "local_view_s_sum": local_view,
        "local_rank_map_s_sum": local_rank,
        "local_route_s_sum": local_route,
        "local_expand_s_sum": local_expand,
        "global_emit_wall_s": g_wall,
        "global_emit_engine_s": float(eg_line["engine_s"]),
        "global_emit_expand_s": float(eg_line["expand_s"]),
        "global_emit_maxrss_kb": eg_rss,
        "local_emit_maxrss_kb_max": max((b["emit_maxrss_kb"] or 0) for b in local_bands),
        "carry_fixes_sum": sum(b["carry_file"]["fixes"] for b in local_bands),
    }

    # ---- equal-key closure probe (2-band plan splitting at K9) ----
    if not a.no_equal_key_probe:
        K9 = "09090909097d0a0909"
        eqdir = work / "eqprobe"
        eqdir.mkdir(parents=True, exist_ok=True)
        eqplan_bin = work / "eqprobe-plan.bin"
        write_plan_bin(eqplan_bin, raw_size, int(plan["m"]), int(plan["k"]),
                       int(plan["descriptors"]), int(plan["terminal_type"]), target_rows,
                       [("", K9), (K9, "")])
        cmd = [lab_full, "select-all", raw, columns, "--plan-bin", eqplan_bin,
               "--outdir", eqdir, "--directory", dir_path,
               "--summary", eqdir / "summary.json"]
        rec(cmd)
        p = run(cmd, env_full, timeout=a.timeout)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        eq_m = []
        for k, (lo_hex, hi_hex) in enumerate([("", K9), (K9, "")]):
            mp = eqdir / f"manifest-{k}.json"
            lab_manifest(f"eq{k}", k, lo_hex, hi_hex, eqdir / f"selection-{k}.bin",
                         out_json=mp, probe=True)
            check_manifest(f"eq{k}", mp)
            eq_m.append(json.loads(mp.read_text()))
        assert eq_m[0]["boundary"]["first_excluded_key_hex"] == K9
        assert eq_m[1]["boundary"]["first_included_key_hex"] == K9
        assert eq_m[0]["boundary"]["closure_ok"] and eq_m[1]["boundary"]["closure_ok"]
        assert eq_m[0]["boundary"]["equal_split"] is False
        assert eq_m[0]["descriptor_count"] + eq_m[1]["descriptor_count"] == int(plan["descriptors"])
        assert eq_m[0]["descriptor_rows"] + eq_m[1]["descriptor_rows"] == raw_size
        assert eq_m[0]["boundary"]["last_included_key_hex"] < K9
        assert eq_m[0]["boundary"]["last_excluded_left_type"] == (1 << 64) - 1
        summary["equal_key_closure"] = {
            "boundary_key_hex": K9,
            "band0_descriptors": eq_m[0]["descriptor_count"],
            "band0_rows": eq_m[0]["descriptor_rows"],
            "band1_descriptors": eq_m[1]["descriptor_count"],
            "band1_rows": eq_m[1]["descriptor_rows"],
            "first_excluded_key_hex": eq_m[0]["boundary"]["first_excluded_key_hex"],
            "first_included_key_hex": eq_m[1]["boundary"]["first_included_key_hex"],
            "partition_descriptors": True, "partition_rows": True,
            "closure_ok": True, "equal_split": False,
        }

    # ---- tiny / empty band checks and refusal matrix ----
    if not a.no_refusals:
        # tiny prefix [empty, 01)
        tiny_man = work / "tiny-manifest.json"
        tiny_state = work / "tiny-state.txt"
        cmd = [lab, "manifest", raw, columns, "02", "--out", tiny_man, "--state-out", tiny_state]
        rec(cmd)
        p = run(cmd, env_lab, timeout=a.timeout)
        log_ev("tiny-manifest.stderr", p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        tm = json.loads(tiny_man.read_text())
        assert tm["descriptor_count"] > 0 and tm["rows"] == tm["descriptor_rows"] + 1
        tiny_dir = work / "tiny-emit"
        tiny_dir.mkdir(exist_ok=True)
        tiny_rows, tiny_el, _, _ = emit_local("tiny", 0, "", "02", None, tiny_dir)
        assert len(tiny_rows) == int(tm["rows"]) * 12
        summary["tiny_band"] = {"key_hi_hex": "02", "descriptor_count": tm["descriptor_count"],
                                "descriptor_rows": tm["descriptor_rows"], "rows": tm["rows"],
                                "emit": tiny_el}
        del tiny_rows

        # empty / reversed bounds via the W28/W29 scan manifest probe path
        for name, lo, hi, needles in [
            ("interval-empty", "0a", "0a", ["empty or reversed"]),
            ("interval-reversed", "0b", "0a", ["empty or reversed"]),
        ]:
            cmd = [lab, "manifest", raw, columns, hi, "--key-lo", lo, "--probe"]
            rec(cmd)
            p = run(cmd, env_lab, timeout=120)
            txt = p.stderr.decode(errors="replace")
            ok = p.returncode == 75 and all(n in txt for n in needles)
            summary["refusals"].append({"name": name, "rc": p.returncode, "named": ok,
                                        "excerpt": txt.strip().splitlines()[-1] if txt.strip() else ""})
            assert ok, txt[-2000:]

        # manifest version/schema/boundary mutations on band 0
        mtxt = man_paths[0].read_text()
        mj = json.loads(mtxt)
        muts = [
            ("manifest-v1", [('"magic":"XSBANDM2"', '"magic":"XSBANDM1"'),
                             (f'"version":{mj["version"]}', '"version":1')], ["XSBANDM1", "version"]),
            ("manifest-schema", [(f'"boundary_schema_version":{mj["boundary_schema_version"]}',
                                  '"boundary_schema_version":1')], ["boundary schema version 1"]),
            ("manifest-closure", [('"closure_ok":true', '"closure_ok":false')], ["not closed"]),
            ("manifest-equal-split", [('"equal_split":false', '"equal_split":true')], ["splits an equal"]),
            ("manifest-row-end", [(f'"row_end":{mj["row_end"]}', f'"row_end":{mj["row_end"] - 1}')],
             ["row_end"]),
        ]
        for name, reps, needles in muts:
            s = mtxt
            for old, new in reps:
                assert old in s, (name, old)
                s = s.replace(old, new, 1)
            badp = work / f"{name}.json"
            badp.write_text(s)
            p = check_manifest(name, badp, expect_ok=False)
            txt = p.stderr.decode(errors="replace")
            ok = p.returncode == 75 and all(n in txt for n in needles)
            summary["refusals"].append({"name": name, "rc": p.returncode, "named": ok,
                                        "excerpt": txt.strip().splitlines()[-1] if txt.strip() else ""})
            assert ok, (name, txt[-2000:])

        # state magic/version/adjacency/row-continuity/terminal-seed refusals
        stxt = state_paths[0].read_text()
        st_kv = dict(l.split("=", 1) for l in stxt.splitlines() if l)
        b1 = bands[1]
        state_muts = [
            ("state-magic", [("magic=XSBANDB2", "magic=XSBANDB1"), ("version=2", "version=1")],
             ["XSBANDB1", "version 1"]),
            ("state-version", [("version=2", "version=3")], ["version 3"]),
            ("state-adjacency", [(f"key_hi_hex={st_kv['key_hi_hex']}", "key_hi_hex=0800")],
             ["not adjacent"]),
            ("state-row-continuity", [(f"rows={st_kv['rows']}", f"rows={int(st_kv['rows']) - 1}")],
             ["does not end at this row_base"]),
        ]
        for name, reps, needles in state_muts:
            s = stxt
            for old, new in reps:
                assert old in s, (name, old)
                s = s.replace(old, new, 1)
            badp = work / f"{name}.txt"
            badp.write_text(s)
            p = lab_manifest(name, 1, b1["lo_hex"], b1["hi_hex"],
                             sel_dir / "selection-1.bin", badp, art_dirs[0] / "carry",
                             probe=True, expect_ok=False)
            txt = p.stderr.decode(errors="replace")
            ok = p.returncode == 75 and all(n in txt for n in needles)
            summary["refusals"].append({"name": name, "rc": p.returncode, "named": ok,
                                        "excerpt": txt.strip().splitlines()[-1] if txt.strip() else ""})
            assert ok, (name, txt[-2000:])

        # terminal state cannot seed a middle superband
        bad_state = work / "terminal-seed-state.txt"
        s = stxt
        s = s.replace(f"key_hi_hex={st_kv['key_hi_hex']}", f"key_hi_hex={b1['lo_hex']}")
        s = s.replace("end_boundary=fresh", "end_boundary=terminal")
        s = s.replace("end_boundary=continue", "end_boundary=terminal")
        # keep adjacency fields consistent enough; load_state refuses terminal before adjacency checks
        bad_state.write_text(s)
        p = lab_manifest("terminal-seed2", 1, b1["lo_hex"], b1["hi_hex"],
                         sel_dir / "selection-1.bin", bad_state, art_dirs[0] / "carry",
                         probe=True, expect_ok=False)
        txt = p.stderr.decode(errors="replace")
        ok = p.returncode == 75 and "terminal/pending states cannot seed" in txt
        summary["refusals"].append({"name": "state-terminal-seed", "rc": p.returncode, "named": ok,
                                    "excerpt": txt.strip().splitlines()[-1] if txt.strip() else ""})
        assert ok, txt[-2000:]

        # selection magic/version corruption
        sel0 = (sel_dir / "selection-0.bin").read_bytes()
        for name, repl, needles in [
            ("selection-magic", (b"XSBANDS1", b"XSBANDS9"), ["XSBANDS9", "selection magic", "XSBANDS1"]),
            ("selection-version", None, ["selection version 2"]),
        ]:
            badsel = work / f"{name}.bin"
            if repl:
                b = bytearray(sel0); b[:8] = repl[1]; badsel.write_bytes(bytes(b))
            else:
                b = bytearray(sel0); struct.pack_into("<Q", b, 8, 2); badsel.write_bytes(bytes(b))
            p = lab_manifest(name, 0, bands[0]["lo_hex"], bands[0]["hi_hex"], badsel,
                             probe=True, expect_ok=False)
            txt = p.stderr.decode(errors="replace")
            ok = p.returncode == 75 and all(n in txt for n in needles)
            summary["refusals"].append({"name": name, "rc": p.returncode, "named": ok,
                                        "excerpt": txt.strip().splitlines()[-1] if txt.strip() else ""})
            assert ok, (name, txt[-2000:])

        # carry corruption refusals (band 0 carry)
        cbytes = (art_dirs[0] / "carry").read_bytes()
        for name, off, val, needles in [
            ("carry-ledger", 0, 0x314744454C574F52, ["ROWLEDG1"]),
            ("carry-version", 8, 3, ["version 3"]),
            ("carry-magic", 0, 0xDEADBEEF, ["magic 3735928559"]),
            ("carry-row-base", 24, int(json.loads(man_paths[0].read_text())["row_end"]) + 1, ["row_base"]),
            ("carry-code", 56, 999, ["code"]),
        ]:
            b = bytearray(cbytes)
            b[off:off + 8] = struct.pack("<Q", val)
            badc = work / f"{name}.carry"
            badc.write_bytes(bytes(b))
            p = carry_check(name, state_paths[0], badc, "out", expect_ok=False)
            txt = p.stderr.decode(errors="replace")
            ok = p.returncode == 75 and all(n in txt for n in needles)
            summary["refusals"].append({"name": name, "rc": p.returncode, "named": ok,
                                        "excerpt": txt.strip().splitlines()[-1] if txt.strip() else ""})
            assert ok, (name, txt[-2000:])

        # corrupt m1 block directory in a stitched group refusal
        g0 = art_dirs[0] / "group"
        gb = bytearray(g0.read_bytes())
        # find m1 directory offset from container directory
        count, hs = struct.unpack_from("<II", gb, 32)
        dir_at = len(gb) - 40 * count
        m1off, m1bytes, m1cnt = struct.unpack_from("<QQQ", gb, dir_at + 8)
        nblocks = (m1cnt + 1023) // 1024
        # corrupt last block directory payload offset
        struct.pack_into("<Q", gb, m1off + m1bytes - 16 * nblocks, 123456789)
        badg = work / "bad-m1-group"
        badg.write_bytes(bytes(gb))
        cmd = [lab_full, "stitch-groups", work / "bad-stitch.group", badg,
               "--carry-final", art_dirs[0] / "carry", "--rows", n_rows,
               "--last-row", int(json.loads(man_paths[0].read_text())["row_end"]), "--partial"]
        rec(cmd)
        p = run(cmd, env_full, timeout=a.timeout)
        txt = p.stderr.decode(errors="replace")
        ok = p.returncode != 0 and ("m1 block" in txt or "m1" in txt or "XSB_FULL_LAB_ERROR" in txt)
        summary["refusals"].append({"name": "stitch-m1-corrupt-directory", "rc": p.returncode,
                                    "named": ok,
                                    "excerpt": txt.strip().splitlines()[-1] if txt.strip() else ""})
        assert ok, p.stderr[-2000:]

        # ROWLEDG1 final carry refusal in the stitch parser
        bfc = bytearray(final_local_carry.read_bytes())
        bfc[0:8] = struct.pack("<Q", 0x314744454C574F52)
        badfc = work / "bad-final-carry"
        badfc.write_bytes(bytes(bfc))
        cmd = [lab_full, "stitch-groups", work / "bad-stitch2.group", *groups_arg,
               "--carry-final", badfc, "--rows", n_rows]
        rec(cmd)
        p = run(cmd, env_full, timeout=a.timeout)
        txt = p.stderr.decode(errors="replace")
        ok = p.returncode == 75 and "ROWLEDG1" in txt
        summary["refusals"].append({"name": "stitch-final-carry-ledger", "rc": p.returncode,
                                    "named": ok,
                                    "excerpt": txt.strip().splitlines()[-1] if txt.strip() else ""})
        assert ok, txt[-2000:]

    # ---- forbidden spool audit ----
    badspool = []
    for base in ([work, ev] if ev else [work]):
        for pat in FORBIDDEN:
            badspool.extend(str(p) for p in base.rglob(pat))
    assert not badspool, f"forbidden spool artifacts: {badspool[:5]}"
    summary["forbidden_spools"] = []

    summary["commands"] = commands
    summary["result"] = "LEXICAL_SUPERBAND_FULL_GATE_PASS"
    log_ev("commands.txt", "\n".join(commands) + "\n")
    if ev:
        (ev / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        (ev / "refusals.txt").write_text("\n".join(
            f"{r['name']} rc={r['rc']} named={r['named']} :: {r.get('excerpt', '')}"
            for r in summary["refusals"]) + "\n")
    print("LEXICAL_SUPERBAND_FULL_GATE_PASS "
          f"profile={a.profile} bands={B} rows={local_rows_total} runs={local_total_runs} "
          f"row_oracle_equal=1 stitch_members=7/7 chi_union=1 tail_fold=1 "
          f"container_pin={final_sha[:16]} bytes={final_bytes} "
          f"refusals={len(summary['refusals'])} forbidden_spools=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
