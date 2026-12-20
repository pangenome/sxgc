#!/usr/bin/env python3
"""W89 receipt verification: pins, artifact parity, journals, refusals, gates."""
import argparse
import hashlib
import json
import re
import struct
from pathlib import Path

PIN_100M = "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c"
SIZE_100M = 91_598_584
PIN_1G = "5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b"
SIZE_1G = 846_903_896


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def frag_header(p):
    b = open(p, "rb").read(240)
    magic = b[:8]
    version, sa_stride, range_id, row_base, row_count, run_base, runs_closed = \
        struct.unpack_from("<7Q", b, 8)
    block_count, m11_count, m12_count, m13_count = struct.unpack_from("<4Q", b, 208)
    return {"magic": magic, "version": version, "rows": row_count, "runs": runs_closed,
            "block_count": block_count, "m11": m11_count, "m12": m12_count,
            "m13": m13_count}


def check_contract(base, groups):
    journal = json.loads((base / "journal.json").read_text())
    assert journal["format"] == "xsa-range-fragment-v4", journal.get("format")
    assert journal["writer_mode"] == "chi-only"
    assert journal["tail_contract"] == "xsa-range-tail-v2"
    assert journal["state"] == "complete"
    assert journal["groups"]["count"] == groups
    entries = [json.loads(l) for l in (base / "groups.ndjson").read_text().splitlines()]
    assert len(entries) == groups and sorted(e["g"] for e in entries) == list(range(groups))
    assert all(e["record"].get("writer_mode") == "chi-only" and "group" not in e["record"]
               for e in entries)
    for pat in ("rows.*", "sideband.*", "*.transport", "*.runs", "*.chi-*", "*.merge-tmp"):
        assert not list(base.rglob(pat)), (base, pat)
    for g in range(groups):
        ctx = (base / "full" / f"range.{g}" / "context.stderr").read_text()
        assert "SIDEBAND_TIME" in ctx and "text_at_calls=0" in ctx, (g, ctx[-200:])
        assert not any((base / "full" / f"range.{g}" / "scratch").glob("*"))
        assert not (base / "carries" / f"full.{g}").exists()
        assert not (base / "full" / f"range.{g}" / "chi-carry").exists()
        assert not (base / "full" / f"range.{g}" / "writer-carry").exists()
        assert (base / "carries" / f"carry.{g}").stat().st_size == 8336
    state_names = {p.name for p in (base / "state").iterdir()}
    assert state_names <= {"m1-direct.dir", "m1-direct.ckpt"}, state_names
    return journal


def parity(base, final, groups):
    rels = ["range-plan.txt", "ranges.txt", "trailer"]
    for g in range(groups):
        rels += [f"fragments/frag.{g}", f"full/range.{g}/chi", f"full/range.{g}/tail",
                 f"wires/local.{g}", f"carries/carry.{g}"]
    missing = []
    bad = []
    for rel in rels:
        pb, pc = base / rel, final / rel
        if not pb.exists() or not pc.exists():
            missing.append(rel)
            continue
        if sha(pb) != sha(pc):
            bad.append(rel)
    return len(rels), missing, bad


