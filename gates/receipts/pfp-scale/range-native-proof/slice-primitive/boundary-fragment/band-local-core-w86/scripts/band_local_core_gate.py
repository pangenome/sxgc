#!/usr/bin/env python3
"""Private W86 band-local execution-core gate.

Prototype only; not part of the product build.  Compiles the private
`band_local_core_lab` (receipt-local source, gated by PFP_LEXICAL_SUPERBAND +
PFP_RANK_METADATA_CACHE + PFP_ONLINE_RADIX_RANK) and runs:

  * fixture phase: deterministic synthetic PFP columns (repeated types,
    duplicate/split offsets, terminal, 11 bands); W59 online selection;
    exact inline occurrence routing for all 11 active bands vs the W59
    rank_closure_online oracle (field-by-field records, PLCP, group RMQ);
    band-local emit over the inline-routed metadata vs the baseline
    lexical_superband_lab emit-local row stream; named refusals.
  * 100 MB phase (read-only inputs): fresh W59 online compact selection (12
    bands), exact inline routing of the single occurrence stream to all 12
    bands vs the W59 oracle and the committed W59 per-band counts; band-0 and
    band-1 exact canonical row streams vs the W33 row pins (prefix + continued
    middle band through the band-0 state/carry chain); production xsa_finish
    group/chi/carry artifacts and stream-context tail-v2 compared to the W33
    band pins and to the baseline writer; named refusals; no product-source
    references.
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

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "xsa").is_dir())
RECEIPT = Path(__file__).resolve().parents[1]

PROFILES = {
    "100m": {
        "raw": "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw",
        "map": "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map",
        "columns": "/tmp/range-summary-100m/columns",
        "n": 100000503,
        "target_rows": 10000000,
        "mapping_stride": 1000,
        "bands": 12,
        "selection_bytes": 145032347,
        "selection_records": 23735396,
        "descriptors": 95434516,
        "terminal_type": 901698,
        "m": 3170531,
        "k": 2689467,
        "band0_row_sha256":
            "b9715e7e835550f692f430e9d541c528d448bfcfb230990b63bddb62965a9be5",
        "band1_row_sha256":
            "771dcd345177169485e4c842920d4cb71ba8590e98d4df93e3ec3ddf1cd65e9c",
        "band0_runs": 5021219,
        "band1_runs": 6945655,
        "band0_group_bytes": 10887768,
        "band1_group_bytes": 13463424,
        "band0_chi_raw_bytes": 31983544,
        "band1_chi_raw_bytes": 44340944,
        "band0_chi_chunks_bytes": 3284127,
        "band0_tail_bytes": 1037656,
    },
}

W33_SUMMARY = ("gates/receipts/pfp-scale/range-native-proof/slice-primitive/"
               "boundary-fragment/lexical-superband-full-w34-w35-integration/"
               "w33-full-100m/summary.json")
W59_BAND_EVIDENCE = ("gates/receipts/pfp-scale/range-native-proof/slice-primitive/"
                     "boundary-fragment/online-tape-machine/radix-rank-w59/"
                     "evidence/100m/rank-band-counts.stderr")
W83_LEDGER = ("gates/receipts/pfp-scale/range-native-proof/slice-primitive/"
              "disk/pile-ledger-w83/metrics/ledger.json")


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


def find_line(text, prefix, last=True):
    lines = [s for s in text.splitlines() if s.startswith(prefix + " ")]
    assert lines, f"missing {prefix} line:\n{text[-4000:]}"
    return fields(lines[-1] if last else lines[0])


def find_lines(text, prefix):
    return [fields(s) for s in text.splitlines() if s.startswith(prefix + " ")]


def run(cmd, env=None, inp=None, timeout=7200, stdout_path=None):
    if stdout_path is not None:
        with open(stdout_path, "wb") as f:
            p = sp.run([str(x) for x in cmd], input=inp, stdout=f,
                       stderr=sp.PIPE, timeout=timeout, env=env)
        return p
    p = sp.run([str(x) for x in cmd], input=inp, capture_output=True,
               timeout=timeout, env=env)
    return p


def env_base():
    e = dict(os.environ)
    for k in (
        "PFP_LEXICAL_SUPERBAND", "PFP_RANK_METADATA_CACHE",
        "PFP_ONLINE_RADIX_RANK", "PFP_RANK_CACHE_PAGES",
        "PFP_RANK_CACHE_CREDIT", "PFP_RANK_CACHE_VERIFY",
        "PFP_RANK_CACHE_CAP", "PFP_SHAPE_RADIX_DIRECTORY",
        "PFP_LEXICAL_SUPERBAND_FULL", "PFP_PAGED_ROUTE_DIRECTORY",
        "PFP_PARALLEL_ROUTE_REFINE", "XSA_CTX_TAIL", "XSA_CTX_ROWS",
        "XSA_M20_LOOKUPS", "XSA_CTX_SIDEBAND", "XSA_CTX_SIDEBAND_FD",
        "XSA_PFP_FRAGMENT_WRITER", "XSA_SA_STRIDE",
        "PFP_COMPRESSED_CHI_CHUNKS",
    ):
        e.pop(k, None)
    return e


def make_fixture(root):
    """Deterministic structural PFP fixture: periodic raw segments so types
    repeat (freq > 1), duplicate descriptors split across complete-key bands,
    a unique terminal type, and token-sequence occurrence ranks grouped per
    type id (contiguous head..head+freq rank intervals)."""
    root = Path(root)
    cols = root / "cols"
    cols.mkdir(parents=True, exist_ok=True)
    raw = (b"ab" * 40) + (b"abc" * 24) + (b"xy" * 64) + (b"zz" * 32) + b"qrstuvwx" * 4
    n = len(raw)
    starts, widths = [], []
    pos = 0
    while n - pos > 24:
        starts.append(pos)
        widths.append(2)
        pos += 2
    starts.append(pos)
    widths.append(n - pos)
    m = len(starts)
    assert m > 10 and widths[-1] >= 8
    occ = []
    for j, (p, w) in enumerate(zip(starts, widths)):
        term = (j == m - 1)
        key = (w, raw[p:p + w] if term else raw[p:p + w + 8])
        occ.append((key, p, w, term))
    uniq = {}
    for key, p, w, term in occ:
        uniq.setdefault(key, {"p": p, "w": w, "term": term, "freq": 0})
        uniq[key]["freq"] += 1
    items = sorted(uniq.items(), key=lambda kv: kv[0][1])
    k = len(items)
    tid = {}
    vox = [8 * (k + 1)]
    blob = b""
    refs = b""
    for i, (key, info) in enumerate(items):
        tid[key] = i
        payload = raw[info["p"]:info["p"] + info["w"] + (0 if info["term"] else 8)]
        assert len(payload) == info["w"] + (0 if info["term"] else 8)
        blob += payload
        vox.append(vox[-1] + len(payload))
        refs += struct.pack("<QQQ", info["p"], info["w"], info["freq"])
    terms = [i for i, (key, info) in enumerate(items) if info["term"]]
    assert len(terms) == 1
    ttype = terms[0]
    assert sum(info["w"] * info["freq"] for key, info in items) == n
    assert sum(info["freq"] for key, info in items) == m
    parse = [tid[(w, raw[p:p + w] if (j == m - 1) else raw[p:p + w + 8])]
             for j, (p, w) in enumerate(zip(starts, widths))]
    # Rank phrase starts by their lexicographic token sequence, shorter (END)
    # first; identical first tokens (type ids) form contiguous rank groups.
    order = sorted(range(m), key=lambda j: parse[j:])
    rank = [0] * m
    for i, j in enumerate(order, start=1):
        rank[j] = i
    (cols / "vocab").write_bytes(struct.pack(f"<{len(vox)}Q", *vox) + blob)
    (cols / "phrases.ref").write_bytes(refs)
    (cols / "parse.u64").write_bytes(struct.pack(f"<{m}Q", *parse))
    (cols / "inverse").write_bytes(struct.pack(f"<{m}Q", *rank))
    (cols / "histogram").write_bytes(b"\0" * 2048)
    (root / "raw").write_bytes(raw)
    return {
        "raw": root / "raw", "cols": cols, "n": n, "m": m, "k": k,
        "terminal_type": ttype, "descriptors": sum(info["w"] for _, info in items),
        "raw_sha256": sha(raw), "types": k,
    }


def compile_all(work, evidence, commands):
    lab = work / "band_local_core_lab"
    w59_lab = work / "online_radix_rank_lab"
    base_lab = work / "lexical_superband_lab"
    chi_test = work / "chi_witness_chunks_test"
    lab_src = RECEIPT / "scripts" / "band_local_core_lab.cpp"
    cmd = ["g++", "-O2", "-std=c++20", "-fopenmp", "-pthread",
           "-DPFP_LEXICAL_SUPERBAND", "-DPFP_RANK_METADATA_CACHE",
           "-DPFP_ONLINE_RADIX_RANK",
           "-I", ROOT / "xsa" / "runtime", "-I", ROOT / "xsa" / "runtime" / "bit6",
           lab_src, "-o", lab]
    commands.append(" ".join(map(str, cmd)))
    p = sp.run(cmd, capture_output=True, timeout=600)
    (evidence / "compile.log").write_text(p.stdout.decode(errors="replace") +
                                          p.stderr.decode(errors="replace"))
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    # negative compile: the private PFP_ONLINE_RADIX_RANK gate refuses.
    bad = ["g++", "-O2", "-std=c++20", "-fopenmp", "-pthread",
           "-DPFP_LEXICAL_SUPERBAND", "-DPFP_RANK_METADATA_CACHE",
           "-I", ROOT / "xsa" / "runtime", "-I", ROOT / "xsa" / "runtime" / "bit6",
           lab_src, "-o", work / "bad_lab"]
    commands.append(" ".join(map(str, bad)))
    pb = sp.run(bad, capture_output=True, timeout=300)
    (evidence / "compile-nogate.log").write_text(
        pb.stdout.decode(errors="replace") + pb.stderr.decode(errors="replace"))
    assert pb.returncode != 0 and \
        b"private to the gated PFP_ONLINE_RADIX_RANK prototype" in pb.stderr
    # existing W59 online lab (selection + oracle closure)
    c = ["g++", "-O2", "-std=c++20", "-fopenmp", "-pthread",
         "-DPFP_ONLINE_RADIX_RANK", "-DPFP_RANK_METADATA_CACHE",
         "-I", ROOT / "xsa" / "runtime", "-I", ROOT / "xsa" / "runtime" / "bit6",
         ROOT / "xsa" / "tests" / "online_radix_rank_lab.cpp", "-o", w59_lab]
    commands.append(" ".join(map(str, c)))
    q = sp.run(c, capture_output=True, timeout=600)
    assert q.returncode == 0, q.stderr.decode(errors="replace")[-4000:]
    # existing baseline lexical superband emit lab (row oracle / writer parity)
    c = ["g++", "-O2", "-std=c++20", "-fopenmp", "-pthread",
         "-DPFP_LEXICAL_SUPERBAND", "-DPFP_RANK_METADATA_CACHE",
         "-I", ROOT / "xsa" / "runtime", "-I", ROOT / "xsa" / "runtime" / "bit6",
         ROOT / "xsa" / "tests" / "lexical_superband_lab.cpp", "-o", base_lab]
    commands.append(" ".join(map(str, c)))
    q = sp.run(c, capture_output=True, timeout=600)
    assert q.returncode == 0, q.stderr.decode(errors="replace")[-4000:]
    # chi chunk converter
    c = ["g++", "-std=c++17", "-O2", "-DPFP_COMPRESSED_CHI_CHUNKS",
         "-I", ROOT / "xsa" / "runtime" / "bit6",
         ROOT / "xsa" / "tests" / "chi_witness_chunks_test.cpp", "-o", chi_test]
    commands.append(" ".join(map(str, c)))
    q = sp.run(c, capture_output=True, timeout=600)
    assert q.returncode == 0, q.stderr.decode(errors="replace")[-4000:]
    # no product source references the private W86 lab.
    bad_refs = []
    for base in (ROOT / "xsa", ROOT / "bit6"):
        for pth in base.rglob("*"):
            if "target" in pth.relative_to(ROOT).parts:
                continue
            if pth.is_file() and pth.suffix in (".hpp", ".h", ".cpp", ".rs", ".py", ".sh"):
                try:
                    txt = pth.read_text(errors="ignore")
                except Exception:
                    continue
                if "band_local_core_lab" in txt or "W86_INLINE_ROUTE" in txt:
                    bad_refs.append(str(pth.relative_to(ROOT)))
    assert not bad_refs, f"W86 private lab referenced in product tree: {bad_refs}"
    return lab, w59_lab, base_lab, chi_test


def runtime_gate_refusals(lab, work, env, commands):
    refusals = []
    env_all = dict(env, PFP_LEXICAL_SUPERBAND="1",
                   PFP_RANK_METADATA_CACHE="1", PFP_ONLINE_RADIX_RANK="1")
    for var in ("PFP_LEXICAL_SUPERBAND", "PFP_RANK_METADATA_CACHE",
                "PFP_ONLINE_RADIX_RANK"):
        e = dict(env_all)
        e.pop(var, None)
        cmd = [lab, "route-closure", "/nonexistent", "--raw", "/nonexistent",
               "--selection", "/nonexistent"]
        commands.append(" ".join(map(str, cmd)))
        p = sp.run(cmd, capture_output=True, timeout=60, env=e)
        txt = p.stderr.decode(errors="replace")
        ok = p.returncode == 75 and f"runtime gate {var}=1 required" in txt
        assert ok, (var, p.returncode, txt[-1000:])
        refusals.append({"name": f"runtime-gate-{var}", "rc": p.returncode,
                         "named": ok,
                         "excerpt": txt.strip().splitlines()[-1] if txt.strip() else ""})
    return refusals


def route_closure(lab, cols, raw, sels, work, env, commands, tag, extra=None):
    cmd = [lab, "route-closure", cols, "--raw", raw, "--selection", *sels,
           "--oracle", "--lce-page-bytes", "4096", "--lce-credit", "67108864"]
    if extra:
        cmd += extra
    commands.append(" ".join(map(str, cmd)))
    p = sp.run(cmd, capture_output=True, timeout=7200, env=env)
    txt = p.stderr.decode(errors="replace")
    (work / f"route-{tag}.stderr").write_text(txt)
    assert p.returncode == 0, txt[-4000:]
    total = find_line(txt, "W86_ROUTE_TOTAL")
    bands = find_lines(txt, "W86_ROUTE_BAND")
    oracle = find_line(txt, "W86_ROUTE_ORACLE")
    rss = find_line(txt, "W86_ROUTE_RSS")
    assert oracle["all_exact"] == "1", oracle
    assert len(bands) == len(sels)
    assert all(b["exact"] == "1" for b in bands)
    return {"total": total, "bands": bands, "oracle": oracle, "rss": rss,
            "stderr": str(work / f"route-{tag}.stderr")}


def emit_one(lab, raw, cols, hi, sel, workdir, workers, grant, env, commands,
             refusals, expect_pin=None, prev_state=None, carry_in=None,
             outname="rows.bin"):
    workdir.mkdir(parents=True, exist_ok=True)
    cmd = [lab, "emit-inline", raw, cols, hi, "--selection", sel,
           "--workers", str(workers), "--grant", str(grant), "--work", workdir,
           "--lce-page-bytes", "4096", "--lce-credit", "67108864"]
    if prev_state:
        cmd += ["--prev-state", prev_state]
    if carry_in:
        cmd += ["--carry-in", carry_in]
    commands.append(" ".join(map(str, cmd)))
    rows_path = workdir / outname
    p = run(cmd, env=env, timeout=7200, stdout_path=rows_path)
    txt = p.stderr.decode(errors="replace")
    (workdir / "emit.stderr").write_text(txt)
    if p.returncode != 0:
        # name the refusal and record it
        line = txt.strip().splitlines()[-1] if txt.strip() else ""
        refusals.append({"name": f"emit-inline-{workdir.name}", "rc": p.returncode,
                         "named": "inline_middle_band_requires_boundary_state" in txt,
                         "excerpt": line})
        return None, txt, rows_path
    route = find_line(txt, "W86_INLINE_ROUTE")
    el = find_line(txt, "SUPERBAND_EMIT_LOCAL")
    rss = find_line(txt, "W86_EMIT_RSS")
    row_sha = sha_file(rows_path)
    rows = el["rows"]
    if expect_pin:
        assert row_sha == expect_pin, (row_sha, expect_pin)
    assert rows_path.stat().st_size == int(rows) * 12
    return {"route": route, "emit": el, "rss": rss, "row_sha256": row_sha,
            "rows": rows, "rows_bytes": rows_path.stat().st_size,
            "rows_path": str(rows_path), "stderr": str(workdir / "emit.stderr")}, txt, rows_path


def baseline_emit(base_lab, raw, cols, hi, sel, workdir, workers, grant, env, commands,
                  outname="rows.bin"):
    workdir.mkdir(parents=True, exist_ok=True)
    cmd = [base_lab, "emit-local", raw, cols, hi, "--selection", sel,
           "--workers", str(workers), "--grant", str(grant), "--work", workdir]
    commands.append(" ".join(map(str, cmd)))
    rows_path = workdir / outname
    p = run(cmd, env=env, timeout=7200, stdout_path=rows_path)
    txt = p.stderr.decode(errors="replace")
    (workdir / "emit.stderr").write_text(txt)
    assert p.returncode == 0, txt[-4000:]
    el = find_line(txt, "SUPERBAND_EMIT_LOCAL")
    return {"emit": el, "row_sha256": sha_file(rows_path),
            "rows": el["rows"], "rows_bytes": rows_path.stat().st_size,
            "rows_path": str(rows_path)}, txt


def run_writer(xsa_finish, hist, rows_path, outdir, row_base, row_end, end_boundary,
               env, commands, carry_in=None, chi_only=False):
    if outdir.exists():
        shutil.rmtree(outdir)
    (outdir / "scratch").mkdir(parents=True, exist_ok=True)
    group = "" if chi_only else str(outdir / "group")
    cmd = [xsa_finish, "--from-rows", hist, outdir / "scratch", group,
           "--rows", f"{row_base}:{row_end}", "--carry-out", outdir / "carry",
           "--chi-fragment", outdir / "chi", "--end-boundary", end_boundary]
    if carry_in:
        cmd += ["--carry-in", str(carry_in)]
    if chi_only:
        cmd += ["--chi-only"]
    commands.append(" ".join(map(str, cmd)))
    with open(rows_path, "rb") as fin:
        p = sp.run([str(x) for x in cmd], stdin=fin, capture_output=True,
                   timeout=7200, env=env)
    txt = p.stderr.decode(errors="replace")
    (outdir / "writer.stderr").write_text(txt)
    assert p.returncode == 0, txt[-4000:]
    if chi_only:
        return None
    rc = find_line(txt, "XSA_FINISH_ROW_CARRY")
    return rc


def parse_carry(path):
    raw = Path(path).read_bytes()
    w = list(struct.unpack(f"<{len(raw)//8}Q", raw))
    return {
        "bytes": len(raw), "magic": hex(w[0]), "version": w[1], "n": w[2],
        "row_base": w[3], "run_base": w[4], "prev": w[5], "open": w[6],
        "c": w[7], "len": w[8], "h": w[9], "t": w[10], "top": w[11],
        "interior": w[12], "first": w[13], "m": w[14], "p": w[15],
        "p_sa_last": w[16], "previous_interior": w[17], "idx_row": w[18],
        "fixes": w[19], "boundary_fresh": w[20],
    }


def fixture_phase(work, lab, w59_lab, base_lab, env, commands, summary):
    froot = work / "fixture"
    fx = make_fixture(froot)
    cols, raw = fx["cols"], fx["raw"]
    env_w59 = dict(env, PFP_ONLINE_RADIX_RANK="1", PFP_RANK_METADATA_CACHE="1")
    env_lab = dict(env, PFP_LEXICAL_SUPERBAND="1",
                   PFP_RANK_METADATA_CACHE="1", PFP_ONLINE_RADIX_RANK="1")
    env_base_lab = dict(env, PFP_LEXICAL_SUPERBAND="1",
                        PFP_RANK_METADATA_CACHE="1")
    sel_dir = froot / "sel"
    sel_dir.mkdir(parents=True, exist_ok=True)
    cmd = [w59_lab, "run", cols, "--n", str(fx["n"]), "--target-rows", "40",
           "--outdir", sel_dir, "--raw", raw, "--mapping-stride", "1"]
    commands.append(" ".join(map(str, cmd)))
    p = sp.run(cmd, capture_output=True, timeout=120, env=env_w59)
    txt = p.stderr.decode(errors="replace")
    (froot / "online-run.stderr").write_text(txt)
    assert p.returncode == 0, txt[-3000:]
    plan = find_line(txt, "ONLINE_PLAN")
    assert plan["bands"] == "11", plan
    sels = [sel_dir / f"selection-{i}.bin" for i in range(11)]
    assert all(s.is_file() for s in sels)
    route = route_closure(lab, cols, raw, sels, froot, env_lab, commands, "fixture")
    # band-local emit vs baseline on the prefix band
    base, _ = baseline_emit(base_lab, raw, cols, "00", sels[0],
                            froot / "emit-base", 2, 268435456, env_base_lab, commands)
    inline, _, _ = emit_one(lab, raw, cols, "00", sels[0], froot / "emit-inline",
                            2, 268435456, env_lab, commands, summary["refusals"])
    assert inline is not None, "fixture emit-inline failed"
    assert inline["row_sha256"] == base["row_sha256"]
    assert inline["rows"] == base["rows"]
    # named refusals exercised on the fixture
    refusals = []
    # non-prefix band without boundary state
    r = sp.run([str(lab), "emit-inline", str(raw), str(cols), "00", "--selection",
                str(sels[1]), "--workers", "2", "--grant", "268435456",
                "--work", str(froot / "emit-mid")],
               capture_output=True, timeout=120, env=env_lab)
    rt = r.stderr.decode(errors="replace")
    ok = r.returncode == 75 and "inline_middle_band_requires_boundary_state" in rt
    assert ok, (r.returncode, rt[-1000:])
    refusals.append({"name": "emit-inline-middle-without-state", "rc": r.returncode,
                     "named": ok, "excerpt": rt.strip().splitlines()[-1]})
    # type mask credit refusal
    r = sp.run([str(lab), "route-closure", str(cols), "--raw", str(raw),
                "--selection", *map(str, sels), "--type-mask-credit", "1"],
               capture_output=True, timeout=120, env=env_lab)
    rt = r.stderr.decode(errors="replace")
    ok = r.returncode == 75 and "route_type_mask_credit" in rt
    assert ok, (r.returncode, rt[-1000:])
    refusals.append({"name": "route-type-mask-credit", "rc": r.returncode,
                     "named": ok, "excerpt": rt.strip().splitlines()[-1]})
    # active-band count budget refusal
    r = sp.run([str(lab), "route-closure", str(cols), "--raw", str(raw),
                "--selection", *map(str, sels), "--max-bands", "1"],
               capture_output=True, timeout=120, env=env_lab)
    rt = r.stderr.decode(errors="replace")
    ok = r.returncode == 75 and "route_band_count_budget" in rt
    assert ok, (r.returncode, rt[-1000:])
    refusals.append({"name": "route-band-count-budget", "rc": r.returncode,
                     "named": ok, "excerpt": rt.strip().splitlines()[-1]})
    # raw LCE credit below one page
    r = sp.run([str(lab), "route-closure", str(cols), "--raw", str(raw),
                "--selection", str(sels[0]), "--lce-page-bytes", "4096",
                "--lce-credit", "1024"],
               capture_output=True, timeout=120, env=env_lab)
    rt = r.stderr.decode(errors="replace")
    ok = r.returncode == 75 and "raw_cache_credit" in rt
    assert ok, (r.returncode, rt[-1000:])
    refusals.append({"name": "route-raw-cache-credit", "rc": r.returncode,
                     "named": ok, "excerpt": rt.strip().splitlines()[-1]})
    summary["refusals"] += refusals
    summary["fixture"] = {
        "raw_bytes": fx["n"], "m": fx["m"], "k": fx["k"],
        "terminal_type": fx["terminal_type"], "descriptors": fx["descriptors"],
        "raw_sha256": fx["raw_sha256"], "bands": 11,
        "selection_files": [s.name for s in sels],
        "selection_total_bytes": sum(s.stat().st_size for s in sels),
        "route": route,
        "emit_base": base, "emit_inline": inline,
        "row_sha_equal": base["row_sha256"] == inline["row_sha256"],
    }


def profile_100m(work, args, lab, w59_lab, base_lab, chi_test, env, commands, summary):
    prof = PROFILES["100m"]
    raw = Path(args.raw or prof["raw"])
    cols = Path(args.columns or prof["columns"])
    docs_map = Path(args.map or prof["map"])
    assert raw.is_file() and cols.is_dir(), (raw, cols)
    wdir = work / "100m"
    wdir.mkdir(parents=True, exist_ok=True)
    env_w59 = dict(env, PFP_ONLINE_RADIX_RANK="1", PFP_RANK_METADATA_CACHE="1")
    env_lab = dict(env, PFP_LEXICAL_SUPERBAND="1",
                   PFP_RANK_METADATA_CACHE="1", PFP_ONLINE_RADIX_RANK="1")
    env_base_lab = dict(env, PFP_LEXICAL_SUPERBAND="1",
                        PFP_RANK_METADATA_CACHE="1")
    # fresh compact W59 online selection
    sel_dir = wdir / "sel"
    if sel_dir.exists():
        shutil.rmtree(sel_dir)
    sel_dir.mkdir(parents=True)
    cmd = [w59_lab, "run", cols, "--n", str(prof["n"]),
           "--target-rows", str(prof["target_rows"]), "--outdir", sel_dir,
           "--raw", raw, "--mapping-stride", str(prof["mapping_stride"])]
    commands.append(" ".join(map(str, cmd)))
    p = sp.run(cmd, capture_output=True, timeout=3600, env=env_w59)
    txt = p.stderr.decode(errors="replace")
    (wdir / "online-run.stderr").write_text(txt)
    assert p.returncode == 0, txt[-4000:]
    census = find_line(txt, "ONLINE_CENSUS")
    plan = find_line(txt, "ONLINE_PLAN")
    sel = find_line(txt, "ONLINE_SELECT")
    rss = find_line(txt, "ONLINE_RSS")
    assert plan["bands"] == str(prof["bands"])
    assert int(sel["selection_file_bytes"]) == prof["selection_bytes"]
    assert int(sel["selected_type_records"]) == prof["selection_records"]
    assert int(sel["descriptors"]) == prof["descriptors"]
    sels = [sel_dir / f"selection-{i}.bin" for i in range(prof["bands"])]
    assert all(s.is_file() for s in sels)
    # exact inline routing for all 12 active bands vs W59 oracle
    route = route_closure(lab, cols, raw, sels, wdir, env_lab, commands, "100m-12b")
    w59_lines = []
    for line in (ROOT / W59_BAND_EVIDENCE).read_text().splitlines():
        if line.startswith("ONLINE_BAND "):
            w59_lines.append(fields(line))
    assert len(w59_lines) == prof["bands"]
    for i, (a, b) in enumerate(zip(w59_lines, route["bands"])):
        for k in ("types", "selected_ranks", "base_ranks", "extra_only",
                  "records", "groups", "rmq_values"):
            assert int(a[k]) == int(b[k]), (i, k, a[k], b[k])
    w59_total = None
    for line in (ROOT / W59_BAND_EVIDENCE).read_text().splitlines():
        if line.startswith("ONLINE_BAND_TOTAL "):
            w59_total = fields(line)
    assert w59_total is not None
    for k, wk in (("selected_ranks", "selected_ranks"),
                  ("records", "records"), ("groups", "groups"),
                  ("rmq_values", "rmq_values"),
                  ("min_record_bytes", "record_bytes_min"),
                  ("min_group_bytes", "group_bytes_min")):
        assert int(w59_total[k]) == int(route["total"][wk]), (k, w59_total[k],
                                                               route["total"][wk])
    assert int(route["total"]["passes"]) == 2
    assert int(w59_total["passes"]) == prof["bands"]
    # W33 committed per-band pins
    w33 = json.loads((ROOT / W33_SUMMARY).read_text())
    w33_bands = w33["local_bands"]
    assert len(w33_bands) == prof["bands"]
    # emit band 0 with inline routing and with the baseline oracle
    inline0, _, _ = emit_one(lab, raw, cols, "2066", sels[0], wdir / "emit-inline-0",
                             args.workers, args.grant, env_lab, commands,
                             summary["refusals"],
                             expect_pin=prof["band0_row_sha256"])
    assert inline0 is not None
    if not args.skip_baseline_emit:
        base0, _ = baseline_emit(base_lab, raw, cols, "2066", sels[0],
                                 wdir / "emit-base-0", args.workers, args.grant,
                                 env_base_lab, commands)
        assert base0["row_sha256"] == inline0["row_sha256"]
        assert base0["rows"] == inline0["rows"]
        parity = {}
        for k in ("rows", "descriptors", "pages", "local_base_pages",
                  "row_base", "row_end", "run_base", "row0_included",
                  "posting_extent", "posting_peak", "posting_wire", "pages_bytes",
                  "marks_bytes", "arena_bytes", "local_lce_calls",
                  "outside_position_reads", "outside_prev_lcp_calls",
                  "sort_pairs", "sort_textcmp", "first_desc_p",
                  "first_desc_pred", "last_p", "last_pred"):
            assert inline0["emit"][k] == base0["emit"][k], (k, inline0["emit"][k],
                                                            base0["emit"][k])
            parity[k] = inline0["emit"][k]
        # Baseline raw_lce_calls includes selected-rank PLCP construction
        # (selected_ranks - 1); inline emit-time calls exclude it because the
        # router computed PLCP through its bounded 64 MiB raw page cache.
        sel_rank_n = int(inline0["route"]["selected_ranks"])
        diff = int(base0["emit"]["raw_lce_calls"]) - int(inline0["emit"]["raw_lce_calls"])
        assert diff == sel_rank_n - 1, (diff, sel_rank_n)
        summary["baseline_emit_band0"] = base0
        summary["emit_parity_fields"] = parity
    else:
        base0 = None
    # production writer on inline band-0 rows: compare to W33 pins and baseline
    hist = cols / "histogram"
    env_writer = dict(env, XSA_PFP_FRAGMENT_WRITER="1", XSA_SA_STRIDE="6")
    env_chi = dict(env_writer, PFP_COMPRESSED_CHI_CHUNKS="1")
    art0 = wdir / "art0"
    rc0 = run_writer(args.xsa_finish, hist, Path(inline0["rows_path"]), art0,
                     0, int(inline0["emit"]["row_end"]), "fresh", env_writer,
                     commands)
    assert int(rc0["runs"]) == prof["band0_runs"]
    assert int(rc0["next_row"]) == int(inline0["emit"]["row_end"])
    assert int(rc0["row_base"]) == 0
    assert int(rc0["run_base"]) == prof["band0_runs"]
    assert rc0["open_run"] == "0" and rc0["open_code"] == "75"
    assert rc0["boundary_fresh"] == "1"
    assert (art0 / "group").stat().st_size == prof["band0_group_bytes"]
    assert (art0 / "chi").stat().st_size == prof["band0_chi_raw_bytes"]
    carry0 = parse_carry(art0 / "carry")
    assert carry0["bytes"] == 16552 and carry0["n"] == prof["n"] + 1
    assert carry0["row_base"] == int(inline0["emit"]["row_end"])
    assert carry0["run_base"] == prof["band0_runs"]
    assert carry0["open"] == 0 and carry0["c"] == 75 and carry0["fixes"] == 0
    if base0 is not None:
        art0b = wdir / "art0-base"
        run_writer(args.xsa_finish, hist, Path(base0["rows_path"]), art0b, 0,
                   int(base0["emit"]["row_end"]), "fresh", env_writer, commands)
        for rel in ("group", "carry", "chi"):
            assert sha_file(art0 / rel) == sha_file(art0b / rel), rel
        summary["writer_artifacts_equal_baseline"] = {
            "group_sha256": sha_file(art0 / "group"),
            "carry_sha256": sha_file(art0 / "carry"),
            "chi_raw_sha256": sha_file(art0 / "chi"),
        }
    # chi-only production chunks == canonical conversion
    chi0 = wdir / "chi0"
    run_writer(args.xsa_finish, hist, Path(inline0["rows_path"]), chi0, 0,
               int(inline0["emit"]["row_end"]), "fresh", env_chi, commands,
               chi_only=True)
    assert (chi0 / "chi").stat().st_size == prof["band0_chi_chunks_bytes"]
    conv = wdir / "conv-band0.chi"
    cmd = [chi_test, "convert", art0 / "chi", conv, str(prof["n"] + 1)]
    commands.append(" ".join(map(str, cmd)))
    cp = sp.run(cmd, capture_output=True, timeout=600, env=env)
    assert cp.returncode == 0, cp.stderr.decode(errors="replace")[-2000:]
    assert (chi0 / "chi").read_bytes() == conv.read_bytes()
    chi_chunks_sha = sha_file(chi0 / "chi")
    # stream-context tail-v2
    env_ctx = dict(env, XSA_CTX_TAIL="xsa-range-tail-v2",
                   XSA_M20_LOOKUPS="direct",
                   XSA_CTX_ROWS=f"0:{int(inline0['emit']['row_end'])}")
    cmd = [args.xsa, "stream-context", raw, docs_map]
    commands.append(" ".join(map(str, cmd)))
    tail0 = wdir / "tail0.bin"
    with open(Path(inline0["rows_path"]), "rb") as fin, open(tail0, "wb") as fout:
        tp = sp.run([str(x) for x in cmd], stdin=fin, stdout=fout,
                    stderr=sp.PIPE, timeout=7200, env=env_ctx)
    assert tp.returncode == 0, tp.stderr.decode(errors="replace")[-3000:]
    assert tail0.read_bytes()[:8] == b"XSAFRGT2"
    assert tail0.stat().st_size == prof["band0_tail_bytes"]
    if base0 is not None:
        env_ctx_base = dict(env_ctx)
        cmd = [args.xsa, "stream-context", raw, docs_map]
        tail0b = wdir / "tail0-base.bin"
        with open(Path(base0["rows_path"]), "rb") as fin, open(tail0b, "wb") as fout:
            tp = sp.run([str(x) for x in cmd], stdin=fin, stdout=fout,
                        stderr=sp.PIPE, timeout=7200, env=env_ctx_base)
        assert tp.returncode == 0
        assert sha_file(tail0) == sha_file(tail0b)
    # band-0 manifest boundary state (baseline oracle state for the carry chain)
    state_dir = wdir / "state0"
    state_dir.mkdir(parents=True, exist_ok=True)
    cmd = [base_lab, "manifest", raw, cols, "2066", "--selection", sels[0],
           "--out", state_dir / "manifest-0.json",
           "--state-out", state_dir / "state-0.txt"]
    commands.append(" ".join(map(str, cmd)))
    mp = sp.run([str(x) for x in cmd], capture_output=True, timeout=3600,
                env=env_base_lab)
    mtxt = mp.stderr.decode(errors="replace")
    (state_dir / "manifest.stderr").write_text(mtxt)
    assert mp.returncode == 0, mtxt[-3000:]
    man0 = find_line(mtxt, "SUPERBAND_MANIFEST")
    assert int(man0["row_end"]) == int(inline0["emit"]["row_end"])
    # band 1 (middle slice) through the exact band-0 state + carry chain
    inline1, _, _ = emit_one(lab, raw, cols, "2c", sels[1], wdir / "emit-inline-1",
                             args.workers, args.grant, env_lab, commands,
                             summary["refusals"],
                             expect_pin=prof["band1_row_sha256"],
                             prev_state=state_dir / "state-0.txt",
                             carry_in=art0 / "carry")
    assert inline1 is not None
    art1 = wdir / "art1"
    rc1 = run_writer(args.xsa_finish, hist, Path(inline1["rows_path"]), art1,
                     int(inline1["emit"]["row_base"]),
                     int(inline1["emit"]["row_end"]),
                     w33_bands[1]["end_boundary"], env_writer, commands,
                     carry_in=art0 / "carry")
    assert int(rc1["runs"]) == prof["band1_runs"]
    assert int(rc1["next_row"]) == int(inline1["emit"]["row_end"])
    assert int(rc1["run_base"]) == prof["band0_runs"] + prof["band1_runs"]
    assert int(rc1["row_base"]) == int(inline1["emit"]["row_base"])
    assert (art1 / "group").stat().st_size == prof["band1_group_bytes"]
    assert (art1 / "chi").stat().st_size == prof["band1_chi_raw_bytes"]
    carry1 = parse_carry(art1 / "carry")
    assert carry1["row_base"] == int(inline1["emit"]["row_end"])
    assert carry1["run_base"] == prof["band0_runs"] + prof["band1_runs"]
    # record
    summary["prototype_100m"] = {
        "inputs": {
            "raw": str(raw), "raw_bytes": raw.stat().st_size,
            "raw_sha256": sha_file(raw), "columns": str(cols),
            "columns_bytes": sum(p.stat().st_size for p in cols.iterdir() if p.is_file()),
            "n": prof["n"], "m": prof["m"], "k": prof["k"],
            "terminal_type": prof["terminal_type"],
        },
        "selection": {
            "census": census, "plan": plan, "select": sel, "rss": rss,
            "files": [s.name for s in sels],
            "bytes": sum(s.stat().st_size for s in sels),
            "per_band_bytes": [s.stat().st_size for s in sels],
        },
        "route_12_bands": route,
        "w59_band_counts_equal": True,
        "w59_total": w59_total,
        "emit_inline_band0": inline0,
        "baseline_emit_band0": base0,
        "writer_band0": {
            "carry": rc0, "group_bytes": (art0 / "group").stat().st_size,
            "chi_raw_bytes": (art0 / "chi").stat().st_size,
            "carry_file": carry0,
            "chi_chunks_bytes": (chi0 / "chi").stat().st_size,
            "chi_chunks_sha256": chi_chunks_sha,
            "chi_chunks_equal_convert": True,
            "tail_bytes": tail0.stat().st_size,
            "tail_sha256": sha_file(tail0),
        },
        "manifest_band0": man0,
        "emit_inline_band1": inline1,
        "writer_band1": {
            "carry": rc1, "group_bytes": (art1 / "group").stat().st_size,
            "chi_raw_bytes": (art1 / "chi").stat().st_size,
            "carry_file": carry1,
        },
        "band0_pin_equal": inline0["row_sha256"] == prof["band0_row_sha256"],
        "band1_pin_equal": inline1["row_sha256"] == prof["band1_row_sha256"],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", choices=("fixture", "100m", "all"), default="all")
    ap.add_argument("--raw", type=Path)
    ap.add_argument("--columns", type=Path)
    ap.add_argument("--map", type=Path)
    ap.add_argument("--work", type=Path)
    ap.add_argument("--evidence", type=Path, default=RECEIPT / "logs")
    ap.add_argument("--metrics", type=Path, default=RECEIPT / "metrics")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--grant", type=int, default=4294967296)
    ap.add_argument("--xsa", type=Path, default=Path("/tmp/w27-target-opt/release/xsa"))
    ap.add_argument("--xsa-finish", type=Path,
                    default=Path("/home/erikg/.cache/xsa/247450338ea4e8071eaf4e7623d7ffd9036d0481eab3f72abcbffeb2ab8e4a9d/xsa_finish"))
    ap.add_argument("--skip-baseline-emit", action="store_true")
    ap.add_argument("--timeout", type=int, default=14400)
    a = ap.parse_args()
    work = a.work or Path(f"/tmp/w86-band-local-core-{os.getpid()}")
    work.mkdir(parents=True, exist_ok=True)
    a.evidence.mkdir(parents=True, exist_ok=True)
    a.metrics.mkdir(parents=True, exist_ok=True)
    commands = []
    env = env_base()
    summary = {
        "lane": "W86 band-local View/postings + inline occurrence-rank routing prototype",
        "base_commit": sp.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True).stdout.strip(),
        "profile": a.profile,
        "refusals": [],
    }
    load_before = os.getloadavg()
    lab, w59_lab, base_lab, chi_test = compile_all(work, a.evidence, commands)
    summary["compile"] = {"lab": str(lab), "w59_lab": str(w59_lab),
                          "baseline_lab": str(base_lab),
                          "negative_compile_refused": True,
                          "product_references": []}
    summary["refusals"] += runtime_gate_refusals(lab, work, env, commands)
    if a.profile in ("fixture", "all"):
        fixture_phase(work, lab, w59_lab, base_lab, env, commands, summary)
    if a.profile in ("100m", "all"):
        profile_100m(work, a, lab, w59_lab, base_lab, chi_test, env, commands, summary)
    # product-tree diff audit (receipt + lean only)
    gd = sp.run(["git", "diff", "--name-only", "a062e113", "--", "xsa", "bit6"],
                cwd=ROOT, capture_output=True, text=True)
    assert gd.returncode == 0
    summary["product_tree_diff"] = gd.stdout.split()
    assert not summary["product_tree_diff"], summary["product_tree_diff"]
    load_after = os.getloadavg()
    summary["environment"] = {
        "loadavg_before": list(load_before), "loadavg_after": list(load_after),
        "nproc": os.cpu_count(), "workers": a.workers, "grant": a.grant,
        "taskset": "caller-provided (workers/grant recorded)",
    }
    summary["commands"] = commands
    summary["result"] = "pass" if a.profile != "fixture" else "fixture-pass"
    out = a.metrics / "summary.json"
    # merge with existing summary when running one profile after the other
    if out.is_file() and a.profile != "all":
        old = json.loads(out.read_text())
        old.update({k: v for k, v in summary.items() if k != "refusals"})
        old["refusals"] = old.get("refusals", []) + summary["refusals"]
        summary = old
    out.write_text(json.dumps(summary, indent=1, sort_keys=True))
    print(f"W86_BAND_LOCAL_CORE_GATE_PASS profile={a.profile} "
          f"refusals={len(summary['refusals'])} base={summary['base_commit'][:8]} "
          f"summary={out}")


if __name__ == "__main__":
    main()
