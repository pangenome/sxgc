#!/usr/bin/env python3
"""Private W34 W29+W32 integration gate.

Combines the W29 middle lexical-superband carry/end-boundary/M1 stitch lane
with the W32 multi-band Route / W30 shape<->radix directory selector and
sparse local rank pages.  It proves on the 100 MB fixture:

  * the combined `SuperbandView` constructor accepts prefix and middle
    intervals, incoming boundary/carry state, build_maps and optional
    dir_path/boundary_probe;
  * directory selection (W30) and the W28/W29 sequential manifest scan produce
    identical manifest v2 bytes (XSBANDM2, boundary schema 2, state XSBANDB2,
    ROWGRP01 v2 carry) including middle key_lo/key_hi, left/right excluded
    split, first/last included/excluded keys and exit edge predictions;
  * W29 middle carry/end-boundary and ROWGRP01 v2 carry-in/out checks pass
    through the directory selector;
  * default, multi-band target/paged/parallel/lookahead local emits are
    byte-identical to each other and to the global View/Route/Emit oracle;
  * production group m1/m4/m7/m10/m11/m12/m13 from per-superband writers
    stitch to the combined oracle group, and carry/chi artifacts match;
  * no forbidden spool is created and default product paths are untouched.

All lab binaries are private compile/runtime gated (PFP_LEXICAL_SUPERBAND=1
and, when compiled in, PFP_SHAPE_RADIX_DIRECTORY=1).
"""
import argparse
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
DEFAULT_SRDIR = "/tmp/srdir100/dir.bin"
DEFAULT_XSA = "/tmp/w27-target-opt/release/xsa"
DEFAULT_FINISH = "/home/erikg/.cache/xsa/247450338ea4e8071eaf4e7623d7ffd9036d0481eab3f72abcbffeb2ab8e4a9d/xsa_finish"
FORBIDDEN = ("rows.*", "sideband.*", "*.transport", "*.runs")


