#!/usr/bin/env python3
"""Private W19 repair-ledger gate check.

Validates a default work tree, an optional in-memory-ledger work tree whose
carries must be byte-identical to default, and a compact-ledger work tree.
Checks exact index pin, artifact byte identity, compact carry state/prefix/digest
parity against the default carries, journal v4 / chi-only / tail-v2 / group log,
and (with --xsa-finish-gated/--xsa-finish-default) named carry-loader refusals.
"""
import argparse, hashlib, json, pathlib, shutil, struct, subprocess as sp, tempfile

LEG_MAGIC = 0x3130505247574F52  # ROWGRP01 v2
LED_MAGIC = 0x314744454C574F52  # ROWLEDG1 v1
FNV_OFFSET = 1469598103934665603
FNV_PRIME = 1099511628211
GROUP_FILE_KINDS = ("fragment", "chi", "tail", "chi_carry")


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


def check_journal(base, groups, label):
    journal = json.loads((base / "journal.json").read_text())
    assert journal.get("format") == "xsa-range-fragment-v4", (label, journal.get("format"))
    assert journal.get("writer_mode") == "chi-only", (label, journal.get("writer_mode"))
    assert journal.get("tail_contract") == "xsa-range-tail-v2", (label, journal.get("tail_contract"))
    assert journal.get("groups", {}).get("count") == groups, (label, journal.get("groups"))
    entries = [json.loads(line) for line in (base / "groups.ndjson").read_text().splitlines()]
    assert len(entries) == groups and sorted(e["g"] for e in entries) == list(range(groups)), label
    assert all(e["record"].get("writer_mode") == "chi-only" and "group" not in e["record"]
               for e in entries), (label, entries[:1])
    assert not list(base.glob("full/range.*/group")), f"{label}: group artifact"
    for pat in ("rows.*", "sideband.*", "*.transport", "*.runs", "*.chi-*", "*.merge-tmp"):
        bad = list(base.rglob(pat))
        assert not bad, f"{label}: forbidden scratch {pat}: {bad[:3]}"
    return journal


def artifacts(base, groups, include_carries):
    out = []
    for g in range(groups):
        out += [f"fragments/frag.{g}", f"full/range.{g}/chi", f"full/range.{g}/tail",
                f"wires/local.{g}", f"carries/carry.{g}"]
        if include_carries:
            out += [f"carries/full.{g}", f"full/range.{g}/chi-carry",
                    f"full/range.{g}/writer-carry"]
    out += ["trailer", "index"]
    return out


def carry_sizes(base, groups):
    s = {"full": 0, "chi_carry": 0, "writer_carry": 0}
    for g in range(groups):
        s["full"] += (base / "carries" / f"full.{g}").stat().st_size
        s["chi_carry"] += (base / "full" / f"range.{g}" / "chi-carry").stat().st_size
        s["writer_carry"] += (base / "full" / f"range.{g}" / "writer-carry").stat().st_size
    return s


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
        local = w[19]
        assert w[1] == 1, (path, "ledger version", w[1])
        assert len(w) == 24 + 2048 + 4 * local, (path, "ledger length", len(w), local)
        scalars = w[2:19] + (w[20],)
        arrays = w[24:24 + 2048]
        fixes = [list(w[24 + 2048 + 4 * i:24 + 2048 + 4 * i + 4]) for i in range(local)]
        off, cnt, dig = w[21], w[22], w[23]
        assert off <= cnt and cnt - off == local, (path, "slice", off, cnt, local)
        assert cnt <= (1 << 20), (path, "prefix cap", cnt)
        return {"fmt": "ledger", "version": w[1], "scalars": scalars, "arrays": arrays,
                "fixes": fixes, "meta": (off, cnt, dig)}
    raise AssertionError((path, "unknown magic", hex(magic)))


def fnv_fixes(h, fixes):
    for f in fixes:
        for v in f:
            for byte in struct.pack("<Q", v):
                h ^= byte
                h = (h * FNV_PRIME) & 0xffffffffffffffff
    return h


