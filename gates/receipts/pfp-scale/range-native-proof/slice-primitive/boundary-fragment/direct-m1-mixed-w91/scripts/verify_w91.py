#!/usr/bin/env python3
"""W91 direct final m1 streaming for mixed retained/oversize default shapes.

Verifies the exact 100 MB / 1 GB arms, the mixed retained/oversize fixtures
against the pre-W91 staged fallback baseline, cross-session direct adoption
and incomplete-state rebuild, named direct-m1 refusals, and the fresh ordinary
default 10 GB gate against the W88 staged baseline.
"""
import argparse
import hashlib
import json
import os
import struct
from pathlib import Path

PIN_100M = "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c"
SIZE_100M = 91_598_584
PIN_1G = "5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b"
SIZE_1G = 846_903_896
PIN_10G = "5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7"
SIZE_10G = 7_780_454_408
CREDIT = 4_294_967_296
WINDOW = 64


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def members_of(path):
    with open(path, "rb") as f:
        h = f.read(64)
        if h[:4] != b"SXI2":
            return None
        count = struct.unpack_from("<I", h, 32)[0]
        length = struct.unpack_from("<Q", h, 40)[0]
        f.seek(length - 40 * count)
        d = f.read(40 * count)
    out = {}
    with open(path, "rb") as f:
        for i in range(count):
            mid, codec, off, byts, cnt, chk = struct.unpack_from("<IIQQQI", d, 40 * i)
            f.seek(off)
            hh = hashlib.sha256()
            left = byts
            while left:
                b = f.read(min(left, 1 << 20))
                assert b, ("short member", mid)
                hh.update(b)
                left -= len(b)
            out[mid] = {"codec": codec, "offset": off, "bytes": byts,
                        "count": cnt, "sha256": hh.hexdigest()}
    return out


def frag_header(path):
    b = open(path, "rb").read(264)
    magic = b[:8]
    version, sa_stride, range_id, row_base, row_count, run_base, runs_closed = \
        struct.unpack_from("<7Q", b, 8)
    block_count, m11_count, m12_count, m13_count = struct.unpack_from("<4Q", b, 208)
    return {"magic": magic, "version": version, "range_id": range_id,
            "row_base": row_base, "rows": row_count, "runs": runs_closed,
            "block_count": block_count, "m11": m11_count, "m12": m12_count,
            "m13": m13_count, "bytes": os.path.getsize(path)}


def fields(lines, prefix):
    return [dict(tok.split("=", 1) for tok in line.split()[1:] if "=" in tok)
            for line in lines if line.startswith(prefix + " ")]


def file_bytes(path):
    return sum(p.stat().st_size for p in Path(path).glob("frag.*")) if Path(path).is_dir() else 0


def artifact_parity(a, b):
    rels = []
    for name in ("range-plan.txt", "ranges.txt", "trailer"):
        if (a / name).is_file() and (b / name).is_file():
            rels.append(name)
    for pat in ("wires/local.*", "carries/carry.*", "full/range.*/chi", "full/range.*/tail"):
        for p in sorted(b.glob(pat)):
            rel = p.relative_to(b).as_posix()
            if (a / rel).is_file():
                rels.append(rel)
    diffs = [rel for rel in rels if (a / rel).read_bytes() != (b / rel).read_bytes()]
    return len(rels), diffs


def check_contract(base, groups, label):
    j = json.loads((base / "journal.json").read_text())
    assert j["format"] == "xsa-range-fragment-v4", (label, j.get("format"))
    assert j["writer_mode"] == "chi-only", (label, j.get("writer_mode"))
    assert j["tail_contract"] == "xsa-range-tail-v2", (label, j.get("tail_contract"))
    assert j["groups"]["count"] == groups, (label, j.get("groups"))
    assert j["state"] == "complete", (label, j.get("state"))
    for pat in ("rows.*", "sideband.*", "*.transport", "*.runs", "*.tmp-range-fragment*"):
        hits = list(base.rglob(pat))
        assert not hits, (label, pat, hits[:3])
    entries = [json.loads(l) for l in (base / "groups.ndjson").read_text().splitlines()]
    assert len(entries) == groups, (label, len(entries), groups)
    assert all(e["record"]["writer_mode"] == "chi-only" and "group" not in e["record"]
               for e in entries), (label, "group record layout")
    ctx = 0
    for g in range(groups):
        t = (base / "full" / f"range.{g}" / "context.stderr").read_text(errors="replace")
        assert "SIDEBAND_TIME" in t and "text_at_calls=0" in t, (label, g, "context")
        assert t.count("SIDEBAND_TIME") == 1, (label, g, "duplicate context")
        ctx += 1
    return j, ctx


