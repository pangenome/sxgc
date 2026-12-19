#!/usr/bin/env python3
"""W72 compact carry ledger (unconditional default) gate check.

Validates a baseline default work tree and a W72 default work tree:
  * exact index pin/size, journal v4 / chi-only / tail-v2 / chi-only group log;
  * the new default emits NO cumulative/duplicate full.<g>, chi-carry or
    writer-carry, leaves no scratch files, and keeps one compact 8,336-byte
    per-band carry (carries/carry.<g>);
  * every non-carry artifact is byte-identical between baseline and W72;
  * REPAIR_LEDGER reports mode=compact, policy=compact-chi-only, prefix cap
    2^32, local cap 1,048,576, and bounded ledger bytes;
  * ROWLEDG1 v1/v2 version and cap refusals, legacy ROWGRP01 v2 cap and
    mixed carry-in refusals, and a positive 9,564,613-repair ROWLEDG1 v2
    cursor through the chi-only writer.
"""
import argparse, hashlib, json, os, pathlib, shutil, struct, subprocess as sp, tempfile

LEG_MAGIC = 0x3130505247574F52  # ROWGRP01 v2
LED_MAGIC = 0x314744454C574F52  # ROWLEDG1 v1/v2
XSB_MAGIC = b"XSBCARR1"
LEGACY_CAP = 1 << 20
COMPACT_PREFIX_CAP = 1 << 32
LEDGER_VERSIONS = {1: (LEGACY_CAP, LEGACY_CAP), 2: (COMPACT_PREFIX_CAP, LEGACY_CAP)}
FNV_OFFSET = 1469598103934665603
FNV_PRIME = 1099511628211
GROUP_FILE_KINDS = ("fragment", "chi", "tail")


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:])


def parse_prefix(lines, prefix):
    return [fields(line) for line in lines if line.startswith(prefix + " ")]


def find_base(path):
    path = pathlib.Path(path)
    return path / "range-fragment" if (path / "range-fragment").is_dir() else path


def check_journal(base, groups, label, w72=False):
    journal = json.loads((base / "journal.json").read_text())
    assert journal.get("format") == "xsa-range-fragment-v4", (label, journal.get("format"))
    assert journal.get("writer_mode") == "chi-only", (label, journal.get("writer_mode"))
    assert journal.get("tail_contract") == "xsa-range-tail-v2", (label, journal.get("tail_contract"))
    assert journal.get("groups", {}).get("count") == groups, (label, journal.get("groups"))
    entries = [json.loads(line) for line in (base / "groups.ndjson").read_text().splitlines()]
    assert len(entries) == groups and sorted(e["g"] for e in entries) == list(range(groups)), label
    assert all(e["record"].get("writer_mode") == "chi-only" and "group" not in e["record"]
               for e in entries), (label, entries[:1])
    if w72:
        assert all("chi_carry" not in e["record"] for e in entries), (label, "chi_carry recorded")
    assert not list(base.glob("full/range.*/group")), f"{label}: group artifact"
    for pat in ("rows.*", "sideband.*", "*.transport", "*.runs", "*.chi-*", "*.merge-tmp"):
        bad = list(base.rglob(pat))
        assert not bad, f"{label}: forbidden scratch {pat}: {bad[:3]}"
    return journal


def artifacts(base, groups):
    out = []
    for g in range(groups):
        out += [f"fragments/frag.{g}", f"full/range.{g}/chi", f"full/range.{g}/tail",
                f"wires/local.{g}", f"carries/carry.{g}"]
    out += ["trailer", "index"]
    return out


def carry_sizes(base, groups):
    s = {"carry": 0, "full": 0, "chi_carry": 0, "writer_carry": 0}
    for g in range(groups):
        s["carry"] += (base / "carries" / f"carry.{g}").stat().st_size
        for key, rel in (("full", base / "carries" / f"full.{g}"),
                         ("chi_carry", base / "full" / f"range.{g}" / "chi-carry"),
                         ("writer_carry", base / "full" / f"range.{g}" / "writer-carry")):
            p = rel if isinstance(rel, pathlib.Path) else pathlib.Path(rel)
            if p.exists():
                s[key] += p.stat().st_size
    return s