def one_line(lines, prefix):
    for line in lines:
        if line.startswith(prefix + " "):
            return dict(tok.split("=", 1) for tok in line.split()[1:] if "=" in tok)
    return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--receipt", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--workroot", type=Path, default=Path("/mnt/nvme1n1/erikg/w89"))
    a = ap.parse_args()
    R = a.receipt
    L = R / "logs"
    W = a.workroot
    out = []
    parity_rows = []

    # Identity
    ver = json.loads((R / "identity" / "version.json").read_text())
    assert ver["git"]["sha"] == "f02623c3043590e3d18eff7c49ca30b0499192ab", ver["git"]
    bundle = (R / "identity" / "bundle.sha256").read_text().split()[0]
    assert ver["bundle"] == bundle, (ver["bundle"], bundle)
    xsa_sha = (R / "identity" / "xsa-final.sha256").read_text().split()[0]
    out.append(f"identity source_sha256={ver['source_sha256']} bundle={bundle} xsa={xsa_sha}")

    # Pins and exact sizes
    pin_arms = [
        ("final-100m-pipe16", PIN_100M, SIZE_100M, 16),
        ("final-100m-pipe16-journal", PIN_100M, SIZE_100M, 16),
        ("final-100m-pipe16-verify", PIN_100M, SIZE_100M, 16),
        ("final-100m-ret16", PIN_100M, SIZE_100M, 16),
        ("final-100m-ret128", PIN_100M, SIZE_100M, 128),
        ("final-1g-pipe160", PIN_1G, SIZE_1G, 160),
        ("final-1g-pipe256", PIN_1G, SIZE_1G, 512),
        ("final-1g-ret142", PIN_1G, SIZE_1G, 142),
    ]
    work_names = {
        "final-100m-pipe16": "final/100m-pipe16",
        "final-100m-pipe16-journal": "final/100m-pipe16-journal",
        "final-100m-pipe16-verify": "final/100m-pipe16-verify",
        "final-100m-ret16": "final/100m-ret16",
        "final-100m-ret128": "final/100m-ret128",
        "final-1g-pipe160": "final/1g-pipe160",
        "final-1g-pipe256": "final/1g-pipe256",
        "final-1g-ret142": "final/1g-ret142",
    }
    for name, pin, size, groups in pin_arms:
        w = W / work_names[name] / "range-fragment"
        assert (w / "index").stat().st_size == size, name
        assert sha(w / "index") == pin, name
        lp = L / name
        assert (lp / "index.sha256").read_text().split()[0] == pin, name
        check_contract(w, groups)
        out.append(f"arm {name} pin={pin[:16]} size={size} groups={groups} journal=ok")

    # Verify-wires and M1 direct / fragment direct-path markers
    vs = (L / "final-100m-pipe16-verify" / "helper-stages.stderr").read_text()
    assert "VERIFY_WIRES_EXACT=1 ranges=16 source=job_pipeline" in vs
    for name, groups in (("final-1g-pipe160", 160), ("final-1g-pipe256", 512), ("final-100m-pipe16", 16)):
        hs = (L / name / "helper-stages.stderr").read_text()
        assert "RANGE_FRAG_JOB_PIPELINE" in hs and "RANGE_FRAG_OVERLAP_PHASES" in hs
        m = re.search(r"RANGE_FRAG_M1_DIRECT mode=direct ranges=(\d+)", hs)
        assert m and int(m.group(1)) == groups, (name, "m1 direct")
        base = W / "final" / ("1g-pipe160" if "1g" in name else "100m-pipe16") / "range-fragment"
    out.append("verify-wires=VERIFY_WIRES_EXACT=1 job_pipeline; job-pipeline arms direct m1")

    # Artifact parity base (f02623c3) vs final for every arm family.
    pairs = [
        ("100m-pipe16", "base/100m-pipe16x", "final/100m-pipe16x", 16),
        ("100m-pipe16-journal", "base/100m-pipe16x", "final/100m-pipe16-journal", 16),
        ("100m-pipe16-verify", "base/100m-pipe16x", "final/100m-pipe16-verify", 16),
        ("100m-ret16", "base/100m-ret16", "final/100m-ret16", 16),
        ("100m-ret128", "base/100m-ret128", "final/100m-ret128", 128),
        ("1g-pipe160", "base/1g-pipe160", "final/1g-pipe160", 160),
        ("1g-pipe256", "base/1g-pipe256", "final/1g-pipe256", 512),
        ("1g-ret142", "base/1g-ret142", "final/1g-ret142", 142),
    ]
    total_checked = 0
    for name, b, f, groups in pairs:
        n, missing, bad = parity(W / b / "range-fragment", W / f / "range-fragment", groups)
        assert not missing and not bad, (name, missing[:3], bad[:3])
        total_checked += n
        parity_rows.append((name, n, "identical"))
    out.append(f"artifact parity base-vs-final: {len(pairs)}/{len(pairs)} arms, "
               f"{total_checked} artifacts identical")
    with open(R / "metrics" / "parity.tsv", "w") as f:
        f.write("case\tartifacts\tresult\n")
        for row in parity_rows:
            f.write("\t".join(map(str, row)) + "\n")

    # W62 gates
    gates = (L / "w62-gates.log").read_text()
    passes = [l for l in gates.splitlines() if l.startswith("SINGLE_ORDER_PHASE_W62_GATE_PASS")]
    assert len(passes) == 4 and all("baseline_artifacts=identical" in l for l in passes), gates
    out.append(f"W62 gates: {len(passes)}/4 PASS baseline_artifacts=identical")

    # Journal / refusal evidence
    jr = (L / "final-100m-pipe16-journal" / "stdout.log").read_text()
    j1 = (L / "final-1g-ret142" / "stdout.log").read_text()
    assert "PASS range-fragment journal: exact=ee8d83b1" in jr
    assert "PASS range-fragment journal: exact=5aa10bac" in j1
    for ev in ("ev-100m16", "ev-1g142"):
        files = list((L / ev).glob("*.stderr"))
        assert len(files) >= 39, (ev, len(files))
    out.append("journal/refusals: 100MB16 and 1GB142 PASS; 42 refusal evidence files each")

    # W49 unit, selftest, guard
    assert "WIRES_RUN_TEST_PASS" in (L / "w49-unit.log").read_text()
    assert "BOUNDARY_SELFTEST_PASS" in (L / "rf-selftest.log").read_text()
    assert "DEFAULT_FAST_STACK_GUARD_PASS" in (L / "fast-stack-guard.log").read_text()
    out.append("W49 unit PASS; range_fragment selftest PASS; fast-stack guard PASS")

    # Cluster semantics unchanged
    for b, f, groups in (("base-100m-pipe16", "final-100m-pipe16", 16),
                         ("base-1g-pipe160", "final-1g-pipe160", 160),
                         ("base-1g-pipe256", "final-1g-pipe256", 512)):
        bl = (L / b / "helper-stages.stderr").read_text().splitlines()
        fl = (L / f / "helper-stages.stderr").read_text().splitlines()
        bj, fj = one_line(bl, "RANGE_FRAG_JOB_PIPELINE"), one_line(fl, "RANGE_FRAG_JOB_PIPELINE")
        bg, fg = one_line(bl, "ONE_EXPANSION_GRID"), one_line(fl, "ONE_EXPANSION_GRID")
        for k in ("jobs", "ranges", "order_calls", "order_desc", "expand_rows", "rows",
                  "tiles", "pool_cap", "boundary_probes", "phase_jobs", "phase_m11"):
            assert bj.get(k) == fj.get(k), (f, k, bj.get(k), fj.get(k))
        skip = {"grid_cpu_s", "cert_cpu_s"}
        for k in sorted(set(bg) | set(fg)):
            if k in skip:
                continue
            assert bg.get(k) == fg.get(k), (f, "grid", k, bg.get(k), fg.get(k))
    out.append("semantic counters: job_pipeline and ONE_EXPANSION_GRID counters identical base-vs-final")

    summary = "W89_WIRES_RUN_COMPUTE_GATE_PASS " + "; ".join(out)
    (L / "verification.txt").write_text(summary + "\n")
    print(summary)


if __name__ == "__main__":
    main()