def check_refusals(ev, label, metrics):
    if not ev.is_dir() or not (ev / "summary.json").is_file():
        return
    s = json.loads((ev / "summary.json").read_text())
    assert s["result"] == "pass" and len(s["checks"]) == 38, (label, len(s.get("checks", [])))
    assert all(c["refused"] and c["path_named"] for c in s["checks"]), label
    assert "RANGE_FRAG_ADOPT index" in (ev / "validated-resume.stdout").read_text(), label
    metrics["refusals"].append({"case": label, "named_refusals": len(s["checks"]),
                                "validated_resume": True})


def check_direct_line(d, mode, ranges, m1_bytes, m1_count=None):
    assert d["mode"] == mode, d
    assert int(d["ranges"]) == ranges, d
    assert int(d["reorder_window"]) == WINDOW, d
    assert int(d["reorder_credit"]) == CREDIT, d
    blocks = int(d["blocks"])
    assert int(d["direct_blocks"]) + int(d["seam_blocks"]) == blocks, d
    assert int(d["directory_bytes"]) == blocks * 16, d
    assert int(d["payload_bytes"]) + int(d["directory_bytes"]) + 2336 == m1_bytes, d
    assert int(d["peak_reorder_bytes"]) <= CREDIT, d
    if m1_count is not None:
        assert blocks == (m1_count + 1023) // 1024, (blocks, m1_count)


def check_adopt(al, d, ranges, m1_bytes):
    adopt = fields(al, "RANGE_FRAG_M1_ADOPT")
    assert len(adopt) == 1 and adopt[0]["mode"] == "direct", adopt
    a = adopt[0]
    for key in ("ranges", "runs", "blocks", "direct_blocks", "seam_blocks",
                "payload_bytes", "directory_bytes", "m1_crc", "directory_fnv"):
        assert a[key] == d[key], (key, a[key], d[key])
    assert int(a["payload_bytes"]) + int(a["directory_bytes"]) + 2336 == m1_bytes
    return a


def check_nonmixed(root, base_root, case, groups, pin, size, metrics, out, base_disk_case=None):
    A = root / case / "range-fragment"
    B = base_root / case / "range-fragment"
    assert (A / "index").stat().st_size == size and sha_file(A / "index") == pin, case
    assert (B / "index").stat().st_size == size and sha_file(B / "index") == pin, case
    ma, mb = members_of(A / "index"), members_of(B / "index")
    assert set(ma) == set(mb) and len(ma) == 10, case
    for mid in sorted(ma):
        for k in ("bytes", "count", "sha256"):
            assert ma[mid][k] == mb[mid][k], (case, mid, k)
        out.append((case, mid, ma[mid]["bytes"], ma[mid]["count"], ma[mid]["sha256"], "equal"))
    n_art, diffs = artifact_parity(A, B)
    assert not diffs, (case, "artifacts", diffs[:5])
    bfrag = [frag_header(p) for p in sorted((B / "fragments").glob("frag.*"))]
    frag = [frag_header(p) for p in sorted((A / "fragments").glob("frag.*"))]
    assert len(frag) == len(bfrag) == groups, case
    assert all(f["block_count"] == 0 for f in frag), (case, "final block_count")
    assert all(f["block_count"] == 0 for f in bfrag), (case, "base block_count")
    assert sum(f["runs"] for f in frag) == sum(f["runs"] for f in bfrag), case
    for fd in sorted((A / "fragments").glob("frag.*")):
        assert fd.read_bytes() == (B / "fragments" / fd.name).read_bytes(), (case, fd.name)
    assert (A / "state" / "m1-direct.ckpt").stat().st_size == 96
    st = (A / "logs" / "stages.stderr").read_text(errors="replace").splitlines()
    al = (A / "logs" / "assemble.stderr").read_text(errors="replace").splitlines()
    direct = fields(st, "RANGE_FRAG_M1_DIRECT")
    assert len(direct) == 1, (case, direct)
    d = direct[0]
    check_direct_line(d, "direct", groups, ma[1]["bytes"], int(d["runs"]))
    assert (A / "state" / "m1-direct.dir").stat().st_size == int(d["directory_bytes"])
    assert not fields(st, "RANGE_FRAG_M1_DEFER"), (case, "DEFER on non-mixed arm")
    check_adopt(al, d, groups, ma[1]["bytes"])
    j, ctx = check_contract(A, groups, case)
    check_refusals(root / f"ev-{case}", case, metrics)
    metrics["parity"].append({"case": case, "artifacts": n_art, "identical": n_art,
                              "diff": 0, "members": len(ma), "contexts": ctx})
    metrics["direct"].append(d)
    fbytes = file_bytes(A / "fragments")
    if base_disk_case:
        bdisk = file_bytes(base_root / base_disk_case / "range-fragment" / "fragments")
        removed = bdisk - fbytes
        net = removed - int(d["directory_bytes"]) - 96
    else:
        bdisk, removed, net = None, None, None
    metrics["disk"].append({
        "case": case, "groups": groups,
        "base_fragment_bytes": bdisk,
        "final_fragment_bytes": fbytes,
        "fragment_bytes_removed": removed,
        "m1_dir_stage_bytes": (A / "state" / "m1-direct.dir").stat().st_size,
        "m1_ckpt_bytes": 96, "net_removed": net})
    print(f"OK {case} members=10 artifacts={n_art} direct={d['mode']}")


