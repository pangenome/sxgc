#!/usr/bin/env python3
"""Private W29 middle lexical-superband gate (carry, end-boundary, m1 stitch).

Proves two adjacent lexical superbands over the real fixtures:
  * the prefix superband and a middle [key_lo,key_hi) superband consume the
    previous superband's exact boundary/state and produce an exact exit state;
  * a fresh internal boundary and a continued (mid-run) internal boundary;
  * the concatenated local row stream equals the global View/Route/Emit oracle
    rows for the combined interval;
  * production group members m1/m4/m7/m10/m11/m12/m13 from the per-superband
    writers stitch exactly to the single combined oracle group, including a
    canonical m1 block cut across the key boundary and m13 cross-group repairs;
  * chi witness fragments, compressed chi chunks and tail-v2 fold exactly;
  * version/corruption/refusal checks name the incompatible magic/version;
  * no row/sideband/transport/runs spool is created.

The lab is private (`-DPFP_LEXICAL_SUPERBAND`, runtime PFP_LEXICAL_SUPERBAND=1).
No product path, default build, pin, journal v4, chi-only writer or tail-v2
contract is changed.
"""
import argparse
import array
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess as sp
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "xsa" / "tests"))
import lexical_superband_stitch as stitch  # noqa: E402

DEFAULT_INPUTS = "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs"
DEFAULT_COLUMNS = "/tmp/range-summary-100m/columns"
DEFAULT_XSA = "/tmp/w27-target-opt/release/xsa"
DEFAULT_FINISH = "/home/erikg/.cache/xsa/247450338ea4e8071eaf4e7623d7ffd9036d0481eab3f72abcbffeb2ab8e4a9d/xsa_finish"
FORBIDDEN = ("rows.*", "sideband.*", "*.transport", "*.runs")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def fields(line):
    out = {}
    for t in line.split()[1:]:
        if "=" in t:
            k, v = t.split("=", 1)
            out[k] = v
    return out


def find_line(stderr, prefix):
    lines = [s for s in stderr.splitlines() if s.startswith(prefix + " ")]
    assert lines, f"missing {prefix} line in stderr:\n{stderr[-4000:]}"
    return fields(lines[-1])


def parse_state(path):
    kv = {}
    for line in Path(path).read_text().splitlines():
        if not line:
            continue
        k, v = line.split("=", 1)
        kv[k] = v
    return kv


def run(cmd, env, inp=None, timeout=600):
    return sp.run([str(x) for x in cmd], input=inp, capture_output=True, timeout=timeout, env=env)


