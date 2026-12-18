#!/usr/bin/env python3
"""Private W28 lexical-superband vertical-slice gate.

Checks, on the 100 MB fixture:
  * the prefix superband manifest from a sequential vocab/phrases.ref scan
    (contiguous complete-key prefix, closed at the boundary, no global Route);
  * SuperbandView against the existing global rawview::View oracle for every
    selected local rank and every mapped outside successor rank;
  * local Route/Engine/Emit row stream (position, LCP, predecessor/head byte,
    head/run sequence) against the full global View/Route/Emit oracle;
  * production xsa_finish group m1/m4/m7/m10/m11/m12/m13, witness chi fragment
    (raw and compressed chunks), carry and stream-context tail-v2 artifacts,
    comparing local and global-oracle streams byte-for-byte;
  * no row/sideband/transport/runs spool and local scratch/working-disk bounds.

The lab is a private test binary compiled with -DPFP_LEXICAL_SUPERBAND and
requires the runtime gate PFP_LEXICAL_SUPERBAND=1.  Default product paths and
pins are untouched.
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

DEFAULT_INPUTS = "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs"
DEFAULT_COLUMNS = "/tmp/range-summary-100m/columns"
FORBIDDEN = ("rows.*", "sideband.*", "*.transport", "*.runs")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def fields(line):
    toks = line.split()
    out = {}
    for t in toks[1:]:
        if "=" in t:
            k, v = t.split("=", 1)
            out[k] = v
    return out


def find_line(stderr, prefix, last=True):
    lines = [s for s in stderr.splitlines() if s.startswith(prefix + " ")]
    assert lines, f"missing {prefix} line in stderr:\n{stderr[-4000:]}"
    return fields(lines[-1] if last else lines[0])


def run(cmd, env, inp=None, timeout=600):
    p = sp.run([str(x) for x in cmd], input=inp, capture_output=True, timeout=timeout, env=env)
    return p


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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lab", type=Path)
    ap.add_argument("--compile", action="store_true")
    ap.add_argument("--xsa", type=Path, default=Path("/tmp/w27-target-opt/release/xsa"))
    ap.add_argument("--xsa-finish", type=Path)
    ap.add_argument("--raw", type=Path, default=Path(DEFAULT_INPUTS) / "raw")
    ap.add_argument("--map", dest="docs_map", type=Path, default=Path(DEFAULT_INPUTS) / "map")
    ap.add_argument("--columns", type=Path, default=Path(DEFAULT_COLUMNS))
    ap.add_argument("--work", type=Path)
    ap.add_argument("--evidence", type=Path)
    ap.add_argument("--key-hi", default="0a")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--grant", type=int, default=1 << 30)
    ap.add_argument("--timeout", type=int, default=600)
    a = ap.parse_args()
    root = Path(__file__).resolve().parents[2]
    if a.work:
        work = a.work
        if work.exists():
            shutil.rmtree(work)
    else:
        work = Path("/tmp") / f"xsa-lexical-superband-{os.getpid()}"
    work.mkdir(parents=True, exist_ok=True)
    ev = a.evidence
    if ev:
        ev.mkdir(parents=True, exist_ok=True)
    commands = []
    summary = {"key_hi": a.key_hi, "fixture": {
        "raw_bytes": a.raw.stat().st_size, "columns": str(a.columns)}}

    def log_evidence(name, data):
        if ev:
            p = ev / name
            p.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(data, bytes):
                p.write_bytes(data)
            else:
                p.write_text(data)

    # ---- compile lab (private gate; not part of the product tree/build) ----
    lab = a.lab
    if lab is None or a.compile:
        lab = work / "lexical_superband_lab"
        cmd = ["g++", "-O2", "-std=c++20", "-fopenmp", "-pthread",
               "-DPFP_LEXICAL_SUPERBAND", "-I", root / "xsa" / "runtime",
               root / "xsa" / "tests" / "lexical_superband_lab.cpp", "-o", lab]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, dict(os.environ), timeout=300)
        log_evidence("compile.log", p.stdout + p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    lab = lab.resolve()
    env_base = dict(os.environ)
    for k in ("PFP_COMPRESSED_CHI_CHUNKS", "XSA_CTX_TAIL", "XSA_CTX_ROWS", "XSA_M20_LOOKUPS",
              "XSA_CTX_SIDEBAND", "XSA_CTX_SIDEBAND_FD", "PFP_LEXICAL_SUPERBAND"):
        env_base.pop(k, None)
    env_lab = dict(env_base, PFP_LEXICAL_SUPERBAND="1")

    # ---- runtime gate refusal ----
    p = run([lab, "manifest", a.raw, a.columns, a.key_hi], env_base, timeout=30)
    assert p.returncode == 75 and b"runtime gate PFP_LEXICAL_SUPERBAND=1 required" in p.stderr, (p.returncode, p.stderr)
    summary["runtime_gate_refusal"] = {"rc": p.returncode, "named": True}

    # ---- 1. manifest / descriptor selector (no global View/Route) ----
    manifest_path = work / "manifest.json"
    cmd = [lab, "manifest", a.raw, a.columns, a.key_hi, "--out", manifest_path]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_lab, timeout=120)
    log_evidence("manifest.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    man = json.loads(manifest_path.read_text())
    log_evidence("manifest.json", manifest_path.read_bytes())
    assert man["row_base"] == 0 and man["run_base"] == 0
    assert man["rows"] == man["descriptor_rows"] + 1
    assert man["descriptor_count"] > 0 and man["rank_count"] > 0
    assert man["boundary"]["closure_ok"] is True and man["boundary"]["equal_split"] is False
    assert man["boundary"]["left"] == "empty"
    last_hex = man["boundary"]["last_included_key_hex"]
    first_hex = man["boundary"]["first_excluded_key_hex"]
    assert bytes.fromhex(last_hex) < bytes.fromhex(first_hex), (last_hex, first_hex)
    assert first_hex.startswith(a.key_hi), (first_hex, a.key_hi)
    assert man["prev_defaults"]["incoming_key_hex"] == "" and man["prev_defaults"]["incoming_rank"] == 0
    assert man["prev_defaults"]["row0_p"] == man["total"]["n"]
    sc = man["shape_census"]
    assert sum(e["descriptors"] for e in sc) == man["total"]["total_descriptors"]
    assert sum(e["rows"] for e in sc) == man["total"]["n"]
    if len(a.key_hi) == 2:
        th = int(a.key_hi, 16)
        assert sum(e["descriptors"] for e in sc if e["radix"] < th) == man["descriptor_count"]
        assert sum(e["rows"] for e in sc if e["radix"] < th) == man["descriptor_rows"]
        assert sum(e["descriptors"] for e in sc if e["radix"] >= th) == man["boundary"]["excluded_descriptors"]
        assert sum(e["rows"] for e in sc if e["radix"] >= th) == man["boundary"]["excluded_rows"]
    summary["manifest"] = man

    # ---- 2. exact SuperbandView oracle on all local and mapped outside ranks ----
    cmd = [lab, "view-oracle", a.raw, a.columns, a.key_hi,
           "--workers", str(a.workers), "--grant", str(a.grant)]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_lab, timeout=a.timeout)
    log_evidence("view-oracle.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    vo = find_line(p.stderr.decode(errors="replace"), "SUPERBAND_VIEW_ORACLE")
    assert vo["selected"] == str(man["rank_count"]) and vo["mismatches"] == "0", vo
    summary["view_oracle"] = vo
    summary["view_oracle"]["pass"] = True

    # ---- 3. local emit row stream ----
    local_scratch = work / "local_scratch"
    local_scratch.mkdir(parents=True, exist_ok=True)
    cmd = [lab, "emit-local", a.raw, a.columns, a.key_hi, "--workers", str(a.workers),
           "--grant", str(a.grant), "--work", local_scratch]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_lab, timeout=a.timeout)
    log_evidence("emit-local.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    local_rows = p.stdout
    el = find_line(p.stderr.decode(errors="replace"), "SUPERBAND_EMIT_LOCAL")
    assert int(el["rows"]) == man["rows"], (el["rows"], man["rows"])
    assert len(local_rows) == man["rows"] * 12, (len(local_rows), man["rows"])
    assert "PFP_VIEW_PHASES" not in p.stderr.decode(errors="replace"), "local emit built a global View"
    summary["emit_local"] = el

    # ---- 3b. same local slice through the gated paged/parallel Route path ----
    paged_lab = work / "lexical_superband_lab_paged"
    cmd = ["g++", "-O2", "-std=c++20", "-fopenmp", "-pthread",
           "-DPFP_LEXICAL_SUPERBAND", "-DPFP_PARALLEL_ROUTE_REFINE",
           "-DPFP_PAGED_ROUTE_DIRECTORY", "-I", root / "xsa" / "runtime",
           root / "xsa" / "tests" / "lexical_superband_lab.cpp", "-o", paged_lab]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, dict(os.environ), timeout=300)
    log_evidence("compile-paged.log", p.stdout + p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    paged_scratch = work / "local_paged_scratch"
    paged_scratch.mkdir(parents=True, exist_ok=True)
    cmd = [paged_lab, "emit-local", a.raw, a.columns, a.key_hi,
           "--workers", str(a.workers), "--grant", str(a.grant), "--work", paged_scratch]
    commands.append(" ".join(map(str, cmd)))
    env_paged = dict(env_lab, PFP_PAGED_ROUTE_DIRECTORY="1", PFP_PARALLEL_ROUTE_REFINE="1")
    p = run(cmd, env_paged, timeout=a.timeout)
    log_evidence("emit-local-paged.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    assert p.stdout == local_rows, "paged/parallel local rows differ from default local rows"
    ptext = p.stderr.decode(errors="replace")
    assert "PFP_ROUTE_DIRECTORY phase=publish" in ptext and "PFP_ROUTE_CONSTRUCTION" in ptext, ptext[-3000:]
    assert "PFP_ROUTE_PARALLEL" in ptext, ptext[-3000:]
    ep = find_line(ptext, "SUPERBAND_EMIT_LOCAL")
    summary["emit_local_paged"] = ep
    summary["emit_local_paged"]["local_equals_default"] = True

    # ---- 4. full global View/Route/Emit oracle prefix row stream ----
    global_scratch = work / "global_scratch"
    global_scratch.mkdir(parents=True, exist_ok=True)
    cmd = [lab, "emit-global", a.raw, a.columns, a.key_hi, str(man["rows"]),
           "--workers", str(a.workers), "--grant", str(a.grant), "--work", global_scratch]
    commands.append(" ".join(map(str, cmd)))
    p = run(cmd, env_lab, timeout=a.timeout)
    log_evidence("emit-global.stderr", p.stderr)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    global_rows = p.stdout
    eg = find_line(p.stderr.decode(errors="replace"), "SUPERBAND_EMIT_GLOBAL")
    assert len(global_rows) == len(local_rows), (len(global_rows), len(local_rows))
    assert local_rows == global_rows, "local superband rows differ from global oracle prefix"
    summary["emit_global"] = eg

    # Row/head/run sequence comparison and evidence.
    mv = memoryview(local_rows)
    rows = [struct.unpack_from("<III", mv, 12 * i) for i in range(man["rows"])]
    assert rows[0][0] == man["total"]["n"] and rows[0][1] == 0 and (rows[0][2] & 511) == man["prev_defaults"]["row0_b"]
    raw_bytes = a.raw.read_bytes()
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
        "count": len(rows), "bytes": len(local_rows), "sha256": sha(local_rows),
        "position_sha256": pos_sha, "lcp_sha256": lcp_sha,
        "head_sha256": sha(head_bytes), "predecessor_sha256": sha(pred),
        "run_count": runs, "run_sequence_sha256": run_seq_sha,
        "local_equals_global": True,
    }

    # ---- 5. production fragments / chi / context local vs global oracle ----
    hist = a.columns / "histogram"
    xf = a.xsa_finish
    assert xf is not None and xf.is_file(), "--xsa-finish required"
    assert a.xsa.is_file(), a.xsa
    rows_arg = f"0:{man['rows']}"
    art = {"local": work / "local_art", "global": work / "global_art"}
    row_inputs = {"local": local_rows, "global": global_rows}
    fin = {}
    for side in ("local", "global"):
        d = art[side]; d.mkdir(parents=True, exist_ok=True)
        (d / "scratch").mkdir(exist_ok=True)
        env = dict(env_base, XSA_PFP_FRAGMENT_WRITER="1", XSA_SA_STRIDE="6")
        # m1/m4/m7/m10/m11/m12/m13 group container (private default end boundary fresh)
        cmd = [xf, "--from-rows", hist, d / "scratch", d / "group",
               "--rows", rows_arg, "--carry-out", d / "carry",
               "--chi-fragment", d / "group-chi", "--end-boundary", "fresh"]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, env, inp=row_inputs[side], timeout=a.timeout)
        log_evidence(f"{side}-group.stderr", p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        # chi-only witness fragment (raw u64 positions)
        cmd = [xf, "--from-rows", hist, d / "scratch", "",
               "--rows", rows_arg, "--carry-out", d / "carry-chi",
               "--chi-fragment", d / "chi", "--chi-only", "--end-boundary", "fresh"]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, env, inp=row_inputs[side], timeout=a.timeout)
        log_evidence(f"{side}-chi.stderr", p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        # compressed-chunk witness path
        envc = dict(env, PFP_COMPRESSED_CHI_CHUNKS="1")
        cmd = [xf, "--from-rows", hist, d / "scratch", "",
               "--rows", rows_arg, "--carry-out", d / "carry-chunk",
               "--chi-fragment", d / "chunks", "--chi-only", "--end-boundary", "fresh"]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, envc, inp=row_inputs[side], timeout=a.timeout)
        log_evidence(f"{side}-chunks.stderr", p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        assert b"XSA_FINISH_CHI_CHUNKS" in p.stderr, p.stderr[-2000:]
        # tail-v2 context partial
        envcx = dict(env_base, XSA_CTX_ROWS=rows_arg, XSA_CTX_TAIL="xsa-range-tail-v2",
                     XSA_M20_LOOKUPS="direct")
        cmd = [a.xsa, "stream-context", a.raw, a.docs_map]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, envcx, inp=row_inputs[side], timeout=a.timeout)
        log_evidence(f"{side}-context.stderr", p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        assert b"XSAFRGT2" in p.stdout[:8] and len(p.stdout) > 16, p.stdout[:16]
        assert f"rows={man['rows']} first=0".encode() in p.stderr, p.stderr[-1000:]
        fin[side] = {"group": d / "group", "carry": d / "carry", "chi": d / "chi",
                     "chunks": d / "chunks", "tail": p.stdout,
                     "context_stderr": p.stderr}
    # Compare artifact bytes.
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
    # chi raw u64 multiset comparison (uncompressed witness fragment)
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
        "members": {f"m{mid}": {"bytes": v["bytes"], "count": v["count"],
                                "sha256": v["sha256"]}
                    for mid, v in sorted(lg["members"].items())},
        "carry_bytes": len((art["local"] / "carry").read_bytes()),
        "carry_sha256": sha((art["local"] / "carry").read_bytes()),
        "chi_entries": len(wl), "chi_sorted_sha256": sha(b"".join(struct.pack("<Q", x) for x in sorted(wl))),
        "chi_fragment_bytes": len(lb), "chi_fragment_sha256": sha(lb),
        "compressed_chunks_bytes": len(comp), "compressed_chunks_sha256": sha(comp),
        "tail_bytes": len(fin["local"]["tail"]), "tail_sha256": sha(fin["local"]["tail"]),
        "local_equals_global": True,
    }

    # ---- 6. no row/sideband spool + working-disk comparison ----
    bad = []
    for pat in FORBIDDEN:
        bad.extend(str(p) for p in work.rglob(pat))
    assert not bad, f"forbidden scratch artifacts: {bad[:5]}"
    summary["forbidden_spools"] = []
    lm = summary["emit_local"]
    gm = summary["emit_global"]
    local_d = int(lm["local_metadata_bytes"])
    global_d = int(gm["view_scratch_bytes"])
    local_post = int(lm["posting_extent"])
    global_post = int(gm["posting_extent"])
    assert local_d < global_d and local_post < global_post, (local_d, global_d, local_post, global_post)
    summary["working_disk"] = {
        "local_metadata_bytes": local_d, "global_view_scratch_bytes": global_d,
        "metadata_ratio": local_d / global_d,
        "local_posting_extent": local_post, "global_posting_extent": global_post,
        "posting_ratio": local_post / global_post,
        "local_pages_bytes": int(lm["pages_bytes"]), "global_pages_bytes": int(gm["pages_bytes"]),
        "local_arena_bytes": int(lm["arena_bytes"]), "global_arena_bytes": int(gm["arena_bytes"]),
        "local_total_s": float(lm["total_s"]), "global_total_s": float(gm["total_s"]),
        "local_view_s": float(lm["view_s"]), "local_expand_s": float(lm["expand_s"]),
        "global_expand_s": float(gm["expand_s"]),
        "note": "global oracle expands its first full job to supply the prefix; times are not a matched full-build speed claim",
    }
    summary["commands"] = commands
    log_evidence("commands.txt", "\n".join(commands) + "\n")
    if ev:
        (ev / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("LEXICAL_SUPERBAND_GATE_PASS rows=%d descriptors=%d selected_ranks=%d "
          "view_mismatches=%s group_sha=%s tail_sha=%s chi_entries=%d "
          "local_metadata=%d global_view=%d local_posting=%d global_posting=%d" % (
              man["rows"], man["descriptor_count"], man["rank_count"], vo["mismatches"],
              lg["sha256"][:16], summary["artifacts"]["tail_sha256"][:16], len(wl),
              local_d, global_d, local_post, global_post))
    return 0


if __name__ == "__main__":
    sys.exit(main())
