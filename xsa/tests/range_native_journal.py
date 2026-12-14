#!/usr/bin/env python3
"""Journaled range-native mode: exact output + fail-closed resume tests.

Usage: range_native_journal.py XSA [--raw RAW --map MAP --columns DIR]
       (the test invokes the hidden xsa build --pfp --range-native-internal mode)
       [--work DIR] [--groups 4] [--workers 8] [--grant 1G] [--cap 1G]
       [--expected-sha HEX --expected-size N] [--reuse]

With --reuse the work directory must already contain a complete range-native
journal; the test only exercises corruption refusal and validated adoption.
Without --reuse it first runs the compiled xsa/C++ mode (no Python producer).
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess as sp
import tempfile

PIN_100M = "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c"
SIZE_100M = 91_598_584
DEFAULT_INPUTS = "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs"
DEFAULT_COLUMNS = "/tmp/range-summary-100m/columns"


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xsa", type=Path)
    ap.add_argument("--raw", type=Path, default=Path(DEFAULT_INPUTS) / "raw")
    ap.add_argument("--map", dest="docs_map", type=Path, default=Path(DEFAULT_INPUTS) / "map")
    ap.add_argument("--columns", type=Path, default=Path(DEFAULT_COLUMNS))
    ap.add_argument("--work", type=Path)
    ap.add_argument("--groups", type=int, default=4)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--grant", default=str(1 << 30))
    ap.add_argument("--cap", default=str(1 << 30))
    ap.add_argument("--expected-sha", default=PIN_100M)
    ap.add_argument("--expected-size", type=int, default=SIZE_100M)
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--evidence", type=Path, help="write each refusal's stderr and a summary here")
    a = ap.parse_args()
    xsa = a.xsa.resolve()
    assert xsa.is_file(), xsa
    evidence = a.evidence
    if evidence:
        if evidence.exists():
            shutil.rmtree(evidence)
        evidence.mkdir(parents=True)
    checks = []
    def record(name, p):
        if evidence:
            (evidence / (name + ".stderr")).write_text(p.stderr)
        checks.append({"check": name, "refused": p.returncode != 0,
                       "path_named": "range-native" in p.stderr})
    tmp = None
    if a.work:
        work = a.work
        if not a.reuse and work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True, exist_ok=True)
    else:
        tmp = Path(tempfile.mkdtemp(prefix="xsa-range-native-journal-"))
        work = tmp
    if not a.reuse:
        cmd = [xsa, "build", "--pfp", a.raw, "--docs-map", a.docs_map,
               "--range-native-internal", a.columns,
               "--range-native-work", work, "--range-native-groups", str(a.groups),
               "--range-native-workers", str(a.workers),
               "--range-native-grant", str(a.grant), "--range-native-cap", str(a.cap),
               "--expected-sha", a.expected_sha, "--expected-size", str(a.expected_size)]
        p = sp.run([str(x) for x in cmd], capture_output=True, text=True, timeout=3600)
        assert p.returncode == 0, p.stderr[-8000:]
        assert "RANGE_NATIVE_DONE" in p.stdout, p.stdout[-2000:]
    base = work / "range-native"
    journal = base / "journal.json"
    assert journal.is_file(), journal
    index = base / "index"
    assert index.stat().st_size == a.expected_size
    assert sha(index) == a.expected_sha

    common = [xsa, "build", "--pfp", a.raw, "--docs-map", a.docs_map,
              "--range-native-internal", a.columns,
              "--range-native-work", work, "--range-native-resume",
              "--range-native-groups", str(a.groups),
              "--range-native-workers", str(a.workers),
              "--range-native-grant", str(a.grant), "--range-native-cap", str(a.cap),
              "--expected-sha", a.expected_sha, "--expected-size", str(a.expected_size)]

    def resume(ok=False, extra=()):
        p = sp.run([str(x) for x in [*common, *extra]], capture_output=True, text=True, timeout=600)
        if ok:
            assert p.returncode == 0, p.stderr[-8000:]
        else:
            assert p.returncode != 0, (p.stdout[-2000:], p.stderr[-2000:])
        return p

    def check_no_rows():
        assert not list(work.rglob("rows.*")), "row spool appeared"
        assert not list(work.rglob("sideband.*")), "sideband appeared"
        assert not list(work.rglob("*.transport")), "transport appeared"
        assert not list(work.rglob("*.runs")), "runs appeared"
        names = {p.name for p in work.rglob("*") if p.is_file()}
        assert not any("row" in n.lower() and n not in {"range-native"} for n in names), names

    plan = base / "range-plan.bin"
    wires = [base / "wires" / f"summary.{g}" for g in range(a.groups)]
    groups = [base / f"final-{g}" / "group" for g in range(a.groups)]

    def refused_named(p, path, kind):
        err = p.stderr
        assert "resume refused" in err, err[-4000:]
        assert kind in err and path.name in err, err[-4000:]
        check_no_rows()

    def mutate_restore(path, data, check, restore=True):
        saved = path.read_bytes()
        try:
            path.write_bytes(data)
            p = resume()
            check(p, path)
            if restore:
                assert path.read_bytes() == data, f"{path} was silently rebuilt"
        finally:
            if restore:
                path.write_bytes(saved)

    # Plan: corrupt magic, truncation and trailing bytes are all refused by
    # name before any Wires/group work is adopted.
    saved = plan.read_bytes()
    for label, data, needle in [
        ("corrupt", bytes([saved[0] ^ 1]) + saved[1:], "sha"),
        ("truncated", saved[: len(saved) // 2], "size"),
        ("trailing", saved + b"junk", "size"),
    ]:
        def check(p, path, needle=needle, label=label):
            record("plan-" + label, p)
            err = p.stderr
            assert "range-native resume refused" in err, err[-4000:]
            assert "range-plan.bin" in err, err[-4000:]
            assert needle.lower() in err.lower(), (label, err[-4000:])
            check_no_rows()
        mutate_restore(plan, data, check)
        assert plan.read_bytes() == saved
    saved_plan = plan.read_bytes()
    plan.unlink()
    p = resume()
    record("plan-missing", p)
    assert "range-plan.bin" in p.stderr and "resume refused" in p.stderr, p.stderr[-4000:]
    check_no_rows()
    plan.write_bytes(saved_plan)

    # Wires: every byte is covered by the journal.  A corrupt or truncated
    # Wires is refused, never regenerated or replayed from rows.
    saved = {p: p.read_bytes() for p in wires}
    for g in (0, a.groups // 2, a.groups - 1):
        wire = wires[g]
        mutate_restore(wire, bytes([saved[wire][0] ^ 1]) + saved[wire][1:],
                       lambda p, path, g=g: (record(f"wires-{g}-corrupt", p), refused_named(p, path, "Wires"))[1])
        mutate_restore(wire, saved[wire][:100],
                       lambda p, path, g=g: (record(f"wires-{g}-truncated", p), refused_named(p, path, "Wires"))[1])
        wire.unlink()
        p = resume()
        record(f"wires-{g}-missing", p)
        assert "Wires" in p.stderr and wire.name in p.stderr, p.stderr[-4000:]
        wire.write_bytes(saved[wire])
        assert wire.read_bytes() == saved[wire]
        check_no_rows()

    # A journaled group fragment is likewise re-hashed before adoption.
    victim = groups[-1]
    saved_group = victim.read_bytes()
    victim.write_bytes(bytes([saved_group[0] ^ 1]) + saved_group[1:])
    p = resume()
    record("group-corrupt", p)
    assert "group" in p.stderr and "final-%d" % (a.groups - 1) in p.stderr and "refused" in p.stderr, p.stderr[-4000:]
    assert victim.read_bytes() != saved_group, "corrupt group was silently rebuilt"
    victim.write_bytes(saved_group)
    victim.unlink()
    p = resume()
    record("group-missing", p)
    assert "group" in p.stderr and "final-%d" % (a.groups - 1) in p.stderr, p.stderr[-4000:]
    victim.write_bytes(saved_group)
    check_no_rows()

    # Truncated journal itself is named, not ignored and reinitialized.
    j_saved = journal.read_bytes()
    journal.write_bytes(j_saved[: len(j_saved) // 2])
    p = resume()
    record("journal-truncated", p)
    assert "journal" in p.stderr and "resume refused" in p.stderr, p.stderr[-4000:]
    journal.write_bytes(j_saved)
    check_no_rows()

    # Positive control: the fully validated work is adopted, no producer stage
    # reruns, and the canonical container remains exact.
    before = {p: (p.stat().st_mtime_ns, sha(p)) for p in [*wires, *groups]}
    p = resume(ok=True)
    if evidence:
        (evidence / "validated-resume.stdout").write_text(p.stdout)
        (evidence / "validated-resume.stderr").write_text(p.stderr)
    assert "RANGE_NATIVE_ADOPT index" in p.stdout, p.stdout[-3000:]
    after = {p: (p.stat().st_mtime_ns, sha(p)) for p in [*wires, *groups]}
    assert before == after, "resume rewrote validated Wires/groups"
    assert sha(index) == a.expected_sha
    check_no_rows()
    if evidence:
        (evidence / "summary.json").write_text(__import__("json").dumps({
            "result": "pass", "expected_sha256": a.expected_sha,
            "expected_bytes": a.expected_size, "groups": a.groups,
            "checks": checks}, indent=2) + "\n")
    print(f"PASS range-native journal: exact={a.expected_sha} groups={a.groups} refusals=plan/Wires/groups/journal")
    if tmp:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
