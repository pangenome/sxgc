#!/usr/bin/env python3
"""Private W94 inline rank-event producer + chunked-mask fold gate.

Prototype only; not part of the product build.  Compiles the private
`inline_rank_events_lab` (receipt-local source, gated by PFP_LEXICAL_SUPERBAND +
PFP_RANK_METADATA_CACHE + PFP_ONLINE_RADIX_RANK) and runs:

  * fixture phase: deterministic synthetic PFP columns (repeated types,
    duplicate/split offsets, terminal, 11 bands); W59 online selection;
    rank-chunk direct fold into 11 band-local Views vs the W59
    rank_closure_online oracle (field-by-field records, PLCP, group RMQ);
    open band-local emit vs the baseline lexical_superband_lab emit-local
    row stream; named refusals.
  * 100 MB phase (read-only inputs): fresh W59 online compact selection (12
    bands); rank-chunk direct fold of all 12 active bands into local Views vs
    the W59 oracle and committed W59 per-band counts; exact open/middle/final
    canonical row streams (band 0 prefix, band 1 continued middle, band 11
    terminal final) vs W33 row pins; production xsa_finish
    group/chi/carry artifacts, chi-only chunks and stream-context tail-v2
    compared to W33 and the accepted W33 artifacts; local postings/View byte
    accounting, bounded chunk/raw/credit refusals; no product-source
    references and no temp/spool/shared-store use.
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
        "bands_cfg": {
            0: {
                "key_hi": "2066", "rows": 9867574, "row_base": 0,
                "row_end": 9867574, "run_base": 0, "runs": 5021219,
                "row_sha256": "b9715e7e835550f692f430e9d541c528d448bfcfb230990b63bddb62965a9be5",
                "metadata_bytes": 496209800, "posting_extent": 6587064,
                "marks_bytes": 402632,
                "group_bytes": 10887768, "chi_raw_bytes": 31983544,
                "carry_bytes": 16552, "chi_chunks_bytes": 3284127,
                "tail_bytes": 1037656, "end_boundary": "fresh",
                "carry_in": None, "state": None,
            },
            1: {
                "key_hi": "2c", "rows": 9918952, "row_base": 9867574,
                "row_end": 19786526, "run_base": 5021219, "runs": 6945655,
                "row_sha256": "771dcd345177169485e4c842920d4cb71ba8590e98d4df93e3ec3ddf1cd65e9c",
                "metadata_bytes": 510075744, "posting_extent": 6721328,
                "marks_bytes": 402632,
                "group_bytes": 13463424, "chi_raw_bytes": 44340944,
                "carry_bytes": 21800, "chi_chunks_bytes": 4241456,
                "tail_bytes": 1230136, "end_boundary": "fresh",
                "carry_in": 0, "state": 0,
            },
            11: {
                "key_hi": "", "rows": 3101100, "row_base": 96899404,
                "row_end": 100000504, "run_base": 37645635, "runs": 1001886,
                "row_sha256": "3b36caea70c8ce3a8cade2f11bcec54650cfc96775ac9c1e790b5d3f863896a5",
                "metadata_bytes": 341931992, "posting_extent": 2435232,
                "marks_bytes": 402632,
                "group_bytes": 2128328, "chi_raw_bytes": 6137608,
                "carry_bytes": 72616, "chi_chunks_bytes": 862759,
                "tail_bytes": 359960, "end_boundary": "terminal",
                "carry_in": 10, "state": 10,
            },
        },
    },
}

W33_SUMMARY = ("gates/receipts/pfp-scale/range-native-proof/slice-primitive/"
               "boundary-fragment/lexical-superband-full-w34-w35-integration/"
               "w33-full-100m/summary.json")
W33_MANIFEST10 = ("gates/receipts/pfp-scale/range-native-proof/slice-primitive/"
                  "boundary-fragment/lexical-superband-full-w34-w35-integration/"
                  "w33-full-100m/manifest-10.json")
W59_BAND_EVIDENCE = ("gates/receipts/pfp-scale/range-native-proof/slice-primitive/"
                     "boundary-fragment/online-tape-machine/radix-rank-w59/"
                     "evidence/100m/rank-band-counts.stderr")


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


def dir_unique_bytes(root):
    """Logical bytes of unique regular files below root (hardlinks counted once)."""
    root = Path(root)
    if not root.exists():
        return 0
    seen = set()
    total = 0
    for pth in root.rglob("*"):
        try:
            st = pth.stat()
        except OSError:
            continue
        if not pth.is_file() or pth.is_symlink():
            continue
        key = (st.st_dev, st.st_ino)
        if key in seen:
            continue
        seen.add(key)
        total += st.st_size
    return total


def pinned(cmd):
    return ["taskset", "-c", "0-7", *map(str, cmd)]


def run_pinned(cmd, env=None, stdin_path=None, stdout_path=None, timeout=7200):
    out = None
    if stdout_path is not None:
        out = open(stdout_path, "wb")
    fin = open(stdin_path, "rb") if stdin_path is not None else None
    try:
        p = sp.run(pinned(cmd), stdin=fin, stdout=out, stderr=sp.PIPE,
                   timeout=timeout, env=env)
    finally:
        if out is not None:
            out.close()
        if fin is not None:
            fin.close()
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
        "raw_sha256": hashlib.sha256(raw).hexdigest(), "types": k,
    }



def _width_for(maxv):
    if maxv <= 0xff:
        return 1
    if maxv <= 0xffff:
        return 2
    if maxv <= 0xffffffff:
        return 4
    if maxv <= ((1 << 40) - 1):
        return 5
    return 8


def _pack_u64(vals, width):
    import numpy as np
    a = np.asarray(vals, dtype="<u8")
    if width in (1, 2, 4, 8):
        return a.astype(f"<u{width}").tobytes()
    out = np.zeros((len(a), width), dtype=np.uint8)
    for b in range(width):
        out[:, b] = ((a >> (8 * b)) & 0xff).astype(np.uint8)
    return out.tobytes()


def make_compact_columns(legacy_cols, out_dir, terminal_type):
    """Convert accepted legacy u64 columns to the production W60 compact
    columns (XSCIDS01 parse.u64, XSCTYP01 typemeta, XSCINV01 inverse) plus the
    unchanged legacy vocab/phrases.ref/histogram files, for the PFP View/rank
    stage to consume exactly as production pfp_parse emits them."""
    import numpy as np
    legacy_cols = Path(legacy_cols)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    parse = np.fromfile(legacy_cols / "parse.u64", dtype="<u8")
    inverse = np.fromfile(legacy_cols / "inverse", dtype="<u8")
    refs = np.fromfile(legacy_cols / "phrases.ref", dtype="<u8").reshape(-1, 3)
    k = len(refs)
    m = len(parse)
    p, w, freq = refs[:, 0], refs[:, 1], refs[:, 2]
    assert len(inverse) == m and k > 0 and m > 0
    assert terminal_type is not None and terminal_type < k
    assert int((freq == 1).sum()) >= 1
    raw_n = int((w * freq).sum())
    assert int(freq.sum()) == m
    assert int(parse.max()) < k and int(inverse.min()) >= 1 and int(inverse.max()) <= m
    assert len(np.unique(parse)) > 0
    vox = np.fromfile(legacy_cols / "vocab", dtype="<u8", count=k + 1)
    assert int(vox[0]) == 8 * (k + 1)
    plen = np.diff(vox).astype("<u8")
    want_plen = w + np.where(np.arange(k) == terminal_type, 0, 8).astype("<u8")
    assert np.array_equal(plen, want_plen), "vocab payload width disagrees with phrases.ref"
    pbytes = _width_for(k - 1)
    ibytes = _width_for(m)
    fbytes = _width_for(m)
    sbytes = _width_for(raw_n)
    h = bytearray(64)
    h[:8] = b"XSCIDS01"
    struct.pack_into("<QQQ", h, 8, m, k, pbytes)
    (out_dir / "parse.u64").write_bytes(bytes(h) + _pack_u64(parse, pbytes))
    h = bytearray(64)
    h[:8] = b"XSCINV01"
    struct.pack_into("<QQ", h, 8, m, ibytes)
    (out_dir / "inverse").write_bytes(bytes(h) + _pack_u64(inverse, ibytes))
    h = bytearray(64)
    h[:8] = b"XSCTYP01"
    struct.pack_into("<QQQQQQ", h, 8, k, m, raw_n, terminal_type, fbytes, sbytes)
    (out_dir / "typemeta").write_bytes(
        bytes(h) + _pack_u64(freq, fbytes) + _pack_u64(w, sbytes))
    for name in ("vocab", "phrases.ref", "histogram"):
        src = legacy_cols / name
        dst = out_dir / name
        if dst.exists() or dst.is_symlink():
            dst.unlink()
        try:
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)
    return {
        "dir": str(out_dir), "k": k, "m": m, "n": raw_n,
        "terminal_type": int(terminal_type), "parse_width": pbytes,
        "inverse_width": ibytes, "freq_width": fbytes, "stride_width": sbytes,
        "parse_bytes": (out_dir / "parse.u64").stat().st_size,
        "inverse_bytes": (out_dir / "inverse").stat().st_size,
        "typemeta_bytes": (out_dir / "typemeta").stat().st_size,
        "vocab_bytes": (out_dir / "vocab").stat().st_size,
    }


def compile_all(work, evidence, commands):
    lab = work / "inline_rank_events_lab"
    w59_lab = work / "online_radix_rank_lab"
    base_lab = work / "lexical_superband_lab"
    chi_test = work / "chi_witness_chunks_test"
    lab_src = RECEIPT / "scripts" / "inline_rank_events_lab.cpp"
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
    for src, out, flags in (
        (ROOT / "xsa" / "tests" / "online_radix_rank_lab.cpp", w59_lab,
         ["-DPFP_ONLINE_RADIX_RANK", "-DPFP_RANK_METADATA_CACHE"]),
        (ROOT / "xsa" / "tests" / "lexical_superband_lab.cpp", base_lab,
         ["-DPFP_LEXICAL_SUPERBAND", "-DPFP_RANK_METADATA_CACHE"]),
        (ROOT / "xsa" / "tests" / "chi_witness_chunks_test.cpp", chi_test,
         ["-DPFP_COMPRESSED_CHI_CHUNKS"]),
    ):
        c = ["g++", "-O2", "-std=c++20" if "chi" not in src.name else "-std=c++17",
             "-fopenmp" if "chi" not in src.name else "-O2",
             "-pthread" if "chi" not in src.name else "-O2", *flags,
             "-I", ROOT / "xsa" / "runtime", "-I", ROOT / "xsa" / "runtime" / "bit6",
             src, "-o", out]
        # drop duplicate -O2 for chi
        c = [x for x in c if x != "-O2" or c.index(x) == c.index("-O2")]
        commands.append(" ".join(map(str, c)))
        q = sp.run(c, capture_output=True, timeout=600)
        assert q.returncode == 0, q.stderr.decode(errors="replace")[-4000:]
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
                if "inline_rank_events_lab" in txt or "W94_FOLD" in txt or "W94_EVENT_PRODUCER" in txt:
                    bad_refs.append(str(pth.relative_to(ROOT)))
    assert not bad_refs, f"W94 private lab referenced in product tree: {bad_refs}"
    return lab, w59_lab, base_lab, chi_test


def runtime_gate_refusals(lab, work, env, commands):
    refusals = []
    env_all = dict(env, PFP_LEXICAL_SUPERBAND="1",
                   PFP_RANK_METADATA_CACHE="1", PFP_ONLINE_RADIX_RANK="1")
    for var in ("PFP_LEXICAL_SUPERBAND", "PFP_RANK_METADATA_CACHE",
                "PFP_ONLINE_RADIX_RANK"):
        e = dict(env_all)
        e.pop(var, None)
        cmd = [lab, "route-fold", "/nonexistent", "--raw", "/nonexistent",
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


def route_fold(lab, cols, raw, sels, work, env, commands, tag,
               compact_cols=None, view_workers=4, event_oracle=True,
               chunk_ranks=262144, chunk_credit=67108864,
               type_index_credit=67108864, inverse_credit=67108864):
    assert compact_cols is not None
    vscratch = work / f"view-{tag}"
    vscratch.mkdir(parents=True, exist_ok=True)
    cmd = [lab, "route-fold", cols, "--raw", raw,
           "--compact-cols", compact_cols, "--selection", *sels,
           "--oracle", "--chunk-ranks", str(chunk_ranks),
           "--chunk-credit", str(chunk_credit),
           "--lce-page-bytes", "4096", "--lce-credit", "67108864",
           "--metadata-credit", str(192 << 30),
           "--inverse-page-bytes", "4096", "--inverse-credit", str(inverse_credit),
           "--type-index-credit", str(type_index_credit),
           "--view-scratch", vscratch, "--view-workers", str(view_workers),
           "--work", work]
    if event_oracle:
        cmd += ["--event-oracle"]
    commands.append(" ".join(map(str, cmd)))
    p = run_pinned(cmd, env=env, timeout=7200)
    txt = p.stderr.decode(errors="replace")
    (work / f"route-{tag}.stderr").write_text(txt)
    assert p.returncode == 0, txt[-4000:]
    total = find_line(txt, "W94_FOLD_TOTAL")
    bands = find_lines(txt, "W94_FOLD_BAND")
    oracle_bands = find_lines(txt, "W94_FOLD_ORACLE_BAND")
    oracle = find_line(txt, "W94_FOLD_ORACLE")
    rank_stage = find_line(txt, "W94_RANK_STAGE")
    rss = find_line(txt, "W94_FOLD_RSS")
    ev_oracle = find_line(txt, "W94_EVENT_ORACLE") if event_oracle else None
    view_scratch = find_line(txt, "PFP_VIEW_SCRATCH") if "PFP_VIEW_SCRATCH " in txt else None
    view_phases = find_line(txt, "PFP_VIEW_PHASES") if "PFP_VIEW_PHASES " in txt else None
    assert oracle["all_exact"] == "1", oracle
    assert len(bands) == len(sels) == len(oracle_bands)
    assert all(b["exact"] == "1" for b in oracle_bands)
    if event_oracle:
        assert ev_oracle["exact"] == "1" and ev_oracle["mismatches"] == "0", ev_oracle
    assert total["stream_scans"] == "2" and total["event_passes"] == "2", total
    return {"total": total, "bands": bands, "oracle_bands": oracle_bands,
            "oracle": oracle, "rss": rss, "rank_stage": rank_stage,
            "event_oracle": ev_oracle, "view_scratch": view_scratch,
            "view_phases": view_phases, "stderr": str(work / f"route-{tag}.stderr")}


def emit_fold(lab, raw, cols, key_hi, sel, workdir, workers, grant, env, commands,
              refusals, compact_cols=None, view_workers=4, event_oracle=False,
              chunk_ranks=262144, chunk_credit=67108864,
              type_index_credit=67108864, inverse_credit=67108864,
              prev_state=None, carry_in=None, expect_pin=None):
    assert compact_cols is not None
    workdir.mkdir(parents=True, exist_ok=True)
    vscratch = workdir / "view-scratch"
    vscratch.mkdir(parents=True, exist_ok=True)
    cmd = [lab, "emit-fold", raw, cols, key_hi, "--selection", sel,
           "--compact-cols", compact_cols,
           "--workers", str(workers), "--grant", str(grant), "--work", workdir,
           "--chunk-ranks", str(chunk_ranks), "--chunk-credit", str(chunk_credit),
           "--lce-page-bytes", "4096", "--lce-credit", "67108864",
           "--metadata-credit", str(192 << 30),
           "--inverse-page-bytes", "4096", "--inverse-credit", str(inverse_credit),
           "--type-index-credit", str(type_index_credit),
           "--view-scratch", vscratch, "--view-workers", str(view_workers)]
    if event_oracle:
        cmd += ["--event-oracle"]
    if prev_state:
        cmd += ["--prev-state", str(prev_state)]
    if carry_in:
        cmd += ["--carry-in", str(carry_in)]
    commands.append(" ".join(map(str, cmd)))
    rows_path = workdir / "rows.bin"
    p = run_pinned(cmd, env=env, stdin_path=None, stdout_path=rows_path, timeout=7200)
    txt = p.stderr.decode(errors="replace")
    (workdir / "emit.stderr").write_text(txt)
    if p.returncode != 0:
        refusals.append({"name": f"emit-fold-{workdir.name}", "rc": p.returncode,
                         "named": "fold_middle_band_requires_boundary_state" in txt,
                         "excerpt": txt.strip().splitlines()[-1] if txt.strip() else ""})
        return None, txt, rows_path
    fold = find_line(txt, "W94_EMIT_FOLD")
    el = find_line(txt, "SUPERBAND_EMIT_LOCAL")
    rss = find_line(txt, "W94_EMIT_RSS")
    rank_stage = find_line(txt, "W94_RANK_STAGE")
    view_scratch = find_line(txt, "PFP_VIEW_SCRATCH") if "PFP_VIEW_SCRATCH " in txt else None
    ev_oracle = find_line(txt, "W94_EVENT_ORACLE") if event_oracle else None
    if event_oracle:
        assert ev_oracle["exact"] == "1" and ev_oracle["mismatches"] == "0", ev_oracle
    row_sha = sha_file(rows_path)
    rows = el["rows"]
    if expect_pin:
        assert row_sha == expect_pin, (row_sha, expect_pin)
    assert rows_path.stat().st_size == int(rows) * 12
    return {"fold": fold, "emit": el, "rss": rss, "row_sha256": row_sha,
            "rows": rows, "rows_bytes": rows_path.stat().st_size,
            "rows_path": str(rows_path), "rank_stage": rank_stage,
            "view_scratch": view_scratch, "event_oracle": ev_oracle,
            "stderr": str(workdir / "emit.stderr")}, txt, rows_path


def baseline_emit(base_lab, raw, cols, hi, sel, workdir, workers, grant, env, commands):
    workdir.mkdir(parents=True, exist_ok=True)
    cmd = [base_lab, "emit-local", raw, cols, hi, "--selection", sel,
           "--workers", str(workers), "--grant", str(grant), "--work", workdir]
    commands.append(" ".join(map(str, cmd)))
    rows_path = workdir / "rows.bin"
    p = run_pinned(cmd, env=env, stdout_path=rows_path, timeout=7200)
    txt = p.stderr.decode(errors="replace")
    (workdir / "emit.stderr").write_text(txt)
    assert p.returncode == 0, txt[-4000:]
    el = find_line(txt, "SUPERBAND_EMIT_LOCAL")
    return {"emit": el, "row_sha256": sha_file(rows_path), "rows": el["rows"],
            "rows_path": str(rows_path)}


def run_writer(xsa_finish, hist, rows_path, outdir, args, env, commands,
               carry_in=None, chi_only=False):
    if outdir.exists():
        shutil.rmtree(outdir)
    (outdir / "scratch").mkdir(parents=True, exist_ok=True)
    group = "" if chi_only else str(outdir / "group")
    cmd = [xsa_finish, "--from-rows", hist, outdir / "scratch", group,
           *map(str, args), "--carry-out", outdir / "carry",
           "--chi-fragment", outdir / "chi"]
    if carry_in:
        cmd += ["--carry-in", str(carry_in)]
    if chi_only:
        cmd += ["--chi-only"]
    commands.append(" ".join(map(str, cmd)))
    p = run_pinned(cmd, env=env, stdin_path=rows_path, timeout=7200)
    txt = p.stderr.decode(errors="replace")
    (outdir / "writer.stderr").write_text(txt)
    assert p.returncode == 0, txt[-4000:]
    if chi_only:
        return None
    return find_line(txt, "XSA_FINISH_ROW_CARRY")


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


def state_from_w33_manifest10(out_path):
    d = json.loads((ROOT / W33_MANIFEST10).read_text())
    b, e = d["boundary"], d["exit"]
    lines = [
        "magic=XSBANDB2", f"version={d['version']}",
        f"boundary_schema_version={d['boundary_schema_version']}",
        "n=100000503", f"key_lo_hex={d['key_lo_hex']}",
        f"key_hi_hex={d['key_hi_hex']}",
        f"first_included_key_hex={b['first_included_key_hex']}",
        f"last_included_key_hex={b['last_included_key_hex']}",
        f"first_excluded_key_hex={b['first_excluded_key_hex']}",
        f"last_excluded_left_key_hex={b['last_excluded_left_key_hex']}",
        f"first_included_type={b['first_included_type']}",
        f"first_included_off={b['first_included_off']}",
        f"last_included_type={b['last_included_type']}",
        f"last_included_off={b['last_included_off']}",
        f"first_excluded_type={b['first_excluded_type']}",
        f"first_excluded_off={b['first_excluded_off']}",
        f"last_excluded_left_type={b['last_excluded_left_type']}",
        f"last_excluded_left_off={b['last_excluded_left_off']}",
        f"row_base={d['row_base']}", f"rows={d['rows']}",
        f"descriptor_rows={d['descriptor_rows']}",
        f"descriptor_count={d['descriptor_count']}",
        f"row0_included={1 if d['row0_included'] else 0}",
        f"run_base={d['run_base']}",
        f"first_descriptor_row_pred={e['first_descriptor_row_pred']}",
        f"last_row_pred={e['last_row_pred']}",
        f"next_first_pred={e['next_first_pred']}",
        f"end_boundary={e['end_boundary']}",
    ]
    Path(out_path).write_text("\n".join(lines) + "\n")


def fixture_phase(work, lab, w59_lab, base_lab, env, commands, summary):
    froot = work / "fixture"
    fx = make_fixture(froot)
    cols, raw = fx["cols"], fx["raw"]
    compact = make_compact_columns(cols, froot / "compact", fx["terminal_type"])
    (froot / "view-refuse").mkdir(parents=True, exist_ok=True)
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
    route = route_fold(lab, cols, raw, sels, froot, env_lab, commands,
                       "fixture", compact_cols=compact["dir"], view_workers=1,
                       event_oracle=True, chunk_ranks=64, chunk_credit=1048576)
    base = baseline_emit(base_lab, raw, cols, "00", sels[0],
                         froot / "emit-base", 2, 268435456, env_base_lab, commands)
    inline, _, _ = emit_fold(lab, raw, cols, "00", sels[0],
                             froot / "emit-fold", 2, 268435456, env_lab,
                             commands, summary["refusals"],
                             compact_cols=compact["dir"], view_workers=1,
                             event_oracle=True,
                             chunk_ranks=64, chunk_credit=1048576,
                             expect_pin=base["row_sha256"])
    assert inline is not None, "fixture emit-fold failed"
    assert inline["row_sha256"] == base["row_sha256"]
    assert inline["rows"] == base["rows"]
    assert int(inline["emit"]["local_metadata_bytes"]) == \
        int(base["emit"]["local_metadata_bytes"])
    refusals = []
    env_lab_all = env_lab
    # non-prefix band without boundary state
    r = sp.run([str(lab), "emit-fold", str(raw), str(cols), "00", "--selection",
                str(sels[1]), "--compact-cols", compact["dir"],
                "--view-scratch", str(froot / "view-refuse"), "--view-workers", "1",
                "--workers", "2", "--grant", "268435456",
                "--chunk-ranks", "64", "--chunk-credit", "1048576",
                "--work", str(froot / "emit-mid")],
               capture_output=True, timeout=120, env=env_lab_all)
    rt = r.stderr.decode(errors="replace")
    ok = r.returncode == 75 and "fold_middle_band_requires_boundary_state" in rt
    assert ok, (r.returncode, rt[-1000:])
    refusals.append({"name": "emit-fold-middle-without-state",
                     "rc": r.returncode, "named": ok,
                     "excerpt": rt.strip().splitlines()[-1]})
    # active-band count budget refusal
    r = sp.run([str(lab), "route-fold", str(cols), "--raw", str(raw),
                "--compact-cols", compact["dir"],
                "--view-scratch", str(froot / "view-refuse"), "--view-workers", "1",
                "--selection", *map(str, sels), "--max-bands", "1",
                "--chunk-ranks", "64", "--chunk-credit", "1048576",
                "--work", str(froot)],
               capture_output=True, timeout=120, env=env_lab_all)
    rt = r.stderr.decode(errors="replace")
    ok = r.returncode == 75 and "fold_band_count_budget" in rt
    assert ok, (r.returncode, rt[-1000:])
    refusals.append({"name": "route-fold-band-count-budget",
                     "rc": r.returncode, "named": ok,
                     "excerpt": rt.strip().splitlines()[-1]})
    # rank chunk credit refusal (below one chunk event + mask window)
    r = sp.run([str(lab), "route-fold", str(cols), "--raw", str(raw),
                "--compact-cols", compact["dir"],
                "--view-scratch", str(froot / "view-refuse"), "--view-workers", "1",
                "--selection", str(sels[0]), "--chunk-ranks", "64",
                "--chunk-credit", "1024", "--work", str(froot)],
               capture_output=True, timeout=120, env=env_lab_all)
    rt = r.stderr.decode(errors="replace")
    ok = r.returncode == 75 and "rank_chunk_credit" in rt
    assert ok, (r.returncode, rt[-1000:])
    refusals.append({"name": "route-fold-rank-chunk-credit",
                     "rc": r.returncode, "named": ok,
                     "excerpt": rt.strip().splitlines()[-1]})
    # metadata credit refusal
    r = sp.run([str(lab), "route-fold", str(cols), "--raw", str(raw),
                "--compact-cols", compact["dir"],
                "--view-scratch", str(froot / "view-refuse"), "--view-workers", "1",
                "--selection", str(sels[0]), "--chunk-ranks", "64",
                "--chunk-credit", "1048576", "--metadata-credit", "1024",
                "--work", str(froot)],
               capture_output=True, timeout=120, env=env_lab_all)
    rt = r.stderr.decode(errors="replace")
    ok = r.returncode == 75 and "fold_metadata_credit" in rt
    assert ok, (r.returncode, rt[-1000:])
    refusals.append({"name": "route-fold-metadata-credit",
                     "rc": r.returncode, "named": ok,
                     "excerpt": rt.strip().splitlines()[-1]})
    # raw LCE credit below one page
    r = sp.run([str(lab), "route-fold", str(cols), "--raw", str(raw),
                "--compact-cols", compact["dir"],
                "--view-scratch", str(froot / "view-refuse"), "--view-workers", "1",
                "--selection", str(sels[0]), "--chunk-ranks", "64",
                "--chunk-credit", "1048576", "--lce-page-bytes", "4096",
                "--lce-credit", "1024", "--work", str(froot)],
               capture_output=True, timeout=120, env=env_lab_all)
    rt = r.stderr.decode(errors="replace")
    ok = r.returncode == 75 and "raw_cache_credit" in rt
    assert ok, (r.returncode, rt[-1000:])
    refusals.append({"name": "route-fold-raw-cache-credit",
                     "rc": r.returncode, "named": ok,
                     "excerpt": rt.strip().splitlines()[-1]})
    # chunk geometry refusal
    r = sp.run([str(lab), "route-fold", str(cols), "--raw", str(raw),
                "--compact-cols", compact["dir"],
                "--view-scratch", str(froot / "view-refuse"), "--view-workers", "1",
                "--selection", str(sels[0]), "--chunk-ranks", "0",
                "--work", str(froot)],
               capture_output=True, timeout=120, env=env_lab_all)
    rt = r.stderr.decode(errors="replace")
    ok = r.returncode == 75 and "fold_chunk_geometry" in rt
    assert ok, (r.returncode, rt[-1000:])
    refusals.append({"name": "route-fold-chunk-geometry",
                     "rc": r.returncode, "named": ok,
                     "excerpt": rt.strip().splitlines()[-1]})
    # sampled type index credit refusal (below one block directory)
    r = sp.run([str(lab), "route-fold", str(cols), "--raw", str(raw),
                "--compact-cols", compact["dir"],
                "--view-scratch", str(froot / "view-refuse"), "--view-workers", "1",
                "--selection", str(sels[0]), "--chunk-ranks", "64",
                "--chunk-credit", "1048576", "--type-index-credit", "4",
                "--work", str(froot)],
               capture_output=True, timeout=120, env=env_lab_all)
    rt = r.stderr.decode(errors="replace")
    ok = r.returncode == 75 and "fold_type_index_credit" in rt
    assert ok, (r.returncode, rt[-1000:])
    refusals.append({"name": "route-fold-type-index-credit",
                     "rc": r.returncode, "named": ok,
                     "excerpt": rt.strip().splitlines()[-1]})
    # inverse page cache credit below one page
    r = sp.run([str(lab), "route-fold", str(cols), "--raw", str(raw),
                "--compact-cols", compact["dir"],
                "--view-scratch", str(froot / "view-refuse"), "--view-workers", "1",
                "--selection", str(sels[0]), "--chunk-ranks", "64",
                "--chunk-credit", "1048576", "--inverse-page-bytes", "4096",
                "--inverse-credit", "1024", "--work", str(froot)],
               capture_output=True, timeout=120, env=env_lab_all)
    rt = r.stderr.decode(errors="replace")
    ok = r.returncode == 75 and "inverse_cache_credit" in rt
    assert ok, (r.returncode, rt[-1000:])
    refusals.append({"name": "route-fold-inverse-cache-credit",
                     "rc": r.returncode, "named": ok,
                     "excerpt": rt.strip().splitlines()[-1]})
    summary["refusals"] += refusals
    summary["fixture"] = {
        "raw_bytes": fx["n"], "m": fx["m"], "k": fx["k"],
        "terminal_type": fx["terminal_type"], "descriptors": fx["descriptors"],
        "raw_sha256": fx["raw_sha256"], "bands": 11,
        "compact_columns": compact,
        "selection_files": [s.name for s in sels],
        "selection_total_bytes": sum(s.stat().st_size for s in sels),
        "route": route, "emit_base": base, "emit_fold": inline,
        "row_sha_equal": base["row_sha256"] == inline["row_sha256"],
        "metadata_bytes_equal": int(inline["emit"]["local_metadata_bytes"]) ==
                                int(base["emit"]["local_metadata_bytes"]),
    }


def profile_100m(args, work, lab, w59_lab, chi_test, env, commands, summary):
    prof = PROFILES["100m"]
    raw = Path(args.raw or prof["raw"])
    cols = Path(args.columns or prof["columns"])
    docs_map = Path(args.map or prof["map"])
    assert raw.is_file() and cols.is_dir(), (raw, cols)
    wdir = work / "100m"
    wdir.mkdir(parents=True, exist_ok=True)
    compact = make_compact_columns(cols, wdir / "compact", prof["terminal_type"])
    env_w59 = dict(env, PFP_ONLINE_RADIX_RANK="1", PFP_RANK_METADATA_CACHE="1")
    env_lab = dict(env, PFP_LEXICAL_SUPERBAND="1",
                   PFP_RANK_METADATA_CACHE="1", PFP_ONLINE_RADIX_RANK="1")
    env_writer = dict(env, XSA_PFP_FRAGMENT_WRITER="1", XSA_SA_STRIDE="6")
    env_chi = dict(env_writer, PFP_COMPRESSED_CHI_CHUNKS="1")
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
    route = route_fold(lab, cols, raw, sels, wdir, env_lab, commands, "100m-12b",
                       compact_cols=compact["dir"],
                       view_workers=args.view_workers, event_oracle=True)
    # committed W59 per-band counts must equal the W87 direct fold exactly
    w59_lines = [fields(line) for line in
                 (ROOT / W59_BAND_EVIDENCE).read_text().splitlines()
                 if line.startswith("ONLINE_BAND ")]
    assert len(w59_lines) == prof["bands"]
    for i, (a, b) in enumerate(zip(w59_lines, route["bands"])):
        for k in ("types", "selected_ranks", "base_ranks", "extra_only",
                  "records", "groups", "rmq_values"):
            assert int(a[k]) == int(b[k]), (i, k, a[k], b[k])
    w59_total = [fields(line) for line in
                 (ROOT / W59_BAND_EVIDENCE).read_text().splitlines()
                 if line.startswith("ONLINE_BAND_TOTAL ")][0]
    for k in ("selected_ranks", "records", "groups", "rmq_values"):
        assert int(w59_total[k]) == int(route["total"][k]), k
    assert int(route["total"]["passes"] if "passes" in route["total"] else
               route["total"]["event_passes"]) == 2
    assert int(route["total"]["chunk_bytes_peak"]) <= \
        int(route["total"]["chunk_credit_bytes"])
    assert route["event_oracle"]["exact"] == "1"
    assert int(route["event_oracle"]["checked"]) == prof["m"]
    assert int(route["event_oracle"]["mismatches"]) == 0
    assert int(route["total"]["stream_scans"]) == 2
    assert int(route["total"]["type_index_bytes"]) <= \
        int(route["total"]["type_index_credit_bytes"])
    # W33 committed per-band pins/artifacts
    w33 = json.loads((ROOT / W33_SUMMARY).read_text())
    w33_bands = w33["local_bands"]
    assert len(w33_bands) == prof["bands"]
    w33_root = Path(args.w33_root) if args.w33_root else Path("/tmp/w38-w33-100m")
    hist = cols / "histogram"
    # band-0 manifest boundary state (baseline oracle state for the carry chain)
    state_dir = wdir / "state0"
    state_dir.mkdir(parents=True, exist_ok=True)
    cmd = [w59_lab.parent / "lexical_superband_lab", "manifest", raw, cols,
           "2066", "--selection", sels[0], "--out",
           state_dir / "manifest-0.json", "--state-out",
           state_dir / "state-0.txt"]
    commands.append(" ".join(map(str, cmd)))
    env_base_lab = dict(env, PFP_LEXICAL_SUPERBAND="1",
                        PFP_RANK_METADATA_CACHE="1")
    mp = sp.run(pinned(cmd), capture_output=True, timeout=3600, env=env_base_lab)
    assert mp.returncode == 0, mp.stderr.decode(errors="replace")[-3000:]
    (state_dir / "manifest.stderr").write_text(mp.stderr.decode(errors="replace"))
    state10 = wdir / "state10.txt"
    state_from_w33_manifest10(state10)
    states = {0: state_dir / "state-0.txt", 10: state10}
    emit_summary = {}
    artifact_summary = {}
    for b, spec in prof["bands_cfg"].items():
        prev_state = states[spec["state"]] if spec["state"] is not None else None
        carry_in = None
        if spec["carry_in"] is not None:
            if spec["carry_in"] == 0:
                carry_in = wdir / "art-0" / "carry"
            else:
                carry_in = w33_root / f"art-{spec['carry_in']}" / "carry"
                assert carry_in.is_file(), f"missing W33 carry-in {carry_in}"
        res, txt, rows_path = emit_fold(
            lab, raw, cols, spec["key_hi"], sels[b],
            wdir / f"emit-fold-{b}", args.workers, args.grant, env_lab,
            commands, summary["refusals"],
            compact_cols=compact["dir"], view_workers=args.view_workers,
            event_oracle=(b == 0),
            prev_state=prev_state, carry_in=carry_in,
            expect_pin=spec["row_sha256"])
        assert res is not None, (b, txt[-2000:])
        assert res["rows"] == str(spec["rows"])
        assert int(res["emit"]["row_base"]) == spec["row_base"]
        assert int(res["emit"]["row_end"]) == spec["row_end"]
        assert int(res["emit"]["run_base"]) == spec["run_base"]
        assert int(res["emit"]["local_metadata_bytes"]) == spec["metadata_bytes"], \
            (b, res["emit"]["local_metadata_bytes"], spec["metadata_bytes"])
        assert int(res["emit"]["posting_extent"]) == spec["posting_extent"]
        assert int(res["emit"]["marks_bytes"]) == spec["marks_bytes"]
        emit_summary[str(b)] = res
        # production writer group/chi/carry exactness
        art = wdir / f"art-{b}"
        wargs = ["--rows", f"{spec['row_base']}:{spec['row_end']}"]
        if spec["end_boundary"] == "fresh":
            wargs += ["--end-boundary", "fresh"]
        rc = run_writer(args.xsa_finish, hist, rows_path, art, wargs,
                        env_writer, commands, carry_in=carry_in)
        assert (art / "group").stat().st_size == spec["group_bytes"]
        assert (art / "chi").stat().st_size == spec["chi_raw_bytes"]
        assert (art / "carry").stat().st_size == spec["carry_bytes"]
        assert int(rc["runs"]) == spec["runs"]
        assert int(rc["run_base"]) == spec["run_base"] + spec["runs"]
        w33_sha = {}
        for rel in ("group", "chi", "carry"):
            ref = w33_root / f"art-{b}" / rel
            if ref.is_file():
                assert sha_file(art / rel) == sha_file(ref), (b, rel)
                w33_sha[rel] = sha_file(art / rel)
        if b == 0:
            # band-0 carry is the carry-in for band 1 if W33 artifacts are absent
            pass
        # chi-only chunks equal canonical convert and W33 chunk bytes
        chi_out = wdir / f"chi-{b}"
        c_wargs = ["--rows", f"{spec['row_base']}:{spec['row_end']}"]
        if spec["end_boundary"] == "fresh":
            c_wargs += ["--end-boundary", "fresh"]
        # chi-only carry chain needs the prior band carry; use artifact carry of band 0/10
        run_writer(args.xsa_finish, hist, rows_path, chi_out, c_wargs,
                   env_chi, commands, carry_in=carry_in, chi_only=True)
        assert (chi_out / "chi").stat().st_size == spec["chi_chunks_bytes"]
        conv = wdir / f"conv-band{b}.chi"
        cmd = [chi_test, "convert", art / "chi", conv, str(prof["n"] + 1)]
        commands.append(" ".join(map(str, cmd)))
        cp = sp.run(cmd, capture_output=True, timeout=600, env=env)
        assert cp.returncode == 0, cp.stderr.decode(errors="replace")[-2000:]
        assert (chi_out / "chi").read_bytes() == conv.read_bytes()
        # stream-context tail-v2 exactness
        env_ctx = dict(env, XSA_CTX_TAIL="xsa-range-tail-v2",
                       XSA_M20_LOOKUPS="direct",
                       XSA_CTX_ROWS=f"{spec['row_base']}:{spec['row_end']}")
        cmd = [args.xsa, "stream-context", raw, docs_map]
        commands.append(" ".join(map(str, cmd)))
        tail = wdir / f"tail-{b}.bin"
        tp = run_pinned(cmd, env=env_ctx, stdin_path=rows_path,
                        stdout_path=tail, timeout=7200)
        assert tp.returncode == 0, tp.stderr.decode(errors="replace")[-3000:]
        assert tail.read_bytes()[:8] == b"XSAFRGT2"
        assert tail.stat().st_size == spec["tail_bytes"]
        tail_ref = w33_root / f"tail-{b}.bin"
        if tail_ref.is_file():
            assert sha_file(tail) == sha_file(tail_ref)
        artifact_summary[str(b)] = {
            "writer_carry": rc,
            "group_sha256": w33_sha.get("group", sha_file(art / "group")),
            "chi_sha256": w33_sha.get("chi", sha_file(art / "chi")),
            "carry_sha256": w33_sha.get("carry", sha_file(art / "carry")),
            "chi_chunks_sha256": sha_file(chi_out / "chi"),
            "tail_sha256": sha_file(tail),
            "w33_artifact_sha_equal": bool(w33_sha),
        }
    summary["prototype_100m"] = {
        "inputs": {
            "raw": str(raw), "raw_bytes": raw.stat().st_size,
            "raw_sha256": sha_file(raw), "columns": str(cols),
            "compact_columns": compact,
            "columns_bytes": sum(p.stat().st_size for p in cols.iterdir() if p.is_file()),
            "n": prof["n"], "m": prof["m"], "k": prof["k"],
            "terminal_type": prof["terminal_type"],
        },
        "selection": {"census": census, "plan": plan, "select": sel, "rss": rss},
        "selection_files": [str(s) for s in sels],
        "route_12_bands": route,
        "w59_band_counts_equal": True,
        "emit_fold": emit_summary,
        "writer_artifacts": artifact_summary,
        "w33_pins": w33_bands,
        "w33_artifact_root": str(w33_root),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", choices=("all", "fixture", "100m"), default="all")
    ap.add_argument("--work", type=Path, default=Path("/tmp/w94-inline-rank-events"))
    ap.add_argument("--evidence", type=Path, default=RECEIPT / "logs")
    ap.add_argument("--metrics", type=Path, default=RECEIPT / "metrics")
    ap.add_argument("--raw", default="")
    ap.add_argument("--columns", default="")
    ap.add_argument("--map", default="")
    ap.add_argument("--w33-root", default="")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--view-workers", type=int, default=4)
    ap.add_argument("--grant", type=int, default=4294967296)
    ap.add_argument("--xsa-finish", type=Path,
                    default=Path("/home/erikg/.cache/xsa/247450338ea4e8071eaf4e7623d7ffd9036d0481eab3f72abcbffeb2ab8e4a9d/xsa_finish"))
    ap.add_argument("--xsa", type=Path, default=Path("/tmp/w27-target-opt/release/xsa"))
    args = ap.parse_args()
    work = args.work
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    evidence = args.evidence
    evidence.mkdir(parents=True, exist_ok=True)
    metrics = args.metrics
    metrics.mkdir(parents=True, exist_ok=True)
    env = env_base()
    commands = []
    load_before = Path("/proc/loadavg").read_text().strip()
    summary = {"lane": "W94 inline rank-event producer + chunked-mask fold",
               "base_commit": "af03b0c9",
               "product_tree_diff": "",
               "commands": commands,
               "refusals": [],
               "environment": {
                   "nproc": os.cpu_count(), "loadavg_before": load_before,
                   "workers": args.workers, "grant": args.grant,
                   "taskset": "0-7",
                   "work": str(work)}}
    lab, w59_lab, base_lab, chi_test = compile_all(work, evidence, commands)
    summary["refusals"] += runtime_gate_refusals(lab, work, env, commands)
    if args.profile in ("all", "fixture"):
        fixture_phase(work, lab, w59_lab, base_lab, env, commands, summary)
    if args.profile in ("all", "100m"):
        profile_100m(args, work, lab, w59_lab, chi_test, env, commands, summary)
    summary["environment"]["loadavg_after"] = Path("/proc/loadavg").read_text().strip()
    dirs = {}
    for sub in sorted(work.iterdir()):
        if sub.is_dir():
            dirs[sub.name] = dir_unique_bytes(sub)
    summary["disk"] = {
        "work_unique_bytes": dir_unique_bytes(work),
        "work_subdir_unique_bytes": dirs,
    }
    # Product tree change is limited to the four W94 rank-order event
    # accessors on the existing rawview::View stage; no builder/flag/gate or
    # other product source is changed.
    allowed = {"xsa/runtime/rolling/raw_rank_view64.hpp"}
    pm = sp.run(["git", "diff", "--name-only", "af03b0c9", "--", "xsa", "bit6"],
                cwd=ROOT, capture_output=True, text=True)
    assert pm.returncode == 0, pm.stderr[-2000:]
    changed = {x for x in pm.stdout.splitlines() if x.strip()}
    assert changed <= allowed, changed
    pd = sp.run(["git", "diff", "af03b0c9", "--", "xsa", "bit6"],
                cwd=ROOT, capture_output=True, text=True)
    summary["product_tree_diff"] = pd.stdout.strip()
    summary["product_tree_files"] = sorted(changed)
    summary["product_tree_diff_bytes"] = len(pd.stdout)
    summary["result"] = "pass"
    (evidence / "commands.txt").write_text("\n".join(commands) + "\n")
    (metrics / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True))
    print(f"W94_GATE_PASS out={metrics / 'summary.json'} refusals={len(summary['refusals'])}")


if __name__ == "__main__":
    main()
