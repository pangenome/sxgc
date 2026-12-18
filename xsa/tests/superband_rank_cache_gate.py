#!/usr/bin/env python3
"""Private W35 occurrence-rank metadata cache gate.

Exercises the private `XSRKMC01` paged occurrence-rank cache on the 100 MB and
1 GB fixtures:

  * deterministic, versioned, checksummed cache build from selected type /
    head-rank groups (exact ordinal/position/successor/type fields, PLCP and
    per-group RMQ segment trees);
  * exact SuperbandView manifests/states and local Route/Emit rows with the
    cache versus the current no-cache path and the pinned global-oracle row
    SHA-256 values;
  * adjacent/overlapping lexical superbands: partial hits against a cache
    built for the previous slice (W29 pair2-style A then B) and full hits
    against a union cache, with carry, stitch, group, chi exactness;
  * bounded LRU page window / byte credit, compile+runtime gate refusals,
    named corrupt/version/geometry/cap refusals;
  * measurements of local metadata/scratch, rank_map_s/view_s, cache hits and
    page bytes, wall and peak RSS versus current.

All lab binaries are private compile/runtime gated (PFP_LEXICAL_SUPERBAND=1,
PFP_SHAPE_RADIX_DIRECTORY=1 and PFP_RANK_METADATA_CACHE=1).  Default product
paths/pins/journal v4/tail-v2 are untouched.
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
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "xsa" / "tests"))
import lexical_superband_stitch as stitch  # noqa: E402

FORBIDDEN = ("rows.*", "sideband.*", "*.transport", "*.runs")
HEADER_BYTES = 32768
PAGE_BYTES = 8192
PAGE_HEADER_BYTES = 40
PAGE_PAYLOAD = PAGE_BYTES - PAGE_HEADER_BYTES
FNV_OFFSET = 1469598103934665603
FNV_PRIME = 1099511628211
MASK64 = (1 << 64) - 1
HDR = {
    "magic": 0, "version": 8, "page_bytes": 16, "header_bytes": 24,
    "field_bytes": 32, "record_bytes": 40, "records": 48, "record_pages": 56,
    "groups": 64, "group_payload_bytes": 72, "group_pages": 80,
    "n": 88, "m": 96, "k": 104, "terminal_type": 112, "digest": 120,
    "checksum": 128,
}

PROFILES = {
    "100m": {
        "raw": "/tmp/raw100",
        "columns": "/tmp/range-summary-100m/columns",
        "srdir": "/tmp/srdir100/dir.bin",
        "key_hi": "0a",
        "known_rows_sha": "fe8f55f102f91e15d176307b18ff60ee3c473f6a80528f27f7ce6a3692fd2546",
        "pair2_split": "0a10",
        "pair2_hi": "0a20",
        "workers": 4,
        "grant": 1 << 30,
        "view_oracle": True,
    },
    "1g": {
        "raw": "/tmp/raw1g",
        "columns": "/tmp/rowadm-parallel-16/columns",
        "srdir": "/tmp/srdir1g/dir.bin",
        "key_hi": "0a",
        "known_rows_sha": "e4bd9c7257c1be54d3d9b366a8bb8f2d6a2f63cddff3174a2cb78c04bf3e8465",
        "pair2_split": "0920",
        "pair2_hi": "0940",
        "workers": 16,
        "grant": 4 << 30,
        "view_oracle": False,
    },
}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def fields(line):
    out = {}
    for tok in line.split()[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def find_line(text, prefix, last=True):
    lines = [s for s in text.splitlines() if s.startswith(prefix + " ")]
    assert lines, f"missing {prefix} line:\n{text[-4000:]}"
    return fields(lines[-1] if last else lines[0])


def run(cmd, env, inp=None, timeout=1800):
    return sp.run([str(x) for x in cmd], input=inp, capture_output=True,
                  timeout=timeout, env=env)


def fnv1a(data, h=FNV_OFFSET):
    h = int(h)
    for b in data:
        h ^= b
        h = (h * FNV_PRIME) & MASK64
    return h


def hdr_u64(b, key):
    return struct.unpack_from("<Q", b, HDR[key])[0]


def rehash_header(b):
    struct.pack_into("<Q", b, HDR["checksum"], 0)
    c = fnv1a(bytes(b[:HEADER_BYTES]))
    struct.pack_into("<Q", b, HDR["checksum"], c)


def repair_cache(b):
    total = hdr_u64(b, "record_pages") + hdr_u64(b, "group_pages")
    for i in range(total):
        off = HEADER_BYTES + i * PAGE_BYTES
        struct.pack_into("<Q", b, off + 32, 0)
        x = fnv1a(bytes(b[off:off + PAGE_HEADER_BYTES]))
        y = fnv1a(bytes(b[off + PAGE_HEADER_BYTES:off + PAGE_BYTES]), x)
        struct.pack_into("<Q", b, off + 32, y)
    d = FNV_OFFSET
    for i in range(total):
        off = HEADER_BYTES + i * PAGE_BYTES
        d = fnv1a(bytes(b[off:off + PAGE_BYTES]), d)
    struct.pack_into("<Q", b, HDR["digest"], d)
    rehash_header(b)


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
    ap.add_argument("--profile", choices=sorted(PROFILES), default="100m")
    ap.add_argument("--compile", action="store_true")
    ap.add_argument("--lab-cache", type=Path)
    ap.add_argument("--lab-current", type=Path)
    ap.add_argument("--raw", type=Path)
    ap.add_argument("--columns", type=Path)
    ap.add_argument("--srdir", type=Path)
    ap.add_argument("--xsa-finish", type=Path,
                    default=Path("/home/erikg/.cache/xsa/247450338ea4e8071eaf4e7623d7ffd9036d0481eab3f72abcbffeb2ab8e4a9d/xsa_finish"))
    ap.add_argument("--work", type=Path)
    ap.add_argument("--evidence", type=Path)
    ap.add_argument("--timeout", type=int, default=1800)
    a = ap.parse_args()
    prof = PROFILES[a.profile]
    raw = (a.raw or Path(prof["raw"])).resolve()
    cols = (a.columns or Path(prof["columns"])).resolve()
    srdir = (a.srdir or Path(prof["srdir"])).resolve()
    hist = cols / "histogram"
    if a.work:
        work = a.work
        if work.exists():
            shutil.rmtree(work)
    else:
        work = Path("/tmp") / f"xsa-superband-rank-cache-{a.profile}-{os.getpid()}"
    work.mkdir(parents=True, exist_ok=True)
    ev = a.evidence
    if ev:
        ev.mkdir(parents=True, exist_ok=True)
    commands = []
    summary = {
        "lane": "W35 lexical superband occurrence-rank metadata cache",
        "profile": a.profile,
        "fixture": {
            "raw_bytes": raw.stat().st_size,
            "columns": str(cols),
            "vocab_bytes": (cols / "vocab").stat().st_size,
            "refs_bytes": (cols / "phrases.ref").stat().st_size,
            "srdir": str(srdir),
            "srdir_bytes": srdir.stat().st_size,
        },
        "refusals": {}, "cache": {}, "measurements": {}, "pairs": {},
        "forbidden_spools": [],
    }

    def log_evidence(name, data):
        if ev:
            p = ev / name
            p.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(data, bytes):
                p.write_bytes(data)
            else:
                p.write_text(data)

    def run_cmd(cmd, env, inp=None, timeout=None):
        commands.append(" ".join(map(str, cmd)))
        return run(cmd, env, inp=inp, timeout=timeout or a.timeout)

    time_counter = [0]

    def run_timed(cmd, env, inp=None, timeout=None):
        time_counter[0] += 1
        tf = work / f"wall-{time_counter[0]}.txt"
        tcmd = ["/usr/bin/time", "-f", "WALL_S=%e MAX_RSS_KB=%M", "-o", str(tf)] + [str(x) for x in cmd]
        commands.append(" ".join(map(str, tcmd)))
        p = run(tcmd, env, inp=inp, timeout=timeout or a.timeout)
        txt = tf.read_text() if tf.exists() else ""
        vals = {}
        for tok in txt.split():
            if "=" in tok:
                k, v = tok.split("=", 1)
                vals[k] = v
        return p, float(vals.get("WALL_S", "nan")), int(float(vals.get("MAX_RSS_KB", "0")))

    # ---- private compile/runtime gates ----
    lab_cache, lab_current = a.lab_cache, a.lab_current
    if a.compile or lab_cache is None or lab_current is None:
        base = ["g++", "-O2", "-std=c++20", "-fopenmp", "-pthread"]
        inc = ["-I", ROOT / "xsa" / "runtime", ROOT / "xsa" / "tests" / "lexical_superband_lab.cpp"]
        if a.compile or lab_cache is None:
            lab_cache = work / "lexical_superband_lab_cache"
            cmd = base + ["-DPFP_LEXICAL_SUPERBAND", "-DPFP_SHAPE_RADIX_DIRECTORY",
                          "-DPFP_RANK_METADATA_CACHE"] + inc + ["-o", lab_cache]
            commands.append(" ".join(map(str, cmd)))
            p = run(cmd, dict(os.environ), timeout=300)
            log_evidence("compile-cache.log", p.stdout + p.stderr)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        if a.compile or lab_current is None:
            lab_current = work / "lexical_superband_lab_current"
            cmd = base + ["-DPFP_LEXICAL_SUPERBAND", "-DPFP_SHAPE_RADIX_DIRECTORY"] + inc + ["-o", lab_current]
            commands.append(" ".join(map(str, cmd)))
            p = run(cmd, dict(os.environ), timeout=300)
            log_evidence("compile-current.log", p.stdout + p.stderr)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    lab_cache, lab_current = lab_cache.resolve(), lab_current.resolve()

    env_base = dict(os.environ)
    for k in ("PFP_COMPRESSED_CHI_CHUNKS", "XSA_CTX_TAIL", "XSA_CTX_ROWS", "XSA_M20_LOOKUPS",
              "XSA_CTX_SIDEBAND", "XSA_CTX_SIDEBAND_FD", "PFP_LEXICAL_SUPERBAND",
              "PFP_SHAPE_RADIX_DIRECTORY", "PFP_RANK_METADATA_CACHE",
              "PFP_PAGED_ROUTE_DIRECTORY", "PFP_PARALLEL_ROUTE_REFINE",
              "PFP_ROUTE_LOOKAHEAD", "PFP_RANK_CACHE_PAGES", "PFP_RANK_CACHE_CREDIT",
              "PFP_RANK_CACHE_VERIFY", "PFP_RANK_CACHE_CAP",
              "PFP_SRDIR_CACHE_PAGES", "PFP_SRDIR_CREDIT"):
        env_base.pop(k, None)
    env_current = dict(env_base, PFP_LEXICAL_SUPERBAND="1", PFP_SHAPE_RADIX_DIRECTORY="1")
    env_cache = dict(env_current, PFP_RANK_METADATA_CACHE="1")
    env_finish = dict(env_base, XSA_PFP_FRAGMENT_WRITER="1", XSA_SA_STRIDE="6")

    # Runtime gate refusal (rank cache compiled in, runtime env missing).
    p = run_cmd([lab_cache, "manifest", raw, cols, prof["key_hi"]], env_current, timeout=30)
    assert p.returncode == 75 and b"runtime gate PFP_RANK_METADATA_CACHE=1 required" in p.stderr, (p.returncode, p.stderr)
    summary["refusals"]["rank_cache_runtime_gate"] = {"rc": 75, "named": True}

    # Compile gate refusal for the private cache header.
    probe = work / "rank_cache_compile_probe.cpp"
    probe.write_text('#include "rolling/occurrence_rank_cache.hpp"\nint main(){return 0;}\n')
    p = run(["g++", "-std=c++20", "-I", ROOT / "xsa" / "runtime", "-fsyntax-only", probe],
            dict(os.environ), timeout=60)
    assert p.returncode != 0 and b"private to the gated PFP_RANK_METADATA_CACHE prototype" in p.stderr, p.stderr
    summary["refusals"]["rank_cache_compile_gate"] = {"rc": p.returncode, "named": True}

    def build_cache(path, intervals, extra_args=(), env=env_cache, timeout=None):
        cmd = [lab_cache, "build-rank-cache", raw, cols, srdir, path]
        for lo_hex, hi_hex in intervals:
            cmd += [lo_hex if lo_hex else "-", hi_hex if hi_hex else "-"]
        cmd += list(extra_args)
        p = run_cmd(cmd, env, timeout=timeout or a.timeout)
        txt = p.stderr.decode(errors="replace")
        log_evidence(Path(path).name + ".build.stderr", p.stderr)
        assert p.returncode == 0, txt[-4000:]
        return find_line(txt, "SUPERBAND_RANK_CACHE_BUILD"), txt

    def verify_cache(path, env=env_cache, extra_args=()):
        cmd = [lab_cache, "verify-rank-cache", path] + list(extra_args)
        p = run_cmd(cmd, env, timeout=300)
        txt = p.stderr.decode(errors="replace")
        log_evidence(Path(path).name + ".verify.stderr", p.stderr)
        assert p.returncode == 0, txt[-4000:]
        return find_line(txt, "SUPERBAND_RANK_CACHE_VERIFY_PASS"), txt

    # ---- controls / corruption battery on a small cache (100m only) ----
    if a.profile == "100m":
        small = work / "small-rank-cache.bin"
        sb, _ = build_cache(small, [("", "02")], extra_args=["--verify-cache"])
        assert small.is_file() and sb["records"] != "0"
        refusals = summary["refusals"]

        def expect_refusal(name, cmd, env, kind):
            p = run_cmd(cmd, env, timeout=120)
            txt = p.stderr.decode(errors="replace")
            log_evidence(f"refusal-{name}.stderr", p.stderr)
            assert p.returncode != 0 and f"kind={kind}" in txt, (name, p.returncode, txt[-800:])
            refusals[name] = {"rc": p.returncode, "kind": kind}

        expect_refusal("invalid_cache_pages_zero",
                       [lab_cache, "verify-rank-cache", small, "--cache-pages", "0"], env_cache,
                       "invalid_control")
        expect_refusal("invalid_cache_pages_max",
                       [lab_cache, "verify-rank-cache", small, "--cache-pages", "65"], env_cache,
                       "invalid_control")
        expect_refusal("credit_shortfall",
                       [lab_cache, "verify-rank-cache", small, "--cache-pages", "8", "--credit", "1024"],
                       env_cache, "credit_shortfall")
        cap_path = work / "cap-rank-cache.bin"
        expect_refusal("cache_cap",
                       [lab_cache, "build-rank-cache", raw, cols, srdir, cap_path, "-", "02",
                        "--max-cache-bytes", "1024"], env_cache, "cache_cap")
        assert not cap_path.exists(), "cache_cap refusal left a partial cache file"
        refusals["cache_cap"]["no_partial_output"] = True

        def corrupt(name, mutate, kind, cmd="verify", repair=False):
            path = work / f"corrupt-{name}.bin"
            shutil.copyfile(small, path)
            b = bytearray(path.read_bytes())
            mutate(b)
            if repair:
                repair_cache(b)
            path.write_bytes(bytes(b))
            if cmd == "verify":
                args = [lab_cache, "verify-rank-cache", path]
            else:
                args = [lab_cache, "manifest", raw, cols, prof["key_hi"], "--dir", srdir,
                        "--rank-cache", path, "--out", work / f"corrupt-{name}.json"]
            expect_refusal(name, args, env_cache, kind)

        corrupt("header_magic", lambda b: b.__setitem__(0, ord("Y")), "header_magic")
        corrupt("header_version", lambda b: struct.pack_into("<Q", b, HDR["version"], 2),
                "header_version")
        corrupt("header_checksum", lambda b: b.__setitem__(HDR["checksum"] + 2, b[HDR["checksum"] + 2] ^ 0x55),
                "header_checksum")
        corrupt("page_magic", lambda b: b.__setitem__(HEADER_BYTES, 0), "page_magic")
        corrupt("page_index", lambda b: struct.pack_into("<Q", b, HEADER_BYTES + 16, 7),
                "page_index")
        corrupt("page_checksum",
                lambda b: b.__setitem__(HEADER_BYTES + PAGE_HEADER_BYTES + 3,
                                        b[HEADER_BYTES + PAGE_HEADER_BYTES + 3] ^ 0x40),
                "page_checksum")
        corrupt("truncated", lambda b: b.__delitem__(slice(len(b) - 1, len(b))), "cache_extent")
        corrupt("extra_byte", lambda b: b.append(0), "cache_extent")
        path = work / "corrupt-digest_only.bin"
        shutil.copyfile(small, path)
        b = bytearray(path.read_bytes())
        struct.pack_into("<Q", b, HDR["digest"], hdr_u64(b, "digest") ^ 0x1234)
        rehash_header(b)
        path.write_bytes(bytes(b))
        expect_refusal("digest_only", [lab_cache, "verify-rank-cache", path],
                       env_cache, "digest_mismatch")

        # Geometry mismatch: mutate header geometry, rehash header, then open
        # through a real SuperbandView (which calls require_geometry).
        path = work / "corrupt-geometry.bin"
        shutil.copyfile(small, path)
        b = bytearray(path.read_bytes())
        struct.pack_into("<Q", b, HDR["n"], hdr_u64(b, "n") + 1)
        rehash_header(b)
        path.write_bytes(bytes(b))
        expect_refusal("geometry", [lab_cache, "manifest", raw, cols, prof["key_hi"],
                                    "--dir", srdir, "--rank-cache", path,
                                    "--out", work / "corrupt-geometry.json"], env_cache, "geometry")

        # Structural corruptions with repaired page checksums + digest.
        path = work / "corrupt-record_rank_extent.bin"
        shutil.copyfile(small, path)
        b = bytearray(path.read_bytes())
        struct.pack_into("<I", b, HEADER_BYTES + PAGE_HEADER_BYTES, 0)
        repair_cache(b)
        path.write_bytes(bytes(b))
        expect_refusal("record_rank_extent", [lab_cache, "verify-rank-cache", path],
                       env_cache, "record_rank_extent")

        path = work / "corrupt-record_order.bin"
        shutil.copyfile(small, path)
        b = bytearray(path.read_bytes())
        rb = hdr_u64(b, "record_bytes")
        r0 = struct.unpack_from("<I", b, HEADER_BYTES + PAGE_HEADER_BYTES)[0]
        struct.pack_into("<I", b, HEADER_BYTES + PAGE_HEADER_BYTES + rb, r0)
        repair_cache(b)
        path.write_bytes(bytes(b))
        expect_refusal("record_order", [lab_cache, "verify-rank-cache", path],
                       env_cache, "record_order")

        # Group RMQ leaf corruption with valid page/digest checksums.
        path = work / "corrupt-group_rmq.bin"
        shutil.copyfile(small, path)
        b = bytearray(path.read_bytes())
        rp = hdr_u64(b, "record_pages")
        goff = HEADER_BYTES + rp * PAGE_BYTES + PAGE_HEADER_BYTES
        fb = hdr_u64(b, "field_bytes")
        if fb == 4:
            base = struct.unpack_from("<I", b, goff + 3 * fb)[0]
            struct.pack_into("<I", b, goff + 4 * fb + base * fb, hdr_u64(b, "n") + 1)
        else:
            base = struct.unpack_from("<Q", b, goff + 3 * fb)[0]
            struct.pack_into("<Q", b, goff + 4 * fb + base * fb, hdr_u64(b, "n") + 1)
        repair_cache(b)
        path.write_bytes(bytes(b))
        expect_refusal("group_rmq_corrupt", [lab_cache, "verify-rank-cache", path],
                       env_cache, "group_rmq_corrupt")

        # Selector page-window/credit refusal (bounded paged selector metadata).
        expect_refusal("selector_credit_shortfall",
                       [lab_cache, "select", cols, srdir, "-", prof["key_hi"]],
                       dict(env_cache, PFP_SRDIR_CACHE_PAGES="8", PFP_SRDIR_CREDIT="1024"),
                       "credit_shortfall")
        sel_env = dict(env_cache, PFP_SRDIR_CACHE_PAGES="8", PFP_SRDIR_CREDIT="65536")
        p = run_cmd([lab_cache, "select", cols, srdir, "-", prof["key_hi"]], sel_env, timeout=300)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-2000:]
        summary["selector_bounded"] = find_line(p.stderr.decode(errors="replace"), "SUPERBAND_SELECT")

    # ---- prefix cache: deterministic build, verify, exact manifest/rows ----
    cache_prefix1 = work / "prefix-cache-1.bin"
    cache_prefix2 = work / "prefix-cache-2.bin"
    cb1, _ = build_cache(cache_prefix1, [("", prof["key_hi"])])
    cb2, _ = build_cache(cache_prefix2, [("", prof["key_hi"])], extra_args=["--verify-cache"])
    assert sha(cache_prefix1.read_bytes()) == sha(cache_prefix2.read_bytes()), "cache build not deterministic"
    vp, _ = verify_cache(cache_prefix1)
    summary["cache"]["prefix"] = dict(cb1, deterministic=True, sha256=sha(cache_prefix1.read_bytes()),
                                     verify=vp)

    def manifest_run(lab, env, lo_hex, hi_hex, out_json, state_out=None,
                     prev_state=None, carry_in=None, rank_cache=None):
        cmd = [lab, "manifest", raw, cols, hi_hex]
        if lo_hex:
            cmd += ["--key-lo", lo_hex]
        if prev_state:
            cmd += ["--prev-state", prev_state]
        if carry_in:
            cmd += ["--carry-in", carry_in]
        if srdir:
            cmd += ["--dir", srdir]
        if rank_cache:
            cmd += ["--rank-cache", rank_cache]
        cmd += ["--out", out_json]
        if state_out:
            cmd += ["--state-out", state_out]
        p, wall, rss = run_timed(cmd, env)
        txt = p.stderr.decode(errors="replace")
        log_evidence(Path(out_json).stem + ".manifest.stderr", p.stderr)
        assert p.returncode == 0, txt[-4000:]
        return (json.loads(Path(out_json).read_text()), txt, wall, rss)

    def emit_local_run(lab, env, lo_hex, hi_hex, tag, prev_state=None, carry_in=None,
                       rank_cache=None, target=4096):
        scratch = work / f"emit-{tag}"
        scratch.mkdir(parents=True, exist_ok=True)
        cmd = [lab, "emit-local", raw, cols, hi_hex]
        if lo_hex:
            cmd += ["--key-lo", lo_hex]
        if prev_state:
            cmd += ["--prev-state", prev_state]
        if carry_in:
            cmd += ["--carry-in", carry_in]
        if srdir:
            cmd += ["--dir", srdir]
        if rank_cache:
            cmd += ["--rank-cache", rank_cache]
        cmd += ["--workers", str(prof["workers"]), "--grant", str(prof["grant"]),
                "--work", scratch, "--target", str(target)]
        p, wall, rss = run_timed(cmd, env)
        txt = p.stderr.decode(errors="replace")
        log_evidence(f"{tag}.emit-local.stderr", p.stderr)
        assert p.returncode == 0, txt[-4000:]
        assert "PFP_VIEW_PHASES" not in txt, "local emit built a global View"
        return p.stdout, find_line(txt, "SUPERBAND_EMIT_LOCAL"), txt, wall, rss

    man_cur, txt_cur, wall_mc, rss_mc = manifest_run(
        lab_current, env_current, "", prof["key_hi"], work / "man-prefix-cur.json")
    man_c, txt_c, wall_mcache, rss_mcache = manifest_run(
        lab_cache, env_cache, "", prof["key_hi"], work / "man-prefix-cache.json",
        rank_cache=cache_prefix1)
    diff = diff_paths(strip_scratch(man_c), strip_scratch(man_cur))
    assert not diff, f"prefix cache manifest differs: {diff[:10]}"
    sel_cur = find_line(txt_cur, "PFP_SUPERBAND_SELECT")
    rc_line = find_line(txt_c, "PFP_SUPERBAND_RANK_CACHE")
    assert rc_line["used"] == "1" and rc_line["misses"] == "0", rc_line
    summary["measurements"]["manifest_prefix"] = {
        "current": find_line(txt_cur, "SUPERBAND_MANIFEST"),
        "cached": find_line(txt_c, "SUPERBAND_MANIFEST"),
        "current_wall_s": wall_mc, "current_max_rss_kb": rss_mc,
        "cached_wall_s": wall_mcache, "cached_max_rss_kb": rss_mcache,
        "cache": rc_line, "selector": sel_cur, "manifest_equal": True,
    }

    rows_cur, el_cur, txt_e_cur, wall_ec, rss_ec = emit_local_run(
        lab_current, env_current, "", prof["key_hi"], "prefix-cur")
    rows_c, el_c, txt_e_c, wall_ecache, rss_ecache = emit_local_run(
        lab_cache, env_cache, "", prof["key_hi"], "prefix-cache", rank_cache=cache_prefix1)
    assert rows_c == rows_cur, "prefix cache rows differ from current"
    assert sha(rows_c) == prof["known_rows_sha"], (sha(rows_c), prof["known_rows_sha"])
    rc_e_line = find_line(txt_e_c, "PFP_SUPERBAND_RANK_CACHE")
    assert rc_e_line["used"] == "1" and rc_e_line["misses"] == "0", rc_e_line
    summary["measurements"]["emit_local_prefix"] = {
        "current": el_cur, "cached": el_c,
        "current_wall_s": wall_ec, "current_max_rss_kb": rss_ec,
        "cached_wall_s": wall_ecache, "cached_max_rss_kb": rss_ecache,
        "cache": rc_e_line, "rows12_sha256": sha(rows_c),
        "rows_equal_current": True, "matches_w32_pin": True,
        "rank_map_speedup": float(el_cur["rank_map_s"]) / max(1e-9, float(el_c["rank_map_s"])),
        "view_speedup": float(el_cur["view_s"]) / max(1e-9, float(el_c["view_s"])),
        "total_speedup": float(el_cur["total_s"]) / max(1e-9, float(el_c["total_s"])),
        "local_metadata_bytes_current": int(el_cur["local_metadata_bytes"]),
        "local_metadata_bytes_cached": int(el_c["local_metadata_bytes"]),
    }

    if prof["view_oracle"]:
        cmd = [lab_cache, "view-oracle", raw, cols, prof["key_hi"], "--dir", srdir,
               "--rank-cache", cache_prefix1, "--workers", str(prof["workers"]),
               "--grant", str(prof["grant"])]
        p = run_cmd(cmd, env_cache)
        txt = p.stderr.decode(errors="replace")
        log_evidence("view-oracle-cached.stderr", p.stderr)
        assert p.returncode == 0, txt[-4000:]
        vo = find_line(txt, "SUPERBAND_VIEW_ORACLE")
        assert vo["mismatches"] == "0" and int(vo["selected"]) == int(man_c["rank_count"]), vo
        summary["measurements"]["view_oracle_cached"] = dict(vo, cache=find_line(txt, "PFP_SUPERBAND_RANK_CACHE"))

    # ---- adjacent/overlapping pair: partial cache then union full cache ----
    split_hex, hi_hex = prof["pair2_split"], prof["pair2_hi"]
    cache_a = work / "pair-cache-a.bin"
    cache_ab = work / "pair-cache-ab.bin"
    cb_a, _ = build_cache(cache_a, [("", split_hex)])
    cb_ab, _ = build_cache(cache_ab, [("", split_hex), (split_hex, hi_hex)], extra_args=["--verify-cache"])
    summary["cache"]["pair_a"] = cb_a
    summary["cache"]["pair_ab"] = cb_ab

    man_a_cur, txt_ma_c_cur, wall_ma_c, rss_ma_c = manifest_run(
        lab_current, env_current, "", split_hex, work / "man-a-cur.json",
        state_out=work / "state-a-cur.txt")
    man_a_c, txt_ma_c, wall_ma, rss_ma = manifest_run(
        lab_cache, env_cache, "", split_hex, work / "man-a-cache.json",
        state_out=work / "state-a-cache.txt", rank_cache=cache_a)
    assert not diff_paths(strip_scratch(man_a_c), strip_scratch(man_a_cur)), "A cache manifest differs"
    assert (work / "state-a-cache.txt").read_bytes() == (work / "state-a-cur.txt").read_bytes()
    ra_cur, ela_cur, _, wall_ea_c, rss_ea_c = emit_local_run(
        lab_current, env_current, "", split_hex, "a-cur")
    ra_c, ela_c, txt_ea_c, wall_ea, rss_ea = emit_local_run(
        lab_cache, env_cache, "", split_hex, "a-cache", rank_cache=cache_a)
    assert ra_c == ra_cur, "A cache rows differ from current"
    rca = find_line(txt_ea_c, "PFP_SUPERBAND_RANK_CACHE")
    assert rca["used"] == "1" and rca["misses"] == "0", rca

    def writer(tag, rows_bytes, row_base, row_end, outdir, end_boundary, carry_in=None):
        if outdir.exists():
            shutil.rmtree(outdir)
        (outdir / "scratch").mkdir(parents=True, exist_ok=True)
        cmd = [a.xsa_finish, "--from-rows", hist, outdir / "scratch", outdir / "group",
               "--rows", f"{row_base}:{row_end}"]
        if carry_in:
            cmd += ["--carry-in", str(carry_in)]
        cmd += ["--carry-out", outdir / "carry", "--chi-fragment", outdir / "chi",
                "--end-boundary", end_boundary]
        p = run_cmd(cmd, env_finish, inp=rows_bytes)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        assert (outdir / "group").is_file() and (outdir / "carry").is_file() and (outdir / "chi").is_file()
        hdr = stitch.parse_group_carry(outdir / "carry")
        return {
            "prev": str(hdr["prev"]), "open": str(int(hdr["open"])),
            "boundary_fresh": str(int(hdr["boundary_fresh"])),
            "code": str(hdr["c"]), "len": str(hdr["len"]), "idx_row": str(hdr["idx_row"]),
            "fixes": str(len(hdr["fixes"])),
        }

    def carry_check(tag, state_path, carry_path, role):
        cmd = [lab_current, "carry-check", "--state", state_path, "--carry", carry_path,
               "--role", role, "--histogram", hist]
        p = run_cmd(cmd, env_current, timeout=120)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        return find_line(p.stderr.decode(errors="replace"), "SUPERBAND_CARRY_CHECK_PASS")

    art_a = work / "art-a"
    rca_carry = writer("a", ra_c, int(man_a_cur["row_base"]), int(man_a_cur["row_end"]),
                       art_a, man_a_cur["exit"]["end_boundary"])
    cc_a_out = carry_check("a-out", work / "state-a-cache.txt", art_a / "carry", "out")

    # Baseline B (no cache), partial-cache B (cache A), full-cache B (union).
    man_b_cur, _, wall_mb_c, rss_mb_c = manifest_run(
        lab_current, env_current, split_hex, hi_hex, work / "man-b-cur.json",
        state_out=work / "state-b-cur.txt", prev_state=work / "state-a-cur.txt",
        carry_in=art_a / "carry")
    man_b_pa, txt_mb_pa, wall_mb_pa, rss_mb_pa = manifest_run(
        lab_cache, env_cache, split_hex, hi_hex, work / "man-b-partial.json",
        state_out=work / "state-b-partial.txt", prev_state=work / "state-a-cache.txt",
        carry_in=art_a / "carry", rank_cache=cache_a)
    man_b_full, txt_mb_full, wall_mb_full, rss_mb_full = manifest_run(
        lab_cache, env_cache, split_hex, hi_hex, work / "man-b-full.json",
        state_out=work / "state-b-full.txt", prev_state=work / "state-a-cache.txt",
        carry_in=art_a / "carry", rank_cache=cache_ab)
    assert not diff_paths(strip_scratch(man_b_pa), strip_scratch(man_b_cur)), "B partial manifest differs"
    assert not diff_paths(strip_scratch(man_b_full), strip_scratch(man_b_cur)), "B full manifest differs"
    for s in ("partial", "full"):
        assert (work / f"state-b-{s}.txt").read_bytes() == (work / "state-b-cur.txt").read_bytes()
    line_bp = find_line(txt_mb_pa, "PFP_SUPERBAND_RANK_CACHE")
    line_bf = find_line(txt_mb_full, "PFP_SUPERBAND_RANK_CACHE")
    assert line_bf["misses"] == "0", line_bf
    assert int(line_bp["hits"]) > 0, line_bp

    rb_cur, elb_cur, _, wall_eb_c, rss_eb_c = emit_local_run(
        lab_current, env_current, split_hex, hi_hex, "b-cur",
        prev_state=work / "state-a-cur.txt", carry_in=art_a / "carry")
    rb_pa, elb_pa, txt_eb_pa, wall_eb_pa, rss_eb_pa = emit_local_run(
        lab_cache, env_cache, split_hex, hi_hex, "b-partial",
        prev_state=work / "state-a-cache.txt", carry_in=art_a / "carry", rank_cache=cache_a)
    rb_full, elb_full, txt_eb_full, wall_eb_full, rss_eb_full = emit_local_run(
        lab_cache, env_cache, split_hex, hi_hex, "b-full",
        prev_state=work / "state-a-cache.txt", carry_in=art_a / "carry", rank_cache=cache_ab)
    assert rb_pa == rb_cur and rb_full == rb_cur, "B cache rows differ from current"
    rbp_e = find_line(txt_eb_pa, "PFP_SUPERBAND_RANK_CACHE")
    rbf_e = find_line(txt_eb_full, "PFP_SUPERBAND_RANK_CACHE")
    assert rbf_e["misses"] == "0" and int(rbp_e["hits"]) > 0, (rbp_e, rbf_e)

    art_b = work / "art-b"
    rcb_carry = writer("b", rb_full, int(man_b_cur["row_base"]), int(man_b_cur["row_end"]),
                       art_b, man_b_cur["exit"]["end_boundary"], carry_in=art_a / "carry")
    cc_b_in = carry_check("b-in", work / "state-b-partial.txt", art_a / "carry", "in")
    cc_b_out = carry_check("b-out", work / "state-b-full.txt", art_b / "carry", "out")

    # Combined oracle group/carry/chi and A/B stitch.
    art_o = work / "art-oracle"
    rco_carry = writer("oracle", ra_c + rb_full, 0, int(man_b_cur["row_end"]),
                       art_o, man_b_cur["exit"]["end_boundary"])
    mA = stitch.parse_sxi2_members(art_a / "group")
    mB = stitch.parse_sxi2_members(art_b / "group")
    mO = stitch.parse_sxi2_members(art_o / "group")
    stitched, sstats = stitch.stitch_groups(mA, mB, stitch.parse_group_carry(art_b / "carry"),
                                            int(man_b_cur["row_end"]))
    stitch.compare_stitched(stitched, mO)
    carry_b = stitch.parse_group_carry(art_b / "carry")
    carry_o = stitch.parse_group_carry(art_o / "carry")
    carry_fields = ["n", "row_base", "run_base", "prev", "open", "c", "len", "h", "t",
                    "top", "interior", "idx_row", "occ", "cum", "lastSample",
                    "lastSampleOcc", "boundary_fresh"]
    assert all(carry_b[f] == carry_o[f] for f in carry_fields), "carry fields differ"
    assert (art_a / "chi").read_bytes() + (art_b / "chi").read_bytes() == (art_o / "chi").read_bytes(), "chi order"
    member_summary = {f"m{mid}": {"bytes": len(stitched[mid]["payload"]),
                                  "count": stitched[mid]["count"]}
                      for mid in stitch.REQUIRED_MEMBERS}

    summary["pairs"]["pair2"] = {
        "bounds": {"a": ["", split_hex], "b": [split_hex, hi_hex]},
        "manifest_a_equal": True, "manifest_b_partial_equal": True, "manifest_b_full_equal": True,
        "rows_a_equal": True, "rows_b_partial_equal": True, "rows_b_full_equal": True,
        "state_a_equal": True, "state_b_equal": True,
        "cache_a": cb_a, "cache_ab": cb_ab,
        "cache_b_partial_manifest": line_bp, "cache_b_full_manifest": line_bf,
        "cache_b_partial_emit": rbp_e, "cache_b_full_emit": rbf_e,
        "cache_a_emit": rca,
        "manifest_a": {
            "current_wall_s": wall_ma_c, "current_max_rss_kb": rss_ma_c,
            "cached_wall_s": wall_ma, "cached_max_rss_kb": rss_ma,
            "current": find_line(txt_ma_c_cur, "SUPERBAND_MANIFEST"),
            "cached": find_line(txt_ma_c, "SUPERBAND_MANIFEST"),
        },
        "manifest_b": {
            "current_wall_s": wall_mb_c, "current_max_rss_kb": rss_mb_c,
            "partial_wall_s": wall_mb_pa, "partial_max_rss_kb": rss_mb_pa,
            "full_wall_s": wall_mb_full, "full_max_rss_kb": rss_mb_full,
        },
        "emit_a": {"current": ela_cur, "cached": ela_c,
                   "current_wall_s": wall_ea_c, "current_max_rss_kb": rss_ea_c,
                   "cached_wall_s": wall_ea, "cached_max_rss_kb": rss_ea},
        "emit_b": {"current": elb_cur, "partial": elb_pa, "full": elb_full,
                   "current_wall_s": wall_eb_c, "current_max_rss_kb": rss_eb_c,
                   "partial_wall_s": wall_eb_pa, "partial_max_rss_kb": rss_eb_pa,
                   "full_wall_s": wall_eb_full, "full_max_rss_kb": rss_eb_full},
        "carry": {"a_out": cc_a_out, "b_in": cc_b_in, "b_out": cc_b_out,
                  "a_fixes": rca_carry["fixes"], "b_fixes": rcb_carry["fixes"]},
        "stitch": {"stats": sstats, "members": member_summary,
                   "carry_fields_equal": True, "chi_concatenates": True,
                   "group_sha256": sha((art_o / "group").read_bytes())},
    }

    # ---- forbidden spools ----
    bad = []
    for base in [work] + ([ev] if ev else []):
        for pat in FORBIDDEN:
            bad.extend(str(x) for x in base.rglob(pat))
    assert not bad, f"forbidden spool artifacts: {bad[:5]}"
    summary["forbidden_spools"] = []
    summary["stitch_selftest"] = stitch.selftest()
    summary["commands"] = commands
    log_evidence("commands.txt", "\n".join(commands) + "\n")
    if ev:
        (ev / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        src = ["xsa/runtime/rolling/occurrence_rank_cache.hpp",
               "xsa/runtime/rolling/lexical_superband.hpp",
               "xsa/runtime/rolling/shape_radix_directory.hpp",
               "xsa/tests/lexical_superband_lab.cpp",
               "xsa/tests/superband_rank_cache_gate.py",
               "lean/SuperbandRankCache.lean", "lean/lakefile.lean"]
        lines = []
        for rel in src:
            q = ROOT / rel
            if q.exists():
                lines.append(f"{sha(q.read_bytes())}  {rel}")
        (ev / "source.sha256").write_text("\n".join(lines) + "\n")
    mp = summary["measurements"]["emit_local_prefix"]
    print("SUPERBAND_RANK_CACHE_GATE_PASS profile=%s cache_bytes=%s records=%s groups=%s "
          "rank_map_speedup=%.2f view_speedup=%.2f rows_sha=%s pair_hits_partial=%s "
          "pair_hits_full=%s refusals=%d forbidden_spools=0" % (
              a.profile,
              summary["cache"]["prefix"]["file_bytes"],
              summary["cache"]["prefix"]["records"],
              summary["cache"]["prefix"]["groups"],
              mp["rank_map_speedup"], mp["view_speedup"],
              mp["rows12_sha256"][:16],
              summary["pairs"]["pair2"]["cache_b_partial_emit"]["hits"],
              summary["pairs"]["pair2"]["cache_b_full_emit"]["hits"],
              len(summary["refusals"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
