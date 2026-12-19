#!/usr/bin/env python3
"""Journaled boundary-fragment range-native mode: exact output + fail-closed resume.

Usage: range_fragment.py XSA [--raw RAW --map MAP --columns DIR]
       (invokes the hidden xsa build --pfp --range-native-internal --range-native-fragments mode)
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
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
    ap.add_argument("--lanes", type=int, default=4)
    ap.add_argument("--target", type=int, default=1_000_000)
    ap.add_argument("--grant", default=str(1 << 30))
    ap.add_argument("--cap", default=str(1 << 30))
    ap.add_argument("--expected-sha", default=PIN_100M)
    ap.add_argument("--expected-size", type=int, default=SIZE_100M)
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--evidence", type=Path)
    ap.add_argument("--timeout", type=int, default=1200,
                    help="fresh-build command timeout in seconds")
    ap.add_argument("--resume-timeout", type=int, default=300,
                    help="resume/refusal command timeout in seconds")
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
                       "path_named": "range-fragment" in p.stderr})
    tmp = None
    if a.work:
        work = a.work
        if not a.reuse and work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True, exist_ok=True)
    else:
        tmp = Path(tempfile.mkdtemp(prefix="xsa-range-fragment-"))
        work = tmp
    common = [xsa, "build", "--pfp", a.raw, "--docs-map", a.docs_map,
              "--range-native-internal", a.columns,
              "--range-native-work", work, "--range-native-fragments",
              "--range-native-groups", str(a.groups),
              "--range-native-workers", str(a.workers),
              "--range-native-expand-lanes", str(a.lanes),
              "--range-native-target", str(a.target),
              "--range-native-grant", str(a.grant), "--range-native-cap", str(a.cap)]
    if not a.reuse:
        cmd = [*common, "--expected-sha", a.expected_sha,
               "--expected-size", str(a.expected_size)]
        p = sp.run([str(x) for x in cmd], capture_output=True, text=True, timeout=a.timeout)
        assert p.returncode == 0, p.stderr[-8000:]
        assert "RANGE_FRAG_DONE" in p.stdout, p.stdout[-2000:]
        if evidence:
            (evidence / "fresh.stderr").write_text(p.stderr)
        summary, = [line for line in p.stderr.splitlines()
                    if line.startswith("RANGE_FRAG_COORDINATOR ")]
        fields = dict(tok.split("=", 1) for tok in summary.split()[1:])
        for key in ("helper_ran", "helper_exit_s", "group_hash_wall_s", "group_hash_workers",
                    "journal_writes", "journal_bytes", "journal_json_writes",
                    "journal_json_bytes", "group_log_writes", "group_log_bytes",
                    "fold_wall_s", "assemble_wall_s", "hash_wall_s", "post_helper_tail_s"):
            assert key in fields, (key, summary)
        assert fields["helper_ran"] == "1", summary
        assert int(fields["group_hash_workers"]) >= 1, summary
        assert int(fields["group_hash_files"]) == a.groups * 3, summary
        assert int(fields["group_hash_bytes"]) > 0, summary
        assert int(fields["group_hash_batches"]) == (a.groups + 31) // 32, summary
        assert int(fields["journal_json_writes"]) == 5, summary
        assert int(fields["group_log_writes"]) == (a.groups + 31) // 32, summary
        assert int(fields["journal_writes"]) == 5 + (a.groups + 31) // 32, summary
        assert int(fields["journal_bytes"]) > int(fields["journal_json_bytes"]) > 0, summary
        assert float(fields["post_helper_tail_s"]) >= float(fields["group_hash_wall_s"]) > 0.0, summary
    base = work / "range-fragment"
    journal = base / "journal.json"
    groups_log = base / "groups.ndjson"
    assert journal.is_file(), journal
    assert groups_log.is_file(), groups_log
    index = base / "index"
    assert index.stat().st_size == a.expected_size
    assert sha(index) == a.expected_sha
    for g in range(a.groups):
        ctx = (base / "full" / f"range.{g}" / "context.stderr").read_text()
        assert "SIDEBAND_TIME" in ctx and "text_at_calls=0" in ctx, (g, ctx[-2000:])
    stages_log = base / "logs" / "stages.stderr"
    if not a.reuse:
        assert stages_log.is_file(), stages_log
        stages_text = stages_log.read_text()
        route_builds = stages_text.count("RANGE_FRAG_ROUTE_BUILD builds=1")
        assert route_builds == 1, f"expected one Route build, saw {route_builds}"
        assert stages_text.count("RANGE_FRAG_ROUTE_PHASES view_s=") == 1
        for token in ("PFP_VIEW_PHASES ", "PFP_RADIX_PHASES ",
                      "RANGE_FRAG_PLAN_PHASES ", "RANGE_FRAG_SESSION_PHASES "):
            assert token in stages_text, token
        view_line, = [s for s in stages_text.splitlines()
                      if s.startswith("PFP_VIEW_PHASES ")]
        view = dict(tok.split("=", 1) for tok in view_line.split()[1:])
        scratch_line, = [s for s in stages_text.splitlines()
                         if s.startswith("PFP_VIEW_SCRATCH ")]
        scratch = dict(tok.split("=", 1) for tok in scratch_line.split()[1:])
        assert 0.0 <= float(view["scatter_s"]) <= float(view["total_s"]), view
        assert int(view["scratch_bytes"]) == int(scratch["scratch_bytes"])
        assert int(view["scratch_peak_bytes"]) == int(scratch["peak_bytes"])
        for key in ("vocab_open_s", "columns_open_s", "census_s", "scatter_s",
                    "aligned_open_s", "plcp_s", "rmq_s", "total_s", "rchar", "wchar"):
            assert key in view, (key, view)
        plan_ph, = [line for line in stages_text.splitlines()
                    if line.startswith("RANGE_FRAG_PLAN_PHASES ")]
        plan_fields = dict(tok.split("=", 1) for tok in plan_ph.split()[1:])
        for key in ("parallel_workers", "parallel_probes", "max_in_flight"):
            assert key in plan_fields, (key, plan_ph)
        if int(plan_fields["edge_peeks"]) > 0:
            assert int(plan_fields["parallel_workers"]) == min(a.workers, int(plan_fields["edge_peeks"])), plan_ph
            assert int(plan_fields["parallel_probes"]) == int(plan_fields["edge_peeks"]), plan_ph
            assert 1 <= int(plan_fields["max_in_flight"]) <= int(plan_fields["parallel_workers"]), plan_ph
        assemble_log = (base / "logs" / "assemble.stderr").read_text()
        for token in ("BOUNDARY_CONCAT_PROFILE", "BOUNDARY_ASSEMBLE_PROFILE",
                      "CONTAINER_PROFILE", "XSA_CHI_UNION_SORTED",
                      "BOUNDARY_FULL_M5", "BOUNDARY_FULL_CONTAINER_WRITTEN"):
            assert token in assemble_log, (token, assemble_log[-2000:])
        assert "RANGE_FRAG_ASSEMBLE_HASH" in p.stderr and "hash_wall_s=" in p.stderr, p.stderr[-2000:]
    stage_log_saved = stages_log.read_bytes() if stages_log.is_file() else None
    resume_common = [*common, "--range-native-resume",
                     "--expected-sha", a.expected_sha,
                     "--expected-size", str(a.expected_size)]

    def resume(ok=False, extra=()):
        p = sp.run([str(x) for x in [*resume_common, *extra]],
                   capture_output=True, text=True, timeout=a.resume_timeout)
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
        assert not any("row" in n.lower() and n not in {"range-fragment"} for n in names), names

    plan = base / "range-plan.txt"
    wires = [base / "wires" / f"local.{g}" for g in range(a.groups)]
    carries = [base / "carries" / f"carry.{g}" for g in range(a.groups)]
    ranges = base / "ranges.txt"
    frags = [base / "fragments" / f"frag.{g}" for g in range(a.groups)]
    chis = [base / "full" / f"range.{g}" / "chi" for g in range(a.groups)]
    tails = [base / "full" / f"range.{g}" / "tail" for g in range(a.groups)]
    assert not list(base.glob("full/range.*/group")), "chi-only writer produced a group container"
    journal_data = json.loads(journal.read_text())
    assert journal_data.get("format") == "xsa-range-fragment-v4", journal_data.get("format")
    assert journal_data.get("writer_mode") == "chi-only", journal_data.get("writer_mode")
    assert journal_data.get("tail_contract") == "xsa-range-tail-v2", journal_data.get("tail_contract")
    assert journal_data.get("groups", {}).get("count") == a.groups, journal_data.get("groups")
    assert "full_carries" not in journal_data.get("wires", {}), "Wires journal still records full carries"
    for g in range(a.groups):
        for rel in (base / "carries" / f"full.{g}",
                    base / "full" / f"range.{g}" / "chi-carry",
                    base / "full" / f"range.{g}" / "writer-carry"):
            assert not rel.exists(), f"cumulative/duplicate carry artifact present: {rel}"
        assert not list((base / "full" / f"range.{g}" / "scratch").glob("*")), \
            f"range {g} scratch not clean"
    assert all(p.stat().st_size == 8336 for p in carries), "compact per-band carry size changed"
    log_entries = [json.loads(line) for line in groups_log.read_text().splitlines()]
    assert len(log_entries) == a.groups, len(log_entries)
    assert sorted(e["g"] for e in log_entries) == list(range(a.groups))
    assert all(e["record"].get("writer_mode") == "chi-only" and "group" not in e["record"]
               for e in log_entries), log_entries[:2]
    # Every private range tail is the compact v2 contract: magic, m20 partial and
    # the shared document-map identity. The full m15 member is encoded once in
    # the fold/trailer, never repeated per range.
    n_text = a.raw.stat().st_size
    identities = set()
    tail_m20 = []
    for t in tails:
        b = t.read_bytes()
        assert b[:8] == b"XSAFRGT2", (t, b[:8])
        m20, = struct.unpack_from("<Q", b, 8)
        assert len(b) == 16 + m20 + 48, (t, len(b), m20)
        docs, text_len = struct.unpack_from("<QQ", b, 16 + m20)
        assert docs > 0 and text_len == n_text, (t, docs, text_len, n_text)
        identities.add((docs, text_len, b[16 + m20 + 16:16 + m20 + 48]))
        tail_m20.append(b[16:16 + m20])
    assert len(identities) == 1, "range tails disagree on the shared document-map identity"
    assert len(set(tail_m20)) == a.groups, "range m20 partials are not distinct"

    def refused_named(p, needle):
        err = p.stderr
        assert "range-fragment resume refused" in err, err[-4000:]
        low = err.lower()
        for n in needle:
            assert n.lower() in low, (n, err[-4000:])
        check_no_rows()
        if stage_log_saved is not None:
            assert stages_log.read_bytes() == stage_log_saved, "producer session ran on refusal"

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

    saved = plan.read_bytes()
    for label, data, needle in [
        ("corrupt", bytes([saved[0] ^ 1]) + saved[1:], "sha"),
        ("truncated", saved[: len(saved) // 2], "size"),
        ("trailing", saved + b"junk", "size"),
    ]:
        def check(p, path, needle=needle):
            record("plan-" + label, p)
            refused_named(p, ["range-plan.txt", needle])
        mutate_restore(plan, data, check)
    saved_plan = plan.read_bytes()
    plan.unlink()
    p = resume()
    record("plan-missing", p)
    refused_named(p, ["range-plan.txt"])
    plan.write_bytes(saved_plan)

    for g in (0, a.groups // 2, a.groups - 1):
        wire = wires[g]
        saved_w = wire.read_bytes()
        mutate_restore(wire, bytes([saved_w[0] ^ 1]) + saved_w[1:],
                       lambda p, path, g=g: (record(f"wires-{g}-corrupt", p),
                                             refused_named(p, ["Wires", f"local.{g}"]))[1])
        mutate_restore(wire, saved_w[:100],
                       lambda p, path, g=g: (record(f"wires-{g}-truncated", p),
                                             refused_named(p, ["Wires", f"local.{g}"]))[1])
        wire.unlink()
        p = resume()
        record(f"wires-{g}-missing", p)
        refused_named(p, ["Wires", f"local.{g}"])
        wire.write_bytes(saved_w)

    for g in (0, a.groups - 1):
        carry = carries[g]
        saved_c = carry.read_bytes()
        mutate_restore(carry, bytes([saved_c[0] ^ 1]) + saved_c[1:],
                       lambda p, path, g=g: (record(f"carry-{g}-corrupt", p),
                                             refused_named(p, ["Wires", f"carry.{g}"]))[1])

    ranges_saved = ranges.read_bytes()
    mutate_restore(ranges, bytes([ranges_saved[0] ^ 1]) + ranges_saved[1:],
                   lambda p, path: (record("ranges-corrupt", p),
                                    refused_named(p, ["Wires ranges"]))[1])

    victim = frags[-1]
    saved_frag = victim.read_bytes()
    victim.write_bytes(bytes([saved_frag[0] ^ 1]) + saved_frag[1:])
    p = resume()
    record("group-fragment-corrupt", p)
    refused_named(p, [f"group {a.groups - 1} fragment", victim.name])
    assert victim.read_bytes() != saved_frag, "corrupt fragment was silently rebuilt"
    victim.write_bytes(saved_frag)
    victim.unlink()
    p = resume()
    record("group-fragment-missing", p)
    refused_named(p, [f"group {a.groups - 1} fragment", victim.name])
    victim.write_bytes(saved_frag)

    victim = chis[-1]
    saved_chi = victim.read_bytes()
    victim.write_bytes(bytes([saved_chi[0] ^ 1]) + saved_chi[1:])
    p = resume()
    record("group-chi-corrupt", p)
    refused_named(p, [f"group {a.groups - 1} chi", victim.name])
    assert victim.read_bytes() != saved_chi, "corrupt chi was silently rebuilt"
    victim.write_bytes(saved_chi)

    victim = tails[-1]
    saved_tail = victim.read_bytes()
    mutate_restore(victim, b"XSAFRGT1" + saved_tail[8:],
                   lambda p, path: (record("group-tail-contract", p),
                                    refused_named(p, [f"group {a.groups - 1} tail", "contract",
                                                      "xsa-range-tail-v2"]))[1])

    journal_saved = journal.read_bytes()
    changed = json.loads(journal_saved)
    changed["writer_mode"] = "full"
    journal.write_text(json.dumps(changed, indent=2))
    p = resume()
    record("journal-writer-mode-changed", p)
    refused_named(p, ["writer_mode", "full"])
    changed = json.loads(journal_saved)
    del changed["writer_mode"]
    journal.write_text(json.dumps(changed, indent=2))
    p = resume()
    record("journal-writer-mode-missing", p)
    refused_named(p, ["writer_mode", "missing"])
    changed = json.loads(journal_saved)
    changed["tail_contract"] = "xsa-range-tail-v1"
    journal.write_text(json.dumps(changed, indent=2))
    p = resume()
    record("journal-tail-contract-changed", p)
    refused_named(p, ["tail_contract", "xsa-range-tail-v1"])
    changed = json.loads(journal_saved)
    del changed["tail_contract"]
    journal.write_text(json.dumps(changed, indent=2))
    p = resume()
    record("journal-tail-contract-missing", p)
    refused_named(p, ["tail_contract", "missing"])
    journal.write_bytes(journal_saved)

    log_saved = groups_log.read_bytes()
    log_lines = log_saved.splitlines(keepends=True)
    entry = json.loads(log_lines[-1])
    entry["record"]["writer_mode"] = "full"
    mutate_restore(groups_log, b"".join(log_lines[:-1]) +
                   (json.dumps(entry, separators=(",", ":")) + "\n").encode(),
                   lambda p, path: (record("writer-mode-changed", p),
                                    refused_named(p, ["writer_mode",
                                                      f"group {a.groups - 1}"]))[1])

    trailer = base / "trailer"
    trailer_saved = trailer.read_bytes()
    mutate_restore(trailer, bytes([trailer_saved[0] ^ 1]) + trailer_saved[1:],
                   lambda p, path: (record("trailer-corrupt", p),
                                    refused_named(p, ["trailer"]))[1])
    trail_bad = trailer_saved[: len(trailer_saved) // 2]
    mutate_restore(trailer, trail_bad,
                   lambda p, path: (record("trailer-truncated", p),
                                    refused_named(p, ["trailer"]))[1])
    trailer.unlink()
    p = resume()
    record("trailer-missing", p)
    refused_named(p, ["trailer"])
    trailer.write_bytes(trailer_saved)

    index_saved = index.read_bytes()
    index.write_bytes(bytes([index_saved[0] ^ 1]) + index_saved[1:])
    p = resume()
    record("index-corrupt", p)
    refused_named(p, ["index", "sha"])
    index.write_bytes(index_saved)
    index.unlink()
    p = resume()
    record("index-missing", p)
    refused_named(p, ["index"])
    index.write_bytes(index_saved)
    check_no_rows()

    j_saved = journal.read_bytes()
    journal.write_bytes(j_saved[: len(j_saved) // 2])
    p = resume()
    record("journal-truncated", p)
    refused_named(p, ["journal"])
    journal.write_bytes(j_saved)
    check_no_rows()

    j_value = json.loads(j_saved)
    j_value["format"] = "xsa-range-fragment-v1"
    mutate_restore(journal, json.dumps(j_value).encode(),
                   lambda p, path: (record("journal-v1", p),
                                    refused_named(p, ["journal format", "v1", "incompatible"]))[1])
    j_value = json.loads(j_saved)
    j_value["format"] = "xsa-range-fragment-v2"
    mutate_restore(journal, json.dumps(j_value).encode(),
                   lambda p, path: (record("journal-v2", p),
                                    refused_named(p, ["journal format", "v2", "incompatible"]))[1])
    j_value = json.loads(j_saved)
    j_value["format"] = "xsa-range-fragment-v3"
    mutate_restore(journal, json.dumps(j_value).encode(),
                   lambda p, path: (record("journal-v3", p),
                                    refused_named(p, ["journal format", "v3", "incompatible"]))[1])

    saved_log = groups_log.read_bytes()
    mutate_restore(groups_log, bytes([saved_log[0] ^ 1]) + saved_log[1:],
                   lambda p, path: (record("groups-log-corrupt", p),
                                    refused_named(p, ["groups log", groups_log.name]))[1])
    mutate_restore(groups_log, saved_log[: len(saved_log) // 2],
                   lambda p, path: (record("groups-log-truncated", p),
                                    refused_named(p, ["groups log", groups_log.name]))[1])
    log_lines = saved_log.splitlines(keepends=True)
    mutate_restore(groups_log, b"".join(log_lines[:-1]),
                   lambda p, path: (record("groups-log-unrecorded", p),
                                    refused_named(p, ["groups log", "committed"]))[1])
    groups_log.unlink()
    p = resume()
    record("groups-log-missing", p)
    refused_named(p, ["groups log", "missing"])
    groups_log.write_bytes(saved_log)
    check_no_rows()

    before = {p: (p.stat().st_mtime_ns, sha(p))
              for p in [plan, ranges, *wires, *carries, *frags, *chis, *tails,
                        base / "trailer", journal, groups_log]}
    if stages_log.is_file():
        before[stages_log] = (stages_log.stat().st_mtime_ns, sha(stages_log))
    p = resume(ok=True)
    if evidence:
        (evidence / "validated-resume.stdout").write_text(p.stdout)
        (evidence / "validated-resume.stderr").write_text(p.stderr)
    assert "RANGE_FRAG_ADOPT index" in p.stdout, p.stdout[-3000:]
    after = {p: (p.stat().st_mtime_ns, sha(p))
             for p in [plan, ranges, *wires, *carries, *frags, *chis, *tails,
                       base / "trailer", journal, groups_log]}
    if stages_log.is_file():
        after[stages_log] = (stages_log.stat().st_mtime_ns, sha(stages_log))
    assert before == after, "resume rewrote validated artifacts"
    assert sha(index) == a.expected_sha
    check_no_rows()

    # The range-tail contract is versioned at the fold boundary: a legacy v1
    # tail built from the same m20 partials plus the single m15 block still
    # folds to the identical trailer without --map; with --map it is refused by
    # name, and a v2 tail without --map is refused by name.
    trailer_bytes = (base / "trailer").read_bytes()
    merged_len, = struct.unpack_from("<Q", trailer_bytes, 0)
    map_block = trailer_bytes[8 + merged_len:]
    m15_docs, m15_len = struct.unpack_from("<QQ", map_block, 0)
    assert m15_docs > 0 and len(map_block) == 16 + m15_len
    fold_dir = Path(tempfile.mkdtemp(prefix="xsa-range-fold-contract-"))
    try:
        legacy_tails = []
        for g, m20 in enumerate(tail_m20):
            legacy = fold_dir / f"legacy.{g}"
            legacy.write_bytes(struct.pack("<Q", len(m20)) + m20 + map_block)
            legacy_tails.append(legacy)
        legacy_trailer = fold_dir / "legacy.trailer"
        p = sp.run([str(xsa), "range-fold", str(legacy_trailer), *map(str, legacy_tails)],
                   capture_output=True, text=True, timeout=120)
        assert p.returncode == 0, p.stderr[-4000:]
        assert sha(legacy_trailer) == sha(base / "trailer"), "legacy fold differs from v2 fold"
        p = sp.run([str(xsa), "range-fold", "--map", str(a.docs_map), "--text-len", str(n_text),
                    str(fold_dir / "refused.trailer"), str(legacy_tails[0])],
                   capture_output=True, text=True, timeout=120)
        assert p.returncode != 0, "legacy tail accepted under the v2 contract"
        assert "RANGE_FOLD_REFUSED" in p.stderr and "tail_contract_not_v2" in p.stderr, p.stderr
        assert "xsa-range-tail-v2" in p.stderr, p.stderr
        p = sp.run([str(xsa), "range-fold", str(fold_dir / "refused2.trailer"), str(tails[0])],
                   capture_output=True, text=True, timeout=120)
        assert p.returncode != 0, "v2 tail folded without the shared map"
        assert "tail_contract_v2_requires_map" in p.stderr, p.stderr
    finally:
        shutil.rmtree(fold_dir, ignore_errors=True)
    check_no_rows()
    if evidence:
        (evidence / "summary.json").write_text(json.dumps({
            "result": "pass", "expected_sha256": a.expected_sha,
            "expected_bytes": a.expected_size, "groups": a.groups,
            "checks": checks}, indent=2) + "\n")
    print(f"PASS range-fragment journal: exact={a.expected_sha} groups={a.groups} refusals=plan/Wires/groups/chi/writer-mode/journal/group-log")
    if tmp:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
