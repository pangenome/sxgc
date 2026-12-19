#!/usr/bin/env python3
"""Summarize W72 compact-carry-default measurements from the fresh work trees."""
import json, pathlib, re

ROOT = pathlib.Path("/mnt/nvme1n1/erikg/w72-test")
REC = pathlib.Path(__file__).resolve().parents[1]
SCALES = [("100m-g16", "100m-base", "100m-final"),
          ("100m-g128", "100m-g128-base", "100m-g128-final"),
          ("1g-g142", "1g-base", "1g-final")]


def carry_sizes(root):
    b = pathlib.Path(root) / "range-fragment"
    groups = len(list((b / "carries").glob("carry.*")))
    out = {"groups": groups, "carry": 0, "full": 0, "chi_carry": 0, "writer_carry": 0}
    for g in range(groups):
        out["carry"] += (b / "carries" / f"carry.{g}").stat().st_size
        for k, p in (("full", b / "carries" / f"full.{g}"),
                     ("chi_carry", b / "full" / f"range.{g}" / "chi-carry"),
                     ("writer_carry", b / "full" / f"range.{g}" / "writer-carry")):
            if p.exists():
                out[k] += p.stat().st_size
    out["total"] = sum(out[k] for k in ("carry", "full", "chi_carry", "writer_carry"))
    out["duplicates"] = out["full"] + out["chi_carry"] + out["writer_carry"]
    return out


def parse_time(path):
    text = pathlib.Path(path).read_text() if pathlib.Path(path).exists() else ""
    def find(label):
        m = re.search(rf"{re.escape(label)}:\s*([0-9:.]+|0:[0-9:.]+)", text)
        return m.group(1).strip() if m else ""
    def secs(s):
        if not s:
            return ""
        if ":" in s:
            parts = [float(x) for x in s.split(":")]
            v = 0.0
            for p in parts:
                v = v * 60 + p
            return f"{v:.3f}"
        return f"{float(s):.3f}"
    wall = secs(find("Elapsed (wall clock) time (h:mm:ss or m:ss)"))
    def rss():
        m = re.search(r"Maximum resident set size \(kbytes\):\s*(\d+)", text)
        return m.group(1) if m else ""
    return wall, secs(find("User time (seconds)")), secs(find("System time (seconds)")), rss()


def parse_load(path):
    p = pathlib.Path(path)
    if not p.exists():
        return "", ""
    b, a = "", ""
    for line in p.read_text().splitlines():
        if line.startswith("LOAD_BEFORE "):
            b = line.split(" ", 1)[1].split()[0]
        if line.startswith("LOAD_AFTER "):
            a = line.split(" ", 1)[1].split()[0]
    return b, a


def helper_self(root):
    log = pathlib.Path(root) / "range-fragment" / "logs" / "stages.stderr"
    if not log.exists():
        return {}
    out = {}
    for line in log.read_text().splitlines():
        if line.startswith("RANGE_NATIVE_SELF "):
            out = dict(tok.split("=", 1) for tok in line.split()[1:])
        if line.startswith("REPAIR_LEDGER "):
            out.update({"ledger_" + k: v for k, v in
                        (tok.split("=", 1) for tok in line.split()[1:])})
    return out


def main():
    metrics = REC / "metrics"
    metrics.mkdir(parents=True, exist_ok=True)
    rows = []
    timings = []
    summary = {"scales": {}}
    for label, bname, fname in SCALES:
        bs = carry_sizes(ROOT / bname)
        fs = carry_sizes(ROOT / fname)
        rows.append({
            "scale": label, "groups": fs["groups"],
            "baseline_carry_g": bs["carry"], "baseline_full_g": bs["full"],
            "baseline_chi_carry_g": bs["chi_carry"],
            "baseline_writer_carry_g": bs["writer_carry"],
            "baseline_total": bs["total"], "w72_carry": fs["carry"],
            "w72_full": fs["full"], "w72_chi_carry": fs["chi_carry"],
            "w72_writer_carry": fs["writer_carry"], "w72_total": fs["total"],
            "eliminated": bs["total"] - fs["total"],
            "ratio": round(bs["total"] / max(1, fs["total"]), 3),
        })
        for arm, name in (("baseline", bname), ("w72", fname)):
            wall, user, sys, rss = parse_time(REC / "logs" / f"{name}.time")
            lb, la = parse_load(REC / "logs" / f"{name}.load")
            hs = helper_self(ROOT / name)
            timings.append({
                "scale": label, "arm": arm, "wall_s": wall, "user_s": user,
                "sys_s": sys, "max_rss_kib": rss, "load_before": lb,
                "load_after": la,
                "helper_wall_s": hs.get("wall_s", ""),
                "helper_user_s": hs.get("user_s", ""),
                "helper_sys_s": hs.get("sys_s", ""),
                "helper_maxrss_kib": hs.get("maxrss_kib", ""),
            })
        summary["scales"][label] = {
            "groups": fs["groups"], "baseline_carry_bytes": bs["total"],
            "w72_carry_bytes": fs["total"], "eliminated": bs["total"] - fs["total"],
            "ratio": round(bs["total"] / max(1, fs["total"]), 3),
            "ledger": {k: v for k, v in helper_self(ROOT / fname).items()
                       if k.startswith("ledger_")},
        }
    def write_tsv(path, records):
        keys = list(records[0].keys())
        with open(path, "w") as f:
            f.write("\t".join(keys) + "\n")
            for r in records:
                f.write("\t".join(str(r[k]) for k in keys) + "\n")
    write_tsv(metrics / "carries.tsv", rows)
    write_tsv(metrics / "timing.tsv", timings)
    # W47/W53 100GB measured component projection (W53 section 4.3).
    w47 = {"carry_g": 4_268_032, "full_g": 744_596_256,
           "chi_carry": 744_596_256, "writer_carry": 747_437_440}
    pile_scale = 1_307_910_000_000 / 100_000_000_000
    removed = w47["full_g"] + w47["chi_carry"] + w47["writer_carry"]
    proj = [{
        "item": "W47 100GB duplicate carries removed",
        "bytes_100g": removed, "bytes_pile": round(removed * pile_scale),
        "note": "full.g + chi-carry + writer-carry at 512 bands; W53 measured basis",
    }, {
        "item": "W47 100GB compact carry.g retained",
        "bytes_100g": w47["carry_g"], "bytes_pile": round(w47["carry_g"] * pile_scale),
        "note": "8,336 B/band compact state; unchanged",
    }, {
        "item": "W72 per-band carry at W53 100GB 2501-band geometry",
        "bytes_100g": 2501 * 8336, "bytes_pile": 32698 * 8336,
        "note": "one compact 8,336 B/band state; no three-copy compact ledger",
    }, {
        "item": "W53 section 4.3 projected carry ledger",
        "bytes_100g": 159_679_231, "bytes_pile": 2_087_641_538,
        "note": "W53 target accounting (compact three-carry variant); W72 is lower",
    }]
    write_tsv(metrics / "projection.tsv", proj)
    summary["projection"] = proj
    (metrics / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("W72_SUMMARY_OK scales=%d" % len(SCALES))


if __name__ == "__main__":
    main()
