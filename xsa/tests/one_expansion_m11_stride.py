#!/usr/bin/env python3
"""Compare one-expansion vs default m11 tuples and fragments for every stride.

Usage:
  one_expansion_m11_stride.py XSA RAW MAP COLUMNS WORK
      [--strides 4,5,6,7,8,9,10] [--groups 16 --workers 16 --lanes 16]
      [--target 1000000 --grant 1073741824 --cap 1073741824]

For each XSA_SA_STRIDE exponent in [4,10] both the default (runtime gate
unset) and gated (ONE_EXPANSION_PROTOTYPE=1) builds run on the same 100 MB
columns.  The check proves sampled-tail m11 does not need a separate persisted
TailRef store: every fragment byte and every (global_run, tail) m11 tuple is
identical, the gated fragment grid is exact (ownership=1, m11_samples_seed
equals the fragment sample total), the retained Wires expansion stays skipped
(expand_rows=0), and sampled-tail position reads stay zero.
"""
import argparse
import hashlib
import os
import shutil
import struct
import subprocess as sp
from pathlib import Path


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:])


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def parse_fragment(path):
    b = path.read_bytes()
    assert b[:8] == b"XSBFRG01", path
    v = struct.unpack_from("<32Q", b, 8)
    assert v[0] == 3, (path, v[0])
    hb = v[29]
    assert hb == 8 + 32 * 8 + 256 * 8, (path, hb)
    off = hb
    blocks = [struct.unpack_from("<7Q", b, off + 56 * i) for i in range(v[25])]
    off += 56 * v[25]
    for d in blocks:
        off += d[5] + d[6]
    run_base, runs_closed, stride = v[5], v[6], 1 << v[1]
    first = ((run_base + stride - 1) // stride) * stride
    m11 = []
    for k in range(v[26]):
        tail, = struct.unpack_from("<Q", b, off)
        off += 8
        run = first + k * stride
        assert run_base <= run < run_base + runs_closed, (path, run, run_base, runs_closed)
        m11.append((run, tail))
    return {"run_base": run_base, "runs_closed": runs_closed, "m11": m11}


def run_build(xsa, raw, docs_map, columns, work, a, env, stride):
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    cmd = [str(xsa), "build", "--pfp", str(raw), "--docs-map", str(docs_map),
           "--range-native-internal", str(columns), "--range-native-work", str(work),
           "--range-native-fragments", "--range-native-groups", str(a.groups),
           "--range-native-workers", str(a.workers),
           "--range-native-expand-lanes", str(a.lanes),
           "--range-native-target", str(a.target),
           "--range-native-grant", str(a.grant), "--range-native-cap", str(a.cap),
           "--allow-unpinned"]
    p = sp.run(cmd, capture_output=True, text=True, timeout=1800, env=env)
    assert p.returncode == 0, p.stderr[-8000:]
    return work / "range-fragment"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xsa", type=Path)
    ap.add_argument("raw", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("columns", type=Path)
    ap.add_argument("work", type=Path)
    ap.add_argument("--strides", default="4,5,6,7,8,9,10")
    ap.add_argument("--groups", type=int, default=16)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--lanes", type=int, default=16)
    ap.add_argument("--target", type=int, default=1_000_000)
    ap.add_argument("--grant", type=int, default=1 << 30)
    ap.add_argument("--cap", type=int, default=1 << 30)
    a = ap.parse_args()
    env_off = {k: v for k, v in os.environ.items() if k != "ONE_EXPANSION_PROTOTYPE"}
    env_on = dict(env_off, ONE_EXPANSION_PROTOTYPE="1")
    rows = None
    for tok in a.strides.split(","):
        exp = int(tok)
        assert 4 <= exp <= 10, exp
        env_off_s = dict(env_off, XSA_SA_STRIDE=str(exp))
        env_on_s = dict(env_off_s, ONE_EXPANSION_PROTOTYPE="1")
        base_d = run_build(a.xsa, a.raw, a.map, a.columns, a.work / f"d{exp}",
                           a, env_off_s, exp)
        base_o = run_build(a.xsa, a.raw, a.map, a.columns, a.work / f"o{exp}",
                           a, env_on_s, exp)
        assert (base_d / "index").read_bytes() == (base_o / "index").read_bytes(), exp
        frags = sorted((base_d / "fragments").glob("frag.*"),
                       key=lambda p: int(p.name.split(".")[1]))
        assert len(frags) == a.groups, (exp, len(frags))
        tuples_g = 0
        runs_total = 0
        prev = None
        all_runs = []
        for f in frags:
            g = int(f.name.split(".")[1])
            d = parse_fragment(f)
            o = parse_fragment(base_o / "fragments" / f.name)
            assert f.read_bytes() == (base_o / "fragments" / f.name).read_bytes(), (exp, g)
            assert d["m11"] == o["m11"], (exp, g)
            if prev is None:
                assert d["run_base"] == 0, (exp, g)
            else:
                assert d["run_base"] == prev, (exp, g)
            assert d["run_base"] + d["runs_closed"] == o["run_base"] + o["runs_closed"]
            prev = d["run_base"] + d["runs_closed"]
            for k, (run, tail) in enumerate(d["m11"]):
                assert run % (1 << exp) == 0, (exp, g, k, run)
                assert d["run_base"] <= run < d["run_base"] + d["runs_closed"], \
                    (exp, g, k, run)
                all_runs.append(run)
            tuples_g += len(d["m11"])
            runs_total += d["runs_closed"]
        want = (runs_total + (1 << exp) - 1) // (1 << exp)
        assert tuples_g == want, (exp, tuples_g, want)
        assert all_runs == list(range(0, runs_total, 1 << exp)), (exp, len(all_runs))
        stages = (base_o / "logs" / "stages.stderr").read_text()
        grid = [l for l in stages.splitlines() if l.startswith("ONE_EXPANSION_GRID ")]
        assert len(grid) == 1, (exp, grid)
        f = fields(grid[0])
        assert f["enabled"] == "1" and f["checked"] == str(a.groups), (exp, f)
        assert f["fallback"] == "0" and f["ownership"] == "1", (exp, f)
        assert f["position_reads"] == "0", (exp, f)
        assert f["exact_jobs"] == "0", (exp, f)
        assert int(f["m11_samples_seed"]) == tuples_g, (exp, f["m11_samples_seed"], tuples_g)
        wires = fields([l for l in stages.splitlines()
                        if l.startswith("RANGE_FRAG_WIRES ")][0])
        assert wires["expand_rows"] == "0", (exp, wires)
        retain = fields([l for l in stages.splitlines()
                         if l.startswith("RANGE_FRAG_RETAIN ")][0])
        if rows is None:
            rows = int(retain["replay_rows"])
        else:
            assert rows == int(retain["replay_rows"]), (exp, rows, retain)
        total = {"events": 0, "ordinary": 0, "deferred": 0, "finish": 0, "total": 0}
        wl = [l for l in stages.splitlines() if l.startswith("ONE_EXPANSION_WRITER ")]
        assert len(wl) == a.groups, (exp, len(wl))
        for l in wl:
            w = fields(l)
            assert w["state_ok"] == "1" and w["carry_ok"] == "1", (exp, w)
            for k in total:
                total[k] += int(w[k])
        assert total["events"] == runs_total, (exp, total, runs_total)
        assert total["total"] == total["ordinary"] + total["deferred"] + total["finish"]
        print(f"STRIDE exp={exp} stride={1 << exp} samples={tuples_g} "
              f"m11_samples_seed={f['m11_samples_seed']} runs={runs_total} "
              f"fragments_equal={a.groups}/{a.groups} m11_tuples_equal=1 "
              f"ownership={f['ownership']} position_reads={f['position_reads']} "
              f"expand_rows={wires['expand_rows']} replay_rows={rows} "
              f"events={total['events']} raw_chi={total['total']} "
              f"index_sha={sha(base_d / 'index')[:16]}", flush=True)
        shutil.rmtree(a.work / f"d{exp}", ignore_errors=True)
        shutil.rmtree(a.work / f"o{exp}", ignore_errors=True)
    print("ONE_EXPANSION_M11_STRIDE_PASS strides=" + a.strides)


if __name__ == "__main__":
    main()
