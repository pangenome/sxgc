#!/usr/bin/env python3
"""Collect W112 receipt metrics from the recorded arm logs into metrics/metrics.json."""
import hashlib, json, re, subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PINS = {
    "100m": ("ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c", 91598584,
             "84dab417549563c19de0e092610574844dfdb29040c5bfdeb778d8c8a28931a2"),
    "1g": ("5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b", 846903896,
           "2cafff0fb902cac74e8c72f444650a99aed8c1bc3c37ad960f64c6146a0877f8"),
    "10g": ("5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7", 7780454408,
            "a25d7b66de28f100faea8f56d4de5f35128f4c4ca4f354732f99e2a812c750dd"),
}


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:] if "=" in tok)


def wall_seconds(text):
    m = re.search(r"Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): ([\d:.]+)", text)
    if not m:
        return None
    parts = [float(x) for x in m.group(1).split(":")]
    s = 0.0
    for p in parts:
        s = s * 60 + p
    return s


def time_fields(path):
    out = {}
    if not path.exists():
        return out
    txt = path.read_text(errors="replace")
    out["wall_s"] = wall_seconds(txt)
    for k, pat in (("user_s", r"User time \(seconds\): ([\d.]+)"),
                   ("sys_s", r"System time \(seconds\): ([\d.]+)"),
                   ("max_rss_kib", r"Maximum resident set size \(kbytes\): (\d+)"),
                   ("fs_in_blocks", r"File system inputs: (\d+)"),
                   ("fs_out_blocks", r"File system outputs: (\d+)"),
                   ("minflt", r"Minor \(reclaiming a frame\) page faults: (\d+)"),
                   ("majflt", r"Major \(requiring I/O\) page faults: (\d+)")):
        m = re.search(pat, txt)
        if m:
            v = float(m.group(1)) if "." in m.group(1) else int(m.group(1))
            out[k] = v
    if "user_s" in out and "sys_s" in out:
        out["cpu_s"] = round(out["user_s"] + out["sys_s"], 3)
        if out.get("wall_s"):
            out["avg_cores"] = round(out["cpu_s"] / out["wall_s"], 3)
    return out


def load_pair(d):
    def last(p):
        return re.sub(r".*load average: ", "", p.read_text().strip()) if p.exists() else None
    return {"before": last(d / "load-before.txt"), "after": last(d / "load-after.txt")}


def parse_prep(stderr_text):
    out = {"phases": {}}
    for name in ("parse", "parse P1", "parse P2", "rank P1", "rank P2", "vocab"):
        m = re.findall(rf"^build --pfp: {re.escape(name)} ([\d.]+)s$", stderr_text, re.M)
        if m:
            out["phases"][name] = float(m[-1])
    m = re.search(r"raw-to-prepared ([\d.]+)s", stderr_text)
    if m:
        out["raw_to_prepared_s"] = float(m.group(1))
    for pref in ("PFP_PARSE", "PFP_ID_PARSE", "PFP_LIFT_TIME", "PFP_VOCAB_BUCKETS", "PFP_VOCAB_GATHER", "PFP_CHILD_USAGE", "PFP_VOCAB", "PFP_LEAF", "PFP_CENSUS"):
        rows = [fields(l) for l in stderr_text.splitlines() if l.startswith(pref + " ") or (pref == "PFP_VOCAB" and l.startswith("PFP_VOCAB k="))]
        if rows:
            out[pref] = rows
    return out


def columns_sha(d):
    p = d / "columns.sha256"
    if not p.exists():
        return None
    out = {}
    for line in p.read_text().splitlines():
        sha, name = line.split()
        out[name] = sha
    return out