def fnv_bytes(h, data):
    for byte in data:
        h ^= byte
        h = (h * FNV_PRIME) & 0xffffffffffffffff
    return h


def parse_compact_carry_disk(path):
    b = pathlib.Path(path).read_bytes()
    assert len(b) == 8336, (path, "compact carry size", len(b))
    assert b[:8] == XSB_MAGIC, (path, "compact carry magic", b[:8])
    words = struct.unpack("<1041Q", b[8:])
    assert words[0] == 1, (path, "compact carry version", words[0])
    stored = words[-1]
    data = bytearray(b)
    data[-8:] = b"\0" * 8
    h = fnv_bytes(FNV_OFFSET, data)
    assert h == stored, (path, "compact carry checksum", hex(stored), hex(h))
    return {"range_id": words[1], "row_base": words[2], "row_count": words[3]}


def parse_carry(path):
    b = pathlib.Path(path).read_bytes()
    assert len(b) % 8 == 0, (path, len(b))
    w = struct.unpack("<%dQ" % (len(b) // 8), b)
    magic = w[0]
    if magic == LEG_MAGIC:
        fixes_n = w[19]
        assert len(w) == 21 + 2048 + 4 * fixes_n, (path, "legacy length", len(w), fixes_n)
        scalars = w[2:19] + (w[20],)
        arrays = w[21:21 + 2048]
        fixes = [list(w[21 + 2048 + 4 * i:21 + 2048 + 4 * i + 4]) for i in range(fixes_n)]
        return {"fmt": "legacy", "version": w[1], "scalars": scalars, "arrays": arrays,
                "fixes": fixes, "meta": None}
    if magic == LED_MAGIC:
        version = w[1]
        assert version in LEDGER_VERSIONS, (path, "ledger version", version)
        prefix_cap, local_cap = LEDGER_VERSIONS[version]
        local = w[19]
        assert len(w) == 24 + 2048 + 4 * local, (path, "ledger length", len(w), local)
        scalars = w[2:19] + (w[20],)
        arrays = w[24:24 + 2048]
        fixes = [list(w[24 + 2048 + 4 * i:24 + 2048 + 4 * i + 4]) for i in range(local)]
        off, cnt, dig = w[21], w[22], w[23]
        assert off <= cnt and cnt - off == local, (path, "slice", off, cnt, local)
        assert local <= local_cap, (path, "local cap", local, local_cap)
        assert cnt <= prefix_cap, (path, "prefix cap", version, cnt, prefix_cap)
        return {"fmt": "ledger", "version": version, "scalars": scalars, "arrays": arrays,
                "fixes": fixes, "meta": (off, cnt, dig)}
    raise AssertionError((path, "unknown magic", hex(magic)))


def fnv_fixes(h, fixes):
    for f in fixes:
        for v in f:
            for byte in struct.pack("<Q", v):
                h ^= byte
                h = (h * FNV_PRIME) & 0xffffffffffffffff
    return h


def legacy_to_compact(src, version=1, prefix=0, digest=FNV_OFFSET):
    b = pathlib.Path(src).read_bytes()
    w = list(struct.unpack("<%dQ" % (len(b) // 8), b))
    assert w[0] == LEG_MAGIC and w[1] == 2, (src, "baseline legacy carry")
    assert w[19] == 0, (src, "cold baseline carry should have no local fixes")
    out = [LED_MAGIC, version] + w[2:21] + [prefix, prefix, digest] + w[21:21 + 2048]
    # w[19] is local count; w[20] boundary_fresh; header order matches ROWLEDG1.
    assert out[19] == 0
    return out


def check_compact_against_default(default, compact, groups):
    saved = {"default": carry_sizes(default, groups), "compact": carry_sizes(compact, groups)}
    for rel in artifacts(default, groups):
        a, b = default / rel, compact / rel
        assert a.is_file() and b.is_file(), (rel, a, b)
        assert sha(a) == sha(b), f"artifact differs under compact default: {rel}"
    for g in range(groups):
        for rel in (compact / "carries" / f"full.{g}",
                    compact / "full" / f"range.{g}" / "chi-carry",
                    compact / "full" / f"range.{g}" / "writer-carry"):
            assert not rel.exists(), f"duplicate carry escaped: {rel}"
        assert not list((compact / "full" / f"range.{g}" / "scratch").glob("*")), \
            f"range {g} scratch not clean"
        c = parse_compact_carry_disk(compact / "carries" / f"carry.{g}")
        assert c["range_id"] == g, (g, c)
    assert saved["compact"]["full"] == 0 and saved["compact"]["chi_carry"] == 0
    assert saved["compact"]["writer_carry"] == 0
    assert saved["compact"]["carry"] == groups * 8336, saved
    return saved


def run_refusal(finish, carry, label, env_extra, needles, tmp):
    hist = tmp / "hist"
    hist.write_bytes(struct.pack("<256Q", *([8 if i == ord('a') else 0 for i in range(256)])))
    out = tmp / (label + ".writer-carry")
    chi = tmp / (label + ".chi")
    cmd = [str(finish), "--from-rows", str(hist), str(tmp), "",
           "--rows", "1:2", "--carry-out", str(out), "--chi-fragment", str(chi),
           "--chi-only", "--carry-in", str(carry)]
    env = dict(os.environ)
    env["XSA_PFP_FRAGMENT_WRITER"] = "1"
    env.update(env_extra)
    p = sp.run(cmd, stdin=sp.DEVNULL, capture_output=True, text=True, env=env, timeout=30)
    assert p.returncode != 0, (label, p.stdout, p.stderr)
    for needle in needles:
        assert needle in p.stderr, (label, needle, p.stderr[-2000:])
    return p.stderr.strip().splitlines()[-1]


def mutate_words(src, dst, changes):
    b = pathlib.Path(src).read_bytes()
    words = list(struct.unpack("<%dQ" % (len(b) // 8), b))
    for i, v in changes.items():
        if i >= len(words):
            words.extend([0] * (i + 1 - len(words)))
        words[i] = v
    pathlib.Path(dst).write_bytes(struct.pack("<%dQ" % len(words), *words))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--default", required=True)
    ap.add_argument("--memory", help="deprecated; not used by W72")
    ap.add_argument("--compact", required=True)
    ap.add_argument("--groups", type=int, required=True)
    ap.add_argument("--corpus-n", type=int, required=True)
    ap.add_argument("--pin", required=True)
    ap.add_argument("--size", type=int, required=True)
    ap.add_argument("--xsa-finish", dest="xsa_finish")
    ap.add_argument("--xsa-finish-gated", dest="xsa_finish_gated")
    ap.add_argument("--xsa-finish-default", dest="xsa_finish_default")
    a = ap.parse_args()
    assert a.memory is None, "--memory mode is retired by W72"
    groups = a.groups
    default = find_base(a.default)
    compact = find_base(a.compact)

    jd = check_journal(default, groups, "default")
    jc = check_journal(compact, groups, "w72-default", w72=True)
    assert "full_carries" in jd.get("wires", {}), "baseline journal should record full carries"
    assert "full_carries" not in jc.get("wires", {}), "W72 journal must not record full carries"
    for label, base in (("baseline", default), ("w72-default", compact)):
        assert (base / "index").stat().st_size == a.size, (label, "size")
        assert sha(base / "index") == a.pin, (label, "pin")
    stages = (compact / "logs" / "stages.stderr").read_text()
    lines = parse_prefix(stages.splitlines(), "REPAIR_LEDGER")
    assert len(lines) == 1, lines
    lc = lines[0]
    assert lc["where"] == "wires" and lc["mode"] == "compact", lc
    assert lc["policy"] == "compact-chi-only", lc
    assert int(lc["prefix_cap"]) == COMPACT_PREFIX_CAP, lc
    assert int(lc["ranges"]) == groups, lc
    assert int(lc["repairs"]) > 0 and 0 < int(lc["max_local"]) <= LEGACY_CAP, lc
    assert int(lc["max_prefix"]) <= LEGACY_CAP, lc
    assert int(lc["ledger_bytes"]) < int(lc["naive_prefix_bytes"]), lc
    assert int(lc["ledger_bytes"]) == int(lc["repairs"]) * 32 + int(lc["ranges"]) * 24, lc
    assert "REPAIR_LEDGER" not in (default / "logs" / "stages.stderr").read_text()

    saved = check_compact_against_default(default, compact, groups)

    refusal_lines = []
    pile_lines = []
    fin = pathlib.Path(a.xsa_finish or a.xsa_finish_gated) if (a.xsa_finish or a.xsa_finish_gated) else None
    if fin:
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="w72-refuse-"))
        try:
            hist = tmp / "hist"
            hist.write_bytes(struct.pack("<256Q", *([8 if i == ord('a') else 0 for i in range(256)])))
            # Convert the baseline cold carry (carries/full.0) into a valid
            # compact ROWLEDG1 v1 carry; it is the base for loader/cap refusals
            # and the positive 9,564,613-repair v2 cursor test below.
            env = dict(os.environ)
            env["XSA_PFP_FRAGMENT_WRITER"] = "1"
            src = tmp / "compact-v1.carry"
            cold_words = legacy_to_compact(default / "carries" / "full.0")
            src.write_bytes(struct.pack("<%dQ" % len(cold_words), *cold_words))
            cases = [
                ("bad-version", {1: 3}, ["version 3", "reads versions 1 and 2"]),
                ("bad-magic", {0: 0xDEADBEEF}, ["unknown magic", "ROWGRP01", "ROWLEDG1"]),
                ("bad-overcap-v1", {1: 1, 19: 0, 21: 1 << 20, 22: (1 << 20) + 1},
                 [str(LEGACY_CAP + 1), "required cap is 1048576"]),
                ("bad-overcap-v2", {1: 2, 19: 1, 21: COMPACT_PREFIX_CAP, 22: COMPACT_PREFIX_CAP + 1},
                 [str(COMPACT_PREFIX_CAP + 1),
                  "ROWLEDG1 v2 compact-chi-only policy maximum is 4294967296"]),
                ("bad-local-overcap-v1", {1: 1, 19: LEGACY_CAP + 1, 21: 0, 22: 0},
                 [str(LEGACY_CAP + 1), "local slice", "required cap is 1048576"]),
                ("bad-local-overcap-v2", {1: 2, 19: LEGACY_CAP + 1, 21: 0, 22: 0},
                 [str(LEGACY_CAP + 1), "local slice", "required cap is 1048576"]),
                ("bad-slice", {1: 1, 19: 0, 21: 3, 22: 4},
                 ["does not match", "local repairs"]),
            ]
            for label, changes, needles in cases:
                bad = tmp / (label + ".carry")
                mutate_words(src, bad, changes)
                refusal_lines.append(f"{label}: " + run_refusal(fin, bad, label, {}, needles, tmp))
            bad = tmp / "bad-trailing.carry"
            bad.write_bytes(src.read_bytes() + b"\0")
            refusal_lines.append("bad-trailing: " + run_refusal(
                fin, bad, "bad-trailing", {}, ["has trailing bytes"], tmp))
            leg_over = tmp / "legacy-overcap.carry"
            mutate_words(default / "carries" / "full.0", leg_over, {19: LEGACY_CAP + 1})
            refusal_lines.append("legacy-overcap: " + run_refusal(
                fin, leg_over, "legacy-overcap", {},
                [str(LEGACY_CAP + 1), "row-range carry claims"], tmp))
            leg = tmp / "legacy-for-compact.carry"
            mutate_words(default / "carries" / "full.0", leg, {2: 9, 3: 1, 6: 0, 8: 0})
            refusal_lines.append("legacy-compact: " + run_refusal(
                fin, leg, "legacy-compact", {},
                ["requires a compact repair-ledger carry-in", "ROWGRP01 v2"], tmp))
            stale = tmp / "stale-env.carry"
            shutil.copyfile(src, stale)
            refusal_lines.append("stale-env: " + run_refusal(
                fin, stale, "stale-env", {"PFP_REPAIR_LEDGER": "0"},
                ["PFP_REPAIR_LEDGER=0", "retired"], tmp))
            refusal_lines.append("stale-memory: " + run_refusal(
                fin, stale, "stale-memory", {"PFP_REPAIR_LEDGER": "memory"},
                ["PFP_REPAIR_LEDGER=memory", "retired"], tmp))

            # Positive Pile-scale ROWLEDG1 v2 cursor: 9,564,613 cumulative
            # repairs with one bounded local repair, and a v1 control at the
            # 1,048,576 boundary carrying the identical state arrays.
            words = list(legacy_to_compact(default / "carries" / "full.0"))
            for i, v in {2: 9, 3: 1, 4: 0, 5: 0, 6: 0, 8: 0, 19: 0, 20: 0}.items():
                words[i] = v
            words[1] = 2
            words[21] = 9_564_613
            words[22] = 9_564_613
            words[23] = 0x123456789ABCDEF0
            words = words[:24 + 2048]
            words[24 + 3 * 256 + 1] = 0  # occ[1]
            words[24 + 5 * 256 + 1] = 0  # lastSample[1]
            words[24 + 7 * 256 + 1] = 0  # sample_group[1]: prior owner group 0
            v2_pile = tmp / "pile-cursor-v2.carry"
            v2_pile.write_bytes(struct.pack("<%dQ" % len(words), *words))
            v2_v1 = tmp / "pile-cursor-v1-control.carry"
            words_v1 = list(words)
            words_v1[1] = 1
            words_v1[21] = LEGACY_CAP - 1
            words_v1[22] = LEGACY_CAP - 1
            v2_v1.write_bytes(struct.pack("<%dQ" % len(words_v1), *words_v1))
            row = struct.pack("<III", 1, 0, (1 << 31) | 97)

            def run_ok(carry):
                out = tmp / (carry.stem + ".writer-carry")
                chi = tmp / (carry.stem + ".chi")
                p = sp.run([str(fin), "--from-rows", str(hist), str(tmp), "",
                            "--rows", "1:2", "--carry-out", str(out),
                            "--chi-fragment", str(chi), "--chi-only",
                            "--carry-in", str(carry)],
                           input=row, capture_output=True, env=env, timeout=30)
                assert p.returncode == 0, (carry, p.stdout[-2000:], p.stderr[-4000:])
                return parse_carry(out)

            got_v2 = run_ok(v2_pile)
            got_v1 = run_ok(v2_v1)
            assert got_v2["fmt"] == "ledger" and got_v2["version"] == 2, got_v2
            assert got_v1["fmt"] == "ledger" and got_v1["version"] == 1, got_v1
            nfix = len(got_v2["fixes"])
            assert nfix == 1, ("pile writer local repair count", nfix)
            v1_off, v1_cnt, _ = got_v1["meta"]
            assert v1_off == LEGACY_CAP - 1 and v1_cnt == LEGACY_CAP, (v1_off, v1_cnt)
            off, cnt, dig = got_v2["meta"]
            assert off == 9_564_613 and cnt == 9_564_613 + nfix, (off, cnt, nfix)
            assert dig == fnv_fixes(0x123456789ABCDEF0, got_v2["fixes"]), (
                "pile writer digest", hex(dig))
            assert got_v2["scalars"] == got_v1["scalars"], "pile/v1 writer state scalars differ"
            assert got_v2["arrays"] == got_v1["arrays"], "pile/v1 writer state arrays differ"
            pile_lines.append(
                f"pile-v2: version={got_v2['version']} offset={off} count={cnt} "
                f"local={nfix} digest={dig:016x} state_exact=1 local_cap=1048576 "
                f"control_v1_count={v1_cnt} control_v1_version={got_v1['version']}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    total_def = sum(saved["default"].values())
    total_cmp = sum(saved["compact"].values())
    print(f"REPAIR_LEDGER_GATE_PASS groups={groups} pin={a.pin[:16]} size={a.size} "
          f"compact_per_band_bytes=8336 carry_bytes_baseline={total_def} "
          f"carry_bytes_w72={total_cmp} saved_carry_bytes={total_def - total_cmp} "
          f"carry_ratio={total_def / max(1, total_cmp):.3f} "
          f"repairs={lc['repairs']} max_prefix={lc['max_prefix']} "
          f"max_local={lc['max_local']} ledger_bytes={lc['ledger_bytes']} "
          f"naive_prefix_bytes={lc['naive_prefix_bytes']} digest={lc['digest']} "
          f"journal_v4_chi_only_tail_v2=1 duplicate_carries=0 "
          f"refusals={len(refusal_lines)}")
    for line in refusal_lines:
        print("REFUSAL " + line)
    for line in pile_lines:
        print("PILE_CURSOR " + line)


if __name__ == "__main__":
    main()