def check_compact_against_default(default, compact, groups):
    saved = {"default": carry_sizes(default, groups), "compact": carry_sizes(compact, groups)}
    for rel in artifacts(default, groups, include_carries=False):
        a, b = default / rel, compact / rel
        assert a.is_file() and b.is_file(), (rel, a, b)
        assert sha(a) == sha(b), f"artifact differs under compact gate: {rel}"
    prefix_checked = 0
    for g in range(groups):
        for rel in (f"carries/full.{g}", f"full/range.{g}/chi-carry"):
            da = parse_carry(default / rel)
            db = parse_carry(compact / rel)
            assert da["fmt"] == "legacy" and db["fmt"] == "ledger", (rel, da["fmt"], db["fmt"])
            assert da["scalars"] == db["scalars"], (rel, "state scalars differ")
            assert da["arrays"] == db["arrays"], (rel, "state arrays differ")
            off, cnt, dig = db["meta"]
            assert len(da["fixes"]) == cnt, (rel, "default prefix", len(da["fixes"]), cnt)
            assert da["fixes"][off:cnt] == db["fixes"], (rel, "local repair slice differs")
            want_digest = fnv_fixes(FNV_OFFSET, da["fixes"][:cnt])
            assert dig == want_digest, (rel, "prefix digest", hex(dig), hex(want_digest))
            prefix_checked += 1
        rel = f"full/range.{g}/writer-carry"
        da = parse_carry(default / rel)
        db = parse_carry(compact / rel)
        assert da["fmt"] == "legacy" and db["fmt"] == "ledger", (rel, da["fmt"], db["fmt"])
        assert da["scalars"] == db["scalars"], (rel, "writer state scalars differ")
        assert da["arrays"] == db["arrays"], (rel, "writer state arrays differ")
    return saved, prefix_checked