def check_mixed(root, case, base_case, groups, pin, size, deferred, hold_next,
                metrics, out):
    A = root / case / "range-fragment"
    B = root / base_case / "range-fragment"
    assert (A / "index").stat().st_size == size and sha_file(A / "index") == pin, case
    assert (B / "index").stat().st_size == size and sha_file(B / "index") == pin, base_case
    ma, mb = members_of(A / "index"), members_of(B / "index")
    assert set(ma) == set(mb) and len(ma) == 10, case
    for mid in sorted(ma):
        for k in ("bytes", "count", "sha256"):
            assert ma[mid][k] == mb[mid][k], (case, mid, k)
        out.append((case, mid, ma[mid]["bytes"], ma[mid]["count"], ma[mid]["sha256"], "equal"))
    n_art, diffs = artifact_parity(A, B)
    assert not diffs, (case, "artifacts", diffs[:5])
    bfrag = [frag_header(p) for p in sorted((B / "fragments").glob("frag.*"))]
    frag = [frag_header(p) for p in sorted((A / "fragments").glob("frag.*"))]
    assert len(frag) == len(bfrag) == groups, case
    assert all(f["block_count"] == 0 for f in frag), (case, "final block_count")
    assert all(f["block_count"] > 0 for f in bfrag), (case, "base staged")
    assert sum(f["runs"] for f in frag) == sum(f["runs"] for f in bfrag), case
    st = (A / "logs" / "stages.stderr").read_text(errors="replace").splitlines()
    al = (A / "logs" / "assemble.stderr").read_text(errors="replace").splitlines()
    direct = fields(st, "RANGE_FRAG_M1_DIRECT")
    assert len(direct) == 1, (case, direct)
    d = direct[0]
    check_direct_line(d, "mixed", groups, ma[1]["bytes"], int(d["runs"]))
    assert int(d["deferred_ranges"]) == deferred, (case, d)
    defer = fields(st, "RANGE_FRAG_M1_DEFER")
    assert len(defer) == 1 and defer[0]["mode"] == "mixed", (case, defer)
    assert int(defer[0]["deferred"]) == deferred and int(defer[0]["retained"]) == groups - deferred
    hold = fields(st, "RANGE_FRAG_M1_HOLD")
    assert len(hold) == 1 and hold[0]["mode"] == "mixed", (case, hold)
    assert int(hold[0]["deferred_ranges"]) == deferred, (case, hold)
    assert int(hold[0]["next_range"]) == hold_next, (case, hold)
    if hold_next == 0:
        assert int(hold[0]["committed_blocks"]) == 0, (case, hold)
        assert int(hold[0]["pending_ranges"]) > 0, (case, hold)
    else:
        assert int(hold[0]["committed_blocks"]) > 0, (case, hold)
    assert (A / "state" / "m1-direct.ckpt").stat().st_size == 96
    assert (A / "state" / "m1-direct.dir").stat().st_size == int(d["directory_bytes"])
    check_adopt(al, d, groups, ma[1]["bytes"])
    j, ctx = check_contract(A, groups, case)
    check_refusals(root / f"ev-{case}", case, metrics)
    bbytes, fbytes = file_bytes(B / "fragments"), file_bytes(A / "fragments")
    net = bbytes - fbytes - int(d["directory_bytes"]) - 96
    metrics["parity"].append({"case": case, "artifacts": n_art, "identical": n_art,
                              "diff": 0, "members": len(ma), "contexts": ctx})
    metrics["direct"].append(d)
    metrics["disk"].append({
        "case": case, "groups": groups, "base_fragment_bytes": bbytes,
        "final_fragment_bytes": fbytes, "fragment_bytes_removed": bbytes - fbytes,
        "m1_dir_stage_bytes": int(d["directory_bytes"]), "m1_ckpt_bytes": 96,
        "net_removed": net})
    print(f"OK {case} mixed direct={d['blocks']} blocks deferred={deferred} net_removed={net}")