def arm_metrics(d):
    stderr = (d / "stderr.log").read_text(errors="replace") if (d / "stderr.log").exists() else ""
    m = {
        "rc": (d / "rc.txt").read_text().strip() if (d / "rc.txt").exists() else None,
        "time": time_fields(d / "time.txt"),
        "load": load_pair(d),
        "prep": parse_prep(stderr),
    }
    if (d / "index.sha256").exists():
        m["index_sha256"] = (d / "index.sha256").read_text().split()[0]
    if (d / "index-size.txt").exists():
        m["size"] = int((d / "index-size.txt").read_text().strip())
    if (d / "cmp-rc.txt").exists():
        m["cmp_rc"] = int((d / "cmp-rc.txt").read_text().strip())
    if (d / "scratch-bytes.txt").exists():
        m["scratch_bytes"] = int((d / "scratch-bytes.txt").read_text().split()[0])
    cols = columns_sha(d)
    if cols:
        m["columns_sha256"] = cols
    for name in ("plan", "ranges", "trailer"):
        p = d / f"{name}.sha256"
        if p.exists():
            m[f"{name}_sha256"] = p.read_text().split()[0]
    if (d / "columns_sha256.txt").exists():
        m["columns_sha256"] = {l.split()[1]: l.split()[0] for l in (d / "columns_sha256.txt").read_text().splitlines() if l.strip()}
    return m


def stage_metrics(level, prefix):
    out = {}
    for side in ("base", "cand"):
        log = ROOT / "logs" / level / f"{side}-{prefix}.log"
        if not log.exists():
            continue
        txt = log.read_text(errors="replace")
        load_b = re.search(r"load_before=([^\n]*)", txt)
        load_a = re.search(r"load_after=([^\n]*)", txt)
        rc = re.search(r"^rc=(\d+)", txt, re.M)
        row = {"time": time_fields(Path(str(log) + ".time")),
               "load": {"before": load_b.group(1) if load_b else None,
                        "after": load_a.group(1) if load_a else None},
               "rc": int(rc.group(1)) if rc else None}
        for pref in ("PFP_PARSE", "PFP_ID_PARSE", "PFP_LIFT_TIME", "PFP_LIFT", "PFP_LIFT_LANES",
                     "PFP_VOCAB_BUCKETS", "PFP_VOCAB_GATHER", "PFP_GATHER", "XSA_SHAPE"):
            rows = [fields(l) for l in txt.splitlines() if l.startswith(pref + " ")]
            if rows:
                row[pref] = rows
        out[side] = row
    return out


m = {"schema": "sxgc-w112-prep-residual-opt-v1", "pins": {}, "default_arms": {},
     "stage10g": {}, "stage1g": {}, "design": {}}
for fam, (pin, size, plan) in PINS.items():
    arms = {}
    for side in ("base", "cand"):
        d = ROOT / "logs" / "default" / f"{side}-{fam}"
        if d.exists():
            arms[side] = arm_metrics(d)
    if "base" in arms and "cand" in arms:
        b, c = arms["base"], arms["cand"]
        m["pins"][fam] = {
            "pin": pin, "size": size, "plan": plan,
            "base_exact": b.get("index_sha256") == pin and b.get("size") == size,
            "cand_exact": c.get("index_sha256") == pin and c.get("size") == size,
            "columns_identical": b.get("columns_sha256") == c.get("columns_sha256") and bool(b.get("columns_sha256")),
            "plan_identical": b.get("plan_sha256") == c.get("plan_sha256"),
            "ranges_identical": b.get("ranges_sha256") == c.get("ranges_sha256"),
            "trailer_identical": b.get("trailer_sha256") == c.get("trailer_sha256"),
        }
    m["default_arms"][fam] = arms

for level, names in (("stage10g", ["parse", "idparse", "vocab", "lift"]), ("stage1g", ["parse", "idparse", "rank", "vocab"])):
    for name in names:
        row = stage_metrics(level, name)
        if row:
            m[level][name] = row

(ROOT / "metrics" / "metrics.json").write_text(json.dumps(m, indent=2, sort_keys=True) + "\n")
print("wrote", ROOT / "metrics" / "metrics.json")
