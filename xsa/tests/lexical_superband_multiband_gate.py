#!/usr/bin/env python3
"""Private W32 multi-band lexical-superband gate.

Exercises an exact complete-finite-key prefix superband with the W30 shape<->radix
directory selector, multi-band local Route/Emit, local Route refinement,
paged/parallel construction, lookahead, sparse local rank pages, and global
oracle parity (rows, production group m1/m4/m7/m10/m11/m12/m13, carry, chi,
chunks, tail-v2, context) on 100 MB / 1 GB.

All lab binaries are private compile+runtime gated (PFP_LEXICAL_SUPERBAND=1 and,
when compiled in, PFP_SHAPE_RADIX_DIRECTORY=1).  Default product paths/pins are
untouched.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess as sp
import sys

ROOT = Path(__file__).resolve().parents[2]
RECEIPT = ROOT / "gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment"
W28_DIR = RECEIPT / "lexical-superband"
W30_DIR = RECEIPT / "shape-radix-directory"
FORBIDDEN = ("rows.*", "sideband.*", "*.transport", "*.runs")

PROFILES = {
    "100m": {
        "raw": "/tmp/raw100",
        "columns": "/tmp/range-summary-100m/columns",
        "srdir": "/tmp/srdir100/dir.bin",
        "docs_map": "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map",
        "w28_manifest": W28_DIR / "manifest.json",
        "known_rows_sha": "fe8f55f102f91e15d176307b18ff60ee3c473f6a80528f27f7ce6a3692fd2546",
        "workers": 4,
        "grant": 1 << 30,
        "tiny_desc": 9,
        "short_desc": 16485,
        "short_rows": 16556,
        "closure": {"mode": "K9", "key": "09090909097d0a0909", "eq_desc": 80, "below_desc": 3021},
        "tiny_global": True,
        "fallback_view": True,
        "stream_probe": ("09", "0c", 1111918),
    },
    "1g": {
        "raw": "/tmp/raw1g",
        "columns": "/tmp/rowadm-parallel-16/columns",
        "srdir": "/tmp/srdir1g/dir.bin",
        "docs_map": "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/map",
        "w28_manifest": W28_DIR / "1gb" / "manifest.json",
        "known_rows_sha": "e4bd9c7257c1be54d3d9b366a8bb8f2d6a2f63cddff3174a2cb78c04bf3e8465",
        "workers": 16,
        "grant": 4 << 30,
        "tiny_desc": 125,
        "short_desc": 164240,
        "short_rows": 165626,
        "closure": {"mode": "K", "key": "09f09fa4930a09093c61207461726765743d225f626c616e6b2220687265663d22687474703a2f2f6175676d656e74696e67636f676e6974696f6e2e",
                    "eq_desc": 1, "below_desc": 787009},
        "tiny_global": False,
        "fallback_view": False,
        "stream_probe": None,
    },
}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def fields(line):
    out = {}
    for t in line.split()[1:]:
        if "=" in t:
            k, v = t.split("=", 1)
            out[k] = v
    return out


def lines_starting(text, prefix):
    return [s for s in text.splitlines() if s.startswith(prefix + " ")]


def find_line(text, prefix, last=True):
    lines = lines_starting(text, prefix)
    assert lines, f"missing {prefix} line:\n{text[-4000:]}"
    return fields(lines[-1] if last else lines[0])


def run(cmd, env, inp=None, timeout=900):
    return sp.run([str(x) for x in cmd], input=inp, capture_output=True, timeout=timeout, env=env)


def parse_sxi2_members(path):
    b = Path(path).read_bytes()
    assert b[:4] == b"SXI2", (path, b[:4])
    version = struct.unpack_from("<I", b, 4)[0]
    n, k, r = struct.unpack_from("<QQQ", b, 8)
    count, hs = struct.unpack_from("<II", b, 32)
    length, flags = struct.unpack_from("<QQ", b, 40)
    assert version == 10 and length == len(b), (path, version, length, len(b))
    assert hs == 64 + 40 * count and count >= 7, (path, hs, count)
    dir_at = len(b) - 40 * count
    members = {}
    for i in range(count):
        mid, codec, off, nbytes, ncount = struct.unpack_from("<IIQQQ", b, dir_at + 40 * i)
        assert off + nbytes <= len(b), (path, mid, off, nbytes, len(b))
        payload = b[off:off + nbytes]
        members[mid] = {"codec": codec, "offset": off, "bytes": nbytes,
                        "count": ncount, "sha256": sha(payload), "payload": payload}
    return {"bytes": len(b), "sha256": sha(b), "members": members}


def strip_metadata(man):
    m = json.loads(json.dumps(man))
    # Scratch timings, scan counts and local metadata bytes are runtime
    # instrumentation, not the manifest contract.  W29 keeps the legacy W28
    # fields and adds v2 boundary/entry/exit sections; W32 gate compares the
    # legacy projection against the W28 receipt below.
    m.pop("scratch", None)
    return m


def legacy_w28_projection(man):
    """Project the merged W29 v2 manifest onto the stored W28 v1 schema."""
    b = man["boundary"]
    p = man["prev_defaults"]
    return {
        "magic": "XSBANDM1",
        "version": 1,
        "contract": man["contract"],
        "key_lo_hex": man["key_lo_hex"],
        "key_hi_hex": man["key_hi_hex"],
        "row_base": man["row_base"],
        "rows": man["rows"],
        "run_base": man["run_base"],
        "descriptor_count": man["descriptor_count"],
        "descriptor_rows": man["descriptor_rows"],
        "type_count": man["type_count"],
        "type_lo": man["type_lo"],
        "type_hi": man["type_hi"],
        "rank_lo": man["rank_lo"],
        "rank_hi": man["rank_hi"],
        "rank_count": man["rank_count"],
        "head_group_count": man["head_group_count"],
        "prev_defaults": {
            "incoming_key_hex": p["incoming_key_hex"],
            "incoming_rank": p["incoming_rank"],
            "row0_p": p["row0_p"],
            "row0_h": p["row0_h"],
            "row0_b": p["row0_b"],
            "end_boundary": "fresh",
        },
        "boundary": {
            k: b[k] for k in (
                "left", "closure_ok", "equal_split",
                "last_included_key_len", "last_included_key_hex", "last_included_key_fnv64",
                "last_included_type", "last_included_off",
                "first_excluded_key_len", "first_excluded_key_hex", "first_excluded_key_fnv64",
                "first_excluded_type", "first_excluded_off",
                "excluded_descriptors", "excluded_rows", "rows_after")
        },
        "shape_census": man["shape_census"],
        "total": man["total"],
    }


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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", choices=sorted(PROFILES), default="100m")
    ap.add_argument("--compile", action="store_true")
    ap.add_argument("--lab-dir", type=Path)
    ap.add_argument("--lab-nodir", type=Path)
    ap.add_argument("--lab-paged", type=Path)
    ap.add_argument("--raw", type=Path)
    ap.add_argument("--columns", type=Path)
    ap.add_argument("--srdir", type=Path)
    ap.add_argument("--docs-map", type=Path)
    ap.add_argument("--xsa", type=Path, default=Path("/tmp/w27-target-opt/release/xsa"))
    ap.add_argument("--xsa-finish", type=Path,
                    default=Path("/home/erikg/.cache/xsa/247450338ea4e8071eaf4e7623d7ffd9036d0481eab3f72abcbffeb2ab8e4a9d/xsa_finish"))
    ap.add_argument("--w28-manifest", type=Path)
    ap.add_argument("--known-rows-sha", default=None)
    ap.add_argument("--key-hi", default="0a")
    ap.add_argument("--target", type=int, default=4096)
    ap.add_argument("--exact-target", type=int, default=64)
    ap.add_argument("--workers", type=int)
    ap.add_argument("--grant", type=int)
    ap.add_argument("--work", type=Path)
    ap.add_argument("--evidence", type=Path)
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--skip-artifacts", action="store_true")
    a = ap.parse_args()
    prof = PROFILES[a.profile]
    raw = a.raw or Path(prof["raw"])
    cols = a.columns or Path(prof["columns"])
    srdir = a.srdir or Path(prof["srdir"])
    docs_map = a.docs_map or Path(prof["docs_map"])
    w28_manifest = a.w28_manifest or Path(prof["w28_manifest"])
    known_sha = a.known_rows_sha or prof["known_rows_sha"]
    workers = a.workers or prof["workers"]
    grant = a.grant or prof["grant"]
    if a.work:
        work = a.work
        if work.exists():
            shutil.rmtree(work)
    else:
        work = Path("/tmp") / f"xsa-lexical-superband-multiband-{a.profile}-{os.getpid()}"
    work.mkdir(parents=True, exist_ok=True)
    ev = a.evidence
    if ev:
        ev.mkdir(parents=True, exist_ok=True)
    commands = []
    summary = {
        "profile": a.profile,
        "loadavg_at_start": os.getloadavg(),
        "key_hi": a.key_hi,
        "target": a.target,
        "fixture": {
            "raw_bytes": raw.stat().st_size,
            "columns": str(cols),
            "vocab_bytes": (cols / "vocab").stat().st_size,
            "refs_bytes": (cols / "phrases.ref").stat().st_size,
            "srdir": str(srdir),
            "srdir_bytes": srdir.stat().st_size,
            "srdir_sha256": sha(srdir.read_bytes()) if srdir.stat().st_size <= 256 * 1024 * 1024 else "digest_only",
        },
    }
    if summary["fixture"]["srdir_sha256"] == "digest_only":
        h = hashlib.sha256()
        with open(srdir, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        summary["fixture"]["srdir_sha256"] = h.hexdigest()

    def log_evidence(name, data):
        if ev:
            p = ev / name
            p.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(data, bytes):
                p.write_bytes(data)
            else:
                p.write_text(data)

    # ---- compile private labs ----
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

    # ---- runtime gate refusals ----
    refusals = {}
    p = run([lab_dir, "manifest", raw, cols, a.key_hi], env_base, timeout=30)
    assert p.returncode == 75 and b"runtime gate PFP_LEXICAL_SUPERBAND=1 required" in p.stderr, (p.returncode, p.stderr)
    refusals["lexical_gate"] = {"rc": p.returncode, "named": True}
    p = run([lab_dir, "manifest", raw, cols, a.key_hi], env_nodir, timeout=30)
    assert p.returncode == 75 and b"runtime gate PFP_SHAPE_RADIX_DIRECTORY=1 required" in p.stderr, (p.returncode, p.stderr)
    refusals["srdir_gate"] = {"rc": p.returncode, "named": True}
    p = run([lab_nodir, "manifest", raw, cols, a.key_hi, "--dir", srdir], env_nodir, timeout=30)
    assert p.returncode == 75 and b"requires PFP_SHAPE_RADIX_DIRECTORY" in p.stderr, (p.returncode, p.stderr[-500:])
    refusals["no_dir_compile"] = {"rc": p.returncode, "named": True}
    summary["runtime_gate_refusals"] = refusals

    # ---- manifest: directory selector + W28 scan fallback ----
    man_dir_path = work / "manifest-dir.json"
    cmd = [lab_dir, "manifest", raw, cols, a.key_hi, "--dir", srdir, "--out", man_dir_path]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_lab, timeout=a.timeout)
    log_evidence("manifest-dir.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    man = json.loads(man_dir_path.read_text())
    log_evidence("manifest.json", man_dir_path.read_bytes())
    sel_dir = find_line(p.stderr.decode(errors="replace"), "PFP_SUPERBAND_SELECT")
    assert sel_dir["mode"] == "dispatch" and sel_dir["broad_fallback"] == "0", sel_dir
    summary["manifest_selector"] = sel_dir
    assert man["row_base"] == 0 and man["run_base"] == 0
    assert man["rows"] == man["descriptor_rows"] + 1
    assert man["boundary"]["closure_ok"] is True and man["boundary"]["equal_split"] is False
    assert man["boundary"]["left"] == "empty"
    assert bytes.fromhex(man["boundary"]["last_included_key_hex"]) < bytes.fromhex(man["boundary"]["first_excluded_key_hex"])
    assert man["boundary"]["first_excluded_key_hex"].startswith(a.key_hi)
    sc = man["shape_census"]
    assert sum(e["descriptors"] for e in sc) == man["total"]["total_descriptors"]
    assert sum(e["rows"] for e in sc) == man["total"]["n"]
    if len(a.key_hi) == 2:
        th = int(a.key_hi, 16)
        assert sum(e["descriptors"] for e in sc if e["radix"] < th) == man["descriptor_count"]
        assert sum(e["rows"] for e in sc if e["radix"] < th) == man["descriptor_rows"]
        assert sum(e["descriptors"] for e in sc if e["radix"] >= th) == man["boundary"]["excluded_descriptors"]
        assert sum(e["rows"] for e in sc if e["radix"] >= th) == man["boundary"]["excluded_rows"]
    w28 = json.loads(w28_manifest.read_text())
    w28_diff = diff_paths(legacy_w28_projection(man), strip_metadata(w28))
    assert not w28_diff, f"W32 manifest differs from W28 manifest: {w28_diff[:10]}"
    summary["manifest_w28_parity"] = {"equal": True, "compared_without_metadata_bytes": True,
                                      "compared_as_legacy_w28_projection": True,
                                      "w28_manifest": str(w28_manifest)}
    # Exact non-directory selector fallback.
    man_nodir_path = work / "manifest-nodir.json"
    cmd = [lab_nodir, "manifest", raw, cols, a.key_hi, "--out", man_nodir_path]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_nodir, timeout=a.timeout)
    log_evidence("manifest-nodir.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    man_nodir = json.loads(man_nodir_path.read_text())
    fallback_diff = diff_paths(strip_metadata(man_nodir), strip_metadata(man))
    assert not fallback_diff, f"W28 exact fallback manifest differs: {fallback_diff[:10]}"
    summary["manifest_exact_fallback"] = {"equal": True, "local_metadata_bytes": man_nodir["scratch"]["local_metadata_bytes"]}

    # ---- selector interval battery: empty, tiny, short/terminal key, exact-key closure, stream fallback ----
    def select(lo, hi):
        cmd = [lab_dir, "select", cols, srdir, lo, hi]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, env_lab, timeout=a.timeout)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        return find_line(p.stderr.decode(errors="replace"), "SUPERBAND_SELECT")

    battery = {}
    st = select("-", "00")
    assert st["mode"] == "empty" and st["descriptors"] == "0" and st["rows"] == "0", st
    battery["empty_prefix_00"] = st
    st = select("-", "02")
    assert st["mode"] == "dispatch" and int(st["descriptors"]) == prof["tiny_desc"], st
    battery["tiny_prefix_02"] = st
    st = select("1e", "1f")
    assert st["mode"] == "dispatch" and st["terminal_short_selected"] == "1", st
    assert int(st["descriptors"]) == prof["short_desc"] and int(st["rows"]) == prof["short_rows"], st
    battery["short_terminal_prefix_1e"] = st
    cl = prof["closure"]
    K = cl["key"]
    st = select(K, K + "00")
    assert st["mode"] == "dispatch" and int(st["descriptors"]) == cl["eq_desc"], st
    battery["equal_key_exact"] = st
    st = select("-", K)
    assert int(st["descriptors"]) == cl["below_desc"], st
    battery["equal_key_below"] = st
    if prof["stream_probe"]:
        lo, hi, want = prof["stream_probe"]
        st = select(lo, hi)
        assert st["mode"] == "stream_scan" and int(st["descriptors"]) == want, st
        battery["stream_scan_fallback"] = st
    summary["selector_battery"] = battery

    # Shared directory instance/cache across slices (one open, repeated intervals).
    ms_slices = ["-", a.key_hi, "-", a.key_hi, "1e", "1f", "-", "02"]
    cmd = [lab_dir, "multi-select", cols, srdir] + ms_slices
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_lab, timeout=a.timeout)
    log_evidence("multi-select.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    summary["shared_selector_cache"] = find_line(p.stderr.decode(errors="replace"), "SUPERBAND_MULTI_SELECT_SUMMARY")

    # ---- SuperbandView oracle ----
    cmd = [lab_dir, "view-oracle", raw, cols, a.key_hi, "--workers", str(workers),
           "--grant", str(grant), "--dir", srdir]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_lab, timeout=a.timeout)
    log_evidence("view-oracle.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    vo = find_line(p.stderr.decode(errors="replace"), "SUPERBAND_VIEW_ORACLE")
    assert vo["selected"] == str(man["rank_count"]) and vo["mismatches"] == "0", vo
    summary["view_oracle"] = dict(vo, pass_=True)
    if prof["fallback_view"]:
        cmd = [lab_nodir, "view-oracle", raw, cols, a.key_hi, "--workers", str(workers),
               "--grant", str(grant)]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, env_nodir, timeout=a.timeout)
        log_evidence("view-oracle-nodir.stderr", p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        vof = find_line(p.stderr.decode(errors="replace"), "SUPERBAND_VIEW_ORACLE")
        assert vof["selected"] == vo["selected"] and vof["mismatches"] == "0", vof
        summary["view_oracle_fallback"] = dict(vof, pass_=True)

    # ---- local Route/Emit: flat multi-band, paged/parallel/lookahead, exact-job/Planner arms ----
    def emit_local(lab, key_hi, tag, env, target=None, slots=None):
        scratch = work / f"scratch-{tag}"
        scratch.mkdir(parents=True, exist_ok=True)
        cmd = [lab, "emit-local", raw, cols, key_hi, "--workers", str(workers),
               "--grant", str(grant), "--work", scratch, "--dir", srdir]
        if target is not None:
            cmd += ["--target", str(target)]
        if slots is not None:
            cmd += ["--emit-slots", str(slots)]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, env, timeout=a.timeout)
        log_evidence(f"emit-local-{tag}.stderr", p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        text = p.stderr.decode(errors="replace")
        assert "PFP_VIEW_PHASES" not in text, "local emit built a global View"
        return p.stdout, find_line(text, "SUPERBAND_EMIT_LOCAL"), text

    local_flat, el_flat, t_flat = emit_local(lab_dir, a.key_hi, "flat", env_lab, target=a.target)
    assert int(el_flat["rows"]) == man["rows"] and len(local_flat) == man["rows"] * 12
    assert int(el_flat["bands"]) > 1 and int(el_flat["jobs"]) == int(el_flat["bands"]), el_flat
    assert int(el_flat["refine_splits"]) > 0, el_flat
    assert int(el_flat["local_base_pages"]) == man["type_count"], el_flat
    assert int(el_flat["pages"]) < man["total"]["m"], (el_flat["pages"], man["total"]["m"])
    assert int(el_flat["pages"]) < int(el_flat["local_base_pages"]) * 4, el_flat
    summary["emit_local_flat"] = el_flat
    summary["emit_local_flat"]["rows12_sha256"] = sha(local_flat)
    assert sha(local_flat) == known_sha, (sha(local_flat), known_sha)

    local_paged, el_paged, t_paged = emit_local(lab_paged, a.key_hi, "paged", env_paged, target=a.target)
    assert local_paged == local_flat, "paged/parallel/lookahead local rows differ from flat local rows"
    assert "PFP_ROUTE_DIRECTORY phase=publish" in t_paged and "PFP_ROUTE_CONSTRUCTION" in t_paged, t_paged[-3000:]
    assert "PFP_ROUTE_PARALLEL mode=lookahead" in t_paged and "PFP_ROUTE_LOOKAHEAD mode=first_divergence" in t_paged, t_paged[-3000:]
    assert "fallback=0" in t_paged, t_paged[-3000:]
    la = find_line(t_paged, "PFP_ROUTE_LOOKAHEAD")
    par = find_line(t_paged, "PFP_ROUTE_PARALLEL")
    assert int(la["parents"]) > 0 and int(par["splits"]) > 0, (la, par)
    summary["emit_local_paged_parallel_lookahead"] = dict(el_paged, local_equals_flat=True)
    summary["route_lookahead"] = la
    summary["route_parallel"] = par

    # 100 MB exact-job / Planner-local-split arm (target and arena below the equal-key group size).
    exact_arm = None
    if prof["tiny_global"]:
        local_exact, el_exact, t_exact = emit_local(lab_dir, a.key_hi, "exact", env_lab,
                                                     target=a.exact_target, slots=a.exact_target)
        assert local_exact == local_flat, "exact-job/Planner local rows differ"
        notes = lines_starting(t_exact, "PFP_RADIX_NOTE")
        eqs = lines_starting(t_exact, "PFP_EQUALITY_SPLIT")
        assert notes and eqs, (len(notes), len(eqs))
        assert int(el_exact["refine_keep"]) > 0 and int(el_exact["refine_unary"]) > 0, el_exact
        exact_arm = {"emit": el_exact, "radix_note_lines": len(notes),
                     "equality_split_lines": len(eqs), "local_equals_flat": True}
    else:
        local_exact, el_exact, t_exact = emit_local(lab_dir, a.key_hi, "exact", env_lab,
                                                     target=a.exact_target, slots=a.exact_target)
        assert local_exact == local_flat, "exact-job/Planner local rows differ"
        notes = lines_starting(t_exact, "PFP_RADIX_NOTE")
        eqs = lines_starting(t_exact, "PFP_EQUALITY_SPLIT")
        assert notes and eqs, (len(notes), len(eqs))
        assert int(el_exact["refine_keep"]) > 0 and int(el_exact["refine_unary"]) > 0, el_exact
        exact_arm = {"emit": el_exact, "radix_note_lines": len(notes),
                     "equality_split_lines": len(eqs), "local_equals_flat": True}
    summary["emit_local_exact_job_planner_split"] = exact_arm

    # Tiny prefix local emit and (100 MB) global oracle parity.
    local_tiny, el_tiny, _ = emit_local(lab_dir, "02", "tiny", env_lab)
    tiny_desc = int(battery["tiny_prefix_02"]["descriptors"])
    tiny_rows = int(battery["tiny_prefix_02"]["rows"])
    assert int(el_tiny["rows"]) == tiny_rows + 1 and len(local_tiny) == (tiny_rows + 1) * 12, el_tiny
    summary["emit_local_tiny"] = el_tiny
    if prof["tiny_global"]:
        tiny_global_scratch = work / "global-scratch-tiny"
        tiny_global_scratch.mkdir(parents=True, exist_ok=True)
        cmd = [lab_nodir, "emit-global", raw, cols, "02", str(tiny_rows + 1),
               "--workers", str(workers), "--grant", str(grant), "--work", tiny_global_scratch]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, env_nodir, timeout=a.timeout)
        log_evidence("emit-global-tiny.stderr", p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        assert p.stdout == local_tiny, "tiny local rows differ from global oracle"
        summary["emit_global_tiny"] = dict(find_line(p.stderr.decode(errors="replace"), "SUPERBAND_EMIT_GLOBAL"),
                                           local_equals_global=True)

    # ---- full global View/Route/Emit oracle prefix row stream ----
    global_scratch = work / "global-scratch"
    global_scratch.mkdir(parents=True, exist_ok=True)
    cmd = [lab_nodir, "emit-global", raw, cols, a.key_hi, str(man["rows"]),
           "--workers", str(workers), "--grant", str(grant), "--work", global_scratch]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_nodir, timeout=a.timeout)
    log_evidence("emit-global.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    global_rows = p.stdout
    eg = find_line(p.stderr.decode(errors="replace"), "SUPERBAND_EMIT_GLOBAL")
    assert len(global_rows) == len(local_flat), (len(global_rows), len(local_flat))
    assert local_flat == global_rows, "local multi-band rows differ from global oracle prefix"
    summary["emit_global"] = eg

    mv = memoryview(local_flat)
    rows = [struct.unpack_from("<III", mv, 12 * i) for i in range(man["rows"])]
    assert rows[0][0] == man["total"]["n"] and rows[0][1] == 0 and (rows[0][2] & 511) == man["prev_defaults"]["row0_b"]
    raw_bytes = raw.read_bytes()
    n = len(raw_bytes)
    pred = bytes((r[2] & 511) for r in rows)
    pos_sha = sha(b"".join(struct.pack("<I", r[0]) for r in rows))
    lcp_sha = sha(b"".join(struct.pack("<I", r[1]) for r in rows))
    head_bytes = bytes((raw_bytes[r[0]] if r[0] < n else 255) for r in rows)
    run_syms, run_lens = [], []
    prev = None
    for i, b in enumerate(pred):
        if prev is not None and b == prev:
            run_lens[-1] += 1
        else:
            run_syms.append(b); run_lens.append(1); prev = b
    runs = len(run_syms)
    run_seq_sha = sha(b"".join(struct.pack("<II", s, l) for s, l in zip(run_syms, run_lens)))
    summary["rows"] = {
        "count": len(rows), "bytes": len(local_flat), "sha256": sha(local_flat),
        "position_sha256": pos_sha, "lcp_sha256": lcp_sha,
        "head_sha256": sha(head_bytes), "predecessor_sha256": sha(pred),
        "run_count": runs, "run_sequence_sha256": run_seq_sha,
        "local_equals_global": True, "matches_w28_known_sha256": sha(local_flat) == known_sha,
    }

    # VM / locality accounting from the Route phase ledger.
    local_phases = find_line(t_flat, "PFP_RADIX_PHASES")
    global_phases = find_line(p.stderr.decode(errors="replace"), "PFP_RADIX_PHASES")
    summary["vm_accounting"] = {
        "local_route_phases": local_phases,
        "global_route_phases": global_phases,
        "local_pages_count": int(el_flat["pages"]),
        "local_base_pages": int(el_flat["local_base_pages"]),
        "global_pages_count_est_from_bytes": None,
        "local_pages_bytes": int(el_flat["pages_bytes"]),
        "global_pages_bytes": int(eg["pages_bytes"]),
        "local_metadata_bytes": int(el_flat["local_metadata_bytes"]),
        "global_view_scratch_bytes": int(eg["view_scratch_bytes"]),
        "local_posting_extent": int(el_flat["posting_extent"]),
        "global_posting_extent": int(eg["posting_extent"]),
        "local_arena_bytes": int(el_flat["arena_bytes"]),
        "global_arena_bytes": int(eg["arena_bytes"]),
        "local_total_s": float(el_flat["total_s"]),
        "global_total_s": float(eg["total_s"]),
        "local_view_s": float(el_flat["view_s"]),
        "local_route_s": float(el_flat["route_s"]),
        "local_expand_s": float(el_flat["expand_s"]),
        "global_engine_s": float(eg["engine_s"]),
        "global_expand_s": float(eg["expand_s"]),
        "note": "global oracle expands its first full band to supply the prefix; times are not a matched speed claim",
    }
    lm_meta = int(el_flat["local_metadata_bytes"])
    gm_view = int(eg["view_scratch_bytes"])
    lm_post = int(el_flat["posting_extent"])
    gm_post = int(eg["posting_extent"])
    assert lm_meta < gm_view and lm_post < gm_post, (lm_meta, gm_view, lm_post, gm_post)
    assert int(el_flat["pages_bytes"]) < int(eg["pages_bytes"]), (el_flat["pages_bytes"], eg["pages_bytes"])
    summary["working_disk"] = {
        "local_metadata_bytes": lm_meta, "global_view_scratch_bytes": gm_view,
        "metadata_ratio": lm_meta / gm_view,
        "local_posting_extent": lm_post, "global_posting_extent": gm_post,
        "posting_ratio": lm_post / gm_post,
        "local_pages_bytes": int(el_flat["pages_bytes"]), "global_pages_bytes": int(eg["pages_bytes"]),
        "pages_ratio": int(el_flat["pages_bytes"]) / max(1, int(eg["pages_bytes"])),
        "local_pages": int(el_flat["pages"]), "local_base_pages": int(el_flat["local_base_pages"]),
        "local_arena_bytes": int(el_flat["arena_bytes"]), "global_arena_bytes": int(eg["arena_bytes"]),
        "local_wall_s": float(el_flat["total_s"]), "global_wall_s": float(eg["total_s"]),
    }

    # ---- production fragments / chi / context local vs global ----
    if not a.skip_artifacts:
        hist = cols / "histogram"
        xf = a.xsa_finish
        assert xf.is_file(), f"xsa_finish missing: {xf}"
        assert a.xsa.is_file(), f"xsa missing: {a.xsa}"
        rows_arg = f"0:{man['rows']}"
        art = {"local": work / "local_art", "global": work / "global_art"}
        row_inputs = {"local": local_flat, "global": global_rows}
        fin = {}
        for side in ("local", "global"):
            d = art[side]; d.mkdir(parents=True, exist_ok=True)
            (d / "scratch").mkdir(exist_ok=True)
            env = dict(env_base, XSA_PFP_FRAGMENT_WRITER="1", XSA_SA_STRIDE="6")
            cmd = [xf, "--from-rows", hist, d / "scratch", d / "group",
                   "--rows", rows_arg, "--carry-out", d / "carry",
                   "--chi-fragment", d / "group-chi", "--end-boundary", "fresh"]
            commands.append(" ".join(map(str, cmd)))
            p = run(cmd, env, inp=row_inputs[side], timeout=a.timeout)
            log_evidence(f"{side}-group.stderr", p.stderr)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
            cmd = [xf, "--from-rows", hist, d / "scratch", "",
                   "--rows", rows_arg, "--carry-out", d / "carry-chi",
                   "--chi-fragment", d / "chi", "--chi-only", "--end-boundary", "fresh"]
            commands.append(" ".join(map(str, cmd)))
            p = run(cmd, env, inp=row_inputs[side], timeout=a.timeout)
            log_evidence(f"{side}-chi.stderr", p.stderr)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
            envc = dict(env, PFP_COMPRESSED_CHI_CHUNKS="1")
            cmd = [xf, "--from-rows", hist, d / "scratch", "",
                   "--rows", rows_arg, "--carry-out", d / "carry-chunk",
                   "--chi-fragment", d / "chunks", "--chi-only", "--end-boundary", "fresh"]
            commands.append(" ".join(map(str, cmd)))
            p = run(cmd, envc, inp=row_inputs[side], timeout=a.timeout)
            log_evidence(f"{side}-chunks.stderr", p.stderr)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
            assert b"XSA_FINISH_CHI_CHUNKS" in p.stderr, p.stderr[-2000:]
            envcx = dict(env_base, XSA_CTX_ROWS=rows_arg, XSA_CTX_TAIL="xsa-range-tail-v2",
                         XSA_M20_LOOKUPS="direct")
            cmd = [a.xsa, "stream-context", raw, docs_map]
            commands.append(" ".join(map(str, cmd)))
            p = run(cmd, envcx, inp=row_inputs[side], timeout=a.timeout)
            log_evidence(f"{side}-context.stderr", p.stderr)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
            assert b"XSAFRGT2" in p.stdout[:8] and len(p.stdout) > 16, p.stdout[:16]
            assert f"rows={man['rows']} first=0".encode() in p.stderr, p.stderr[-1000:]
            fin[side] = {"tail": p.stdout}
        for fname in ("group", "carry", "chi", "carry-chi", "chunks", "carry-chunk"):
            lb = (art["local"] / fname).read_bytes()
            gb = (art["global"] / fname).read_bytes()
            assert lb == gb, f"local/global {fname} differs"
        assert fin["local"]["tail"] == fin["global"]["tail"], "context tail-v2 differs"
        lg = parse_sxi2_members(art["local"] / "group")
        gg = parse_sxi2_members(art["global"] / "group")
        assert lg["sha256"] == gg["sha256"]
        assert sorted(lg["members"]) == [1, 4, 7, 10, 11, 12, 13], sorted(lg["members"])
        for mid in lg["members"]:
            assert lg["members"][mid]["sha256"] == gg["members"][mid]["sha256"], f"m{mid} differs"
        lb = (art["local"] / "chi").read_bytes()
        assert len(lb) % 8 == 0 and lb
        wl = struct.unpack(f"<{len(lb)//8}Q", lb)
        gl = struct.unpack(f"<{len((art['global'] / 'chi').read_bytes())//8}Q",
                           (art["global"] / "chi").read_bytes())
        assert sorted(wl) == sorted(gl) and len(wl) == len(gl), "chi multiset differs"
        comp = (art["local"] / "chunks").read_bytes()
        assert comp[:8] == b"XSCHIWC1"
        summary["artifacts"] = {
            "group_bytes": lg["bytes"], "group_sha256": lg["sha256"],
            "members": {f"m{mid}": {"bytes": v["bytes"], "count": v["count"], "sha256": v["sha256"]}
                        for mid, v in sorted(lg["members"].items())},
            "carry_bytes": len((art["local"] / "carry").read_bytes()),
            "carry_sha256": sha((art["local"] / "carry").read_bytes()),
            "chi_entries": len(wl),
            "chi_sorted_sha256": sha(b"".join(struct.pack("<Q", x) for x in sorted(wl))),
            "chi_fragment_bytes": len(lb), "chi_fragment_sha256": sha(lb),
            "compressed_chunks_bytes": len(comp), "compressed_chunks_sha256": sha(comp),
            "tail_bytes": len(fin["local"]["tail"]), "tail_sha256": sha(fin["local"]["tail"]),
            "local_equals_global": True,
        }

    # ---- forbidden spools / residue ----
    bad = []
    for pat in FORBIDDEN:
        bad.extend(str(x) for x in work.rglob(pat))
    assert not bad, f"forbidden scratch artifacts: {bad[:5]}"
    summary["forbidden_spools"] = []
    summary["commands"] = commands
    log_evidence("commands.txt", "\n".join(commands) + "\n")
    if ev:
        (ev / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        src = ["xsa/runtime/rolling/lexical_superband.hpp",
               "xsa/runtime/rolling/shape_radix_directory.hpp",
               "xsa/runtime/rolling/finite_route_bits.hpp",
               "xsa/runtime/rolling/finite_route64.hpp",
               "xsa/tests/lexical_superband_lab.cpp",
               "xsa/tests/lexical_superband_multiband_gate.py",
               "lean/LexicalSuperbandMultiband.lean", "lean/lakefile.lean"]
        lines = []
        for rel in src:
            q = ROOT / rel
            if q.exists():
                lines.append(f"{sha(q.read_bytes())}  {rel}")
        (ev / "source.sha256").write_text("\n".join(lines) + "\n")
    print("LEXICAL_SUPERBAND_MULTIBAND_GATE_PASS profile=%s rows=%d descriptors=%d bands=%s "
          "refine_splits=%s look_passes=%s pages=%s/%s metadata=%d/%d postings=%d/%d "
          "group_sha=%s rows_sha=%s" % (
              a.profile, man["rows"], man["descriptor_count"], el_flat["bands"],
              el_flat["refine_splits"], la["passes"], el_flat["pages"], man["total"]["m"],
              lm_meta, gm_view, lm_post, gm_post,
              summary.get("artifacts", {}).get("group_sha256", "skipped")[:16],
              sha(local_flat)[:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