def check_mixed_lanes2(root, case, ref_case, pin, size, metrics):
    A = root / case / "range-fragment"
    R = root / ref_case / "range-fragment"
    assert (A / "index").stat().st_size == size and sha_file(A / "index") == pin, case
    ma, mr = members_of(A / "index"), members_of(R / "index")
    for mid in sorted(mr):
        assert ma[mid]["sha256"] == mr[mid]["sha256"], (case, mid)
    n_art, diffs = artifact_parity(A, R)
    assert not diffs, (case, diffs[:5])
    for fp in sorted((A / "fragments").glob("frag.*")):
        assert fp.read_bytes() == (R / "fragments" / fp.name).read_bytes(), (case, fp.name)
    st = (A / "logs" / "stages.stderr").read_text(errors="replace").splitlines()
    al = (A / "logs" / "assemble.stderr").read_text(errors="replace").splitlines()
    d = fields(st, "RANGE_FRAG_M1_DIRECT")[0]
    ref = fields((R / "logs" / "stages.stderr").read_text(errors="replace").splitlines(),
                 "RANGE_FRAG_M1_DIRECT")[0]
    check_direct_line(d, "mixed", 16, ma[1]["bytes"], int(d["runs"]))
    for k in ("blocks", "direct_blocks", "seam_blocks", "payload_bytes", "directory_bytes",
              "m1_crc", "directory_fnv"):
        assert d[k] == ref[k], (case, k, d[k], ref[k])
    check_adopt(al, d, 16, ma[1]["bytes"])
    j, ctx = check_contract(A, 16, case)
    check_refusals(root / f"ev-{case}", case, metrics)
    metrics["parity"].append({"case": case, "artifacts": n_art, "identical": n_art,
                              "diff": 0, "members": len(ma), "contexts": ctx})
    metrics["direct"].append(d)
    print(f"OK {case} lanes=2 mixed direct exact ({n_art} artifacts)")


def check_midresume(root, case, ref_case, groups, pin, size, metrics):
    A = root / case / "range-fragment"
    R = root / ref_case / "range-fragment"
    assert (A / "index").stat().st_size == size and sha_file(A / "index") == pin, case
    st = (A / "logs" / "stages.stderr").read_text(errors="replace").splitlines()
    al = (A / "logs" / "assemble.stderr").read_text(errors="replace").splitlines()
    run = fields(st, "RANGE_FRAG_RUN")
    assert len(run) == 1 and int(run[0]["ranges"]) == 0, (case, run)
    assert int(run[0]["adopted_retained"]) == groups, (case, run)
    assert not fields(st, "RANGE_FRAG_M1_DIRECT"), (case, "should adopt, not rewrite")
    adopt = fields(al, "RANGE_FRAG_M1_ADOPT")
    assert len(adopt) == 1 and adopt[0]["mode"] == "direct", (case, adopt)
    n_art, diffs = artifact_parity(A, R)
    assert not diffs, (case, diffs[:5])
    for fp in sorted((A / "fragments").glob("frag.*")):
        assert fp.read_bytes() == (R / "fragments" / fp.name).read_bytes(), (case, fp.name)
    assert not list(A.glob("*.partial")), (case, "leftover partial")
    check_contract(A, groups, case)
    metrics["parity"].append({"case": case, "artifacts": n_art, "identical": n_art,
                              "diff": 0, "members": 10})
    metrics["mid_resume"] = {"case": case, "adopted": True, "pin": pin}
    print(f"OK {case} cross-session direct adoption exact ({n_art} artifacts)")