def row_stats(rows_bytes):
    n = len(rows_bytes) // 12
    assert n * 12 == len(rows_bytes)
    pos = array.array("I")
    lcp = array.array("I")
    pred = array.array("H")
    runs = []
    prev = None
    for p, h, t in struct.iter_unpack("<III", rows_bytes):
        pos.append(p)
        lcp.append(h)
        b = t & 511
        pred.append(b)
        if b != prev:
            runs.append([b, 1])
            prev = b
        else:
            runs[-1][1] += 1
    run_bytes = b"".join(struct.pack("<II", s, l) for s, l in runs)
    return {
        "count": n, "bytes": len(rows_bytes), "sha256": sha(rows_bytes),
        "position_sha256": sha(pos.tobytes()),
        "lcp_sha256": sha(lcp.tobytes()),
        "predecessor_sha256": sha(pred.tobytes()),
        "run_count": len(runs), "run_sequence_sha256": sha(run_bytes),
        "first_p": pos[0] if n else None, "first_lcp": lcp[0] if n else None,
        "first_pred": pred[0] if n else None,
        "last_p": pos[-1] if n else None, "last_lcp": lcp[-1] if n else None,
        "last_pred": pred[-1] if n else None,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lab", type=Path)
    ap.add_argument("--compile", action="store_true")
    ap.add_argument("--xsa", type=Path, default=Path(DEFAULT_XSA))
    ap.add_argument("--xsa-finish", type=Path, default=Path(DEFAULT_FINISH))
    ap.add_argument("--raw", type=Path, default=Path(DEFAULT_INPUTS) / "raw")
    ap.add_argument("--map", dest="docs_map", type=Path, default=Path(DEFAULT_INPUTS) / "map")
    ap.add_argument("--columns", type=Path, default=Path(DEFAULT_COLUMNS))
    ap.add_argument("--work", type=Path)
    ap.add_argument("--evidence", type=Path)
    ap.add_argument("--pair1-split", default="09")
    ap.add_argument("--pair1-hi", default="0910")
    ap.add_argument("--pair2-split", default="0a10")
    ap.add_argument("--pair2-hi", default="0a20")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--grant", type=int, default=1 << 30)
    ap.add_argument("--no-view-oracle", action="store_true")
    ap.add_argument("--no-paged", action="store_true")
    ap.add_argument("--timeout", type=int, default=1800)
    a = ap.parse_args()

    raw = a.raw
    raw_size = raw.stat().st_size
    hist = a.columns / "histogram"
    if a.work:
        work = a.work
        if work.exists():
            shutil.rmtree(work)
    else:
        work = Path("/tmp") / f"xsa-lexical-superband-middle-{os.getpid()}"
    work.mkdir(parents=True, exist_ok=True)
    ev = a.evidence
    if ev:
        ev.mkdir(parents=True, exist_ok=True)
    commands = []
    stderr_cache = {}
    summary = {
        "lane": "W29 middle lexical superband carry/end-boundary/m1 stitch",
        "schema": {"manifest_magic": "XSBANDM2", "manifest_version": 2,
                   "boundary_schema_version": 2, "state_magic": "XSBANDB2",
                   "state_version": 2, "carry_magic": "ROWGRP01", "carry_version": 2},
        "fixture": {"raw": str(raw), "raw_bytes": raw_size, "raw_sha256": None,
                    "columns": str(a.columns), "map": str(a.docs_map)},
        "pairs": {}, "refusals": [], "forbidden_spools": [],
    }

    def log_evidence(name, data):
        if ev:
            p = ev / name
            p.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(data, bytes):
                p.write_bytes(data)
            else:
                p.write_text(data)

    # ---- compile private labs ----
    lab = a.lab
    if lab is None or a.compile:
        lab = work / "lexical_superband_lab"
        cmd = ["g++", "-O2", "-std=c++20", "-fopenmp", "-pthread",
               "-DPFP_LEXICAL_SUPERBAND", "-I", ROOT / "xsa" / "runtime",
               ROOT / "xsa" / "tests" / "lexical_superband_lab.cpp", "-o", lab]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, dict(os.environ), timeout=300)
        log_evidence("compile.log", p.stdout + p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    lab = lab.resolve()
    paged_lab = work / "lexical_superband_lab_paged"
    cmd = ["g++", "-O2", "-std=c++20", "-fopenmp", "-pthread",
           "-DPFP_LEXICAL_SUPERBAND", "-DPFP_PARALLEL_ROUTE_REFINE",
           "-DPFP_PAGED_ROUTE_DIRECTORY", "-I", ROOT / "xsa" / "runtime",
           ROOT / "xsa" / "tests" / "lexical_superband_lab.cpp", "-o", paged_lab]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, dict(os.environ), timeout=300)
    log_evidence("compile-paged.log", p.stdout + p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    chi_test = work / "chi_witness_chunks_test"
    cmd = ["g++", "-std=c++17", "-O2", "-DPFP_COMPRESSED_CHI_CHUNKS",
           "-I", ROOT / "xsa" / "runtime" / "bit6",
           ROOT / "xsa" / "tests" / "chi_witness_chunks_test.cpp", "-o", chi_test]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, dict(os.environ), timeout=300)
    log_evidence("compile-chi-test.log", p.stdout + p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]

    env_base = dict(os.environ)
    for k in ("PFP_COMPRESSED_CHI_CHUNKS", "XSA_CTX_TAIL", "XSA_CTX_ROWS", "XSA_M20_LOOKUPS",
              "XSA_CTX_SIDEBAND", "XSA_CTX_SIDEBAND_FD", "PFP_LEXICAL_SUPERBAND",
              "XSA_PFP_FRAGMENT_WRITER", "PFP_PAGED_ROUTE_DIRECTORY", "PFP_PARALLEL_ROUTE_REFINE"):
        env_base.pop(k, None)
    env_lab = dict(env_base, PFP_LEXICAL_SUPERBAND="1")
    env_finish = dict(env_base, XSA_PFP_FRAGMENT_WRITER="1", XSA_SA_STRIDE="6")

    # Runtime gate refusal.
    p = run([lab, "check-manifest", str(work / "nonexistent")], env_base, timeout=30)
    assert p.returncode == 75 and b"runtime gate PFP_LEXICAL_SUPERBAND=1 required" in p.stderr, (p.returncode, p.stderr)
    summary["runtime_gate_refusal"] = {"rc": 75, "named": True}

    def lab_manifest(tag, lo_hex, hi_hex, out_json, out_state,
                     prev_state=None, carry_in=None, probe=False, expect_ok=True):
        cmd = [lab, "manifest", raw, a.columns, hi_hex]
        if lo_hex:
            cmd += ["--key-lo", lo_hex]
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
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, env_lab, timeout=a.timeout)
        log_evidence(f"{tag}.manifest.stderr", p.stderr)
        if expect_ok:
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
            j = json.loads(Path(out_json).read_text())
            norm = dict(j)
            norm["closure_ok"] = j["boundary"]["closure_ok"]
            norm["equal_split"] = j["boundary"]["equal_split"]
            norm["end_boundary"] = j["exit"]["end_boundary"]
            return norm
        return p

    def check_manifest(tag, manifest_path, state_path=None, expect_ok=True):
        cmd = [lab, "check-manifest", manifest_path]
        if state_path:
            cmd += ["--state", state_path]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, env_lab, timeout=120)
        log_evidence(f"{tag}.check-manifest.log", p.stderr)
        if expect_ok:
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        return p

    def emit_local(tag, lo_hex, hi_hex, workdir, prev_state=None, carry_in=None,
                   paged=False, expect_ok=True):
        workdir.mkdir(parents=True, exist_ok=True)
        bin_ = paged_lab if paged else lab
        cmd = [bin_, "emit-local", raw, a.columns, hi_hex]
        if lo_hex:
            cmd += ["--key-lo", lo_hex]
        if prev_state:
            cmd += ["--prev-state", prev_state]
        if carry_in:
            cmd += ["--carry-in", carry_in]
        cmd += ["--workers", str(a.workers), "--grant", str(a.grant), "--work", workdir]
        commands.append(" ".join(map(str, cmd)))
        env = dict(env_lab)
        if paged:
            env.update(PFP_PAGED_ROUTE_DIRECTORY="1", PFP_PARALLEL_ROUTE_REFINE="1")
        p = run(cmd, env, timeout=a.timeout)
        stderr_cache[tag] = p.stderr.decode(errors="replace")
        log_evidence(f"{tag}.emit-local.stderr", p.stderr)
        if expect_ok:
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
            el = find_line(p.stderr.decode(errors="replace"), "SUPERBAND_EMIT_LOCAL")
            assert "PFP_VIEW_PHASES" not in p.stderr.decode(errors="replace"), "local emit built a global View"
            return p.stdout, el
        return p

    def run_writer(tag, rows_bytes, row_base, row_end, outdir, end_boundary,
                   carry_in=None, chi_only_chunks=False, expect_ok=True):
        if outdir.exists():
            shutil.rmtree(outdir)
        (outdir / "scratch").mkdir(parents=True, exist_ok=True)
        group = "" if chi_only_chunks else str(outdir / "group")
        cmd = [a.xsa_finish, "--from-rows", hist, outdir / "scratch", group,
               "--rows", f"{row_base}:{row_end}"]
        if carry_in:
            cmd += ["--carry-in", str(carry_in)]
        cmd += ["--carry-out", outdir / "carry",
                "--chi-fragment", outdir / "chi"]
        if chi_only_chunks:
            cmd += ["--chi-only"]
        cmd += ["--end-boundary", end_boundary]
        commands.append(" ".join(map(str, cmd)))
        env = dict(env_finish)
        if chi_only_chunks:
            env["PFP_COMPRESSED_CHI_CHUNKS"] = "1"
        p = run(cmd, env, inp=rows_bytes, timeout=a.timeout)
        log_evidence(f"{tag}.writer.stderr", p.stderr)
        if expect_ok:
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
            assert (outdir / "carry").is_file() and (outdir / "chi").is_file()
            if not chi_only_chunks:
                assert (outdir / "group").is_file()
            rc = find_line(p.stderr.decode(errors="replace"), "XSA_FINISH_ROW_CARRY")
            if not chi_only_chunks:
                hdr = stitch.parse_group_carry(outdir / "carry")
                rc["carry_prev"] = str(hdr["prev"])
                rc["carry_open"] = str(int(hdr["open"]))
                rc["carry_boundary_fresh"] = str(int(hdr["boundary_fresh"]))
                rc["carry_code"] = str(hdr["c"])
                rc["carry_len"] = str(hdr["len"])
                rc["carry_idx_row"] = str(hdr["idx_row"])
                rc["carry_fixes"] = str(len(hdr["fixes"]))
            return rc
        return p

    def carry_check(tag, state_path, carry_path, role, expect_ok=True):
        cmd = [lab, "carry-check", "--state", state_path, "--carry", carry_path,
               "--role", role, "--histogram", hist]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, env_lab, timeout=120)
        log_evidence(f"{tag}.carry-check.log", p.stderr)
        if expect_ok:
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
            return find_line(p.stderr.decode(errors="replace"), "SUPERBAND_CARRY_CHECK_PASS")
        return p

    def refusal(name, p, needles):
        text = p.stderr.decode(errors="replace")
        ok = p.returncode == 75 and all(n in text for n in needles)
        summary["refusals"].append({"name": name, "rc": p.returncode, "named": ok,
                                    "excerpt": text.strip().splitlines()[-1] if text.strip() else ""})
        assert ok, (name, p.returncode, needles, text[-2000:])

    def mutate_file(src, dst, replacements):
        s = Path(src).read_text()
        for old, new in replacements:
            assert old in s, (src, old)
            s = s.replace(old, new, 1)
        Path(dst).write_text(s)
        return Path(dst)

    # ---- 1. Manifest schema + version/corruption refusals ----
    k0, k1, k1b, k2 = a.pair1_split, a.pair1_hi, a.pair2_split, a.pair2_hi
    man_a1 = work / "manifest-a1.json"; state_a1 = work / "state-a1.txt"
    man_a2 = work / "manifest-a2.json"; state_a2 = work / "state-a2.txt"
    ma1 = lab_manifest("a1", "", k0, man_a1, state_a1)
    ma2 = lab_manifest("a2", "", k1b, man_a2, state_a2)
    check_manifest("a1", man_a1, state_a1)
    check_manifest("a2", man_a2, state_a2)
    log_evidence("manifest-a1.json", man_a1.read_bytes())
    log_evidence("manifest-a2.json", man_a2.read_bytes())
    log_evidence("state-a1.txt", state_a1.read_bytes())
    log_evidence("state-a2.txt", state_a2.read_bytes())

    m1_text = man_a1.read_text()
    m1_ver = json.loads(m1_text)["version"]
    bschema = json.loads(m1_text)["boundary_schema_version"]
    row_end_a1 = json.loads(m1_text)["row_end"]
    muts = [
        ("manifest-v1", [('"magic":"XSBANDM2"', '"magic":"XSBANDM1"'),
                         (f'"version":{m1_ver}', '"version":1')],
         ["XSBANDM1", "version"]),
        ("manifest-schema", [(f'"boundary_schema_version":{bschema}', '"boundary_schema_version":1')],
         ["boundary schema version 1"]),
        ("manifest-closure", [('"closure_ok":true', '"closure_ok":false')], ["not closed"]),
        ("manifest-equal-split", [('"equal_split":false', '"equal_split":true')], ["splits an equal"]),
        ("manifest-row-end", [(f'"row_end":{row_end_a1}', f'"row_end":{row_end_a1 - 1}')],
         ["row_end"]),
    ]
    for name, reps, needles in muts:
        bad = mutate_file(man_a1, work / f"{name}.json", reps)
        refusal(name, check_manifest(name, bad, expect_ok=False), needles)

    # State magic/version refuse by name through the manifest --state check.
    for name, reps, needles in [
        ("state-magic", [("magic=XSBANDB2", "magic=XSBANDB1"), ("version=2", "version=1")],
         ["XSBANDB1", "version 1"]),
        ("state-version", [("version=2", "version=3")], ["version 3"]),
    ]:
        bad = mutate_file(state_a1, work / f"{name}.txt", reps)
        refusal(name, check_manifest(name, man_a1, bad, expect_ok=False), needles)

    # Empty/reversed intervals refuse before touching any state.
    for name, lo, hi, needles in [
        ("interval-empty", "0a", "0a", ["empty or reversed"]),
        ("interval-reversed", "0b", "0a", ["empty or reversed"]),
    ]:
        p = lab_manifest(name, lo, hi, work / f"{name}.json", work / f"{name}.state",
                         probe=True, expect_ok=False)
        log_evidence(f"{name}.stderr", p.stderr)
        refusal(name, p, needles)

    # ---- 2. Emit prefix slices and produce their exit carries ----
    rows_a1, el_a1 = emit_local("a1", "", k0, work / "work-a1")
    rows_a2, el_a2 = emit_local("a2", "", k1b, work / "work-a2")

    def writer_and_check(tag, rows, row_base, row_end, end_boundary, carry_in=None):
        art = work / f"art-{tag}"
        rc = run_writer(tag, rows, row_base, row_end, art, end_boundary, carry_in=carry_in)
        cc = carry_check(tag, work / f"state-{tag}.txt", art / "carry", "out") if (work / f"state-{tag}.txt").exists() else None
        return art, rc, cc

    art_a1, rc_a1, cc_a1 = writer_and_check("a1", rows_a1, 0, int(ma1["row_end"]), ma1["end_boundary"])
    art_a2, rc_a2, cc_a2 = writer_and_check("a2", rows_a2, 0, int(ma2["row_end"]), ma2["end_boundary"])
    # Carry prev must be the last row position of the slice.
    assert int(rc_a1["carry_prev"]) == row_stats(rows_a1)["last_p"]
    assert int(rc_a2["carry_prev"]) == row_stats(rows_a2)["last_p"]

    # ---- 3. Middle-slice manifests consuming previous state + carry ----
    man_b1 = work / "manifest-b1.json"; state_b1 = work / "state-b1.txt"
    man_b2 = work / "manifest-b2.json"; state_b2 = work / "state-b2.txt"
    mb1 = lab_manifest("b1", k0, k1, man_b1, state_b1, prev_state=state_a1, carry_in=art_a1 / "carry")
    mb2 = lab_manifest("b2", k1b, k2, man_b2, state_b2, prev_state=state_a2, carry_in=art_a2 / "carry")
    check_manifest("b1", man_b1, state_b1)
    check_manifest("b2", man_b2, state_b2)
    log_evidence("manifest-b1.json", man_b1.read_bytes())
    log_evidence("manifest-b2.json", man_b2.read_bytes())
    log_evidence("state-b1.txt", state_b1.read_bytes())
    log_evidence("state-b2.txt", state_b2.read_bytes())

    # State/carry adjacency and field corruption refusals on the middle slice.
    for name, reps, needles in [
        ("state-adjacency", [(f"key_hi_hex={k0}", "key_hi_hex=0800")], ["not adjacent"]),
        ("state-row-continuity", [(f"rows={ma1['rows']}", f"rows={int(ma1['rows']) - 1}")],
         ["does not end at this row_base"]),
    ]:
        bad = mutate_file(state_a1, work / f"{name}.txt", reps)
        p = lab_manifest(name, k0, k1, work / f"{name}.json", work / f"{name}.state",
                         prev_state=bad, carry_in=art_a1 / "carry", expect_ok=False)
        log_evidence(f"{name}.stderr", p.stderr)
        refusal(name, p, needles)

    # Mutate state first-excluded key (same length replacement byte) -> named key mismatch.
    sa_txt = state_a1.read_text()
    fe_hex = next(l.split("=", 1)[1] for l in sa_txt.splitlines() if l.startswith("first_excluded_key_hex="))
    assert len(fe_hex) >= 2
    alt = ("00" if fe_hex[:2] != "00" else "01") + fe_hex[2:]
    bad = mutate_file(state_a1, work / "state-first-key.txt",
                      [(f"first_excluded_key_hex={fe_hex}", f"first_excluded_key_hex={alt}")])
    p = lab_manifest("state-first-key", k0, k1, work / "state-first-key.json",
                     work / "state-first-key.state", prev_state=bad,
                     carry_in=art_a1 / "carry", expect_ok=False)
    log_evidence("state-first-key.stderr", p.stderr)
    refusal("state-first-key", p, ["first-excluded key differs"])

    # Carry magic/version/code/row_base corruptions refuse by name.
    carry_a1_bytes = bytearray((art_a1 / "carry").read_bytes())
    for name, offset, value, needles in [
        ("carry-ledger", 0, 0x314744454C574F52, ["ROWLEDG1"]),
        ("carry-version", 8, 3, ["version 3"]),
        ("carry-magic", 0, 0xDEADBEEF, ["magic 3735928559"]),
        ("carry-row-base", 24, 1, ["row_base"]),
        ("carry-code", 56, 999, ["code"]),
    ]:
        b = bytearray(carry_a1_bytes)
        b[offset:offset + 8] = struct.pack("<Q", value)
        badp = work / f"{name}.carry"
        badp.write_bytes(b)
        p = carry_check(name, state_a1, badp, "out", expect_ok=False)
        refusal(name, p, needles)

    # ---- 4. Emit middle slices (default and paged/parallel) ----
    rows_b1, el_b1 = emit_local("b1", k0, k1, work / "work-b1",
                                prev_state=state_a1, carry_in=art_a1 / "carry")
    rows_b2, el_b2 = emit_local("b2", k1b, k2, work / "work-b2",
                                prev_state=state_a2, carry_in=art_a2 / "carry")
    if not a.no_paged:
        rows_b1p, el_b1p = emit_local("b1-paged", k0, k1, work / "work-b1-paged",
                                      prev_state=state_a1, carry_in=art_a1 / "carry", paged=True)
        rows_b2p, el_b2p = emit_local("b2-paged", k1b, k2, work / "work-b2-paged",
                                      prev_state=state_a2, carry_in=art_a2 / "carry", paged=True)
        assert rows_b1 == rows_b1p, "paged/parallel middle rows differ (pair1)"
        assert rows_b2 == rows_b2p, "paged/parallel middle rows differ (pair2)"
        assert "PFP_ROUTE_DIRECTORY phase=publish" in stderr_cache["b1-paged"]
        assert "PFP_ROUTE_CONSTRUCTION" in stderr_cache["b1-paged"]
        assert "PFP_ROUTE_PARALLEL" in stderr_cache["b1-paged"]
    else:
        el_b1p = {"skipped": "1"}
        el_b2p = {"skipped": "1"}
        rows_b1p = rows_b2p = None

    # ---- 5. Middle-slice exit carries + carry checks ----
    art_b1, rc_b1, cc_b1 = writer_and_check("b1", rows_b1, int(mb1["row_base"]), int(mb1["row_end"]),
                                            mb1["end_boundary"], carry_in=art_a1 / "carry")
    art_b2, rc_b2, cc_b2 = writer_and_check("b2", rows_b2, int(mb2["row_base"]), int(mb2["row_end"]),
                                            mb2["end_boundary"], carry_in=art_a2 / "carry")
    assert int(rc_b1["carry_prev"]) == row_stats(rows_b1)["last_p"]
    assert int(rc_b2["carry_prev"]) == row_stats(rows_b2)["last_p"]

    # ---- 6. Global View/Route/Emit oracle for both combined intervals ----
    max_row_end = max(int(mb1["row_end"]), int(mb2["row_end"]))
    gwork = work / "global_work"
    gwork.mkdir(parents=True, exist_ok=True)
    cmd = [lab, "emit-global", raw, a.columns, "0a", str(max_row_end),
           "--workers", str(a.workers), "--grant", str(a.grant), "--work", gwork]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_lab, timeout=a.timeout)
    log_evidence("emit-global.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    global_rows = p.stdout
    eg = find_line(p.stderr.decode(errors="replace"), "SUPERBAND_EMIT_GLOBAL")
    assert len(global_rows) == max_row_end * 12, (len(global_rows), max_row_end)
    summary["emit_global"] = eg
    summary["global_rows"] = row_stats(global_rows)
    summary["fixture"]["raw_sha256"] = sha_file(raw)

    pairs = [
        ("pair1-fresh-small",
         {"a_lo": "", "a_hi": k0, "b_lo": k0, "b_hi": k1},
         {"man_a": ma1, "man_b": mb1, "state_a": state_a1, "state_b": state_b1,
          "rows_a": rows_a1, "rows_b": rows_b1, "el_a": el_a1, "el_b": el_b1,
          "el_bp": el_b1p, "art_a": art_a1, "art_b": art_b1, "rc_a": rc_a1, "rc_b": rc_b1}),
        ("pair2-continued-open",
         {"a_lo": "", "a_hi": k1b, "b_lo": k1b, "b_hi": k2},
         {"man_a": ma2, "man_b": mb2, "state_a": state_a2, "state_b": state_b2,
          "rows_a": rows_a2, "rows_b": rows_b2, "el_a": el_a2, "el_b": el_b2,
          "el_bp": el_b2p, "art_a": art_a2, "art_b": art_b2, "rc_a": rc_a2, "rc_b": rc_b2}),
    ]

    view_oracle_results = {}
    for name, bounds, d in pairs:
        ma, mb = d["man_a"], d["man_b"]
        row_base_a, row_end_a = int(ma["row_base"]), int(ma["row_end"])
        row_base_b, row_end_b = int(mb["row_base"]), int(mb["row_end"])
        assert row_base_a == 0 and row_end_a == row_base_b
        assert ma["end_boundary"] == ("continue" if name.startswith("pair2") else "fresh")
        assert mb["end_boundary"] in ("fresh", "continue")

        comb = d["rows_a"] + d["rows_b"]
        # Row-stream exactness against the global oracle.
        assert d["rows_a"] == global_rows[:row_end_a * 12], f"{name} A rows differ from global"
        assert d["rows_b"] == global_rows[row_end_a * 12:row_end_b * 12], f"{name} B rows differ from global"
        assert comb == global_rows[:row_end_b * 12], f"{name} combined rows differ from global"
        row_summary = {
            "a": row_stats(d["rows_a"]), "b": row_stats(d["rows_b"]),
            "combined": row_stats(comb), "equals_global_slice": True,
        }

        # Combined oracle group writer on the concatenated global rows.
        art_o = work / f"art-oracle-{name}"
        rc_o = run_writer(f"{name}.oracle", comb, 0, row_end_b, art_o, mb["end_boundary"])
        assert int(rc_o["carry_prev"]) == row_stats(comb)["last_p"]

        # Stitch adjacent per-superband groups and compare every member.
        mA = stitch.parse_sxi2_members(d["art_a"] / "group")
        mB = stitch.parse_sxi2_members(d["art_b"] / "group")
        mO = stitch.parse_sxi2_members(art_o / "group")
        carry_b = stitch.parse_group_carry(d["art_b"] / "carry")
        carry_o = stitch.parse_group_carry(art_o / "carry")
        stitched, sstats = stitch.stitch_groups(mA, mB, carry_b, row_end_b)
        stitch.compare_stitched(stitched, mO)
        member_summary = {}
        for mid in stitch.REQUIRED_MEMBERS:
            member_summary[f"m{mid}"] = {
                "bytes": len(stitched[mid]["payload"]),
                "count": stitched[mid]["count"],
                "sha256": sha(stitched[mid]["payload"]),
                "oracle_equals": True,
            }
        # sample_group (entry owner row_base) and fixes are group-ownership
        # metadata; the stitched m13 bytes and the final-state fields must match.
        carry_fields = ["n", "row_base", "run_base", "prev", "open", "c", "len", "h", "t",
                        "top", "interior", "idx_row", "occ", "cum", "lastSample",
                        "lastSampleOcc", "boundary_fresh"]
        carry_mismatch = [f for f in carry_fields if carry_b[f] != carry_o[f]]
        assert not carry_mismatch, (name, carry_mismatch)

        # Chi raw fragments, carry chain and compressed chunks.
        chi_a_raw = (d["art_a"] / "chi").read_bytes()
        chi_b_raw = (d["art_b"] / "chi").read_bytes()
        chi_o_raw = (art_o / "chi").read_bytes()
        va = list(struct.unpack(f"<{len(chi_a_raw)//8}Q", chi_a_raw))
        vb = list(struct.unpack(f"<{len(chi_b_raw)//8}Q", chi_b_raw))
        vo = list(struct.unpack(f"<{len(chi_o_raw)//8}Q", chi_o_raw))
        assert len(va) + len(vb) == len(vo), name
        assert sorted(va + vb) == sorted(vo), f"{name} chi multiset differs"
        assert va + vb == vo, f"{name} chi fragments did not concatenate in order"
        chi_work = work / f"chi-{name}"
        chi_work.mkdir(parents=True, exist_ok=True)
        chi_a = run_writer(f"{name}.chi-a", d["rows_a"], row_base_a, row_end_a, chi_work / "a",
                           ma["end_boundary"], chi_only_chunks=True)
        chi_b = run_writer(f"{name}.chi-b", d["rows_b"], row_base_b, row_end_b, chi_work / "b",
                           mb["end_boundary"], carry_in=chi_work / "a" / "carry",
                           chi_only_chunks=True)
        chi_o = run_writer(f"{name}.chi-o", comb, 0, row_end_b, chi_work / "o",
                           mb["end_boundary"], chi_only_chunks=True)
        corpus_n = raw_size + 1
        def convert(raw_path, out_path):
            cmd = [chi_test, "convert", raw_path, out_path, str(corpus_n)]
            commands.append(" ".join(map(str, cmd)))
            pp = run(cmd, env_base, timeout=a.timeout)
            assert pp.returncode == 0, (cmd, pp.stdout[-1000:], pp.stderr[-4000:])
            return Path(out_path).read_bytes()
        comb_raw = chi_work / "combined.raw"
        comb_raw.write_bytes(chi_a_raw + chi_b_raw)
        conv_a = convert(d["art_a"] / "chi", chi_work / "conv-a.chi")
        conv_b = convert(d["art_b"] / "chi", chi_work / "conv-b.chi")
        conv_o = convert(art_o / "chi", chi_work / "conv-o.chi")
        conv_comb = convert(comb_raw, chi_work / "conv-comb.chi")
        chunks_a = (chi_work / "a" / "chi").read_bytes()
        chunks_b = (chi_work / "b" / "chi").read_bytes()
        chunks_o = (chi_work / "o" / "chi").read_bytes()
        assert chunks_a == conv_a, f"{name} per-slice chunk A differs from canonical conversion"
        assert chunks_b == conv_b, f"{name} per-slice chunk B differs from canonical conversion"
        assert chunks_o == conv_o, f"{name} oracle chunk differs from canonical conversion"
        assert conv_comb == chunks_o, f"{name} stitched chunk union differs from oracle chunks"
        chi_summary = {
            "raw_a": len(chi_a_raw), "raw_b": len(chi_b_raw), "raw_combined": len(chi_o_raw),
            "multiset_entries": len(vo), "multiset_equals": True, "order_equals": True,
            "raw_union_sha256": sha(chi_o_raw),
            "sorted_multiset_sha256": sha(b"".join(struct.pack("<Q", x) for x in sorted(vo))),
            "chunks_a_bytes": len(chunks_a), "chunks_b_bytes": len(chunks_b),
            "chunks_oracle_bytes": len(chunks_o), "chunks_sha256": sha(chunks_o),
            "chunks_a_equals_convert": True, "chunks_b_equals_convert": True,
            "chunks_union_equals_oracle": True,
            "chi_carry_open_a": stitch.parse_group_carry(chi_work / "a" / "carry")["open"],
            "chi_carry_open_b": stitch.parse_group_carry(chi_work / "b" / "carry")["open"],
        }

        # tail-v2 partials and exact range-fold trailer.
        tail_work = work / f"tail-{name}"
        tail_work.mkdir(parents=True, exist_ok=True)
        def context(rows_bytes, rows_arg, tag):
            env = dict(env_base, XSA_CTX_ROWS=rows_arg, XSA_CTX_TAIL="xsa-range-tail-v2",
                       XSA_M20_LOOKUPS="direct")
            cmd = [a.xsa, "stream-context", raw, a.docs_map]
            commands.append(" ".join(map(str, cmd)))
            pp = run(cmd, env, inp=rows_bytes, timeout=a.timeout)
            log_evidence(f"{name}.{tag}.context.stderr", pp.stderr)
            assert pp.returncode == 0, pp.stderr.decode(errors="replace")[-4000:]
            assert b"XSAFRGT2" in pp.stdout[:8] and len(pp.stdout) > 16
            return pp.stdout
        tail_a = context(d["rows_a"], f"{row_base_a}:{row_end_a}", "a")
        tail_b = context(d["rows_b"], f"{row_base_b}:{row_end_b}", "b")
        tail_o = context(comb, f"0:{row_end_b}", "o")
        (tail_work / "a.tail").write_bytes(tail_a)
        (tail_work / "b.tail").write_bytes(tail_b)
        (tail_work / "o.tail").write_bytes(tail_o)
        def fold(tails, out_name, tag):
            cmd = [a.xsa, "range-fold", "--map", a.docs_map, "--text-len", str(raw_size),
                   tail_work / out_name, *tails]
            commands.append(" ".join(map(str, cmd)))
            pp = run(cmd, env_base, timeout=a.timeout)
            log_evidence(f"{name}.{tag}.fold.stderr", pp.stderr)
            assert pp.returncode == 0, pp.stderr.decode(errors="replace")[-4000:]
            return (tail_work / out_name).read_bytes()
        folded = fold([tail_work / "a.tail", tail_work / "b.tail"], "folded.trailer", "slices")
        folded_o = fold([tail_work / "o.tail"], "folded-oracle.trailer", "oracle")
        assert folded == folded_o, f"{name} folded tail-v2 trailer differs from oracle"
        tail_summary = {
            "partial_a_bytes": len(tail_a), "partial_b_bytes": len(tail_b),
            "partial_oracle_bytes": len(tail_o),
            "folded_bytes": len(folded), "folded_sha256": sha(folded),
            "folded_equals_oracle": True,
        }

        # View oracle on the middle slice (all selected + mapped outside ranks).
        if not a.no_view_oracle:
            vo_tag = f"{name}.view-oracle-b"
            cmd = [lab, "view-oracle", raw, a.columns, bounds["b_hi"], "--key-lo", bounds["b_lo"],
                   "--prev-state", d["state_a"], "--carry-in", d["art_a"] / "carry",
                   "--workers", str(a.workers), "--grant", str(a.grant)]
            commands.append(" ".join(map(str, cmd)))
            pv = run(cmd, env_lab, timeout=a.timeout)
            log_evidence(f"{vo_tag}.stderr", pv.stderr)
            assert pv.returncode == 0, pv.stderr.decode(errors="replace")[-4000:]
            vo = find_line(pv.stderr.decode(errors="replace"), "SUPERBAND_VIEW_ORACLE")
            assert vo["mismatches"] == "0" and int(vo["selected"]) == int(mb["rank_count"]), vo
            view_oracle_results[name] = vo
        else:
            vo = {"skipped": "1", "reason": "--no-view-oracle"}
            view_oracle_results[name] = vo

        # Paged/parallel middle rows already checked byte-identical.
        if not a.no_paged:
            assert int(d["el_bp"]["rows"]) == int(mb["rows"])
            assert d["el_bp"].get("paged_gate") == "1" and d["el_bp"].get("parallel_gate") == "1"

        # Working-set / wall measurements.
        la_meta = int(d["el_a"]["local_metadata_bytes"])
        lb_meta = int(d["el_b"]["local_metadata_bytes"])
        la_post = int(d["el_a"]["posting_extent"])
        lb_post = int(d["el_b"]["posting_extent"])
        g_view = int(eg["view_scratch_bytes"])
        g_post = int(eg["posting_extent"])
        pair_summary = {
            "bounds": bounds,
            "manifest_a": {k: ma[k] for k in ("magic", "version", "key_lo_hex", "key_hi_hex",
                                             "row0_included", "row_base", "rows", "row_end",
                                             "run_base", "descriptor_count", "descriptor_rows",
                                             "type_count", "rank_count", "closure_ok", "equal_split")},
            "manifest_b": {k: mb[k] for k in ("magic", "version", "key_lo_hex", "key_hi_hex",
                                             "row0_included", "row_base", "rows", "row_end",
                                             "run_base", "descriptor_count", "descriptor_rows",
                                             "type_count", "rank_count", "closure_ok", "equal_split")},
            "boundary_a_exit": ma["exit"], "boundary_b_exit": mb["exit"],
            "entry_b": mb["entry"],
            "state_b": parse_state(d["state_b"]),
            "emit_a": d["el_a"], "emit_b": d["el_b"], "emit_b_paged": d["el_bp"],
            "rows": row_summary,
            "carry_a": d["rc_a"], "carry_b": d["rc_b"], "carry_oracle": rc_o,
            "carry_exit_fields_equal": True,
            "carry_b_fixes": len(carry_b["fixes"]), "carry_oracle_fixes": len(carry_o["fixes"]),
            "stitch": {"stats": sstats, "members": member_summary},
            "chi": chi_summary,
            "tail": tail_summary,
            "view_oracle_b": vo,
            "paged_parallel_rows_equal": (not a.no_paged),
            "working_set": {
                "local_metadata_a": la_meta, "local_metadata_b": lb_meta,
                "local_metadata_sum": la_meta + lb_meta,
                "global_view_scratch": g_view,
                "metadata_ratio": (la_meta + lb_meta) / g_view,
                "local_posting_sum": la_post + lb_post, "global_posting_extent": g_post,
                "posting_ratio": (la_post + lb_post) / g_post,
                "carry_a_bytes": (d["art_a"] / "carry").stat().st_size,
                "carry_b_bytes": (d["art_b"] / "carry").stat().st_size,
                "carry_overhead_bytes": ((d["art_a"] / "carry").stat().st_size +
                                         (d["art_b"] / "carry").stat().st_size),
                "chi_fragment_sum_bytes": len(chi_a_raw) + len(chi_b_raw),
                "local_total_s": float(d["el_a"]["total_s"]) + float(d["el_b"]["total_s"]),
                "local_view_s": float(d["el_a"]["view_s"]) + float(d["el_b"]["view_s"]),
                "local_scan_s": float(d["el_a"]["scan_s"]) + float(d["el_b"]["scan_s"]),
                "local_rank_map_s": float(d["el_a"]["rank_map_s"]) + float(d["el_b"]["rank_map_s"]),
                "global_total_s": float(eg["total_s"]),
            },
            "slice_scan_cost": {
                "a": {k: d["el_a"][k] for k in ("open_s", "scan_s", "edge_s", "rank_map_s") if k in d["el_a"]},
                "b": {k: d["el_b"][k] for k in ("open_s", "scan_s", "edge_s", "rank_map_s") if k in d["el_b"]},
            },
        }
        summary["pairs"][name] = pair_summary

    # ---- 7. Continued-boundary refusal: forcing fresh must be refused ----
    art_bad = work / "art-bad-fresh"
    rc_bad = run_writer("pair2.bad-fresh", rows_a2, 0, int(ma2["row_end"]), art_bad, "fresh")
    rcb = carry_check("pair2.bad-fresh", state_a2, art_bad / "carry", "out", expect_ok=False)
    refusal("continued-forced-fresh-carry-check", rcb, ["end_boundary continue"])
    pbad = run_writer("pair2.bad-fresh-b", rows_b2, int(mb2["row_base"]), int(mb2["row_end"]),
                      work / "art-bad-fresh-b", mb2["end_boundary"],
                      carry_in=art_bad / "carry", expect_ok=False)
    text = pbad.stderr.decode(errors="replace")
    ok = pbad.returncode != 0 and "does not open a fresh run" in text
    summary["refusals"].append({"name": "continued-forced-fresh-writer", "rc": pbad.returncode,
                                "named": ok, "excerpt": [l for l in text.splitlines() if "fresh run" in l][-1:]})
    assert ok, text[-2000:]

    # ---- 8. Stitch corruption/version unit refusals ----
    mA = stitch.parse_sxi2_members(art_a1 / "group")
    mB = stitch.parse_sxi2_members(art_b1 / "group")
    carry_b1 = stitch.parse_group_carry(art_b1 / "carry")
    bad_m = {k: dict(v) for k, v in mA.items()}
    m1p = bytearray(bad_m[1]["payload"])
    m1p[-16] ^= 0x3F
    bad_m[1]["payload"] = bytes(m1p)
    try:
        stitch.stitch_groups(bad_m, mB, carry_b1, int(mb1["row_end"]))
    except stitch.StitchError as e:
        summary["refusals"].append({"name": "stitch-m1-corrupt-directory", "rc": None,
                                    "named": True, "excerpt": str(e)})
    else:
        raise AssertionError("corrupt m1 directory accepted by stitch")
    bad_carry = bytearray((art_b1 / "carry").read_bytes())
    bad_carry[0:8] = struct.pack("<Q", 0x314744454C574F52)
    try:
        stitch.parse_group_carry_bytes(bytes(bad_carry))
    except stitch.StitchError as e:
        summary["refusals"].append({"name": "stitch-carry-ledger-version", "rc": None,
                                    "named": "ROWLEDG1" in str(e), "excerpt": str(e)})
        assert "ROWLEDG1" in str(e)
    else:
        raise AssertionError("ROWLEDG1 carry accepted by stitch")
    summary["stitch_selftest"] = stitch.selftest()

    # ---- 9. Forbidden spool audit and working-set summary ----
    bad = []
    for base in [work, ev] if ev else [work]:
        for pat in FORBIDDEN:
            bad.extend(str(p) for p in base.rglob(pat))
    assert not bad, f"forbidden spool artifacts: {bad[:5]}"
    summary["forbidden_spools"] = []

    # scan/rebuild cost table
    summary["slice_scan_cost"] = {
        "a1": {k: ma1[k] for k in ("row_base", "rows", "descriptor_count", "rank_count")},
        "b1": {k: mb1[k] for k in ("row_base", "rows", "descriptor_count", "rank_count")},
        "a2": {k: ma2[k] for k in ("row_base", "rows", "descriptor_count", "rank_count")},
        "b2": {k: mb2[k] for k in ("row_base", "rows", "descriptor_count", "rank_count")},
    }
    # manifest scrub timings
    scrub = {}
    for tag, path in [("a1", man_a1), ("a2", man_a2), ("b1", man_b1), ("b2", man_b2)]:
        scrub[tag] = json.loads(path.read_text())["scratch"]
    summary["manifest_scrub"] = scrub

    summary["commands"] = commands
    log_evidence("commands.txt", "\n".join(commands) + "\n")
    if ev:
        (ev / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        (ev / "refusals.txt").write_text("\n".join(
            f"{r['name']} rc={r['rc']} named={r['named']} :: {r['excerpt']}"
            for r in summary["refusals"]) + "\n")
        (ev / "manifest-a1.json").write_bytes(man_a1.read_bytes())
        (ev / "manifest-b1.json").write_bytes(man_b1.read_bytes())
        (ev / "manifest-a2.json").write_bytes(man_a2.read_bytes())
        (ev / "manifest-b2.json").write_bytes(man_b2.read_bytes())
        (ev / "state-a1.txt").write_bytes(state_a1.read_bytes())
        (ev / "state-b1.txt").write_bytes(state_b1.read_bytes())
        (ev / "state-a2.txt").write_bytes(state_a2.read_bytes())
        (ev / "state-b2.txt").write_bytes(state_b2.read_bytes())

    print("LEXICAL_SUPERBAND_MIDDLE_GATE_PASS "
          f"pairs={len(summary['pairs'])} "
          f"pair1_stitch_blocks={summary['pairs']['pair1-fresh-small']['stitch']['stats']['blocks']} "
          f"pair1_stitch_m13_fixes={summary['pairs']['pair1-fresh-small']['carry_b_fixes']} "
          f"pair2_stitch_blocks={summary['pairs']['pair2-continued-open']['stitch']['stats']['blocks']} "
          f"pair2_stitch_m13_fixes={summary['pairs']['pair2-continued-open']['carry_b_fixes']} "
          f"refusals={len(summary['refusals'])} "
          f"view_mismatches={'skipped' if a.no_view_oracle else 0} forbidden_spools=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