def fields(line):
    out = {}
    for tok in line.split()[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def find_line(stderr, prefix):
    lines = [s for s in stderr.splitlines() if s.startswith(prefix + " ")]
    assert lines, f"missing {prefix} line in stderr:\n{stderr[-4000:]}"
    return fields(lines[-1])


def run(cmd, env, inp=None, timeout=1800):
    return sp.run([str(x) for x in cmd], input=inp, capture_output=True, timeout=timeout, env=env)


def parse_state(path):
    kv = {}
    for line in Path(path).read_text().splitlines():
        if not line:
            continue
        k, v = line.split("=", 1)
        kv[k] = v
    return kv


def diff_paths(a, b, path="", out=None):
    if out is None:
        out = []
    if type(a) != type(b):
        out.append((path, a, b))
    elif isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append((f"{path}.{k}", a.get(k), b.get(k)))
            else:
                diff_paths(a[k], b[k], f"{path}.{k}", out)
    elif isinstance(a, list):
        if len(a) != len(b):
            out.append((path, f"len={len(a)}", f"len={len(b)}"))
        else:
            for i, (x, y) in enumerate(zip(a, b)):
                diff_paths(x, y, f"{path}[{i}]", out)
    elif a != b:
        out.append((path, a, b))
    return out


def strip_scratch(man):
    m = json.loads(json.dumps(man))
    m.pop("scratch", None)
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lab-dir", type=Path)
    ap.add_argument("--lab-nodir", type=Path)
    ap.add_argument("--lab-paged", type=Path)
    ap.add_argument("--compile", action="store_true")
    ap.add_argument("--raw", type=Path, default=Path(DEFAULT_INPUTS) / "raw")
    ap.add_argument("--columns", type=Path, default=Path(DEFAULT_COLUMNS))
    ap.add_argument("--srdir", type=Path, default=Path(DEFAULT_SRDIR))
    ap.add_argument("--docs-map", type=Path, default=Path(DEFAULT_INPUTS) / "map")
    ap.add_argument("--xsa", type=Path, default=Path(DEFAULT_XSA))
    ap.add_argument("--xsa-finish", type=Path, default=Path(DEFAULT_FINISH))
    ap.add_argument("--work", type=Path)
    ap.add_argument("--evidence", type=Path)
    ap.add_argument("--pair1-split", default="09")
    ap.add_argument("--pair1-hi", default="0910")
    ap.add_argument("--pair2-split", default="0a10")
    ap.add_argument("--pair2-hi", default="0a20")
    ap.add_argument("--target", type=int, default=4096)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--grant", type=int, default=1 << 30)
    ap.add_argument("--timeout", type=int, default=1800)
    a = ap.parse_args()

    raw = a.raw.resolve()
    cols = a.columns.resolve()
    srdir = a.srdir.resolve()
    hist = cols / "histogram"
    work = a.work
    if work:
        if work.exists():
            shutil.rmtree(work)
        work = work.resolve()
    else:
        work = Path("/tmp") / f"xsa-superband-w32-w29-{os.getpid()}"
    work.mkdir(parents=True, exist_ok=True)
    ev = a.evidence
    if ev:
        ev.mkdir(parents=True, exist_ok=True)
    commands = []
    summary = {
        "lane": "W34 W29+W32 lexical superband integration",
        "schema": {"manifest_magic": "XSBANDM2", "manifest_version": 2,
                   "boundary_schema_version": 2, "state_magic": "XSBANDB2",
                   "state_version": 2, "carry_magic": "ROWGRP01", "carry_version": 2},
        "fixture": {"raw": str(raw), "raw_bytes": raw.stat().st_size,
                    "columns": str(cols), "srdir": str(srdir),
                    "srdir_bytes": srdir.stat().st_size},
        "pairs": {}, "refusals": {}, "forbidden_spools": [],
    }

    def log_evidence(name, data):
        if ev:
            p = ev / name
            p.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(data, bytes):
                p.write_bytes(data)
            else:
                p.write_text(data)

    # ---- private compile/runtime gates ----
    lab_dir, lab_nodir, lab_paged = a.lab_dir, a.lab_nodir, a.lab_paged
    if a.compile or lab_dir is None or lab_nodir is None or lab_paged is None:
        base = ["g++", "-O2", "-std=c++20", "-fopenmp", "-pthread"]
        inc = ["-I", ROOT / "xsa" / "runtime", ROOT / "xsa" / "tests" / "lexical_superband_lab.cpp"]
        if a.compile or lab_dir is None:
            lab_dir = work / "lexical_superband_lab_dir"
            cmd = base + ["-DPFP_LEXICAL_SUPERBAND", "-DPFP_SHAPE_RADIX_DIRECTORY"] + inc + ["-o", lab_dir]
            commands.append(" ".join(map(str, cmd)))
            p = run(cmd, dict(os.environ), timeout=300)
            log_evidence("compile-dir.log", p.stdout + p.stderr)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        if a.compile or lab_nodir is None:
            lab_nodir = work / "lexical_superband_lab_nodir"
            cmd = base + ["-DPFP_LEXICAL_SUPERBAND"] + inc + ["-o", lab_nodir]
            commands.append(" ".join(map(str, cmd)))
            p = run(cmd, dict(os.environ), timeout=300)
            log_evidence("compile-nodir.log", p.stdout + p.stderr)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        if a.compile or lab_paged is None:
            lab_paged = work / "lexical_superband_lab_paged_dir"
            cmd = base + ["-DPFP_LEXICAL_SUPERBAND", "-DPFP_SHAPE_RADIX_DIRECTORY",
                          "-DPFP_PARALLEL_ROUTE_REFINE", "-DPFP_PAGED_ROUTE_DIRECTORY"] + inc + ["-o", lab_paged]
            commands.append(" ".join(map(str, cmd)))
            p = run(cmd, dict(os.environ), timeout=300)
            log_evidence("compile-paged.log", p.stdout + p.stderr)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    lab_dir, lab_nodir, lab_paged = lab_dir.resolve(), lab_nodir.resolve(), lab_paged.resolve()

    env_base = dict(os.environ)
    for k in ("PFP_COMPRESSED_CHI_CHUNKS", "XSA_CTX_TAIL", "XSA_CTX_ROWS", "XSA_M20_LOOKUPS",
              "XSA_CTX_SIDEBAND", "XSA_CTX_SIDEBAND_FD", "PFP_LEXICAL_SUPERBAND",
              "PFP_SHAPE_RADIX_DIRECTORY", "PFP_PAGED_ROUTE_DIRECTORY",
              "PFP_PARALLEL_ROUTE_REFINE", "PFP_ROUTE_LOOKAHEAD", "PFP_ROUTE_LOOKAHEAD_GENERATIONS",
              "PFP_ROUTE_LOOKAHEAD_BINS", "PFP_ROUTE_POOL", "PFP_ROUTE_CREDIT", "PFP_ROUTE_EXTENT_CREDIT"):
        env_base.pop(k, None)
    env_lab = dict(env_base, PFP_LEXICAL_SUPERBAND="1", PFP_SHAPE_RADIX_DIRECTORY="1")
    env_nodir = dict(env_base, PFP_LEXICAL_SUPERBAND="1")
    env_paged = dict(env_lab, PFP_PAGED_ROUTE_DIRECTORY="1", PFP_PARALLEL_ROUTE_REFINE="1",
                     PFP_ROUTE_LOOKAHEAD="64")
    env_finish = dict(env_base, XSA_PFP_FRAGMENT_WRITER="1", XSA_SA_STRIDE="6")

    p = run([lab_dir, "manifest", raw, cols, a.pair1_hi], env_nodir, timeout=30)
    assert p.returncode == 75 and b"runtime gate PFP_SHAPE_RADIX_DIRECTORY=1 required" in p.stderr, (p.returncode, p.stderr)
    summary["refusals"]["srdir_runtime_gate"] = {"rc": 75, "named": True}
    p = run([lab_nodir, "manifest", raw, cols, a.pair1_hi, "--dir", srdir], env_nodir, timeout=30)
    assert p.returncode == 75 and b"requires PFP_SHAPE_RADIX_DIRECTORY" in p.stderr, (p.returncode, p.stderr[-500:])
    summary["refusals"]["no_dir_compile"] = {"rc": 75, "named": True}

    def manifest(tag, lab, env, lo_hex, hi_hex, out_json, out_state=None,
                 prev_state=None, carry_in=None, dir_path=None, probe=False):
        cmd = [lab, "manifest", raw, cols, hi_hex]
        if lo_hex:
            cmd += ["--key-lo", lo_hex]
        if prev_state:
            cmd += ["--prev-state", prev_state]
        if carry_in:
            cmd += ["--carry-in", carry_in]
        if dir_path:
            cmd += ["--dir", dir_path]
        if probe:
            cmd += ["--probe"]
        cmd += ["--out", out_json]
        if out_state:
            cmd += ["--state-out", out_state]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, env, timeout=a.timeout)
        log_evidence(f"{tag}.manifest.stderr", p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        return json.loads(Path(out_json).read_text()), p.stderr.decode(errors="replace")

    def emit_local(tag, lab, env, lo_hex, hi_hex, workdir, prev_state=None,
                   carry_in=None, dir_path=None, target=None):
        workdir.mkdir(parents=True, exist_ok=True)
        cmd = [lab, "emit-local", raw, cols, hi_hex]
        if lo_hex:
            cmd += ["--key-lo", lo_hex]
        if prev_state:
            cmd += ["--prev-state", prev_state]
        if carry_in:
            cmd += ["--carry-in", carry_in]
        if dir_path:
            cmd += ["--dir", dir_path]
        if target is not None:
            cmd += ["--target", str(target)]
        cmd += ["--workers", str(a.workers), "--grant", str(a.grant), "--work", workdir]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, env, timeout=a.timeout)
        text = p.stderr.decode(errors="replace")
        log_evidence(f"{tag}.emit-local.stderr", p.stderr)
        assert p.returncode == 0, text[-4000:]
        assert "PFP_VIEW_PHASES" not in text, "local emit built a global View"
        return p.stdout, find_line(text, "SUPERBAND_EMIT_LOCAL"), text

    def writer(tag, rows_bytes, row_base, row_end, outdir, end_boundary, carry_in=None):
        if outdir.exists():
            shutil.rmtree(outdir)
        (outdir / "scratch").mkdir(parents=True, exist_ok=True)
        cmd = [a.xsa_finish, "--from-rows", hist, outdir / "scratch", outdir / "group",
               "--rows", f"{row_base}:{row_end}"]
        if carry_in:
            cmd += ["--carry-in", str(carry_in)]
        cmd += ["--carry-out", outdir / "carry",
                "--chi-fragment", outdir / "chi",
                "--end-boundary", end_boundary]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, env_finish, inp=rows_bytes, timeout=a.timeout)
        log_evidence(f"{tag}.writer.stderr", p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        assert (outdir / "group").is_file() and (outdir / "carry").is_file() and (outdir / "chi").is_file()
        rc = find_line(p.stderr.decode(errors="replace"), "XSA_FINISH_ROW_CARRY")
        hdr = stitch.parse_group_carry(outdir / "carry")
        rc["carry_prev"] = str(hdr["prev"])
        rc["carry_open"] = str(int(hdr["open"]))
        rc["carry_boundary_fresh"] = str(int(hdr["boundary_fresh"]))
        rc["carry_code"] = str(hdr["c"])
        rc["carry_len"] = str(hdr["len"])
        rc["carry_idx_row"] = str(hdr["idx_row"])
        rc["carry_fixes"] = str(len(hdr["fixes"]))
        return rc

    def carry_check(tag, state_path, carry_path, role):
        cmd = [lab_dir, "carry-check", "--state", state_path, "--carry", carry_path,
               "--role", role, "--histogram", hist]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, env_lab, timeout=120)
        log_evidence(f"{tag}.carry-check.log", p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        return find_line(p.stderr.decode(errors="replace"), "SUPERBAND_CARRY_CHECK_PASS")

    # ---- pair definitions: prefix A [empty,split) + middle B [split,hi) ----
    pair_defs = [
        ("pair1-fresh-small", a.pair1_split, a.pair1_hi),
        ("pair2-continued-open", a.pair2_split, a.pair2_hi),
    ]
    pair_state = {}
    row_cache = {}
    max_row_end = 0
    for name, split_hex, hi_hex in pair_defs:
        pdir = work / name
        pdir.mkdir(parents=True, exist_ok=True)
        # Prefix slice A: directory manifest/state vs sequential scan manifest.
        man_a_dir, err_a_dir = manifest(f"{name}.a-dir", lab_dir, env_lab, "", split_hex,
                                        pdir / "manifest-a-dir.json", pdir / "state-a-dir.txt",
                                        dir_path=srdir)
        man_a_scan, _ = manifest(f"{name}.a-scan", lab_nodir, env_nodir, "", split_hex,
                                 pdir / "manifest-a-scan.json", pdir / "state-a-scan.txt")
        assert not diff_paths(strip_scratch(man_a_dir), strip_scratch(man_a_scan)), name + " A manifest"
        assert (pdir / "state-a-dir.txt").read_bytes() == (pdir / "state-a-scan.txt").read_bytes()
        sel_a = find_line(err_a_dir, "PFP_SUPERBAND_SELECT")
        assert int(sel_a["descriptors"]) == man_a_dir["descriptor_count"]
        assert int(sel_a["rows"]) == man_a_dir["descriptor_rows"]
        if not split_hex:
            assert man_a_dir["row0_included"] is True
        # Prefix A rows through directory selector and exact scan fallback.
        rows_a, el_a, _ = emit_local(f"{name}.a-dir", lab_dir, env_lab, "", split_hex,
                                     pdir / "work-a-dir", dir_path=srdir)
        rows_a_scan, el_a_scan, _ = emit_local(f"{name}.a-scan", lab_nodir, env_nodir, "",
                                               split_hex, pdir / "work-a-scan")
        assert rows_a == rows_a_scan, name + " A rows dir!=scan"
        assert len(rows_a) == int(man_a_dir["rows"]) * 12
        assert int(el_a["rows"]) == int(man_a_dir["rows"])
        art_a = pdir / "art-a"
        rc_a = writer(f"{name}.a", rows_a, int(man_a_dir["row_base"]),
                      int(man_a_dir["row_end"]), art_a, man_a_dir["exit"]["end_boundary"])
        cc_a = carry_check(f"{name}.a.out", pdir / "state-a-dir.txt", art_a / "carry", "out")
        assert int(rc_a["carry_prev"]) == int(el_a_scan["last_p"])

        # Middle slice B: directory manifest/state consuming A state+carry, and
        # the sequential scan fallback for the exact same inputs.
        man_b_dir, err_b_dir = manifest(f"{name}.b-dir", lab_dir, env_lab, split_hex, hi_hex,
                                        pdir / "manifest-b-dir.json", pdir / "state-b-dir.txt",
                                        prev_state=pdir / "state-a-dir.txt",
                                        carry_in=art_a / "carry", dir_path=srdir)
        man_b_scan, _ = manifest(f"{name}.b-scan", lab_nodir, env_nodir, split_hex, hi_hex,
                                 pdir / "manifest-b-scan.json", pdir / "state-b-scan.txt",
                                 prev_state=pdir / "state-a-dir.txt",
                                 carry_in=art_a / "carry")
        bdiff = diff_paths(strip_scratch(man_b_dir), strip_scratch(man_b_scan))
        assert not bdiff, (name, bdiff[:10])
        assert (pdir / "state-b-dir.txt").read_bytes() == (pdir / "state-b-scan.txt").read_bytes()
        sel_b = find_line(err_b_dir, "PFP_SUPERBAND_SELECT")
        assert int(sel_b["descriptors"]) == man_b_dir["descriptor_count"]
        assert int(sel_b["rows"]) == man_b_dir["descriptor_rows"]
        assert int(sel_b["excluded_descriptors"]) == man_b_dir["boundary"]["excluded_descriptors"]
        assert int(sel_b["excluded_rows"]) == man_b_dir["boundary"]["excluded_rows"]
        assert int(sel_b["excluded_left_descriptors"]) == man_b_dir["boundary"]["excluded_left_descriptors"]
        assert int(sel_b["excluded_left_rows"]) == man_b_dir["boundary"]["excluded_left_rows"]
        assert int(sel_b["excluded_right_descriptors"]) == man_b_dir["boundary"]["excluded_right_descriptors"]
        assert int(sel_b["excluded_right_rows"]) == man_b_dir["boundary"]["excluded_right_rows"]
        if sel_b["first_excluded_key_len"] != "0":
            assert sel_b["first_excluded_key_hex"] == man_b_dir["boundary"]["first_excluded_key_hex"]
        assert man_b_dir["boundary"]["left"] == "state"
        assert man_b_dir["row0_included"] is False
        assert man_b_dir["entry"]["prev_present"] is True
        assert man_b_dir["entry"]["carry_in_present"] is True
        assert man_b_dir["entry"]["carry_in_consumed"] is True
        assert man_b_dir["entry"]["carry_in_magic"] == 0x3130505247574f52

        # Middle B rows: directory default, sequential scan fallback, and
        # multi-band target/paged/parallel/lookahead directory emit.
        rows_b, el_b, t_b = emit_local(f"{name}.b-dir", lab_dir, env_lab, split_hex, hi_hex,
                                       pdir / "work-b-dir", prev_state=pdir / "state-a-dir.txt",
                                       carry_in=art_a / "carry", dir_path=srdir)
        rows_b_scan, el_b_scan, _ = emit_local(f"{name}.b-scan", lab_nodir, env_nodir,
                                               split_hex, hi_hex, pdir / "work-b-scan",
                                               prev_state=pdir / "state-a-dir.txt",
                                               carry_in=art_a / "carry")
        rows_b_paged, el_b_paged, t_b_paged = emit_local(
            f"{name}.b-paged", lab_paged, env_paged, split_hex, hi_hex,
            pdir / "work-b-paged", prev_state=pdir / "state-a-dir.txt",
            carry_in=art_a / "carry", dir_path=srdir, target=a.target)
        assert rows_b == rows_b_scan, name + " B rows dir!=scan"
        assert rows_b_paged == rows_b, name + " B rows paged!=flat"
        assert len(rows_b) == int(man_b_dir["rows"]) * 12
        assert int(el_b["rows"]) == int(man_b_dir["rows"])
        assert int(el_b["local_base_pages"]) == man_b_dir["type_count"]
        assert int(el_b["pages"]) < man_b_dir["total"]["m"]
        assert int(el_b_paged["target"]) == a.target
        assert int(el_b_paged["planned"]) >= int(el_b_paged["bands"])
        assert int(el_b_paged["bands"]) > 1, (name, el_b_paged)
        assert el_b_paged.get("paged_gate") == "1" and el_b_paged.get("parallel_gate") == "1"
        assert el_b_paged.get("lookahead_env") == "1"
        assert "PFP_ROUTE_DIRECTORY phase=publish" in t_b_paged
        assert "PFP_ROUTE_CONSTRUCTION" in t_b_paged
        assert "PFP_ROUTE_PARALLEL mode=lookahead" in t_b_paged
        assert "PFP_ROUTE_LOOKAHEAD mode=first_divergence" in t_b_paged
        assert "fallback=0" in t_b_paged, t_b_paged[-3000:]

        # Middle B exit carry and W29 carry validation through the directory path.
        art_b = pdir / "art-b"
        rc_b = writer(f"{name}.b", rows_b, int(man_b_dir["row_base"]),
                      int(man_b_dir["row_end"]), art_b, man_b_dir["exit"]["end_boundary"],
                      carry_in=art_a / "carry")
        cc_b_in = carry_check(f"{name}.b.in", pdir / "state-b-dir.txt", art_a / "carry", "in")
        cc_b_out = carry_check(f"{name}.b.out", pdir / "state-b-dir.txt", art_b / "carry", "out")
        assert int(rc_b["carry_prev"]) == int(el_b_scan["last_p"])

        # W29 stitch: per-superband writers vs a single combined oracle writer.
        comb_rows = rows_a + rows_b
        art_o = pdir / "art-oracle"
        rc_o = writer(f"{name}.oracle", comb_rows, 0, int(man_b_dir["row_end"]), art_o,
                      man_b_dir["exit"]["end_boundary"])
        mA = stitch.parse_sxi2_members(art_a / "group")
        mB = stitch.parse_sxi2_members(art_b / "group")
        mO = stitch.parse_sxi2_members(art_o / "group")
        carry_b = stitch.parse_group_carry(art_b / "carry")
        carry_o = stitch.parse_group_carry(art_o / "carry")
        stitched, sstats = stitch.stitch_groups(mA, mB, carry_b, int(man_b_dir["row_end"]))
        stitch.compare_stitched(stitched, mO)
        member_summary = {}
        for mid in stitch.REQUIRED_MEMBERS:
            member_summary[f"m{mid}"] = {
                "bytes": len(stitched[mid]["payload"]),
                "count": stitched[mid]["count"],
                "oracle_equals": True,
            }
        carry_fields = ["n", "row_base", "run_base", "prev", "open", "c", "len", "h", "t",
                        "top", "interior", "idx_row", "occ", "cum", "lastSample",
                        "lastSampleOcc", "boundary_fresh"]
        carry_mismatch = [f for f in carry_fields if carry_b[f] != carry_o[f]]
        assert not carry_mismatch, (name, carry_mismatch)
        assert (art_a / "chi").read_bytes() + (art_b / "chi").read_bytes() == \
               (art_o / "chi").read_bytes(), name + " chi order"

        pair_state[name] = {
            "bounds": {"a": ["", split_hex], "b": [split_hex, hi_hex]},
            "manifest_a": {k: man_a_dir[k] for k in (
                "magic", "version", "boundary_schema_version", "key_lo_hex", "key_hi_hex",
                "row0_included", "row_base", "rows", "row_end", "run_base",
                "descriptor_count", "descriptor_rows", "type_count", "rank_count")},
            "manifest_b": {k: man_b_dir[k] for k in (
                "magic", "version", "boundary_schema_version", "key_lo_hex", "key_hi_hex",
                "row0_included", "row_base", "rows", "row_end", "run_base",
                "descriptor_count", "descriptor_rows", "type_count", "rank_count")},
            "manifest_a_equals_scan": True,
            "manifest_b_equals_scan": True,
            "state_a_equals_scan": True,
            "state_b_equals_scan": True,
            "selector_b": sel_b,
            "exit_a": man_a_dir["exit"],
            "exit_b": man_b_dir["exit"],
            "entry_b": man_b_dir["entry"],
            "emit_a": el_a,
            "emit_b": el_b,
            "emit_b_paged": el_b_paged,
            "carry_a_out": cc_a,
            "carry_b_in": cc_b_in,
            "carry_b_out": cc_b_out,
            "stitch": {"stats": sstats, "members": member_summary,
                       "carry_fields_equal": True},
            "rows": {"a_bytes": len(rows_a), "b_bytes": len(rows_b),
                     "dir_equals_scan": True, "paged_equals_flat": True},
        }
        row_cache[name] = (rows_a, rows_b, int(man_a_dir["row_end"]), int(man_b_dir["row_end"]))
        max_row_end = max(max_row_end, int(man_b_dir["row_end"]))

    # ---- global View/Route/Emit oracle for both combined intervals ----
    gwork = work / "global_work"
    gwork.mkdir(parents=True, exist_ok=True)
    cmd = [lab_nodir, "emit-global", raw, cols, "0a", str(max_row_end),
           "--workers", str(a.workers), "--grant", str(a.grant), "--work", gwork]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_nodir, timeout=a.timeout)
    log_evidence("emit-global.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    global_rows = p.stdout
    eg = find_line(p.stderr.decode(errors="replace"), "SUPERBAND_EMIT_GLOBAL")
    assert len(global_rows) == max_row_end * 12, (len(global_rows), max_row_end)
    summary["emit_global"] = eg

    for name, split_hex, hi_hex in pair_defs:
        rows_a, rows_b, row_end_a, row_end_b = row_cache[name]
        assert rows_a == global_rows[:row_end_a * 12], name + " A rows differ from global oracle"
        assert rows_b == global_rows[row_end_a * 12:row_end_b * 12], name + " B rows differ from global oracle"
        assert rows_a + rows_b == global_rows[:row_end_b * 12], name + " combined rows differ from global oracle"
        pair_state[name]["rows"]["dir_equals_global"] = True
        pair_state[name]["rows"]["global_slice_bytes"] = row_end_b * 12
    summary["pairs"] = pair_state

    # ---- forbidden spools / residue ----
    bad = []
    for base in [work, ev] if ev else [work]:
        for pat in FORBIDDEN:
            bad.extend(str(x) for x in base.rglob(pat))
    assert not bad, f"forbidden spool artifacts: {bad[:5]}"
    summary["forbidden_spools"] = []
    summary["stitch_selftest"] = stitch.selftest()
    summary["commands"] = commands
    log_evidence("commands.txt", "\n".join(commands) + "\n")
    if ev:
        (ev / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        src = ["xsa/runtime/rolling/lexical_superband.hpp",
               "xsa/runtime/rolling/shape_radix_directory.hpp",
               "xsa/runtime/rolling/finite_route64.hpp",
               "xsa/runtime/rolling/finite_route_bits.hpp",
               "xsa/tests/lexical_superband_lab.cpp",
               "xsa/tests/lexical_superband_multiband_gate.py",
               "xsa/tests/lexical_superband_w32_w29_integration_gate.py",
               "lean/LexicalSuperband.lean", "lean/LexicalSuperbandMultiband.lean",
               "lean/lakefile.lean"]
        import hashlib
        lines = []
        for rel in src:
            q = ROOT / rel
            if q.exists():
                lines.append(f"{hashlib.sha256(q.read_bytes()).hexdigest()}  {rel}")
        (ev / "source.sha256").write_text("\n".join(lines) + "\n")
    print("LEXICAL_SUPERBAND_W32_W29_INTEGRATION_GATE_PASS "
          f"pairs={len(pair_state)} "
          f"pair1_bands={pair_state['pair1-fresh-small']['emit_b_paged']['bands']} "
          f"pair2_bands={pair_state['pair2-continued-open']['emit_b_paged']['bands']} "
          f"pair1_m13_fixes={pair_state['pair1-fresh-small']['stitch']['stats'].get('m13_repairs_applied', 0)} "
          f"pair2_m13_fixes={pair_state['pair2-continued-open']['stitch']['stats'].get('m13_repairs_applied', 0)} "
          f"refusals={len(summary['refusals'])} forbidden_spools=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