def check_incomplete_resume(root, case, ref_case, groups, pin, size, metrics):
    A = root / case / "range-fragment"
    R = root / ref_case / "range-fragment"
    assert (A / "index").stat().st_size == size and sha_file(A / "index") == pin, case
    st = (A / "logs" / "stages.stderr").read_text(errors="replace").splitlines()
    al = (A / "logs" / "assemble.stderr").read_text(errors="replace").splitlines()
    rb = fields(st, "RANGE_FRAG_M1_REBUILD")
    assert len(rb) == 1 and rb[0]["mode"] == "run" and int(rb[0]["ranges"]) == groups, (case, rb)
    direct = fields(st, "RANGE_FRAG_M1_DIRECT")
    assert len(direct) == 1 and direct[0]["mode"] == "direct", (case, direct)
    assert int(direct[0]["deferred_ranges"]) == 0, (case, direct)
    check_adopt(al, direct[0], groups, members_of(A / "index")[1]["bytes"])
    frag = [frag_header(p) for p in sorted((A / "fragments").glob("frag.*"))]
    assert len(frag) == groups and all(f["block_count"] == 0 for f in frag), case
    n_art, diffs = artifact_parity(A, R)
    assert not diffs, (case, diffs[:5])
    check_contract(A, groups, case)
    metrics["parity"].append({"case": case, "artifacts": n_art, "identical": n_art,
                              "diff": 0, "members": 10})
    metrics["incomplete_resume"] = {"case": case, "rebuilt_direct": True, "pin": pin}
    print(f"OK {case} incomplete direct state cross-session rebuild exact ({n_art} artifacts)")


def check_refusal_logs(root, metrics):
    results = json.loads((root / "verify" / "refuse-results.json").read_text())
    rows = []
    for tag, r in results.items():
        err = (root / "logs" / f"{tag}.err").read_text(errors="replace")
        assert r["rc"] != 0, (tag, r)
        assert r["needle"] in err, (tag, r["needle"], err[-1000:])
        assert "BOUNDARY_LAB_FATAL" in err, tag
        rows.append({"case": tag, "rc": r["rc"], "refused": True,
                     "path_named": r["needle"]})
        print(f"OK {tag} refused by name: {r['needle']}")
    assert len(rows) == 3, rows
    metrics["direct_refusals"] = rows


def ten_g_workdir(root):
    direct = root / "10g-default" / "range-fragment"
    if (direct / "logs" / "stages.stderr").is_file():
        return direct
    hits = sorted((root / "10g-default" / "scratch").glob(
        ".xsa-pfp-*/range-fragment-work/range-fragment"))
    for h in hits:
        if (h / "logs" / "stages.stderr").is_file():
            return h
    return None