def run_refusal(finish, carry, label, env_extra, needles, tmp, args_prefix=None):
    hist = tmp / "hist"
    hist.write_bytes(struct.pack("<256Q", *([8 if i == ord('a') else 0 for i in range(256)])))
    out = tmp / (label + ".writer-carry")
    chi = tmp / (label + ".chi")
    cmd = [str(finish), "--from-rows", str(hist), str(tmp), "",
           "--rows", "1:2", "--carry-out", str(out), "--chi-fragment", str(chi),
           "--chi-only", "--carry-in", str(carry)]
    env = dict(__import__("os").environ)
    env["XSA_PFP_FRAGMENT_WRITER"] = "1"
    env.update(env_extra)
    p = sp.run(cmd, stdin=sp.DEVNULL, capture_output=True, text=True, env=env, timeout=30)
    assert p.returncode != 0, (label, p.stdout, p.stderr)
    for needle in needles:
        assert needle in p.stderr, (label, needle, p.stderr[-2000:])
    return p.stderr.strip().splitlines()[-1], out, chi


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
    ap.add_argument("--memory")
    ap.add_argument("--compact", required=True)
    ap.add_argument("--groups", type=int, required=True)
    ap.add_argument("--corpus-n", type=int, required=True)
    ap.add_argument("--pin", required=True)
    ap.add_argument("--size", type=int, required=True)
    ap.add_argument("--xsa-finish-gated")
    ap.add_argument("--xsa-finish-default")
    a = ap.parse_args()
    groups = a.groups
    default = find_base(a.default)
    compact = find_base(a.compact)
    memory = find_base(a.memory) if a.memory else None

    check_journal(default, groups, "default")
    check_journal(compact, groups, "compact")
    if memory is not None:
        check_journal(memory, groups, "memory")
    for label, base in (("default", default), ("compact", compact), ("memory", memory)):
        if base is None:
            continue
        assert (base / "index").stat().st_size == a.size, (label, "size")
        assert sha(base / "index") == a.pin, (label, "pin")
        stages = (base / "logs" / "stages.stderr").read_text()
        assert "REPAIR_LEDGER" not in stages if label == "default" else "REPAIR_LEDGER" in stages, \
            (label, "repair ledger log presence")

    mem_saved = None
    if memory is not None:
        for rel in artifacts(default, groups, include_carries=True):
            x, y = default / rel, memory / rel
            assert x.is_file() and y.is_file(), (rel, x, y)
            assert sha(x) == sha(y), f"memory mode differs from default: {rel}"
        mem_saved = carry_sizes(memory, groups)
        assert mem_saved == carry_sizes(default, groups), "memory carry sizes differ"

    saved, prefix_checked = check_compact_against_default(default, compact, groups)
    assert prefix_checked == groups * 2, prefix_checked

    # REPAIR_LEDGER log fields: same ledger/digest, only the mode label changes.
    def ledger_fields(base):
        lines = parse_prefix((base / "logs" / "stages.stderr").read_text().splitlines(), "REPAIR_LEDGER")
        assert len(lines) == 1, (base, lines)
        return lines[0]
    lc = ledger_fields(compact)
    assert lc["where"] == "wires" and lc["mode"] == "compact", lc
    assert int(lc["repairs"]) > 0 and int(lc["max_local"]) > 0, lc
    assert int(lc["ledger_bytes"]) < int(lc["naive_prefix_bytes"]), lc
    assert int(lc["ledger_bytes"]) == int(lc["repairs"]) * 32 + int(lc["ranges"]) * 24, lc
    if memory is not None:
        lm = ledger_fields(memory)
        assert lm["mode"] == "memory", lm
        for k in ("ranges", "repairs", "max_local", "max_prefix", "prefix_sum",
                  "ledger_bytes", "local_slice_bytes", "naive_prefix_bytes", "digest"):
            assert lm[k] == lc[k], (k, lm[k], lc[k])

    refusal_lines = []
    if a.xsa_finish_gated or a.xsa_finish_default:
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="w19-refuse-"))
        try:
            src = compact / "carries" / "full.0"
            if a.xsa_finish_gated:
                fin = pathlib.Path(a.xsa_finish_gated)
                cases = [
                    ("bad-version", {1: 2}, ["version 2", "reads version 1"]),
                    ("bad-magic", {0: 0xDEADBEEF}, ["unknown magic", "ROWGRP01", "ROWLEDG1"]),
                    ("bad-overcap", {19: 0, 21: 1 << 20, 22: (1 << 20) + 1},
                     [str((1 << 20) + 1), "required cap is 1048576"]),
                    ("bad-local-overcap", {19: (1 << 20) + 1, 21: 0, 22: 0},
                     [str((1 << 20) + 1), "local slice", "required cap is 1048576"]),
                    ("bad-slice", {19: 0, 21: 3, 22: 4},
                     ["does not match", "local repairs"]),
                ]
                for label, changes, needles in cases:
                    bad = tmp / (label + ".carry")
                    mutate_words(src, bad, changes)
                    line, _, _ = run_refusal(fin, bad, label, {"PFP_REPAIR_LEDGER": "compact"},
                                             needles, tmp)
                    refusal_lines.append(f"{label}: {line}")
                # trailing bytes after a valid compact carry
                bad = tmp / "bad-trailing.carry"
                raw = src.read_bytes() + b"\0"
                bad.write_bytes(raw)
                line, _, _ = run_refusal(fin, bad, "bad-trailing", {"PFP_REPAIR_LEDGER": "compact"},
                                         ["has trailing bytes"], tmp)
                refusal_lines.append(f"bad-trailing: {line}")
                # legacy ROWGRP01 v2 carry under compact mode refuses before rows
                leg = tmp / "legacy-for-compact.carry"
                mutate_words(default / "carries" / "full.0", leg,
                             {2: 9, 3: 1, 6: 0, 8: 0})
                # n must match a tiny histogram corpus n=9
                line, _, _ = run_refusal(fin, leg, "legacy-compact",
                                         {"PFP_REPAIR_LEDGER": "compact"},
                                         ["requires a compact repair-ledger carry-in", "ROWGRP01 v2"], tmp)
                refusal_lines.append(f"legacy-compact: {line}")
            if a.xsa_finish_default:
                bad = tmp / "compact-for-default.carry"
                shutil.copyfile(src, bad)
                line, _, _ = run_refusal(pathlib.Path(a.xsa_finish_default), bad,
                                         "default-refuses-compact", {},
                                         ["ROWLEDG1 v1", "XSA_BUILD_REPAIR_LEDGER=1"], tmp)
                refusal_lines.append(f"default-refuses-compact: {line}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    total_def = sum(saved["default"].values())
    total_cmp = sum(saved["compact"].values())
    print(f"REPAIR_LEDGER_GATE_PASS groups={groups} pin={a.pin[:16]} size={a.size} "
          f"prefix_digests={prefix_checked} "
          f"carry_bytes_default={total_def} carry_bytes_compact={total_cmp} "
          f"saved_carry_bytes={total_def - total_cmp} "
          f"carry_ratio={total_def / max(1, total_cmp):.3f} "
          f"repairs={lc['repairs']} max_prefix={lc['max_prefix']} "
          f"max_local={lc['max_local']} ledger_bytes={lc['ledger_bytes']} "
          f"naive_prefix_bytes={lc['naive_prefix_bytes']} digest={lc['digest']} "
          f"memory_byte_parity={int(memory is not None)} "
          f"journal_v4_chi_only_tail_v2=1 refusals={len(refusal_lines)}")
    for line in refusal_lines:
        print("REFUSAL " + line)


if __name__ == "__main__":
    main()
