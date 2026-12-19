#!/usr/bin/env python3
"""Private W30 shape<->radix directory gate.

Builds and verifies a compact persistent shape<->radix directory for lexical
superbands on a fixture, without touching occurrences/inverse/raw/View/Route or
global postings.  Checks:

  * private compile gate (header refuses without -DPFP_SHAPE_RADIX_DIRECTORY)
    and runtime gate refusal (exit 75 unless PFP_SHAPE_RADIX_DIRECTORY=1);
  * one sequential vocab/phrases.ref pass build; deterministic byte-identical
    output; page/header/digest checksums; bounded page cache credit/refusals;
  * synthetic fixture: duplicate complete keys, terminal/END shape rules,
    multi-byte prefix/interval selection, broad-list fallback, corruption
    refusal matrix and restricted-columns (vocab+phrases.ref only) execution;
  * fixture scale: build time/bytes vs W28 full-vocab scan; exact selected
    descriptor/row counts and (type,off) sets vs the W28-equivalent full-vocab
    reference selector (and W28 manifest parity for [empty,0a)); census lookup
    vs selection counts; broad-partition streaming fallback and capped-list
    bounded mode; no forbidden spools and no temp residue.

Default product paths, pins, journal v4, tail-v2 and public `xsa` are untouched.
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

FORBIDDEN = ("rows.*", "sideband.*", "*.transport", "*.runs", "*postings*")
HEADER_BYTES = 32768
PAGE_BYTES = 8192
PAGE_HEADER_BYTES = 40
PAGE_PAYLOAD = PAGE_BYTES - PAGE_HEADER_BYTES
DIR_KEYS = ["magic", "version", "page_bytes", "header_bytes", "block_types", "n", "m",
            "k", "descriptors", "terminal_type", "terminal_width", "end_pred_byte",
            "pair_entries", "short_key_desc", "short_key_rows", "block_count",
            "block_pages", "child_pages", "dispatch_bytes", "dispatch_pages",
            "list_cap", "broad_lists", "list_entries", "digest", "checksum"]


def sha(b):
    return hashlib.sha256(b).hexdigest()


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fnv(data, h=1469598103934665603):
    for b in data:
        h ^= b
        h = (h * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return h


def fields(line):
    out = {}
    for t in line.split()[1:]:
        if "=" in t:
            k, v = t.split("=", 1)
            out[k] = v
    return out


def find_line(stderr, prefix):
    lines = [s for s in stderr.splitlines() if s.startswith(prefix + " ")]
    assert lines, f"missing {prefix} line:\n{stderr[-4000:]}"
    return fields(lines[-1])


def run(cmd, env, timeout=3600, cwd=None):
    return sp.run([str(x) for x in cmd], capture_output=True, timeout=timeout, env=env, cwd=cwd)


def parse_header(path):
    with open(path, "rb") as f:
        b = f.read(HEADER_BYTES)
    assert len(b) >= HEADER_BYTES, "short directory"
    vals = struct.unpack_from("<8s24Q", b, 0)
    d = dict(zip(DIR_KEYS, vals))
    d["magic"] = d["magic"].decode("ascii", "replace")
    return d, b


def parse_pages(path):
    b = Path(path).read_bytes()
    d, _ = parse_header(path)
    n = d["block_pages"] + d["child_pages"] + d["dispatch_pages"]
    out = []
    for i in range(n):
        off = HEADER_BYTES + i * PAGE_BYTES
        pg = b[off:off + PAGE_BYTES]
        ph = struct.unpack_from("<8s4Q", pg, 0)
        out.append({"magic": ph[0].decode("ascii", "replace"), "kind": ph[1], "index": ph[2],
                    "payload_bytes": ph[3], "checksum": ph[4], "offset": off})
    return out


def rehash_header(path):
    b = bytearray(Path(path).read_bytes())
    hr = bytearray(b[:HEADER_BYTES])
    struct.pack_into("<Q", hr, 192, 0)
    struct.pack_into("<Q", b, 192, fnv(hr))
    Path(path).write_bytes(bytes(b))


def repair_directory(path):
    """Recompute every page checksum, the whole-file data digest and the
    header checksum (used to isolate deep validation refusals from trivial
    header/page checksum failures)."""
    b = bytearray(Path(path).read_bytes())
    d, _ = parse_header(path)
    n = d["block_pages"] + d["child_pages"] + d["dispatch_pages"]
    dg = 1469598103934665603
    for i in range(n):
        off = HEADER_BYTES + i * PAGE_BYTES
        ph = bytearray(b[off:off + PAGE_HEADER_BYTES])
        struct.pack_into("<Q", ph, 32, 0)
        ck = fnv(b[off + PAGE_HEADER_BYTES:off + PAGE_BYTES], fnv(ph))
        struct.pack_into("<Q", b, off + 32, ck)
        dg = fnv(bytes(b[off:off + PAGE_BYTES]), dg)
    struct.pack_into("<Q", b, 184, dg)       # header.digest
    hr = bytearray(b[:HEADER_BYTES])
    struct.pack_into("<Q", hr, 192, 0)       # header.checksum
    struct.pack_into("<Q", b, 192, fnv(hr))
    Path(path).write_bytes(bytes(b))


def make_synthetic(root):
    """Small deterministic fixture with duplicate complete keys, a terminal
    type (payload_len == width), multi-byte prefixes and END-relevant bytes."""
    cols = root / "cols"
    cols.mkdir(parents=True, exist_ok=True)
    K = b"\x09DUPKEY99"  # 9-byte complete key repeated across shapes

    def mk(width, prefix, suffix=None):
        plen = width + 8
        body = prefix
        if suffix is not None:
            assert len(suffix) == 9 and len(body) <= plen - 9
            body = body + b"." * (plen - 9 - len(body)) + suffix
        else:
            body = body + b"." * (plen - len(body))
        assert len(body) == plen
        return body

    n = 1000
    types = []

    def add(payload, width, freq, p):
        assert len(payload) == width + (0 if p + width == n else 8)
        types.append((p, width, freq, payload))

    add(mk(20, b"\x01one ", K), 20, 2, 0)
    add(mk(30, b"\x09two ", K), 30, 3, 0)      # duplicate K (off=29)
    add(mk(15, b"\x65 "), 15, 5, 0)            # common byte 0x65
    add(b"\x65  " + K, 12, 1, 988)             # terminal type at id 3
    add(mk(10, b"\x0a"), 10, 7, 0)
    add(mk(8, b"\x01Z"), 8, 11, 0)
    add(mk(40, b"\x20space "), 40, 4, 0)
    add(mk(25, b"\x41A"), 25, 6, 0)
    add(mk(50, b"\x65 common "), 50, 3, 0)
    add(mk(35, b"\xffhi"), 35, 2, 0)
    add(mk(22, b"\x09dup"), 22, 2, 0)
    add(mk(17, b"\x01q"), 17, 3, 0)
    assert sum(w * f for _, w, f, _ in types) == n
    vox = [8 * (len(types) + 1)]
    blob = b""
    for _p, _w, _f, payload in types:
        blob += payload
        vox.append(vox[-1] + len(payload))
    vocab = struct.pack(f"<{len(vox)}Q", *vox) + blob
    refs = b"".join(struct.pack("<QQQ", p, w, f) for p, w, f, _ in types)
    (cols / "vocab").write_bytes(vocab)
    (cols / "phrases.ref").write_bytes(refs)
    (cols / "histogram").write_bytes(b"\0" * 2048)
    restricted = root / "cols_restricted"
    restricted.mkdir(parents=True, exist_ok=True)
    for name in ("vocab", "phrases.ref"):
        os.link(cols / name, restricted / name)  # regular-file hardlinks only
    return {"n": n, "k": len(types), "m": sum(f for _, _, f, _ in types),
            "descriptors": sum(w for _, w, _, _ in types),
            "K": K.hex(), "terminal_type": 3, "terminal_width": 12,
            "end_pred_byte": K[-1], "cols": cols, "restricted": restricted}


def expect_refusal(lab, env, args, kind, timeout=60):
    p = run([lab] + args, env, timeout=timeout)
    txt = p.stderr.decode(errors="replace")
    assert p.returncode != 0, f"expected refusal {kind}, rc=0: {args}"
    assert f"kind={kind}" in txt or "refused" in txt, \
        f"expected refusal kind={kind}, got rc={p.returncode}: {txt[-800:]}"
    if kind:
        assert f"kind={kind}" in txt, f"missing kind={kind}: {txt[-800:]}"
    return txt


def synthetic_phase(lab, env, env_base, work, summary):
    syn = make_synthetic(work / "synth")
    cols = syn["cols"]
    restricted = syn["restricted"]
    n = str(syn["n"])
    d1 = work / "synth" / "a.bin"
    d2 = work / "synth" / "b.bin"
    tmp = work / "synth" / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    # Restricted columns (vocab + phrases.ref only) prove no occurrence/inverse/raw.
    p = run([lab, "build", restricted, d1, "--n", n, "--temp", tmp], env)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    bstat = find_line(p.stderr.decode(errors="replace"), "SRDIR_BUILD")
    p = run([lab, "build", cols, d2, "--n", n, "--temp", tmp], env)
    assert p.returncode == 0
    assert sha_file(d1) == sha_file(d2), "synthetic build not deterministic"
    assert not any(tmp.iterdir()), f"temp residue: {list(tmp.iterdir())}"
    hd, _ = parse_header(d1)
    assert hd["version"] == 1 and hd["magic"] == "XSRDIR01" and hd["header_bytes"] == HEADER_BYTES
    assert hd["n"] == syn["n"] and hd["k"] == syn["k"] and hd["m"] == syn["m"]
    assert hd["descriptors"] == syn["descriptors"]
    assert hd["terminal_type"] == syn["terminal_type"]
    assert hd["terminal_width"] == syn["terminal_width"]
    assert hd["end_pred_byte"] == syn["end_pred_byte"]
    assert hd["short_key_desc"] == 1 and hd["short_key_rows"] == 1
    p = run([lab, "verify", d1], env)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    vstat = find_line(p.stderr.decode(errors="replace"), "SRDIR_VERIFY")
    # Broad-list capped build: every list exceeding cap is marked broad.
    db = work / "synth" / "broad.bin"
    p = run([lab, "build", cols, db, "--n", n, "--temp", tmp, "--list-cap", "3"], env)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    bstat_broad = find_line(p.stderr.decode(errors="replace"), "SRDIR_BUILD")
    assert int(bstat_broad["broad_lists"]) > 0
    p = run([lab, "verify", db], env)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    # Interval / prefix battery against the full-vocab reference selector.
    K = bytes.fromhex(syn["K"])
    intervals = [
        ("", "", "full"),
        ("", "0a", "w28prefix"),
        ("09", "0a", "radix09"),
        ("01", "015a", "01..01Z"),
        ("09", "0c", "09..0c"),
        ("65", "66", "e"),
        ("0a", "0b", "lf"),
        (K.hex(), (K + b"\x00").hex(), "equal_key"),
        ("", K.hex(), "below_equal_key"),
        (K.hex(), "", "from_equal_key"),
        ("ff", "ffff", "ff..ffff"),
        ("39", "3a", "terminal_byte"),
        ("09", "0900", "09..0900"),
        ("6520", "6521", "deep_6520"),
    ]
    prefixes = ["09", "65", "6520", "652000", "ff", "01", "39", "0a"]
    pair_checks = []
    for dpath, tag in ((d1, "default"), (db, "broad")):
        for lo, hi, name in intervals:
            dp = work / "synth" / "dp.bin"
            rp = work / "synth" / "rp.bin"
            p = run([lab, "select", cols, dpath, lo, hi, "--dump-pairs", dp], env)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-2000:]
            ds = find_line(p.stderr.decode(errors="replace"), "SRDIR_SELECT")
            p = run([lab, "reference", cols, n, lo, hi, "--dump-pairs", rp], env)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-2000:]
            rs = find_line(p.stderr.decode(errors="replace"), "SRDIR_REFERENCE")
            assert dp.read_bytes() == rp.read_bytes(), f"{tag} interval {name} pairs differ"
            assert ds["pairs_fnv64"] == rs["pairs_fnv64"] and ds["pairs_fnv2"] == rs["pairs_fnv2"]
            for fld in ("descriptors", "rows", "rank_count", "types_selected"):
                assert ds[fld] == rs[fld], (tag, name, fld, ds[fld], rs[fld])
            if tag == "broad" and name in ("w28prefix", "e", "deep_6520", "full"):
                assert ds["mode"] == "stream_scan" and ds["broad_fallback"] == "1", (name, ds)
            pair_checks.append(f"{tag}:{name}")
        for pre in prefixes:
            dp = work / "synth" / "dp.bin"
            rp = work / "synth" / "rp.bin"
            p = run([lab, "select-prefix", cols, dpath, pre, "--dump-pairs", dp], env)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-2000:]
            p = run([lab, "reference-prefix", cols, n, pre, "--dump-pairs", rp], env)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-2000:]
            assert dp.read_bytes() == rp.read_bytes(), f"{tag} prefix {pre} pairs differ"
            pair_checks.append(f"{tag}:prefix:{pre}")
    # Equal-key closure explicit: [K, K+NUL) is exactly the shapes with key==K,
    # disjoint from [empty,K); every such shape lies in both K ranges.
    dp = work / "synth" / "eq.bin"
    rp = work / "synth" / "eqr.bin"
    p = run([lab, "select", cols, d1, K.hex(), (K + b"\x00").hex(), "--dump-pairs", dp], env)
    assert p.returncode == 0
    eq_pairs = struct.unpack(f"<{dp.stat().st_size // 8}Q", dp.read_bytes())
    eq_set = set(zip(eq_pairs[0::2], eq_pairs[1::2]))
    assert len(eq_set) == 3, eq_set  # t0 off=19, t1 off=29, terminal t3 off=3
    p = run([lab, "select", cols, d1, "", K.hex(), "--dump-pairs", dp], env)
    assert p.returncode == 0
    below = struct.unpack(f"<{dp.stat().st_size // 8}Q", dp.read_bytes())
    below_set = set(zip(below[0::2], below[1::2]))
    assert not (eq_set & below_set), "equal-key shapes split across the strict bound"
    # Terminal/END: header END predecessor byte is the terminal payload's last
    # byte; the one-byte terminal key is selected by prefix [end_pred_byte].
    p = run([lab, "select-prefix", cols, d1, bytes([syn["end_pred_byte"]]).hex(),
             "--dump-pairs", dp], env)
    assert p.returncode == 0
    pairs = struct.unpack(f"<{dp.stat().st_size // 8}Q", dp.read_bytes())
    sel = set(zip(pairs[0::2], pairs[1::2]))
    assert (syn["terminal_type"], syn["terminal_width"] - 1) in sel, \
        "terminal one-byte END shape missing from END-predecessor prefix"
    # Census lookup vs selection counts.
    p = run([lab, "lookup", d1, "09", "65", "6520", "ff", "0a", "--iters", "1000"], env)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-2000:]
    lk = {}
    for line in p.stderr.decode(errors="replace").splitlines():
        if line.startswith("SRDIR_LOOKUP "):
            f = fields(line)
            lk[f["prefix_hex"]] = f
    for pre in ("09", "65", "6520", "ff", "0a"):
        p = run([lab, "select-prefix", cols, d1, pre], env)
        assert p.returncode == 0
        f = find_line(p.stderr.decode(errors="replace"), "SRDIR_SELECT")
        assert f["descriptors"] == lk[pre]["descriptors"] and f["rows"] == lk[pre]["rows"], \
            (pre, f["descriptors"], lk[pre]["descriptors"])
    # ---- refusals / corruptions on the synthetic directory ----
    refusals = {}
    # runtime gate refusals
    p = run([lab, "verify", d1], env_base)
    assert p.returncode == 75 and b"runtime gate PFP_SHAPE_RADIX_DIRECTORY=1 required" in p.stderr
    refusals["runtime_gate_refusal"] = {"rc": 75, "named": True}
    env0 = dict(env, PFP_SHAPE_RADIX_DIRECTORY="0")
    p = run([lab, "verify", d1], env0)
    assert p.returncode == 75
    refusals["runtime_gate_zero_refusal"] = {"rc": 75, "named": True}
    # controls / admission
    ctrl = [
        ("cache_pages_zero", [lab, "verify", d1, "--cache-pages", "0"], "invalid_control"),
        ("cache_pages_high", [lab, "verify", d1, "--cache-pages", "65"], "invalid_control"),
        ("credit_shortfall", [lab, "verify", d1, "--cache-pages", "8", "--credit", "1024"],
         "credit_shortfall"),
        ("build_block_types_zero",
         [lab, "build", cols, work / "synth" / "z.bin", "--n", n, "--temp", tmp,
          "--block-types", "0"], "invalid_control"),
        ("build_block_types_high",
         [lab, "build", cols, work / "synth" / "z.bin", "--n", n, "--temp", tmp,
          "--block-types", "5000"], "invalid_control"),
        ("build_credit_shortfall",
         [lab, "build", cols, work / "synth" / "z.bin", "--n", n, "--temp", tmp,
          "--build-credit", "1024"], "build_credit_shortfall"),
        ("expect_n_mismatch", [lab, "select", cols, d1, "", "0a", "--expect-n", "999"],
         "geometry_n"),
    ]
    for name, cmd, kind in ctrl:
        txt = expect_refusal(lab, env, cmd[1:], kind)
        refusals[name] = {"rc": 1, "kind": kind, "named": kind in txt}
    # wrong fixture columns geometry (build a different-k columns dir)
    alt = work / "synth" / "altcols"
    alt.mkdir(parents=True, exist_ok=True)
    (alt / "vocab").write_bytes(struct.pack("<3Q", 24, 26, 28) + b"x" * 20)
    (alt / "phrases.ref").write_bytes(struct.pack("<QQQ", 0, 5, 1) * 2)
    txt = expect_refusal(lab, env, ["select", alt, d1, "", "0a"], "columns_refs_geometry")
    refusals["wrong_columns_geometry"] = {"rc": 1, "kind": "columns_refs_geometry"}
    # directory cap admission (and no partial output left)
    cap_out = work / "synth" / "cap.bin"
    txt = expect_refusal(lab, env, ["build", cols, cap_out, "--n", n, "--temp", tmp,
                                    "--max-dir-bytes", "1024"], "directory_cap")
    assert not cap_out.exists(), "cap refusal left a partial directory"
    refusals["directory_cap"] = {"rc": 1, "kind": "directory_cap"}
    # corruptions: copy and mutate
    def corrupt(name, mutate, kind, repair=False, cmd=("verify",)):
        path = work / "synth" / f"c_{name}.bin"
        shutil.copyfile(d1, path)
        b = bytearray(path.read_bytes())
        mutate(b)
        path.write_bytes(bytes(b))
        if repair:
            repair_directory(path)
        args = [lab] + list(cmd) + [path]
        if cmd[0] == "select":
            # select needs cols and bounds inserted correctly below
            args = [lab, "select", cols, path, "", "0a"]
        txt = expect_refusal(lab, env, args[1:], kind)
        refusals[name] = {"rc": 1, "kind": kind}

    corrupt("header_magic", lambda b: b.__setitem__(0, ord("Y")), "header_magic")
    corrupt("header_version", lambda b: struct.pack_into("<Q", b, 8, 2), "header_version")
    corrupt("header_checksum", lambda b: b.__setitem__(64, b[64] ^ 0x55), "header_checksum")
    corrupt("page_magic", lambda b: b.__setitem__(HEADER_BYTES, 0), "page_magic")
    corrupt("page_index", lambda b: struct.pack_into("<Q", b, HEADER_BYTES + 16, 7), "page_index")
    corrupt("page_checksum",
            lambda b: b.__setitem__(HEADER_BYTES + PAGE_HEADER_BYTES + 3,
                                    b[HEADER_BYTES + PAGE_HEADER_BYTES + 3] ^ 0x40),
            "page_checksum")
    corrupt("truncated", lambda b: b.__delitem__(slice(len(b) - 1, len(b))), "directory_extent")
    corrupt("extra_byte", lambda b: b.append(0), "directory_extent")
    path = work / "synth" / "c_digest.bin"
    shutil.copyfile(d1, path)
    b = bytearray(path.read_bytes())
    struct.pack_into("<Q", b, 184, 12345)
    path.write_bytes(bytes(b))
    rehash_header(path)
    txt = expect_refusal(lab, env, ["verify", path], "digest_mismatch")
    refusals["digest_only"] = {"rc": 1, "kind": "digest_mismatch"}
    # block freq_sum corrupt with valid page+header checksums/digest
    pg0 = parse_pages(d1)[0]
    corrupt("block_freq_sum",
            lambda b: struct.pack_into("<Q", b, pg0["offset"] + PAGE_HEADER_BYTES + 8, 999999),
            "block_freq_mismatch", repair=True, cmd=("select",))
    # dispatch EF payload corrupt with valid page checksums/digest: flip bytes in
    # the first dispatch page likely to break type-id order or value extent.
    hd, _ = parse_header(d1)
    dpages = parse_pages(d1)
    db = dpages[hd["block_pages"] + hd["child_pages"]]

    def ef_flip(b):
        off = db["offset"] + PAGE_HEADER_BYTES
        b[off] ^= 0xff
        b[off + 1] ^= 0x5a

    path = work / "synth" / "c_ef.bin"
    shutil.copyfile(d1, path)
    b = bytearray(path.read_bytes())
    ef_flip(b)
    path.write_bytes(bytes(b))
    repair_directory(path)
    p = run([lab, "verify", path], env)
    assert p.returncode != 0 and b"kind=" in p.stderr, "EF corruption not refused"
    ef_kind = None
    for tok in p.stderr.decode(errors="replace").split():
        if tok.startswith("kind="):
            ef_kind = tok.split("=", 1)[1]
            break
    assert ef_kind and (ef_kind.startswith("dispatch") or ef_kind.startswith("ef_")), ef_kind
    refusals["dispatch_ef_corrupt"] = {"rc": 1, "kind": ef_kind}
    summary["synthetic"] = {
        "k": syn["k"], "n": syn["n"], "m": syn["m"], "descriptors": syn["descriptors"],
        "build": bstat, "build_broad": bstat_broad, "verify": vstat,
        "interval_prefix_checks": pair_checks,
        "equal_key_closure_shapes": len(eq_set),
        "terminal_type": syn["terminal_type"], "end_pred_byte": syn["end_pred_byte"],
        "lookup": lk, "refusals": refusals,
        "restricted_columns_build": True,
    }
    return syn


def fixture_phase(lab, env, work, args, summary, profile, log_evidence):
    raw = args.raw
    cols_src = args.columns
    n = raw.stat().st_size
    # Restricted columns: only vocab + phrases.ref are exposed to the directory
    # and selector, proving no parse/inverse/raw/View/Route/postings access.
    cols = work / "columns_restricted"
    cols.mkdir(parents=True, exist_ok=True)
    for name in ("vocab", "phrases.ref"):
        os.link(cols_src / name, cols / name)  # regular-file hardlinks only
    assert sorted(p.name for p in cols.iterdir()) == ["phrases.ref", "vocab"]
    col_sizes = {name: (cols_src / name).stat().st_size for name in ("vocab", "phrases.ref")}
    full_col_bytes = col_sizes["vocab"] + col_sizes["phrases.ref"]
    w28 = json.loads(args.w28_manifest.read_text()) if args.w28_manifest else None
    if w28:
        assert w28["total"]["n"] == n and w28["total"]["k"] is not None
    tmp = work / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    dir1 = work / "dir.bin"
    dir2 = work / "dir2.bin"
    # ---- build (time + max RSS) ----
    time_cmd = []
    if Path("/usr/bin/time").exists():
        time_cmd = ["/usr/bin/time", "-f", "SRDIR_TIME wall_s=%e maxrss_kb=%M"]
    p = run(time_cmd + [lab, "build", cols, dir1, "--n", str(n), "--temp", tmp], env,
            timeout=args.timeout)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    log_evidence("build.stderr", p.stderr)
    blog = p.stderr.decode(errors="replace")
    bstat = find_line(blog, "SRDIR_BUILD")
    btime = {}
    for line in blog.splitlines():
        if line.startswith("SRDIR_TIME "):
            btime = fields("X " + line[len("SRDIR_TIME "):])
    assert not any(tmp.iterdir()), f"temp residue after build: {list(tmp.iterdir())[:4]}"
    # determinism: second build byte-identical
    p2 = run([lab, "build", cols, dir2, "--n", str(n), "--temp", tmp], env, timeout=args.timeout)
    assert p2.returncode == 0, p2.stderr.decode(errors="replace")[-3000:]
    sha1, sha2 = sha_file(dir1), sha_file(dir2)
    assert sha1 == sha2, "build not deterministic"
    dir2.unlink()
    hd, _ = parse_header(dir1)
    assert dir1.stat().st_size == int(bstat["file_bytes"])
    assert hd["n"] == n
    assert hd["short_key_desc"] == 1 and hd["short_key_rows"] == 1
    # ---- verify ----
    p = run([lab, "verify", dir1], env, timeout=args.timeout)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
    log_evidence("verify.stderr", p.stderr)
    vlog = p.stderr.decode(errors="replace")
    vstat = find_line(vlog, "SRDIR_VERIFY")
    # ---- W28 prefix parity + exact pair set vs reference + W28 manifest ----
    w28_lo, w28_hi = "", "0a"
    dp = work / "w28_pairs_dir.bin"
    rp = work / "w28_pairs_ref.bin"
    p = run(time_cmd + [lab, "select", cols, dir1, w28_lo, w28_hi, "--dump-pairs", dp], env)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    log_evidence("select-w28.stderr", p.stderr)
    dlog = p.stderr.decode(errors="replace")
    dsel = find_line(dlog, "SRDIR_SELECT")
    dtime = fields("X " + [l for l in dlog.splitlines() if l.startswith("SRDIR_TIME ")][-1][len("SRDIR_TIME "):]) \
        if any(l.startswith("SRDIR_TIME ") for l in dlog.splitlines()) else {}
    p = run(time_cmd + [lab, "reference", cols, str(n), w28_lo, w28_hi, "--dump-pairs", rp], env)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    log_evidence("reference-w28.stderr", p.stderr)
    rlog = p.stderr.decode(errors="replace")
    rsel = find_line(rlog, "SRDIR_REFERENCE")
    rtime = fields("X " + [l for l in rlog.splitlines() if l.startswith("SRDIR_TIME ")][-1][len("SRDIR_TIME "):]) \
        if any(l.startswith("SRDIR_TIME ") for l in rlog.splitlines()) else {}
    assert dp.read_bytes() == rp.read_bytes(), "W28 prefix pair sets differ"
    w28_pairs_sha = sha_file(dp)
    assert dsel["pairs_fnv64"] == rsel["pairs_fnv64"] and dsel["pairs_fnv2"] == rsel["pairs_fnv2"]
    for fld in ("descriptors", "rows", "types_selected", "type_lo", "type_hi",
                "rank_lo", "rank_hi", "rank_count", "excluded_descriptors",
                "excluded_rows", "last_included_key_hex"):
        assert dsel[fld] == rsel[fld], (fld, dsel[fld], rsel[fld])
    w28_parity = {}
    if w28:
        mf = w28
        checks = {
            "descriptor_count": (dsel["descriptors"], mf["descriptor_count"]),
            "descriptor_rows": (dsel["rows"], mf["descriptor_rows"]),
            "type_count": (dsel["types_selected"], mf["type_count"]),
            "type_lo": (dsel["type_lo"], mf["type_lo"]),
            "type_hi": (dsel["type_hi"], mf["type_hi"]),
            "rank_lo": (dsel["rank_lo"], mf["rank_lo"]),
            "rank_hi": (dsel["rank_hi"], mf["rank_hi"]),
            "rank_count": (dsel["rank_count"], mf["rank_count"]),
            "excluded_descriptors": (dsel["excluded_descriptors"],
                                     mf["boundary"]["excluded_descriptors"]),
            "excluded_rows": (dsel["excluded_rows"], mf["boundary"]["excluded_rows"]),
            "last_included_key_hex": (dsel["last_included_key_hex"],
                                      mf["boundary"]["last_included_key_hex"]),
            "terminal_type": (hd["terminal_type"], mf["total"]["terminal_type"]),
            "end_pred_byte": (hd["end_pred_byte"], mf["prev_defaults"]["row0_b"]),
            "header_n": (hd["n"], mf["total"]["n"]),
            "header_m": (hd["m"], mf["total"]["m"]),
            "header_k": (hd["k"], mf["total"]["k"]),
            "header_descriptors": (hd["descriptors"], mf["total"]["total_descriptors"]),
        }
        for k, (a, b) in checks.items():
            assert str(a) == str(b), f"W28 manifest parity {k}: dir={a} manifest={b}"
            w28_parity[k] = {"dir": a, "w28_manifest": b}
    # ---- interval battery (stats + dual FNV; exact dumps when modest) ----
    battery = [
        ("prefix", "09", "radix09"),
        ("prefix", "01", "radix01"),
    ]
    if profile == "100m":
        battery += [
            ("interval", ("", "0c"), "empty..0c"),
            ("interval", ("09", "0c"), "09..0c"),
            ("interval", ("09090909097d0a0909", "09090909097d0a090900"), "equal_key_K9"),
            ("interval", ("", "09090909097d0a0909"), "below_K9"),
            ("prefix", "1e", "end_pred_byte_prefix"),
            ("prefix", "65", "common_e"),
            ("prefix", "6520", "deep_6520"),
            ("interval", ("", ""), "full"),
        ]
    else:
        if w28:
            K = w28["boundary"]["last_included_key_hex"]
            battery += [
                ("interval", (K, K + "00"), "equal_key_boundary"),
                ("interval", ("", K), "below_boundary_key"),
            ]
        battery += [("prefix", "1e", "end_pred_byte_prefix")]
    battery_results = []
    for kind, arg, name in battery:
        lo, hi = arg if kind == "interval" else (None, None)
        dcmd = [lab, "select", cols, dir1, lo, hi] if kind == "interval" else \
            [lab, "select-prefix", cols, dir1, arg]
        rcmd = [lab, "reference", cols, str(n), lo, hi] if kind == "interval" else \
            [lab, "reference-prefix", cols, str(n), arg]
        p = run(time_cmd + dcmd, env, timeout=args.timeout)
        assert p.returncode == 0, (name, p.stderr.decode(errors="replace")[-2000:])
        dlog = p.stderr.decode(errors="replace")
        df = find_line(dlog, "SRDIR_SELECT")
        p = run(time_cmd + rcmd, env, timeout=args.timeout)
        assert p.returncode == 0, (name, p.stderr.decode(errors="replace")[-2000:])
        rlog = p.stderr.decode(errors="replace")
        rf = find_line(rlog, "SRDIR_REFERENCE")
        assert df["pairs_fnv64"] == rf["pairs_fnv64"] and df["pairs_fnv2"] == rf["pairs_fnv2"], \
            f"{name} pair hash mismatch"
        for fld in ("descriptors", "rows", "types_selected", "type_lo", "type_hi",
                    "rank_lo", "rank_hi", "rank_count", "shapes_selected",
                    "last_included_key_len", "last_included_key_hex"):
            assert df[fld] == rf[fld], (name, fld, df[fld], rf[fld])
        exact_dump = int(df["shapes_selected"]) <= 2_000_000
        dump_sha = None
        if exact_dump:
            dpp = work / f"pairs_{name}_d.bin"
            rpp = work / f"pairs_{name}_r.bin"
            pd = run(dcmd + ["--dump-pairs", dpp], env, timeout=args.timeout)
            pr = run(rcmd + ["--dump-pairs", rpp], env, timeout=args.timeout)
            assert pd.returncode == 0 and pr.returncode == 0
            assert dpp.read_bytes() == rpp.read_bytes(), f"{name} exact pair dump differs"
            dump_sha = sha_file(dpp)
            dpp.unlink()
            rpp.unlink()
        battery_results.append({
            "name": name, "kind": kind, "arg": list(arg) if isinstance(arg, tuple) else arg,
            "mode": df["mode"], "broad_fallback": df["broad_fallback"],
            "candidate_types": int(df["candidate_types"]),
            "shapes_scanned": int(df["shapes_scanned"]),
            "shapes_selected": int(df["shapes_selected"]),
            "descriptors": int(df["descriptors"]), "rows": int(df["rows"]),
            "pairs_fnv64": df["pairs_fnv64"], "pairs_fnv2": df["pairs_fnv2"],
            "exact_pair_dump_sha256": dump_sha, "exact_hash_match": True,
            "select_wall_s": float(df["wall_s"]), "reference_wall_s": float(rf["wall_s"]),
            "select_dir_page_bytes": int(df["page_bytes"]),
            "select_dir_page_loads": int(df["page_loads"]),
            "select_dispatch_logical_bytes": int(df["dispatch_bytes_logical"]),
            "select_ref_bytes": int(df["ref_bytes_read"]),
            "select_vox_bytes": int(df["vox_bytes_read"]),
            "select_payload_bytes": int(df["payload_bytes_read"]),
            "select_total_col_bytes": int(df["total_col_bytes"]),
            "reference_total_col_bytes": int(rf["total_col_bytes"]),
            "column_bytes_ratio": (int(df["total_col_bytes"]) / int(rf["total_col_bytes"]))
            if int(rf["total_col_bytes"]) else 0.0,
        })
    # ---- equal-key closure / strict-bound partition checks ----
    closure = {}
    if profile == "100m":
        Khex = "09090909097d0a0909"
        Hi = Khex + "00"
        eqp, bpp, frp = work / "eqp.bin", work / "bpp.bin", None
        p = run([lab, "select", cols, dir1, Khex, Hi, "--dump-pairs", eqp], env)
        assert p.returncode == 0
        eqf = find_line(p.stderr.decode(errors="replace"), "SRDIR_SELECT")
        p = run([lab, "select", cols, dir1, "", Khex, "--dump-pairs", bpp], env)
        assert p.returncode == 0
        bpf = find_line(p.stderr.decode(errors="replace"), "SRDIR_SELECT")
        p = run([lab, "select", cols, dir1, Khex, ""], env)
        assert p.returncode == 0
        frf = find_line(p.stderr.decode(errors="replace"), "SRDIR_SELECT")
        eqv = struct.unpack(f"<{eqp.stat().st_size // 8}Q", eqp.read_bytes())
        bpv = struct.unpack(f"<{bpp.stat().st_size // 8}Q", bpp.read_bytes())
        eqset = set(zip(eqv[0::2], eqv[1::2]))
        bpset = set(zip(bpv[0::2], bpv[1::2]))
        assert eqset and not (eqset & bpset), "equal-key shapes straddle the strict bound"
        assert int(bpf["descriptors"]) + int(frf["descriptors"]) == hd["descriptors"]
        assert int(bpf["rows"]) + int(frf["rows"]) == hd["n"]
        assert int(bpf["shapes_selected"]) + int(frf["shapes_selected"]) == hd["descriptors"]
        closure = {"K9": Khex, "eq_shapes": len(eqset),
                   "below_shapes": int(bpf["shapes_selected"]),
                   "from_shapes": int(frf["shapes_selected"]),
                   "below_disjoint_from_eq": True,
                   "partition_descriptors": int(bpf["descriptors"]) + int(frf["descriptors"]),
                   "partition_rows": int(bpf["rows"]) + int(frf["rows"])}
        eqp.unlink(); bpp.unlink()
    elif w28:
        Khex = w28["boundary"]["last_included_key_hex"]
        eqp, bpp = work / "eqp.bin", work / "bpp.bin"
        p = run([lab, "select", cols, dir1, Khex, Khex + "00", "--dump-pairs", eqp], env)
        assert p.returncode == 0
        eqf = find_line(p.stderr.decode(errors="replace"), "SRDIR_SELECT")
        p = run([lab, "select", cols, dir1, "", Khex, "--dump-pairs", bpp], env)
        assert p.returncode == 0
        bpf = find_line(p.stderr.decode(errors="replace"), "SRDIR_SELECT")
        eqv = struct.unpack(f"<{eqp.stat().st_size // 8}Q", eqp.read_bytes())
        bpv = struct.unpack(f"<{bpp.stat().st_size // 8}Q", bpp.read_bytes())
        eqset = set(zip(eqv[0::2], eqv[1::2]))
        bpset = set(zip(bpv[0::2], bpv[1::2]))
        assert eqset and not (eqset & bpset)
        assert int(bpf["descriptors"]) + int(eqf["descriptors"]) == int(dsel["descriptors"])
        assert int(bpf["rows"]) + int(eqf["rows"]) == int(dsel["rows"])
        closure = {"K_boundary": Khex, "eq_shapes": len(eqset),
                   "below_shapes": int(bpf["shapes_selected"]),
                   "below_plus_eq_equals_w28_prefix": True}
        eqp.unlink(); bpp.unlink()

    # ---- census lookup vs selection counts ----
    lookup_prefixes = ["09", "01", "65", "6520", "ff", "0a"]
    p = run(time_cmd + [lab, "lookup", dir1] + lookup_prefixes + ["--iters", "1000000"],
            env, timeout=args.timeout)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
    log_evidence("lookup.stderr", p.stderr)
    llog = p.stderr.decode(errors="replace")
    lookup = {}
    for line in llog.splitlines():
        if line.startswith("SRDIR_LOOKUP "):
            f = fields(line)
            lookup[f["prefix_hex"]] = f
    lbench = None
    for line in llog.splitlines():
        if line.startswith("SRDIR_LOOKUP_BENCH "):
            lbench = fields(line)
    assert lbench is not None
    # Verify 1/2-byte census counts against exact reference selection.
    for pre in lookup_prefixes:
        if len(bytes.fromhex(pre)) > 2:
            assert lookup[pre]["exact"] == "0"
            continue
        assert lookup[pre]["exact"] == "1"
        p = run([lab, "reference-prefix", cols, str(n), pre], env, timeout=args.timeout)
        assert p.returncode == 0
        rf = find_line(p.stderr.decode(errors="replace"), "SRDIR_REFERENCE")
        assert lookup[pre]["descriptors"] == rf["descriptors"], (pre, lookup[pre], rf)
        assert lookup[pre]["rows"] == rf["rows"], (pre, lookup[pre], rf)
    # ---- bounded capped-list mode ----
    capped = {}
    if profile == "100m":
        caps = [30000, 100]
        cap_checks = [("interval", ("", "0a"), "w28prefix"),
                      ("prefix", "65", "common_e"),
                      ("prefix", "09", "radix09")]
    else:
        caps = [300000]
        cap_checks = [("interval", ("", "0a"), "w28prefix"),
                      ("prefix", "20", "common_space")]
    for cap in caps:
        cd = work / f"dir_cap{cap}.bin"
        p = run(time_cmd + [lab, "build", cols, cd, "--n", str(n), "--temp", tmp,
                            "--list-cap", str(cap)], env, timeout=args.timeout)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
        cs = find_line(p.stderr.decode(errors="replace"), "SRDIR_BUILD")
        p = run([lab, "verify", cd], env, timeout=args.timeout)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-3000:]
        assert int(cs["broad_lists"]) > 0
        cd_res = {"build": cs, "file_bytes": cd.stat().st_size,
                  "sha256": sha_file(cd), "broad_lists": int(cs["broad_lists"])}
        for kind, arg, name in cap_checks:
            dcmd = [lab, "select", cols, cd, arg[0], arg[1]] if kind == "interval" \
                else [lab, "select-prefix", cols, cd, arg]
            p = run(time_cmd + dcmd, env, timeout=args.timeout)
            assert p.returncode == 0, p.stderr.decode(errors="replace")[-2000:]
            df = find_line(p.stderr.decode(errors="replace"), "SRDIR_SELECT")
            if name == "w28prefix" and profile == "1g":
                # exact pair identity against the full-dispatch directory W28 slice
                assert df["pairs_fnv64"] == dsel["pairs_fnv64"] and \
                    df["pairs_fnv2"] == dsel["pairs_fnv2"] and \
                    df["descriptors"] == dsel["descriptors"] and \
                    df["rows"] == dsel["rows"], "capped W28 slice differs from full directory"
                rf = None
            elif name == "common_space":
                # exact census counts for the first-byte partition
                pl = run([lab, "lookup", cd, "20", "--iters", "1"], env)
                assert pl.returncode == 0
                lkf = [fields(l) for l in pl.stderr.decode(errors="replace").splitlines()
                       if l.startswith("SRDIR_LOOKUP ")][-1]
                assert df["mode"] == "stream_scan" and df["broad_fallback"] == "1"
                assert df["descriptors"] == lkf["descriptors"] and df["rows"] == lkf["rows"]
                rf = None
            else:
                rcmd = [lab, "reference", cols, str(n), arg[0], arg[1]] if kind == "interval" \
                    else [lab, "reference-prefix", cols, str(n), arg]
                p = run(rcmd, env, timeout=args.timeout)
                assert p.returncode == 0
                rf = find_line(p.stderr.decode(errors="replace"), "SRDIR_REFERENCE")
            if rf is not None:
                assert df["pairs_fnv64"] == rf["pairs_fnv64"] and \
                    df["pairs_fnv2"] == rf["pairs_fnv2"] and \
                    df["descriptors"] == rf["descriptors"] and \
                    df["rows"] == rf["rows"], (cap, name)
            cd_res[name] = {"mode": df["mode"], "broad_fallback": df["broad_fallback"],
                            "descriptors": int(df["descriptors"]), "rows": int(df["rows"]),
                            "select_total_col_bytes": int(df["total_col_bytes"]),
                            "select_wall_s": float(df["wall_s"]),
                            "exact_vs_reference": rf is not None or name in
                            ("common_space",)}
        capped[str(cap)] = cd_res
        cd.unlink()
    # ---- corruption spot checks on the fixture directory (no rehash needed) ----
    corruptions = {}

    def corrupt_simple(name, mutate, kind, cmd="verify"):
        path = work / f"c_{name}.bin"
        shutil.copyfile(dir1, path)
        b = bytearray(path.read_bytes())
        mutate(b)
        path.write_bytes(bytes(b))
        args_ = [lab, cmd, path] if cmd == "verify" else [lab, "select", cols, path, "", "0a"]
        p = run(args_, env, timeout=120)
        txt = p.stderr.decode(errors="replace")
        assert p.returncode != 0 and f"kind={kind}" in txt, \
            f"corruption {name}: rc={p.returncode} kind!={kind}: {txt[-500:]}"
        corruptions[name] = {"rc": p.returncode, "kind": kind}
        path.unlink()

    corrupt_simple("header_magic", lambda b: b.__setitem__(0, ord("Y")), "header_magic")
    corrupt_simple("header_version", lambda b: struct.pack_into("<Q", b, 8, 2), "header_version")
    corrupt_simple("page_magic", lambda b: b.__setitem__(HEADER_BYTES, 0), "page_magic",
                   cmd="verify")
    corrupt_simple("page_checksum",
                   lambda b: b.__setitem__(HEADER_BYTES + PAGE_HEADER_BYTES + 5,
                                           b[HEADER_BYTES + PAGE_HEADER_BYTES + 5] ^ 0x20),
                   "page_checksum", cmd="verify")
    corrupt_simple("truncated", lambda b: b.__delitem__(slice(len(b) - 1, len(b))),
                   "directory_extent")
    corrupt_simple("extra_byte", lambda b: b.append(0), "directory_extent")
    # ---- no forbidden spools / temp residue ----
    bad = []
    for pat in FORBIDDEN:
        bad.extend(str(x) for x in work.rglob(pat))
    assert not bad, f"forbidden scratch artifacts: {bad[:5]}"
    assert not any(tmp.iterdir()), f"temp residue: {list(tmp.iterdir())[:4]}"
    # ---- summary ----
    summary["fixture"] = {
        "raw_bytes": n, "columns": str(cols_src),
        "columns_restricted": [p.name for p in cols.iterdir()],
        "vocab_bytes": col_sizes["vocab"], "refs_bytes": col_sizes["phrases.ref"],
        "full_col_bytes": full_col_bytes,
        "descriptor_shapes": hd["descriptors"], "k": hd["k"], "m": hd["m"],
    }
    summary["build"] = {
        "stats": bstat, "time": btime, "sha256": sha1, "deterministic_second_build": True,
        "dir_bytes": dir1.stat().st_size,
        "dir_ratio_vs_columns": dir1.stat().st_size / full_col_bytes,
        "dir_bytes_per_shape": dir1.stat().st_size / hd["descriptors"],
        "header": {k: hd[k] for k in DIR_KEYS if k != "magic"},
    }
    summary["verify"] = vstat
    summary["w28_prefix"] = {
        "select": dsel, "reference": rsel, "select_time": dtime, "reference_time": rtime,
        "pair_set_sha256": w28_pairs_sha, "exact_pair_sets_equal": True,
        "w28_manifest_parity": w28_parity,
        "column_bytes_ratio": int(dsel["total_col_bytes"]) / full_col_bytes,
        "types_scanned_ratio": int(dsel["candidate_types"]) / hd["k"],
    }
    summary["battery"] = battery_results
    summary["equal_key_closure"] = closure
    summary["lookup"] = {"prefixes": lookup, "bench": lbench}
    summary["capped_mode"] = capped
    summary["corruptions"] = corruptions
    summary["forbidden_spools"] = []
    summary["temp_residue"] = []
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lab", type=Path)
    ap.add_argument("--compile", action="store_true")
    ap.add_argument("--raw", type=Path, required=True)
    ap.add_argument("--columns", type=Path, required=True)
    ap.add_argument("--work", type=Path)
    ap.add_argument("--evidence", type=Path)
    ap.add_argument("--w28-manifest", type=Path)
    ap.add_argument("--profile", choices=("100m", "1g", "synthetic"), default="100m")
    ap.add_argument("--timeout", type=int, default=1200)
    a = ap.parse_args()
    root = Path(__file__).resolve().parents[2]
    if a.work:
        work = a.work
        if work.exists():
            shutil.rmtree(work)
    else:
        work = Path("/tmp") / f"xsa-srdir-{os.getpid()}"
    work.mkdir(parents=True, exist_ok=True)
    ev = a.evidence
    if ev:
        ev.mkdir(parents=True, exist_ok=True)
    commands = []
    summary = {"profile": a.profile, "loadavg_at_start": list(os.getloadavg())}

    def log_evidence(name, data):
        if ev:
            path = ev / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(data, bytes):
                path.write_bytes(data)
            else:
                path.write_text(data)

    env_base = dict(os.environ)
    for k in ("PFP_SHAPE_RADIX_DIRECTORY",):
        env_base.pop(k, None)
    env_lab = dict(env_base, PFP_SHAPE_RADIX_DIRECTORY="1")
    # ---- compile gate ----
    lab = a.lab
    if lab is None or a.compile:
        lab = work / "shape_radix_directory_lab"
        cmd = ["g++", "-O2", "-std=c++20", "-DPFP_SHAPE_RADIX_DIRECTORY",
               "-I", root / "xsa" / "runtime",
               root / "xsa" / "tests" / "shape_radix_directory_lab.cpp", "-o", lab]
        commands.append(" ".join(map(str, cmd)))
        p = run(cmd, env_base, timeout=300)
        log_evidence("compile.log", p.stdout + p.stderr)
        assert p.returncode == 0, p.stderr.decode(errors="replace")[-4000:]
        # the private compile gate must refuse without the macro
        badlab = work / "shape_radix_directory_lab_nogate"
        badcmd = ["g++", "-O2", "-std=c++20", "-I", root / "xsa" / "runtime",
                  root / "xsa" / "tests" / "shape_radix_directory_lab.cpp", "-o", badlab]
        commands.append(" ".join(map(str, badcmd)))
        pb = run(badcmd, env_base, timeout=300)
        log_evidence("compile-nogate.log", pb.stdout + pb.stderr)
        assert pb.returncode != 0 and b"private to the gated PFP_SHAPE_RADIX_DIRECTORY" in pb.stderr, \
            "private compile gate did not refuse"
        summary["compile_gate_refusal"] = {"rc": pb.returncode, "named": True}
    lab = lab.resolve()
    # default product must not include the private header.  W32's private
    # lexical-superband selector integration is also compile/runtime gated.
    allowed_private = {
        "xsa/runtime/rolling/lexical_superband.hpp",
        "xsa/runtime/rolling/lexical_superband_full.hpp",
        "xsa/tests/lexical_superband_multiband_gate.py",
        "xsa/tests/lexical_superband_w32_w29_integration_gate.py",
        "xsa/tests/lexical_superband_lab.cpp",
        "xsa/tests/lexical_superband_full_lab.cpp",
        "xsa/tests/lexical_superband_full_gate.py",
        "xsa/tests/superband_rank_cache_gate.py",
        "xsa/tests/superband_selection_rank_cache_gate.py",
        "xsa/tests/lexical_superband_1g_full_w52_gate.py",
        "xsa/tests/lexical_superband_w52_monitor.py",
        "xsa/tests/online_radix_rank_gate.py",
    }
    outside = []
    for p in (root / "xsa").rglob("*"):
        if "target" in p.relative_to(root).parts:
            continue
        if p.is_file() and p.suffix in (".hpp", ".h", ".cpp", ".rs", ".py"):
            if "shape_radix_directory" in p.name:
                continue
            if str(p.relative_to(root)) in allowed_private:
                continue
            try:
                txt = p.read_text(errors="ignore")
            except Exception:
                continue
            if "shape_radix_directory" in txt:
                outside.append(str(p.relative_to(root)))
    assert not outside, f"private header referenced outside allowed files: {outside}"
    summary["private_header_references"] = []
    # ---- synthetic phase always runs (cheap, exhaustive) ----
    synthetic_phase(lab, env_lab, env_base, work, summary)
    log_evidence("synthetic-summary.json", json.dumps(summary["synthetic"], indent=2) + "\n")
    # ---- fixture phase ----
    if a.profile != "synthetic":
        fixture_phase(lab, env_lab, work, a, summary, a.profile, log_evidence)
    summary["commands"] = commands
    log_evidence("commands.txt", "\n".join(commands) + "\n")
    if ev:
        (ev / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    if a.profile == "synthetic":
        print("SHAPE_RADIX_DIRECTORY_SYNTHETIC_PASS checks=%d" %
              len(summary["synthetic"]["interval_prefix_checks"]))
    else:
        b = summary["build"]
        w = summary["w28_prefix"]
        print("SHAPE_RADIX_DIRECTORY_GATE_PASS fixture=%s dir_bytes=%d ratio_vs_columns=%.3f "
              "bytes_per_shape=%.3f build_total_s=%s select_s=%s ref_s=%s pairs_sha=%s "
              "exact_pair_sets=%s battery=%d" % (
                  a.profile, b["dir_bytes"], b["dir_ratio_vs_columns"], b["dir_bytes_per_shape"],
                  b["stats"]["total_s"], w["select"]["wall_s"], w["reference"]["wall_s"],
                  w["pair_set_sha256"][:16], w["exact_pair_sets_equal"],
                  len(summary["battery"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
