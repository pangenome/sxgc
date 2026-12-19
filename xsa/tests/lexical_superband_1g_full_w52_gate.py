#!/usr/bin/env python3
"""Private W52 1 GB full lexical-superband exact pin + metadata compaction gate.

Runs or reuses the full 1 GB multi-superband partition / local execution /
stitch / assembly path with compact XSBANDS2 selections and the shared
XSRKMC01 rank cache, verifies the canonical 1 GB container pin
`5aa10bac...` / 846,903,896 B plus rows/runs/members/chi/chunks/tail/refusals,
and records per-band selection/cache/metadata/rank_map/view/emit/working-disk/
RSS/PSS/occupancy metrics.

The W52 metadata-compaction prototype is folded into the existing private
`PFP_RANK_METADATA_CACHE` path (no new flag/gate/selectable builder): when a
dense full-partition union cache is present, one compact in-process SharedStore
holds records/groups/RMQ at cache field width and each band retains only
head_ranks/head_end (32-bit) + a closure rank bitset, consuming the XSBANDS2
selection stream without materialising per-band RankRec/GroupRmq/TypeSel
vectors.  Exactness is proven by the full 100 MB 12-band canonical pin and the
full 1 GB 23-band canonical pin, plus old-path/new-path manifest and state
equality, and W33/W35/W39 gates are re-run unchanged.

No default build flag, command, output pin or alternate builder is added.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess as sp
import sys

ROOT = Path(__file__).resolve().parents[2]
FULL_GATE = ROOT / "xsa" / "tests" / "lexical_superband_full_gate.py"
W39_GATE = ROOT / "xsa" / "tests" / "superband_selection_rank_cache_gate.py"
W39_RECEIPT = (ROOT / "gates" / "receipts" / "pfp-scale" / "range-native-proof" /
               "slice-primitive" / "boundary-fragment" / "superband-selection-rank-cache")
W39_FULL_100M = W39_RECEIPT / "full-100m" / "summary.json"
RAW_1G = "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw"
MAP_1G = "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/map"
COLS_1G = "/tmp/rowadm-parallel-16/columns"
RAW_100M = "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw"
COLS_100M = "/tmp/range-summary-100m/columns"
PIN_1G = "5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b"
BYTES_1G = 846903896
PIN_100M = "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c"
BYTES_100M = 91598584
ROW_SHA_100M = "a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3"
CANONICAL_MEMBERS = (1, 4, 5, 7, 10, 11, 12, 13, 15, 20)
STITCH_MEMBERS = (1, 4, 7, 10, 11, 12, 13)
FORBIDDEN = ("rows.*", "sideband.*", "*.transport", "*.runs")
MONITOR = ROOT / "xsa" / "tests" / "lexical_superband_w52_monitor.py"
BAND_PHASES = ("emit-local", "lab-other", "finish-writer", "chi-convert",
               "stream-context", "range-fold", "stitch", "assemble")

sys.path.insert(0, str(ROOT / "xsa" / "tests"))


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fields(line):
    out = {}
    for tok in line.split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def find_line(text, prefix):
    lines = [s for s in text.splitlines() if s.startswith(prefix + " ")]
    assert lines, f"missing {prefix} line in:\n{text[-4000:]}"
    return fields(lines[-1])


def strip_scratch(obj):
    obj = dict(obj)
    obj.pop("scratch", None)
    return obj


def loadavg():
    return [float(x) for x in Path("/proc/loadavg").read_text().split()[:3]]


def load_monitor(paths):
    out = {"peak_sum_rss_kb": 0, "peak_sum_pss_kb": 0, "peak_tree_procs": 0,
           "samples": 0, "coverage": [], "bands": {}, "phases": {}, "summaries": {}}
    for p in paths:
        p = Path(p)
        if not p.is_file():
            continue
        first_t = last_t = None
        nsamples = 0
        for line in p.read_text().splitlines():
            try:
                rec = json.loads(line)
            except Exception:
                continue
            nsamples += 1
            out["samples"] += 1
            out["peak_sum_rss_kb"] = max(out["peak_sum_rss_kb"], rec.get("rss_kb", 0))
            out["peak_sum_pss_kb"] = max(out["peak_sum_pss_kb"], rec.get("pss_kb", 0))
            out["peak_tree_procs"] = max(out["peak_tree_procs"], rec.get("procs", 0))
            t = rec.get("t", 0)
            if first_t is None:
                first_t = t
            last_t = t
            for a in rec.get("active", []):
                b = a.get("band")
                ph = a.get("phase")
                if ph:
                    pd = out["phases"].setdefault(ph, {"peak_rss_kb": 0, "peak_pss_kb": 0})
                    pd["peak_rss_kb"] = max(pd["peak_rss_kb"], a.get("rss_kb", 0))
                    pd["peak_pss_kb"] = max(pd["peak_pss_kb"], a.get("pss_kb", 0))
                if b is not None and ph in BAND_PHASES:
                    bd = out["bands"].setdefault(str(b), {"peak_rss_kb": 0, "peak_pss_kb": 0})
                    bd["peak_rss_kb"] = max(bd["peak_rss_kb"], a.get("rss_kb", 0))
                    bd["peak_pss_kb"] = max(bd["peak_pss_kb"], a.get("pss_kb", 0))
        out["coverage"].append({"file": str(p), "samples": nsamples,
                                "first_t": first_t, "last_t": last_t})
        spath = Path(str(p) + ".summary.json")
        if spath.is_file():
            try:
                out["summaries"][p.name] = json.loads(spath.read_text())
            except Exception:
                pass
    return out


def run_monitored(cmd, monitor_path, timeout=14400, env=None):
    monitor_path = Path(monitor_path)
    monitor_path.parent.mkdir(parents=True, exist_ok=True)
    p = sp.Popen(list(map(str, cmd)), stdout=sp.PIPE, stderr=sp.PIPE, env=env)
    mon = None
    if MONITOR.is_file():
        mon = sp.Popen([sys.executable, str(MONITOR), str(p.pid), str(monitor_path), "1.0"],
                       stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    out, err = p.communicate(timeout=timeout)
    if mon is not None:
        mon.send_signal(signal.SIGTERM)
        try:
            mon.wait(timeout=30)
        except Exception:
            mon.kill()
    return p.returncode, out, err


def verify_full_summary(s, profile, expected_pin, expected_bytes, expected_rows,
                        expected_runs=None, expected_row_sha=None):
    assert s.get("result") == "LEXICAL_SUPERBAND_FULL_GATE_PASS", s.get("result")
    assert s["container"]["sha256"] == expected_pin, s["container"]["sha256"]
    assert s["container"]["bytes"] == expected_bytes, s["container"]["bytes"]
    assert s["container"]["pin_exact"] is True
    assert sorted(int(k[1:]) for k in s["container"]["members"]) == list(CANONICAL_MEMBERS)
    assert s["coverage"]["rows_total"] == expected_rows, s["coverage"]
    assert s["coverage"]["n_plus_one"] == expected_rows
    assert s["coverage"]["row_gaps_or_overlaps"] is False
    if expected_runs is not None:
        assert s["coverage"]["run_total"] == expected_runs, s["coverage"]
    if expected_row_sha is not None:
        assert s["local_total_row_sha256"] == expected_row_sha, s["local_total_row_sha256"]
    assert s["oracle"]["band_row_hashes_equal"] is True
    assert s["oracle"]["total_row_sha256"] == s["local_total_row_sha256"]
    assert s["forbidden_spools"] == []
    for mid in STITCH_MEMBERS:
        m = s["stitch"]["members"][f"m{mid}"]
        assert m["oracle_equals"] is True, (mid, m)
        assert s["container"]["members"][f"m{mid}"]["sha256"] == m["sha256"]
        assert s["container"]["members"][f"m{mid}"]["bytes"] == m["bytes"]
        assert s["container"]["members"][f"m{mid}"]["count"] == m["count"]
    assert s["stitch"]["final_carry_fields_equal"] is True
    assert s["chi"]["raw_multiset_equals"] is True
    assert s["chi"]["chunks_union_equals_oracle"] is True
    assert s["chi"]["per_band_production_chunks_equal_convert"] is True
    assert s["tail"]["folded_equals_oracle"] is True
    assert all(r["named"] for r in s["refusals"]), s["refusals"]
    assert len(s["refusals"]) >= 20
    assert s["partition_checks"]["row_sum_equals_n"] is True
    assert s["partition_checks"]["first_lo_empty"] is True
    assert s["partition_checks"]["last_hi_empty"] is True
    assert s["equal_key_closure"]["closure_ok"] is True
    assert s["w30_dispatch_prefix_parity"]["mode"] == "dispatch"
    assert all(c for c in s["w30_dispatch_prefix_parity"]["checks"].values())
    assert s["continue_probe"]["carry_a_open"] == 1
    assert s["continue_probe"]["forced_fresh_refused_twice"] is True
    return {
        "pin": s["container"]["sha256"], "bytes": s["container"]["bytes"],
        "rows_total": s["coverage"]["rows_total"],
        "run_total": s["coverage"]["run_total"],
        "row_sha256": s["local_total_row_sha256"],
        "stitch_members": {f"m{mid}": {
            "bytes": s["stitch"]["members"][f"m{mid}"]["bytes"],
            "count": s["stitch"]["members"][f"m{mid}"]["count"],
            "sha256": s["stitch"]["members"][f"m{mid}"]["sha256"]}
            for mid in STITCH_MEMBERS},
        "final_members": s["container"]["members"],
        "chi": {k: s["chi"][k] for k in
                ("raw_entries_local", "raw_local_bytes", "raw_union_sha256",
                 "raw_order_equals", "raw_multiset_equals", "chunks_local_bytes",
                 "chunks_sha256", "chunks_union_equals_oracle")},
        "tail": s["tail"],
        "refusals": len(s["refusals"]),
        "forbidden_spools": 0,
    }


def full_measurements(s):
    w = s["working_set"]
    rc = w["rank_cache"]
    lb = s["local_bands"]
    return {
        "bands": len(lb),
        "fixture": s["fixture"],
        "target_rows": s["target_rows"],
        "selection": {
            "summary": s["selection"]["summary"],
            "file_bytes": w["selection_files_bytes"],
            "dir_bytes": w["selection_dir_bytes"],
            "compact": w["selection_compact"],
            "selected_type_records": s["selection"]["summary"]["selected_type_records"],
        },
        "cache": {
            "file_bytes": rc["cache_file_bytes"],
            "build": rc["build"],
            "verify": rc["verify"],
            "manifest_page_loads_sum": rc["manifest_page_loads_sum"],
            "emit_page_loads_sum": rc["emit_page_loads_sum"],
            "emit_hits_sum": rc["emit_hits_sum"],
            "emit_misses_sum": rc["emit_misses_sum"],
            "emit_records_cached_sum": rc["emit_records_cached_sum"],
            "emit_records_computed_sum": rc["emit_records_computed_sum"],
            "emit_groups_cached_sum": rc["emit_groups_cached_sum"],
        },
        "working_set": w,
        "local_emit_maxrss_kb_max": w["local_emit_maxrss_kb_max"],
        "global_emit_maxrss_kb": w["global_emit_maxrss_kb"],
        "per_band": [{
            "index": b["index"], "lo_hex": b["lo_hex"], "hi_hex": b["hi_hex"],
            "rows": b["rows"], "descriptors": b["descriptor_count"],
            "types": b["type_count"], "ranks": b["rank_count"],
            "row_base": b["row_base"], "row_end": b["row_end"],
            "run_base": b["run_base"], "runs": b["runs"],
            "runs_mod_1024": b["runs_mod_1024"],
            "end_boundary": b["end_boundary"],
            "row_sha256": b["row_sha256"],
            "emit": b["emit"],
            "emit_maxrss_kb": b["emit_maxrss_kb"],
            "cache_manifest": b["rank_cache_manifest"],
            "cache_emit": b["rank_cache_emit"],
            "group_bytes": b["group_bytes"], "carry_bytes": b["carry_file"]["bytes"],
            "carry_fixes": b["carry_file"]["fixes"],
            "chi_raw_bytes": b["chi_raw_bytes"], "chi_chunks_bytes": b["chi_chunks_bytes"],
            "tail_bytes": b["tail_bytes"],
        } for b in lb],
    }


def scaling(m100, m1g, label):
    w1 = m1g["working_set"]
    w0 = m100["working_set"]
    def ratio(a, b):
        return (float(a) / float(b)) if b else None
    rows0 = m100["fixture"]["n_rows"] - 1
    rows1 = m1g["fixture"]["n_rows"] - 1
    return {
        "label": label,
        "rows_ratio": ratio(rows1, rows0),
        "selection_bytes_ratio": ratio(w1["selection_files_bytes"], w0["selection_files_bytes"]),
        "cache_file_bytes_ratio": ratio(w1["rank_cache"]["cache_file_bytes"],
                                        w0["rank_cache"]["cache_file_bytes"]),
        "local_metadata_sum_ratio": ratio(w1["local_metadata_bytes_sum"],
                                          w0["local_metadata_bytes_sum"]),
        "metadata_per_mrow_100m": w0["local_metadata_bytes_sum"] / rows0 * 1e6,
        "metadata_per_mrow_1g": w1["local_metadata_bytes_sum"] / rows1 * 1e6,
        "rank_map_s_ratio": ratio(w1["local_rank_map_s_sum"], w0["local_rank_map_s_sum"]),
        "view_s_ratio": ratio(w1["local_view_s_sum"], w0["local_view_s_sum"]),
        "expand_s_ratio": ratio(w1["local_expand_s_sum"], w0["local_expand_s_sum"]),
        "emit_wall_s_ratio": ratio(w1["local_emit_wall_s_sum"], w0["local_emit_wall_s_sum"]),
        "working_disk_ratio": ratio(w1["work_total_bytes_before_final"],
                                    w0["work_total_bytes_before_final"]),
        "rss_max_ratio": ratio(w1["local_emit_maxrss_kb_max"],
                               w0["local_emit_maxrss_kb_max"]),
        "metadata_ratio_vs_global_view_100m": w0["metadata_ratio_vs_global_view"],
        "metadata_ratio_vs_global_view_1g": w1["metadata_ratio_vs_global_view"],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path, default=Path("/tmp/w52-gate"))
    ap.add_argument("--evidence", type=Path, required=True)
    ap.add_argument("--cpus", default="128-191")
    ap.add_argument("--legacy-cpus", default="4-7")
    ap.add_argument("--workers", type=int, default=64)
    ap.add_argument("--grant-1g", type=int, default=8 << 30)
    ap.add_argument("--grant-100m", type=int, default=4 << 30)
    ap.add_argument("--timeout", type=int, default=14400)
    ap.add_argument("--full-1g-work", type=Path, default=Path("/tmp/w52-1g-full2"))
    ap.add_argument("--full-1g-evidence", type=Path, default=Path("/tmp/w52-ev/full-1g2"))
    ap.add_argument("--reuse-full-1g", action="store_true")
    ap.add_argument("--full-1g-monitor", action="append", default=[])
    ap.add_argument("--full-1g-load-start", type=Path)
    ap.add_argument("--legacy-1g-evidence", type=Path, default=Path("/tmp/w52-ev/full-1g"))
    ap.add_argument("--legacy-1g-work", type=Path, default=Path("/tmp/w52-1g-full"))
    ap.add_argument("--legacy-1g-monitor", action="append", default=[])
    ap.add_argument("--oldpath-lab", type=Path, default=Path("/tmp/w52-old-src/lab_cache_old"))
    ap.add_argument("--oldpath-bands", default="")
    ap.add_argument("--proto-100m-work", type=Path, default=Path("/tmp/w52-100m-full"))
    ap.add_argument("--reuse-proto-100m", action="store_true")
    ap.add_argument("--skip-proto-100m", action="store_true")
    ap.add_argument("--skip-legacy", action="store_true")
    ap.add_argument("--skip-regressions", action="store_true")
    ap.add_argument("--w39-work", type=Path, default=Path("/tmp/w52-w39-reg"))
    ap.add_argument("--w33-work", type=Path, default=Path("/tmp/w52-w33-reg"))
    a = ap.parse_args()
    ev = a.evidence
    ev.mkdir(parents=True, exist_ok=True)
    work = a.work
    work.mkdir(parents=True, exist_ok=True)
    commands = []
    env_base = dict(os.environ)
    for k in ("PFP_COMPRESSED_CHI_CHUNKS", "XSA_CTX_TAIL", "XSA_CTX_ROWS", "XSA_M20_LOOKUPS",
              "XSA_CTX_SIDEBAND", "XSA_CTX_SIDEBAND_FD", "PFP_LEXICAL_SUPERBAND",
              "PFP_SHAPE_RADIX_DIRECTORY", "XSA_PFP_FRAGMENT_WRITER", "XSA_SA_STRIDE",
              "PFP_PAGED_ROUTE_DIRECTORY", "PFP_PARALLEL_ROUTE_REFINE",
              "PFP_RANK_METADATA_CACHE", "PFP_RANK_CACHE_PAGES", "PFP_RANK_CACHE_CREDIT",
              "PFP_RANK_CACHE_VERIFY", "PFP_RANK_CACHE_CAP"):
        env_base.pop(k, None)
    env_cache = dict(env_base, PFP_LEXICAL_SUPERBAND="1", PFP_SHAPE_RADIX_DIRECTORY="1",
                     PFP_RANK_METADATA_CACHE="1")

    def rec(cmd):
        commands.append(" ".join(map(str, cmd)))

    def log_ev(name, data):
        p = ev / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            p.write_bytes(data)
        else:
            p.write_text(data)

    summary = {
        "lane": "W52 1 GB full lexical-superband exact pin + metadata compaction prototype",
        "base": "0158eb7a (W56 promotes W47/W48/W49 fast stack as unconditional only default xsa build)",
        "profile": "1g",
        "policy": ("lexical-superband remains a private gated prototype measured as a "
                   "disk/local-scale improvement for the single promoted default build path; "
                   "no new selectable builder, private flag/gate or default change. The "
                   "compact shared-store metadata reduction is folded into the existing "
                   "PFP_RANK_METADATA_CACHE private path for dense full-partition caches."),
        "pins": {"1g": {"sha256": PIN_1G, "bytes": BYTES_1G},
                 "100m": {"sha256": PIN_100M, "bytes": BYTES_100M}},
        "host": {"nproc": os.cpu_count(), "taskset_cpus": a.cpus,
                 "workers": a.workers, "loadavg_script_start": loadavg()},
        "result": None,
    }

    # ---- fixture stat/hashes (read-only inputs) ----
    raw1g = Path(RAW_1G); map1g = Path(MAP_1G); cols1g = Path(COLS_1G)
    raw100 = Path(RAW_100M); cols100 = Path(COLS_100M)
    summary["host"]["inputs"] = {
        "raw_1g": {"path": RAW_1G, "bytes": raw1g.stat().st_size,
                   "mtime_ns": raw1g.stat().st_mtime_ns},
        "map_1g": {"path": MAP_1G, "files": {
            p.name: {"bytes": p.stat().st_size, "mtime_ns": p.stat().st_mtime_ns}
            for p in sorted(map1g.iterdir())}},
        "columns_1g": {"path": COLS_1G, "files": {
            p.name: {"bytes": p.stat().st_size, "mtime_ns": p.stat().st_mtime_ns}
            for p in sorted(cols1g.iterdir())}},
        "raw_100m": {"path": RAW_100M, "bytes": raw100.stat().st_size,
                     "mtime_ns": raw100.stat().st_mtime_ns},
        "columns_100m": {"path": COLS_100M, "files": {
            p.name: {"bytes": p.stat().st_size, "mtime_ns": p.stat().st_mtime_ns}
            for p in sorted(cols100.iterdir())}},
    }

    # ---- full 1 GB run (compacted private cache path) ----
    full_ev = a.full_1g_evidence
    full_work = a.full_1g_work
    if a.reuse_full_1g:
        assert (full_ev / "summary.json").is_file(), full_ev / "summary.json"
        full_summary = json.loads((full_ev / "summary.json").read_text())
        shutil.copytree(full_ev, ev / "full-1g", dirs_exist_ok=True)
        mon_files = [Path(p) for p in a.full_1g_monitor]
        mon = load_monitor(mon_files)
        (ev / "monitor").mkdir(parents=True, exist_ok=True)
        for p in mon_files:
            if p.is_file():
                shutil.copyfile(p, ev / "monitor" / p.name)
            s = Path(str(p) + ".summary.json")
            if s.is_file():
                shutil.copyfile(s, ev / "monitor" / s.name)
        if a.full_1g_load_start and a.full_1g_load_start.is_file():
            lines = a.full_1g_load_start.read_text().splitlines()
            for idx, line in enumerate(lines):
                parts = line.split()
                if len(parts) >= 3:
                    try:
                        vals = [float(x) for x in parts[:3]]
                    except ValueError:
                        continue
                    if idx > 0 and all(v < 10000 for v in vals):
                        summary["host"]["loadavg_start"] = vals
                        summary["host"]["concurrent_at_start"] = lines[idx + 1:]
                        break
    else:
        cmd = ["taskset", "-c", a.cpus, sys.executable, FULL_GATE, "--profile", "1g",
               "--work", full_work, "--evidence", full_ev,
               "--compact-selection", "--shared-rank-cache",
               "--workers", str(a.workers), "--grant", str(a.grant_1g),
               "--timeout", str(a.timeout)]
        rec(cmd)
        rc, out, err = run_monitored(cmd, ev / "monitor" / "monitor-1g.jsonl",
                                     timeout=a.timeout + 600, env=env_base)
        log_ev("full-1g/gate.stdout", out)
        log_ev("full-1g/gate.stderr", err)
        assert rc == 0, err.decode(errors="replace")[-4000:]
        full_summary = json.loads((full_ev / "summary.json").read_text())
        mon = load_monitor([ev / "monitor" / "monitor-1g.jsonl"])
    summary["host"]["loadavg_end"] = loadavg()
    fchecks = verify_full_summary(full_summary, "1g", PIN_1G, BYTES_1G, 1000000666)
    fm1g = full_measurements(full_summary)
    mon_bands = mon.get("bands", {})
    for entry in fm1g["per_band"]:
        i = entry["index"]
        selp = full_work / "selection" / f"selection-{i}.bin"
        entry["selection_bytes"] = selp.stat().st_size if selp.is_file() else None
        mb = mon_bands.get(str(i), {})
        entry["monitor_peak_rss_kb"] = mb.get("peak_rss_kb")
        entry["monitor_peak_pss_kb"] = mb.get("peak_pss_kb")
    w1 = full_summary["working_set"]
    summary["full_1g_compacted"] = {
        "checks": fchecks,
        "measurements": fm1g,
        "plan": full_summary["plan"],
        "directory": full_summary["directory"],
        "refusals": full_summary["refusals"],
        "w30_selector_parity": full_summary["w30_selector_parity"],
        "continue_probe": {k: v for k, v in full_summary["continue_probe"].items() if k != "emit_a"},
        "equal_key_closure": full_summary["equal_key_closure"],
        "tiny_band": full_summary["tiny_band"],
        "oracle": full_summary["oracle"],
        "stitch_line": full_summary["stitch"]["line"],
        "working_disk_ledger": {k: w1[k] for k in (
            "selection_files_bytes", "selection_dir_bytes", "local_groups_bytes",
            "carry_bytes_total", "chi_raw_fragments_bytes", "chi_chunks_bytes",
            "tail_partials_bytes", "oracle_group_bytes", "oracle_chi_bytes",
            "combined_group_bytes", "final_container_bytes",
            "work_total_bytes_before_final", "local_postings_bytes_sum",
            "local_pages_bytes_sum", "local_arena_bytes_sum")},
        "shared_store": {
            "file_bytes": full_summary["shared_rank_cache"]["bytes"],
            "sha256": full_summary["shared_rank_cache"]["sha256"],
            "build": full_summary["shared_rank_cache"]["build"],
            "verify": full_summary["shared_rank_cache"]["verify"],
            "store_bytes": int(full_summary["shared_rank_cache"]["build"]["records"]) * 24 +
                           int(full_summary["shared_rank_cache"]["build"]["groups"]) * 20 +
                           int(full_summary["shared_rank_cache"]["build"]["rmq_values"]) * 4,
        },
    }
    summary["resources_1g"] = mon

    # ---- 100 MB old-path reference (W39 receipt) ----
    w39_ref = json.loads(W39_FULL_100M.read_text())
    m100_old = full_measurements(w39_ref)
    summary["reference_100m_oldpath"] = {
        "source": str(W39_FULL_100M),
        "container_pin": w39_ref["container"]["sha256"],
        "bytes": w39_ref["container"]["bytes"],
        "rows_total": w39_ref["coverage"]["rows_total"],
        "run_total": w39_ref["coverage"]["run_total"],
        "local_metadata_bytes_sum": w39_ref["working_set"]["local_metadata_bytes_sum"],
        "work_total_bytes_before_final": w39_ref["working_set"]["work_total_bytes_before_final"],
        "measurements": m100_old,
    }

    # ---- legacy old-path 1 GB per-band measurements (run1 partial + probes) ----
    legacy = {"bands": {}, "source": {}}
    if not a.skip_legacy:
        lev = a.legacy_1g_evidence
        lwork = a.legacy_1g_work
        lmon = load_monitor([Path(p) for p in a.legacy_1g_monitor])
        if lmon["samples"]:
            summary["resources_1g_legacy_oldpath_partial"] = lmon
        legacy_reason = {}
        for i in range(len(full_summary["local_bands"])):
            emit_p = lev / f"emit-{i}.stderr"
            man_p = lev / f"manifest-{i}.stderr"
            rec_old = None
            if emit_p.is_file():
                txt = emit_p.read_text(errors="replace")
                el = find_line(txt, "SUPERBAND_EMIT_LOCAL")
                rss_p = lwork / f"rss-emit-{i}.txt"
                rss_kb = None
                if rss_p.is_file():
                    vals = [l.split("=", 1)[1] for l in rss_p.read_text().splitlines()
                            if l.startswith("MAXRSS_KB=")]
                    if vals:
                        rss_kb = int(vals[-1])
                rec_old = {
                    "source": "legacy_run_emit",
                    "rows": int(el["rows"]), "descriptors": int(el["descriptors"]),
                    "types": int(full_summary["local_bands"][i]["type_count"]),
                    "ranks": int(full_summary["local_bands"][i]["rank_count"]),
                    "metadata_bytes": int(el["local_metadata_bytes"]),
                    "view_s": float(el["view_s"]), "rank_map_s": float(el["rank_map_s"]),
                    "route_s": float(el["route_s"]), "expand_s": float(el["expand_s"]),
                    "total_s": float(el["total_s"]), "maxrss_kb": rss_kb,
                    "emit_measured": True,
                }
            elif man_p.is_file():
                txt = man_p.read_text(errors="replace")
                ml = find_line(txt, "SUPERBAND_MANIFEST")
                rec_old = {
                    "source": "legacy_run_manifest",
                    "rows": int(ml["rows"]), "descriptors": int(ml["descriptors"]),
                    "types": int(ml["types"]), "ranks": int(ml["ranks"]),
                    "metadata_bytes": int(ml["metadata_bytes"]),
                    "view_s": float(ml["view_s"]), "rank_map_s": float(ml["rank_s"]),
                    "route_s": None, "expand_s": None, "total_s": None,
                    "maxrss_kb": None, "emit_measured": False,
                }
            if rec_old is not None:
                legacy["bands"][str(i)] = rec_old
        # compare legacy old-path manifests/states with the compacted full run
        for i in range(len(full_summary["local_bands"])):
            lman = lev / f"manifest-{i}.json"
            if lman.is_file():
                a1 = strip_scratch(json.loads(lman.read_text()))
                b1 = strip_scratch(json.loads((full_work / f"manifest-{i}.json").read_text()))
                assert a1 == b1, (i, "legacy/compacted manifest differs")
                legacy.setdefault("manifest_equal_bands", []).append(i)
            lst = lev / f"state-{i}.txt"
            if lst.is_file():
                assert lst.read_bytes() == (full_work / f"state-{i}.txt").read_bytes(), (i, "state")
        # old-path manifest probes for bands without legacy lines
        missing = [i for i in range(len(full_summary["local_bands"]))
                   if str(i) not in legacy["bands"]]
        if a.oldpath_bands:
            missing = [int(x) for x in a.oldpath_bands.split(",") if x.strip()]
        legacy_probe_dir = ev / "legacy-1g-oldpath-manifests"
        if missing and a.oldpath_lab.is_file():
            legacy_probe_dir.mkdir(parents=True, exist_ok=True)
            cache1g = full_work / "shared-rank-cache.bin"
            for i in missing:
                b = full_summary["local_bands"][i]
                cmd = [a.oldpath_lab, "manifest", RAW_1G, COLS_1G, b["hi_hex"]]
                if b["lo_hex"]:
                    cmd += ["--key-lo", b["lo_hex"]]
                cmd += ["--selection", str(full_work / "selection" / f"selection-{i}.bin"),
                        "--rank-cache", str(cache1g)]
                if i > 0:
                    cmd += ["--prev-state", str(full_work / f"state-{i - 1}.txt"),
                            "--carry-in", str(full_work / f"art-{i - 1}" / "carry")]
                outp = legacy_probe_dir / f"manifest-{i}.json"
                stp = legacy_probe_dir / f"state-{i}.txt"
                rssp = legacy_probe_dir / f"rss-{i}.txt"
                errp = legacy_probe_dir / f"manifest-{i}.stderr"
                cmd += ["--out", str(outp), "--state-out", str(stp)]
                if outp.is_file() and stp.is_file() and errp.is_file() and rssp.is_file():
                    txt = errp.read_text(errors="replace")
                else:
                    rec(cmd)
                    rcmd = ["taskset", "-c", a.legacy_cpus, "/usr/bin/time",
                            "-f", "MAXRSS_KB=%M", "-o", str(rssp)] + cmd
                    p = sp.run(list(map(str, rcmd)), capture_output=True, timeout=a.timeout,
                               env=env_cache)
                    txt = p.stderr.decode(errors="replace")
                    errp.write_text(txt)
                    assert p.returncode == 0, txt[-4000:]
                man = json.loads(outp.read_text())
                assert strip_scratch(man) == strip_scratch(
                    json.loads((full_work / f"manifest-{i}.json").read_text())), \
                    (i, "oldpath probe manifest differs from compacted run")
                assert stp.read_bytes() == (full_work / f"state-{i}.txt").read_bytes()
                legacy.setdefault("manifest_equal_bands", []).append(i)
                ml = find_line(txt, "SUPERBAND_MANIFEST")
                vals = [l.split("=", 1)[1] for l in rssp.read_text().splitlines()
                        if l.startswith("MAXRSS_KB=")]
                legacy["bands"][str(i)] = {
                    "source": "oldpath_manifest_probe",
                    "rows": int(ml["rows"]), "descriptors": int(ml["descriptors"]),
                    "types": int(ml["types"]), "ranks": int(ml["ranks"]),
                    "metadata_bytes": int(ml["metadata_bytes"]),
                    "view_s": float(ml["view_s"]), "rank_map_s": float(ml["rank_s"]),
                    "route_s": None, "expand_s": None, "total_s": None,
                    "maxrss_kb": int(vals[-1]) if vals else None,
                    "emit_measured": False,
                }
        legacy["missing_bands"] = [i for i in range(len(full_summary["local_bands"]))
                                   if str(i) not in legacy["bands"]]
        old_meta_sum = sum(v["metadata_bytes"] for v in legacy["bands"].values())
        new_meta_sum = fm1g["working_set"]["local_metadata_bytes_sum"]
        old_rank_sum = sum(v["rank_map_s"] for v in legacy["bands"].values())
        old_view_sum = sum(v["view_s"] for v in legacy["bands"].values())
        new_rank_sum = fm1g["working_set"]["local_rank_map_s_sum"]
        new_view_sum = fm1g["working_set"]["local_view_s_sum"]
        store_bytes = summary["full_1g_compacted"]["shared_store"]["store_bytes"]
        legacy["aggregate"] = {
            "bands_measured": len(legacy["bands"]),
            "oldpath_metadata_bytes_sum": old_meta_sum,
            "compacted_metadata_bytes_sum": new_meta_sum,
            "metadata_reduction": old_meta_sum / max(1, new_meta_sum),
            "compacted_plus_store_bytes": new_meta_sum + store_bytes,
            "metadata_reduction_plus_store": old_meta_sum / max(1, new_meta_sum + store_bytes),
            "oldpath_rank_map_s_sum": old_rank_sum,
            "compacted_rank_map_s_sum": new_rank_sum,
            "rank_map_speedup": old_rank_sum / max(1e-9, new_rank_sum),
            "oldpath_view_s_sum": old_view_sum,
            "compacted_view_s_sum": new_view_sum,
            "view_speedup": old_view_sum / max(1e-9, new_view_sum),
            "oldpath_emit_measured_bands": sorted(
                int(k) for k, v in legacy["bands"].items() if v["emit_measured"]),
            "oldpath_emit_total_s_sum_measured": sum(
                v["total_s"] for v in legacy["bands"].values() if v["total_s"] is not None),
        }
        summary["legacy_oldpath_1g"] = legacy
        # old-path 100 MB -> 1 GB observed scaling (metadata/rank/view full bands)
        summary["scaling_oldpath_100m_to_1g_observed"] = {
            "rows_ratio": (full_summary["fixture"]["n_rows"] - 1) /
                          (w39_ref["fixture"]["n_rows"] - 1),
            "selection_bytes_ratio": w1["selection_files_bytes"] /
                                     w39_ref["working_set"]["selection_files_bytes"],
            "cache_file_bytes_ratio": w1["rank_cache"]["cache_file_bytes"] /
                                      w39_ref["working_set"]["rank_cache"]["cache_file_bytes"],
            "local_metadata_sum_ratio": old_meta_sum /
                                        w39_ref["working_set"]["local_metadata_bytes_sum"],
            "rank_map_s_ratio": old_rank_sum /
                                w39_ref["working_set"]["local_rank_map_s_sum"],
            "view_s_ratio": old_view_sum / w39_ref["working_set"]["local_view_s_sum"],
            "bands": len(legacy["bands"]),
        }

    # ---- prototype 100 MB full gate (compacted cache path) ----
    proto100_work = a.proto_100m_work
    proto100_ev = ev / "w39-regression" / "full-100m"
    proto100_summary = None
    if not a.skip_proto_100m:
        if a.reuse_proto_100m and (proto100_ev / "summary.json").is_file():
            proto100_summary = json.loads((proto100_ev / "summary.json").read_text())
        else:
            cmd = ["taskset", "-c", a.cpus, sys.executable, FULL_GATE, "--profile", "100m",
                   "--work", proto100_work, "--evidence", proto100_ev,
                   "--compact-selection", "--shared-rank-cache",
                   "--workers", str(a.workers), "--grant", str(a.grant_100m),
                   "--timeout", str(a.timeout)]
            rec(cmd)
            rc, out, err = run_monitored(cmd, ev / "monitor" / "monitor-proto-100m.jsonl",
                                         timeout=a.timeout + 600, env=env_base)
            log_ev("w39-regression/full-100m/gate.stdout", out)
            log_ev("w39-regression/full-100m/gate.stderr", err)
            assert rc == 0, err.decode(errors="replace")[-4000:]
            proto100_summary = json.loads((proto100_ev / "summary.json").read_text())
        pchecks = verify_full_summary(proto100_summary, "100m", PIN_100M, BYTES_100M,
                                      100000504, 38647521, ROW_SHA_100M)
        pm = full_measurements(proto100_summary)
        pb = proto100_summary["local_bands"]
        wb = w39_ref["local_bands"]
        assert len(pb) == len(wb) == 12
        for i in range(12):
            assert pb[i]["row_sha256"] == wb[i]["row_sha256"], (i, "row hash")
            pman = json.loads((proto100_ev / f"manifest-{i}.json").read_text())
            rman = json.loads((W39_RECEIPT / "full-100m" / f"manifest-{i}.json").read_text())
            assert strip_scratch(pman) == strip_scratch(rman), (i, "manifest differs")
        ret_sum = pm["working_set"]["local_metadata_bytes_sum"]
        cache_bytes = int(proto100_summary["shared_rank_cache"]["bytes"])
        store_bytes = int(proto100_summary["shared_rank_cache"]["build"]["records"]) * 24 + \
                      int(proto100_summary["shared_rank_cache"]["build"]["groups"]) * 20 + \
                      int(proto100_summary["shared_rank_cache"]["build"]["rmq_values"]) * 4
        summary["prototype_100m"] = {
            "checks": pchecks,
            "manifests_equal_w39_all_12": True,
            "row_hashes_equal_w39_all_12": True,
            "measurements": pm,
            "compaction": {
                "baseline_local_metadata_bytes_sum":
                    w39_ref["working_set"]["local_metadata_bytes_sum"],
                "prototype_retained_metadata_bytes_sum": ret_sum,
                "retained_reduction_vs_w39":
                    w39_ref["working_set"]["local_metadata_bytes_sum"] / max(1, ret_sum),
                "shared_store_bytes": store_bytes,
                "cache_file_bytes": cache_bytes,
                "retained_plus_store_bytes": ret_sum + store_bytes,
                "total_workspace_reduction_vs_w39":
                    w39_ref["working_set"]["local_metadata_bytes_sum"] /
                    max(1, ret_sum + store_bytes),
                "metadata_ratio_vs_global_view": pm["working_set"]["metadata_ratio_vs_global_view"],
                "rank_map_s_sum": pm["working_set"]["local_rank_map_s_sum"],
                "view_s_sum": pm["working_set"]["local_view_s_sum"],
                "emit_wall_s_sum": pm["working_set"]["local_emit_wall_s_sum"],
                "local_emit_maxrss_kb_max": pm["working_set"]["local_emit_maxrss_kb_max"],
                "baseline_rank_map_s_sum": w39_ref["working_set"]["local_rank_map_s_sum"],
                "baseline_view_s_sum": w39_ref["working_set"]["local_view_s_sum"],
                "baseline_emit_wall_s_sum": w39_ref["working_set"]["local_emit_wall_s_sum"],
                "baseline_emit_maxrss_kb_max": w39_ref["working_set"]["local_emit_maxrss_kb_max"],
            },
        }
        summary["scaling_compacted_100m_to_1g"] = scaling(pm, fm1g, "compacted 100MB -> 1GB")

    # ---- in-process shared-store probes (one SharedStore across bands) ----
    probe_summary = {}
    lab_full = proto100_work / "lexical_superband_full_lab"
    if proto100_summary is not None and lab_full.is_file():
        cache100 = proto100_summary["shared_rank_cache"]["path"]
        sels100 = [str(proto100_work / "selection" / f"selection-{i}.bin") for i in range(12)]
        total_pages = int(proto100_summary["shared_rank_cache"]["build"]["record_pages"]) + \
                      int(proto100_summary["shared_rank_cache"]["build"]["group_pages"])
        for pages in (8, 20000):
            cmd = ["taskset", "-c", a.legacy_cpus, lab_full, "shared-rank-probe",
                   RAW_100M, COLS_100M, cache100, "--shared-cache-pages", str(pages)] + sels100
            rec(cmd)
            p = sp.run(list(map(str, cmd)), capture_output=True, timeout=a.timeout, env=env_cache)
            txt = p.stderr.decode(errors="replace")
            log_ev(f"proto-100m-probe-{pages}.stderr", p.stderr)
            assert p.returncode == 0, txt[-4000:]
            line = find_line(txt, "PFP_SUPERBAND_SHARED_PROBE")
            assert int(line["misses"]) == 0, line
            assert int(line["page_loads"]) == total_pages, (line, total_pages)
            assert int(line["hits"]) == w39_ref["working_set"]["rank_cache"]["emit_hits_sum"]
            assert int(line["records_cached"]) == w39_ref["working_set"]["rank_cache"]["emit_records_cached_sum"]
            assert int(line["groups_cached"]) == w39_ref["working_set"]["rank_cache"]["emit_groups_cached_sum"]
            probe_summary[f"100m_{pages}_pages"] = line
        summary["probe_100m"] = {
            "lines": probe_summary, "closure_counts_equal_w39": True,
            "retained_metadata_bytes_sum": int(probe_summary["100m_8_pages"]["retained_metadata_bytes_sum"]),
            "store_bytes": int(probe_summary["100m_8_pages"]["store_bytes"]),
        }
    if lab_full.is_file() and (full_work / "shared-rank-cache.bin").is_file():
        nbands = len(full_summary["local_bands"])
        sels1g = [str(full_work / "selection" / f"selection-{i}.bin") for i in range(nbands)]
        cmd = ["taskset", "-c", a.cpus, lab_full, "shared-rank-probe",
               RAW_1G, COLS_1G, str(full_work / "shared-rank-cache.bin"),
               "--shared-cache-pages", "8"] + sels1g
        rec(cmd)
        rc, out, err = run_monitored(cmd, ev / "monitor" / "monitor-probe-1g.jsonl",
                                     timeout=a.timeout, env=env_cache)
        log_ev("proto-1g-probe.stderr", err)
        txt = err.decode(errors="replace")
        assert rc == 0, txt[-4000:]
        line = find_line(txt, "PFP_SUPERBAND_SHARED_PROBE")
        band_lines = [fields(s) for s in txt.splitlines()
                      if s.startswith("PFP_SUPERBAND_SHARED_STORE_BAND ")]
        assert len(band_lines) == nbands
        wrc = full_summary["working_set"]["rank_cache"]
        total_pages = int(wrc["build"]["record_pages"]) + int(wrc["build"]["group_pages"])
        assert int(line["misses"]) == 0, line
        assert int(line["page_loads"]) == total_pages, (line, total_pages)
        assert int(line["hits"]) == wrc["emit_hits_sum"]
        assert int(line["records_cached"]) == wrc["emit_records_cached_sum"]
        assert int(line["groups_cached"]) == wrc["emit_groups_cached_sum"]
        probe_ret = int(line["retained_metadata_bytes_sum"])
        gate_ret = fm1g["working_set"]["local_metadata_bytes_sum"]
        # Per-band narrow_bytes includes sizeof(SuperbandView), which differs by a
        # constant compile-unit padding (432 B/band) between the full lab and the
        # band lab; the vector payloads are identical.
        assert abs(probe_ret - gate_ret) <= nbands * 1024, (probe_ret, gate_ret)
        summary["probe_1g"] = {
            "line": line,
            "per_band": [dict(b, metadata_bytes=int(b["metadata_bytes"]),
                              head_bytes=int(b["head_bytes"]),
                              closure_bytes=int(b["closure_bytes"]),
                              rank_s=float(b["rank_s"]), view_s=float(b["view_s"]),
                              rows=int(b["rows"]), types=int(b["types"]),
                              ranks=int(b["ranks"])) for b in band_lines],
            "closure_counts_equal_full_gate": True,
            "retained_metadata_bytes_sum": probe_ret,
            "full_gate_retained_metadata_bytes_sum": gate_ret,
            "retained_metadata_probe_vs_gate_delta_bytes": probe_ret - gate_ret,
            "retained_metadata_probe_vs_gate_delta_per_band_bytes": (probe_ret - gate_ret) / nbands,
            "store_bytes": int(line["store_bytes"]),
            "store_load_page_loads": int(line["store_load_page_loads"]),
            "store_load_page_bytes": int(line["store_load_page_bytes"]),
            "baseline_oldpath_metadata_bytes_sum":
                summary.get("legacy_oldpath_1g", {}).get("aggregate", {}).get(
                    "oldpath_metadata_bytes_sum"),
            "retained_reduction_vs_oldpath":
                (summary.get("legacy_oldpath_1g", {}).get("aggregate", {}).get(
                    "oldpath_metadata_bytes_sum", 0) /
                 max(1, int(line["retained_metadata_bytes_sum"]))) or None,
            "retained_plus_store_reduction_vs_oldpath":
                (summary.get("legacy_oldpath_1g", {}).get("aggregate", {}).get(
                    "oldpath_metadata_bytes_sum", 0) /
                 max(1, int(line["retained_metadata_bytes_sum"]) + int(line["store_bytes"]))) or None,
            "rank_s_sum": float(line["rank_s"]), "view_s_sum": float(line["view_s"]),
        }

    # ---- regressions: W39 gate (incl. W35 100m) and W33 default gate ----
    if not a.skip_regressions:
        if proto100_summary is not None:
            w39_dir = ev / "w39-regression"
            w39_dir.mkdir(parents=True, exist_ok=True)
            if not (w39_dir / "full-100m" / "summary.json").is_file():
                (w39_dir / "full-100m").mkdir(parents=True, exist_ok=True)
                shutil.copyfile(proto100_ev / "summary.json", w39_dir / "full-100m" / "summary.json")
            cmd = [sys.executable, W39_GATE, "--profile", "100m",
                   "--reuse-full-work", proto100_work, "--work", a.w39_work,
                   "--evidence", w39_dir, "--timeout", str(a.timeout)]
            rec(cmd)
            rc, out, err = run_monitored(cmd, ev / "monitor" / "monitor-w39.jsonl",
                                         timeout=a.timeout + 600, env=env_base)
            log_ev("w39-regression/gate.stderr", err)
            assert rc == 0, err.decode(errors="replace")[-6000:]
            w39 = json.loads((w39_dir / "summary.json").read_text())
            assert w39["result"] == "SUPERBAND_SELECTION_RANK_CACHE_GATE_PASS"
            summary.setdefault("regressions", {})["w39"] = {
                "result": w39["result"],
                "container_pin": w39["full_gate"]["container_pin"],
                "rows_total": w39["full_gate"]["rows_total"],
                "cache_bytes": w39["cache"]["file_bytes"],
                "cache_sha256": w39["cache"]["sha256"],
                "shared_probe": w39["shared_reader_probe"],
                "w35_100m": w39.get("w35_regression"),
            }
        w33_dir = ev / "w33-regression"
        cmd = ["taskset", "-c", a.cpus, sys.executable, FULL_GATE, "--profile", "100m",
               "--work", a.w33_work, "--evidence", w33_dir,
               "--workers", str(a.workers), "--grant", str(a.grant_100m),
               "--timeout", str(a.timeout)]
        rec(cmd)
        rc, out, err = run_monitored(cmd, ev / "monitor" / "monitor-w33.jsonl",
                                     timeout=a.timeout + 600, env=env_base)
        log_ev("w33-regression/gate.stderr", err)
        assert rc == 0, err.decode(errors="replace")[-6000:]
        w33 = json.loads((w33_dir / "summary.json").read_text())
        c33 = verify_full_summary(w33, "100m", PIN_100M, BYTES_100M, 100000504,
                                  38647521, ROW_SHA_100M)
        summary.setdefault("regressions", {})["w33_default"] = {
            "checks": c33,
            "selection_compact": w33["working_set"]["selection_compact"],
            "local_metadata_bytes_sum": w33["working_set"]["local_metadata_bytes_sum"],
            "refusals": len(w33["refusals"]),
        }

    # ---- input immutability + forbidden spool audit ----
    summary["host"]["inputs_unchanged"] = {
        "raw_1g": (raw1g.stat().st_mtime_ns == summary["host"]["inputs"]["raw_1g"]["mtime_ns"] and
                   raw1g.stat().st_size == summary["host"]["inputs"]["raw_1g"]["bytes"]),
        "columns_1g": ({p.name: {"bytes": p.stat().st_size, "mtime_ns": p.stat().st_mtime_ns}
                        for p in sorted(cols1g.iterdir())} ==
                       summary["host"]["inputs"]["columns_1g"]["files"]),
        "raw_100m": (raw100.stat().st_mtime_ns == summary["host"]["inputs"]["raw_100m"]["mtime_ns"] and
                     raw100.stat().st_size == summary["host"]["inputs"]["raw_100m"]["bytes"]),
    }
    bad_spools = []
    for base in (ev, a.proto_100m_work):
        if base.is_dir():
            for pat in FORBIDDEN:
                bad_spools.extend(str(p) for p in base.rglob(pat))
    assert not bad_spools, f"forbidden spool artifacts: {bad_spools[:5]}"
    summary["forbidden_spools"] = []

    summary["commands"] = commands
    summary["result"] = "W52_LEXICAL_SUPERBAND_1G_FULL_GATE_PASS"
    log_ev("commands.txt", "\n".join(commands) + "\n")
    log_ev("summary.json", json.dumps(summary, indent=2, sort_keys=True) + "\n")
    src = [
        "xsa/runtime/rolling/occurrence_rank_cache.hpp",
        "xsa/runtime/rolling/lexical_superband.hpp",
        "xsa/runtime/rolling/lexical_superband_full.hpp",
        "xsa/tests/lexical_superband_lab.cpp",
        "xsa/tests/lexical_superband_full_lab.cpp",
        "xsa/tests/lexical_superband_full_gate.py",
        "xsa/tests/superband_selection_rank_cache_gate.py",
        "xsa/tests/superband_rank_cache_gate.py",
        "xsa/tests/shape_radix_directory_gate.py",
        "xsa/tests/lexical_superband_1g_full_w52_gate.py",
        "xsa/tests/lexical_superband_w52_monitor.py",
        "gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/"
        "superband-selection-rank-cache/full-100m/summary.json",
    ]
    lines = []
    for rel in src:
        q = ROOT / rel
        if q.exists():
            lines.append(f"{sha_file(q)}  {rel}")
    log_ev("source.sha256", "\n".join(lines) + "\n")
    print("W52_LEXICAL_SUPERBAND_1G_FULL_GATE_PASS "
          f"pin_1g={PIN_1G[:16]} bytes_1g={BYTES_1G} "
          f"bands_1g={len(full_summary['local_bands'])} "
          f"pin_100m={PIN_100M[:16]} bytes_100m={BYTES_100M}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
