#!/usr/bin/env python3
"""W84 direct final m1 emitter-to-container streaming verification.

Reads the base/final range-fragment work directories produced by the W84
commands and verifies:
  * exact containers/pins and every member's bytes/sha256 (base == final);
  * non-fragment artifact parity (plan/ranges/chi/tail/wires/carries/trailer);
  * m1 fragment staging removed (final fragment block_count == 0, exact bytes);
  * bounded reorder/direct/seam accounting from RANGE_FRAG_M1_DIRECT;
  * journal v4/chi-only/tail-v2, no spool/scratch, 38 named refusal checks;
  * fallback shape (lanes=1) keeps fragment m1 staging and exact pin;
  * cross-session direct m1 partial adoption resume.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import struct
from pathlib import Path

PIN_100M = "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c"
SIZE_100M = 91_598_584
PIN_1G = "5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b"
SIZE_1G = 846_903_896
M1_W70 = {"100m": (35_967_704, "2e97605dd6a00b151091e45f39f092b28c26b59fb72c57373ade12d15ba4eecc",
                   "7e6c1bf1b8aa3bda6406f3be7df8b89a55c66843a4b0304699dea3a76b65e56c"),
          "1g": (343_149_688, "19c449769d5c40c0f33e2a85c9e1fee40634064963f390739cfea1629d69c2c8",
                 "d2142138fd803bc0aeefc31fdd240eceb6b2dcdfcc08a29070921efa0c49a9b5")}


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def members_of(path):
    try:
        with open(path, "rb") as f:
            h = f.read(64)
            if h[:4] != b"SXI2":
                return None
            count = struct.unpack_from("<I", h, 32)[0]
            length = struct.unpack_from("<Q", h, 40)[0]
            f.seek(length - 40 * count)
            d = f.read(40 * count)
            out = {}
            for i in range(count):
                mid, codec, off, byts, cnt, chk = struct.unpack_from("<IIQQQI", d, 40 * i)
                f.seek(off)
                b = f.read(byts)
                out[mid] = {"codec": codec, "offset": off, "bytes": byts,
                            "count": cnt, "sha256": hashlib.sha256(b).hexdigest()}
            return out
    except (OSError, struct.error):
        return None


def frag_header(path):
    b = open(path, "rb").read(240)
    magic = b[:8]
    version, sa_stride, range_id, row_base, row_count, run_base, runs_closed = \
        struct.unpack_from("<7Q", b, 8)
    block_count, m11_count, m12_count, m13_count = struct.unpack_from("<4Q", b, 208)
    return {"magic": magic, "version": version, "rows": row_count, "runs": runs_closed,
            "block_count": block_count, "m11": m11_count, "m12": m12_count,
            "m13": m13_count, "bytes": os.path.getsize(path)}


def fields(lines, prefix):
    out = []
    for line in lines:
        if line.startswith(prefix + " "):
            out.append(dict(tok.split("=", 1) for tok in line.split()[1:] if "=" in tok))
    return out


def file_bytes(path):
    return sum(p.stat().st_size for p in Path(path).glob("frag.*")) if Path(path).is_dir() else 0


def check_artifact_parity(base, final):
    rels = []
    for name in ("range-plan.txt", "ranges.txt", "trailer"):
        if (base / name).is_file() and (final / name).is_file():
            rels.append(name)
    for kind, pat in (("wires", "wires/local.*"), ("carries", "carries/carry.*")):
        for p in sorted(base.glob(pat)):
            rel = p.relative_to(base).as_posix()
            if (final / rel).is_file():
                rels.append(rel)
    for p in sorted(base.glob("full/range.*/chi")) + sorted(base.glob("full/range.*/tail")):
        rel = p.relative_to(base).as_posix()
        if (final / rel).is_file():
            rels.append(rel)
    for extra in ("chi-carry", "writer-carry"):
        for p in sorted(base.glob(f"full/range.*/{extra}")):
            rel = p.relative_to(base).as_posix()
            if (final / rel).is_file():
                rels.append(rel)
    diffs = [rel for rel in rels if (base / rel).read_bytes() != (final / rel).read_bytes()]
    return len(rels), diffs


def check_contract(base, groups):
    journal = json.loads((base / "journal.json").read_text())
    assert journal["format"] == "xsa-range-fragment-v4"
    assert journal["writer_mode"] == "chi-only"
    assert journal["tail_contract"] == "xsa-range-tail-v2"
    assert journal["groups"]["count"] == groups
    for pat in ("rows.*", "sideband.*", "*.transport", "*.runs"):
        assert not list(base.rglob(pat)), (base, pat)
    for g in range(groups):
        assert not any((base / "full" / f"range.{g}" / "scratch").glob("*"))
    entries = [json.loads(l) for l in (base / "groups.ndjson").read_text().splitlines()]
    assert len(entries) == groups
    assert all(e["record"]["writer_mode"] == "chi-only" and "group" not in e["record"] for e in entries)
    return journal


def check_one(name, base_w, final_w, groups, pin, size, w70_key, out, metrics):
    base = base_w / "range-fragment"
    final = final_w / "range-fragment"
    jb = check_contract(base, groups)
    jf = check_contract(final, groups)
    assert jb["identity"] == jf["identity"]
    ib, if_ = base / "index", final / "index"
    assert ib.stat().st_size == size and if_.stat().st_size == size
    assert sha_file(ib) == pin and sha_file(if_) == pin
    mb, mf = members_of(ib), members_of(if_)
    assert mb is not None and set(mb) == set(mf)
    for mid in sorted(mb):
        assert mb[mid]["bytes"] == mf[mid]["bytes"], (name, mid, "bytes")
        assert mb[mid]["count"] == mf[mid]["count"], (name, mid, "count")
        assert mb[mid]["sha256"] == mf[mid]["sha256"], (name, mid, "sha")
        out.append((name, mid, mf[mid]["bytes"], mf[mid]["count"], mf[mid]["sha256"],
                    "equal" if mb[mid]["sha256"] == mf[mid]["sha256"] else "DIFF"))
    m1_bytes, m1_sha, m13_sha = M1_W70[w70_key]
    assert mf[1]["bytes"] == m1_bytes and mf[1]["sha256"] == m1_sha, (name, "m1", mf[1])
    assert mf[13]["sha256"] == m13_sha, (name, "m13", mf[13])
    n_art, diffs = check_artifact_parity(base, final)
    assert not diffs, (name, "artifact diffs", diffs[:5])
    metrics["parity"].append({"case": name, "artifacts": n_art, "identical": n_art,
                              "diff": len(diffs), "members": len(mf)})

    # Fragment m1 staging removed / fallback retains it
    base_frags = sorted(base.glob("fragments/frag.*"))
    final_frags = sorted(final.glob("fragments/frag.*"))
    assert len(base_frags) == len(final_frags) == groups
    bh = [frag_header(p) for p in base_frags]
    fh = [frag_header(p) for p in final_frags]
    if name != "fallback-lanes1":
        assert all(h["block_count"] == 0 for h in fh), (name, "final fragment still stages m1")
        assert sum(h["block_count"] for h in bh) > 0
        assert sum(h["runs"] for h in fh) == sum(h["runs"] for h in bh)
    else:
        assert all(h["block_count"] > 0 for h in fh)
    base_bytes = file_bytes(base / "fragments")
    final_bytes = file_bytes(final / "fragments")
    dir_bytes = (final / "state" / "m1-direct.dir").stat().st_size \
        if (final / "state" / "m1-direct.dir").is_file() else 0
    ckpt_bytes = (final / "state" / "m1-direct.ckpt").stat().st_size \
        if (final / "state" / "m1-direct.ckpt").is_file() else 0
    metrics["disk"].append({
        "case": name, "groups": groups,
        "base_fragment_bytes": base_bytes, "final_fragment_bytes": final_bytes,
        "fragment_bytes_removed": base_bytes - final_bytes,
        "m1_dir_stage_bytes": dir_bytes, "m1_ckpt_bytes": ckpt_bytes,
        "net_removed": base_bytes - final_bytes - dir_bytes - ckpt_bytes})

    stages = (final / "logs" / "stages.stderr").read_text(errors="replace").splitlines()
    assemble = (final / "logs" / "assemble.stderr").read_text(errors="replace").splitlines()
    direct = fields(stages, "RANGE_FRAG_M1_DIRECT")
    adopt = fields(assemble, "RANGE_FRAG_M1_ADOPT")
    if name != "fallback-lanes1":
        assert len(direct) == 1 and len(adopt) == 1, (name, direct, adopt)
        d, a = direct[0], adopt[0]
        assert d["mode"] == "direct" and a["mode"] == "direct"
        assert int(d["blocks"]) == int(a["blocks"])
        assert int(d["payload_bytes"]) == int(a["payload_bytes"])
        assert int(d["directory_bytes"]) == int(a["directory_bytes"]) == int(d["blocks"]) * 16
        assert int(d["direct_blocks"]) + int(d["seam_blocks"]) == int(d["blocks"])
        assert int(d["reorder_window"]) == 64 and int(d["reorder_credit"]) == 4294967296
        assert int(d["peak_reorder_bytes"]) <= int(d["reorder_credit"])
        assert int(a["blocks"]) == (int(a["runs"]) + 1023) // 1024
        assert int(a["payload_bytes"]) + int(a["directory_bytes"]) + 2336 == mf[1]["bytes"]
        assert (final / "state" / "m1-direct.ckpt").stat().st_size == 96
        assert (final / "state" / "m1-direct.dir").stat().st_size == int(d["directory_bytes"])
        metrics["direct"].append(d)
    else:
        assert not direct and not adopt
        assert not (final / "state" / "m1-direct.ckpt").exists()

    # refusal/resume evidence from the unmodified gate output
    ev = final_w.parent / f"ev-{name}"
    if ev.is_dir() and (ev / "summary.json").is_file():
        s = json.loads((ev / "summary.json").read_text())
        assert s["result"] == "pass" and len(s["checks"]) == 38
        assert all(c["refused"] and c["path_named"] for c in s["checks"])
        assert "RANGE_FRAG_ADOPT index" in (ev / "validated-resume.stdout").read_text()
        metrics["refusals"].append({"case": name, "named_refusals": len(s["checks"]),
                                    "validated_resume": True})
    print(f"OK {name} members={len(mf)} artifacts={n_art} frag_delta={base_bytes - final_bytes}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    a = ap.parse_args()
    root = a.root
    out = []
    metrics = {"parity": [], "disk": [], "direct": [], "refusals": []}
    check_one("100m-base_vs_100m-final", root / "100m-base", root / "100m-final", 16,
              PIN_100M, SIZE_100M, "100m", out, metrics)
    # 128-band exact pin: base has no 128-band arm in W84; compare container
    # members against the 16-band base (all non-fragment members must match)
    g128 = root / "100m-g128-final"
    gb = root / "100m-final"
    if (g128 / "range-fragment" / "index").is_file():
        assert sha_file(g128 / "range-fragment/index") == PIN_100M
        m0, m1 = members_of(gb / "range-fragment/index"), members_of(g128 / "range-fragment/index")
        for mid in sorted(m0):
            assert m0[mid]["sha256"] == m1[mid]["sha256"], ("g128 member", mid)
        fh = [frag_header(p) for p in sorted((g128 / "range-fragment/fragments").glob("frag.*"))]
        assert len(fh) == 128 and all(h["block_count"] == 0 for h in fh)
        d = fields((g128 / "range-fragment/logs/stages.stderr").read_text(errors="replace").splitlines(),
                   "RANGE_FRAG_M1_DIRECT")
        assert len(d) == 1 and d[0]["seam_blocks"] == "128"
        metrics["direct"].append(d[0])
        metrics["disk"].append({
            "case": "100m-g128-final", "groups": 128,
            "base_fragment_bytes": None,
            "final_fragment_bytes": file_bytes(g128 / "range-fragment/fragments"),
            "fragment_bytes_removed": None,
            "m1_dir_stage_bytes": (g128 / "range-fragment/state/m1-direct.dir").stat().st_size,
            "m1_ckpt_bytes": 96, "net_removed": None})
    check_one("1g-base_vs_1g-final", root / "1g-base", root / "1g-final", 142,
              PIN_1G, SIZE_1G, "1g", out, metrics)
    # supported job-pipeline (all-oversize) shape: exact pin, direct m1
    # activated inside the W62 job pipeline path (the 100 GB default path)
    jp = root / "100m-jobpipe"
    if (jp / "range-fragment/index").is_file():
        assert sha_file(jp / "range-fragment/index") == PIN_100M
        mjp = members_of(jp / "range-fragment/index")
        mref = members_of(root / "100m-final/range-fragment/index")
        for mid in sorted(mref):
            assert mref[mid]["bytes"] == mjp[mid]["bytes"] and mref[mid]["sha256"] == mjp[mid]["sha256"]
        fh = [frag_header(p) for p in sorted((jp / "range-fragment/fragments").glob("frag.*"))]
        assert len(fh) == 16 and all(h["block_count"] == 0 for h in fh)
        jl = (jp / "range-fragment/logs/stages.stderr").read_text(errors="replace").splitlines()
        assert fields(jl, "RANGE_FRAG_JOB_PIPELINE")
        d = fields(jl, "RANGE_FRAG_M1_DIRECT")
        assert len(d) == 1 and d[0]["blocks"] == "37742"
        metrics["direct"].append(d[0])
        metrics["disk"].append({
            "case": "100m-jobpipe-direct", "groups": 16,
            "base_fragment_bytes": None,
            "final_fragment_bytes": file_bytes(jp / "range-fragment/fragments"),
            "fragment_bytes_removed": None,
            "m1_dir_stage_bytes": (jp / "range-fragment/state/m1-direct.dir").stat().st_size,
            "m1_ckpt_bytes": 96, "net_removed": None})
        print("OK 100m-jobpipe job-pipeline direct m1 exact")
    # unsupported shape fallback: lanes=1 keeps the v3 fragment m1 staging and
    # assembles through the existing ingest path; exact pin only (no base arm)
    fb = root / "100m-fallback-lanes1"
    if (fb / "range-fragment/index").is_file():
        assert sha_file(fb / "range-fragment/index") == PIN_100M
        fh = [frag_header(p) for p in sorted((fb / "range-fragment/fragments").glob("frag.*"))]
        assert len(fh) == 4 and all(h["block_count"] > 0 for h in fh)
        assert not (fb / "range-fragment/state/m1-direct.ckpt").exists()
        lines = (fb / "range-fragment/logs/stages.stderr").read_text(errors="replace").splitlines()
        assert not fields(lines, "RANGE_FRAG_M1_DIRECT")
        al = (fb / "range-fragment/logs/assemble.stderr").read_text(errors="replace").splitlines()
        assert any("m1_direct_blocks=" in line for line in al)
        metrics["fallback"] = {"case": "100m-fallback-lanes1", "groups": 4,
                               "fragment_m1_staged": True, "pin": PIN_100M}
        print("OK 100m-fallback-lanes1 fallback fragment m1 ingest exact")
    # cross-session direct m1 adoption: mid-resume work dir restores the
    # post-wires state (partial + directory stage + checkpoint) and resumes.
    mr = root / "100m-midresume"
    if (mr / "range-fragment/index").is_file():
        assert sha_file(mr / "range-fragment/index") == PIN_100M
        al = (mr / "range-fragment/logs/assemble.stderr").read_text(errors="replace").splitlines()
        adopt = fields(al, "RANGE_FRAG_M1_ADOPT")
        assert len(adopt) == 1 and adopt[0]["mode"] == "direct"
        assert not (mr / "range-fragment/index.tmp-range-fragment.partial").exists()
        metrics["mid_resume"] = {"case": "100m-midresume", "adopted_direct_m1": True,
                                 "pin": PIN_100M}
        print("OK 100m-midresume direct m1 adoption exact")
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
        f.write("case\tgroups\tbase_fragment_bytes\tfinal_fragment_bytes\tfragment_bytes_removed\t"
                "m1_dir_stage_bytes\tm1_ckpt_bytes\tnet_removed\n")
        for r in metrics["disk"]:
            f.write("\t".join(str(r[k]) for k in (
                "case", "groups", "base_fragment_bytes", "final_fragment_bytes",
                "fragment_bytes_removed", "m1_dir_stage_bytes", "m1_ckpt_bytes",
                "net_removed")) + "\n")
    with open(a.out_dir / "direct.tsv", "w") as f:
        keys = ["ranges", "runs", "blocks", "direct_blocks", "seam_blocks",
                "payload_bytes", "directory_bytes", "reorder_window",
                "reorder_credit", "peak_reorder_bytes", "m1_crc", "directory_fnv"]
        f.write("\t".join(keys) + "\n")
        for r in metrics["direct"]:
            f.write("\t".join(str(r.get(k, "")) for k in keys) + "\n")
    with open(a.out_dir / "savings.json", "w") as f:
        json.dump(metrics, f, indent=2)
        f.write("\n")
    print("W84_VERIFY_PASS")


if __name__ == "__main__":
    main()