def check_10g(root, w88_root, metrics, out):
    A = ten_g_workdir(root)
    assert A is not None, "10g workdir missing"
    B = w88_root
    verify_dir = root / "10g-verify"
    IDX = (A / "index") if (A / "index").is_file() else (root / "10g-default" / "out" / "index")
    assert IDX.stat().st_size == SIZE_10G, "10g size"
    assert sha_file(IDX) == PIN_10G, "10g pin"
    assert (verify_dir / "index.sha256").read_text().split()[0] == PIN_10G
    assert (verify_dir / "cmp-rc.txt").read_text().strip() == "0"
    assert int((verify_dir / "index-size.txt").read_text().strip()) == SIZE_10G
    assert (verify_dir / "reference.sha256").read_text().split()[0] == PIN_10G
    IDXB = (B / "index") if (B / "index").is_file() else (B.parent.parent / "index")
    assert IDXB.is_file(), IDXB
    ma = members_of(IDX)
    mb = members_of(IDXB)
    assert set(ma) == set(mb) == {1, 4, 5, 7, 10, 11, 12, 13, 15, 20}, sorted(ma)
    for mid in sorted(ma):
        for k in ("bytes", "count", "sha256"):
            assert ma[mid][k] == mb[mid][k], ("10g", mid, k, ma[mid][k], mb[mid][k])
        out.append(("10g-default", mid, ma[mid]["bytes"], ma[mid]["count"], ma[mid]["sha256"], "equal"))
    n_art, diffs = artifact_parity(A, B)
    assert not diffs, ("10g artifacts", diffs[:8])
    frag = [frag_header(p) for p in sorted((A / "fragments").glob("frag.*"))]
    bfrag = [frag_header(p) for p in sorted((B / "fragments").glob("frag.*"))]
    assert len(frag) == len(bfrag) == 512, (len(frag), len(bfrag))
    assert all(f["version"] == 3 and f["block_count"] == 0 for f in frag), "10g block_count"
    assert sum(f["block_count"] for f in bfrag) == 3_393_953, "w88 staged blocks"
    assert sum(f["runs"] for f in frag) == 3_474_883_891, "10g runs"
    fbytes, bbytes = file_bytes(A / "fragments"), file_bytes(B / "fragments")
    st = (A / "logs" / "stages.stderr").read_text(errors="replace").splitlines()
    al = (A / "logs" / "assemble.stderr").read_text(errors="replace").splitlines()
    direct = fields(st, "RANGE_FRAG_M1_DIRECT")
    assert len(direct) == 1, ("10g direct lines", len(direct))
    d = direct[0]
    check_direct_line(d, "mixed", 512, ma[1]["bytes"], 3_474_883_891)
    assert int(d["deferred_ranges"]) == 117, d
    assert int(d["blocks"]) == 3_393_442, d
    assert int(d["peak_reorder_ranges"]) > WINDOW, d
    assert int(d["peak_reorder_bytes"]) <= CREDIT, d
    defer = fields(st, "RANGE_FRAG_M1_DEFER")
    assert len(defer) == 1 and defer[0]["mode"] == "mixed", defer
    assert int(defer[0]["deferred"]) == 117 and int(defer[0]["retained"]) == 395, defer
    hold = fields(st, "RANGE_FRAG_M1_HOLD")
    assert len(hold) == 1 and hold[0]["mode"] == "mixed", hold
    assert int(hold[0]["deferred_ranges"]) == 117 and int(hold[0]["next_range"]) == 0, hold
    assert int(hold[0]["pending_ranges"]) == 395, hold
    assert int(hold[0]["committed_blocks"]) == 0, hold
    assert (A / "state" / "m1-direct.ckpt").stat().st_size == 96, "10g ckpt"
    dir_stage = (A / "state" / "m1-direct.dir").stat().st_size
    assert dir_stage == 54_295_072 == int(d["directory_bytes"]), dir_stage
    assert not list(A.glob("*.partial")), "10g leftover partial"
    check_adopt(al, d, 512, ma[1]["bytes"])
    prof = fields(al, "BOUNDARY_ASSEMBLE_PROFILE")
    assert len(prof) == 1, "10g assemble profile"
    p = prof[0]
    assert int(p["payload_bytes"]) == int(d["payload_bytes"]) == 3_200_571_304, p
    assert int(p["directory_bytes"]) == int(d["directory_bytes"]) == 54_295_072, p
    assert int(p["blocks"]) == 3_393_442 and int(p["m11"]) == 54_295_061, p
    assert int(p["m12"]) == 3_393_442 and int(p["m13"]) == 99_899_961, p
    assert float(p["encode_sum_s"]) == 0.0 and float(p["ingest_block_s"]) < 0.1, p
    j, ctx = check_contract(A, 512, "10g-default")
    refusals = fields(st, "PFP_WIRES_RUN_FALLBACK")
    assert any(r.get("reason") == "nonoversize" for r in refusals), refusals
    net = bbytes - fbytes - dir_stage - 96
    assert net == 3_324_466_301, (net, bbytes, fbytes, dir_stage)
    metrics["parity"].append({"case": "10g-default", "artifacts": n_art, "identical": n_art,
                              "diff": 0, "members": len(ma), "contexts": ctx})
    metrics["direct"].append(d)
    metrics["disk"].append({
        "case": "10g-default", "groups": 512, "base_fragment_bytes": bbytes,
        "final_fragment_bytes": fbytes, "fragment_bytes_removed": bbytes - fbytes,
        "m1_dir_stage_bytes": dir_stage, "m1_ckpt_bytes": 96, "net_removed": net})
    metrics["ten_gb"] = {
        "pin": PIN_10G, "size": SIZE_10G, "cmp_rc": 0, "fragments": 512,
        "block_count": 0, "blocks": int(d["blocks"]), "direct_blocks": int(d["direct_blocks"]),
        "seam_blocks": int(d["seam_blocks"]), "payload_bytes": int(d["payload_bytes"]),
        "directory_bytes": dir_stage, "base_fragment_bytes": bbytes,
        "final_fragment_bytes": fbytes, "net_removed": net, "peak_reorder_bytes": int(d["peak_reorder_bytes"]),
        "peak_reorder_ranges": int(d["peak_reorder_ranges"]), "deferred_ranges": 117,
        "retained_ranges": 395, "artifacts": n_art, "contexts": ctx,
        "assemblies": {k: p[k] for k in ("total_s", "ingest_block_s", "encode_sum_s",
                                         "ingest_m11_s", "ingest_m12_s", "ingest_m13_s",
                                         "payload_bytes", "directory_bytes", "blocks")},
    }
    print(f"OK 10g-default pin exact block_count=0 blocks={d['blocks']} net_removed={net}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--w84-root", type=Path, required=True)
    ap.add_argument("--w88-root", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    a = ap.parse_args()
    root = a.root
    metrics = {"parity": [], "disk": [], "direct": [], "refusals": []}
    out = []
    check_nonmixed(root, a.w84_root, "100m-final", 16, PIN_100M, SIZE_100M, metrics, out,
                   base_disk_case="100m-base")
    check_nonmixed(root, a.w84_root, "100m-g128-final", 128, PIN_100M, SIZE_100M, metrics, out)
    check_nonmixed(root, a.w84_root, "1g-final", 142, PIN_1G, SIZE_1G, metrics, out,
                   base_disk_case="1g-base")
    check_mixed(root, "100m-mixed-gap0", "100m-mixed-gap0-base", 16, PIN_100M, SIZE_100M,
                6, 0, metrics, out)
    check_mixed(root, "100m-mixed-gap9", "100m-mixed-gap9-base", 16, PIN_100M, SIZE_100M,
                1, 9, metrics, out)
    check_mixed_lanes2(root, "100m-mixed-gap0-lanes2", "100m-mixed-gap0",
                       PIN_100M, SIZE_100M, metrics)
    check_midresume(root, "100m-mixed-gap0-midresume", "100m-mixed-gap0", 16,
                    PIN_100M, SIZE_100M, metrics)
    check_incomplete_resume(root, "100m-mixed-gap9-incomplete-resume", "100m-mixed-gap9", 16,
                            PIN_100M, SIZE_100M, metrics)
    check_refusal_logs(root, metrics)
    if ten_g_workdir(root) is not None:
        check_10g(root, a.w88_root, metrics, out)
    a.out_dir.mkdir(parents=True, exist_ok=True)
    with open(a.out_dir / "members.tsv", "w") as f:
        f.write("case\tmember\tbytes\tcount\tsha256\tbase_equal\n")
        for row in out:
            f.write("\t".join(map(str, row)) + "\n")
    with open(a.out_dir / "parity.tsv", "w") as f:
        f.write("case\tartifacts\tidentical\tdiff\tmembers\n")
        for r in metrics["parity"]:
            f.write(f"{r['case']}\t{r['artifacts']}\t{r['identical']}\t{r['diff']}\t{r['members']}\n")
    with open(a.out_dir / "disk.tsv", "w") as f:
        keys = ("case", "groups", "base_fragment_bytes", "final_fragment_bytes",
                "fragment_bytes_removed", "m1_dir_stage_bytes", "m1_ckpt_bytes", "net_removed")
        f.write("\t".join(keys) + "\n")
        for r in metrics["disk"]:
            f.write("\t".join("" if r.get(k) is None else str(r.get(k)) for k in keys) + "\n")
    with open(a.out_dir / "direct.tsv", "w") as f:
        keys = ("mode", "ranges", "runs", "blocks", "direct_blocks", "seam_blocks",
                "payload_bytes", "directory_bytes", "reorder_window", "reorder_credit",
                "peak_reorder_bytes", "peak_reorder_ranges", "deferred_ranges",
                "m1_crc", "directory_fnv")
        f.write("\t".join(keys) + "\n")
        for r in metrics["direct"]:
            f.write("\t".join(str(r.get(k, "")) for k in keys) + "\n")
    with open(a.out_dir / "savings.json", "w") as f:
        json.dump(metrics, f, indent=2)
        f.write("\n")
    print("W91_VERIFY_PASS")


if __name__ == "__main__":
    main()
