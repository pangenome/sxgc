#!/usr/bin/env python3
"""Collect W49 receipt metrics from arm summaries and stage logs."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ARMS = [
    ("full-100m/base", "full-100m/base"),
    ("full-100m/overlap", "full-100m/overlap"),
    ("full-1g/base", "full-1g/base"),
    ("full-1g/overlap", "full-1g/overlap"),
    ("full-1g-lowgrant/base", "full-1g-lowgrant/base"),
    ("full-1g-lowgrant/overlap", "full-1g-lowgrant/overlap"),
    ("full-1g-oversize/base", "full-1g-oversize/base"),
    ("full-1g-oversize/overlap", "full-1g-oversize/overlap"),
    ("full-100m-g4/base", "full-100m-g4/base"),
    ("full-100m-g4/overlap", "full-100m-g4/overlap"),
    ("full-100m-g4/overlap-l2", "full-100m-g4/overlap-l2"),
    ("plan-10g/overlap", "plan-10g/overlap"),
]


def fields(line):
    return dict(t.split("=", 1) for t in line.split()[1:])


def lines_pref(text, prefix):
    return [fields(l) for l in text.splitlines() if l.startswith(prefix + " ")]


def one(rows):
    return rows[0] if rows else {}


def parse_arm(name, rel):
    d = ROOT / rel
    rec = {"arm": name}
    sp = d / "summary.json"
    if sp.is_file():
        rec.update(json.loads(sp.read_text()))
    sp = d / "stages.stderr"
    if not sp.is_file():
        return rec
    text = sp.read_text(errors="replace")
    policy = one(lines_pref(text, "PFP_WIRES_RUN_POLICY"))
    if policy:
        rec["mode"] = "stream" if policy.get("stream") == "1" else "retained_fallback"
        rec["policy_schedule"] = policy.get("schedule")
        rec["effective_lanes"] = int(policy["lanes"])
        rec["plan_ranges"] = int(policy["ranges"])
        rec["ready_credit"] = int(policy["ready_credit"])
        rec["scan_window"] = int(policy["scan_window"])
        rec["cert_threads"] = int(policy["cert_threads"])
    else:
        rec["mode"] = "base"
    fb = one(lines_pref(text, "PFP_WIRES_RUN_FALLBACK"))
    if fb:
        rec["fallback_reason"] = fb.get("reason")
    cert = one(lines_pref(text, "PFP_WIRES_RUN_CERT"))
    ocert = one(lines_pref(text, "ONE_EXPANSION_GRID_CERT"))
    if ocert:
        rec["cert_ops"] = int(ocert["ops"])
        rec["cert_after_head"] = int(ocert["after_head"])
        rec["cert_bytes"] = int(ocert["bytes"])
        rec["cert_cpu_s"] = float(ocert["cpu_s"])
    if cert:
        rec["cert_parallel"] = 1
        rec["cert_wall_s"] = float(cert["wall_s"])
        rec["cert_cpu_s_parallel"] = float(cert["cpu_s"])
    else:
        rec["cert_wall_s"] = rec.get("cert_cpu_s", 0.0)

    oval = one(lines_pref(text, "RANGE_FRAG_OVERLAP"))
    oph = one(lines_pref(text, "RANGE_FRAG_OVERLAP_PHASES"))
    if oval:
        rec["overlap_ranges"] = int(oval["ranges"])
        rec["overlap_scans"] = int(oval["scans"])
        rec["overlap_emits"] = int(oval["emits"])
        rec["overlap_rows"] = int(oval["rows"])
        rec["emit_order_calls"] = int(oval["order_calls"])
        rec["emit_order_desc"] = int(oval["order_desc"])
        rec["emit_expand_rows"] = int(oval["expand_rows"])
        rec["emit_order_s"] = float(oval["order_s"])
        rec["emit_expand_s"] = float(oval["expand_s"])
    if oph:
        rec["stream_wall_s"] = float(oph["stream_wall_s"])
        rec["scan_wall_sum"] = float(oph["scan_wall_sum"])
        rec["emit_wall_sum"] = float(oph["emit_wall_sum"])
        rec["lane_occupancy"] = float(oph["lane_occupancy"])
        rec["phase_proc_cpu_s"] = float(oph["proc_cpu_s"])
        rec["phase_child_cpu_s"] = float(oph["child_cpu_s"])
        rec["phase_total_cpu_s"] = float(oph["total_cpu_s"])
        rec["phase_avg_cores"] = float(oph["avg_cores"])
        rec["first_emit_start_s"] = float(oph["first_emit_start_s"])
        rec["last_scan_end_s"] = float(oph["last_scan_end_s"])
        rec["last_emit_end_s"] = float(oph["last_emit_end_s"])
        rec["overlap_s"] = float(oph["overlap_s"])
        rec["emit_before_all_scans"] = int(oph["emit_before_all_scans"])
        rec["pending_peak"] = int(oph["pending_peak"])
        rec["ready_queue_peak"] = int(oph["ready_queue_peak"])
        rec["credit_hits"] = int(oph["credit_hits"])
        rec["scan_inflight_peak"] = int(oph["scan_inflight_peak"])

    fp = one(lines_pref(text, "RANGE_FRAG_PLAN"))
    if fp:
        rec["plan_ranges"] = int(fp.get("ranges", rec.get("plan_ranges", 0)))
        rec["plan_jobs"] = int(fp.get("jobs", 0))
        rec["plan_n"] = int(fp.get("n", 0))
    wp = one(lines_pref(text, "RANGE_FRAG_WIRES_PHASES"))
    if wp:
        rec["effective_lanes"] = int(wp.get("lanes", rec.get("effective_lanes", 0)))
        rec["oversize_scan_s"] = float(wp["oversize_scan_s"])
        rec["retained_scan_s"] = float(wp["retained_scan_s"])
        rec["compose_s"] = float(wp["compose_s"])
        rec["replay_s"] = float(wp["replay_s"])
        rec["save_s"] = float(wp["save_s"])
        rec["wires_stage_s"] = float(wp["wires_s"])
        rec["lane_prepare_s"] = float(wp["lane_prepare_s"])
        rec["wires_lanes"] = int(wp["lanes"])
    wr = one(lines_pref(text, "RANGE_FRAG_WIRES"))
    if wr:
        rec["wires_runs"] = int(wr["runs"])
        rec["wires_order_calls"] = int(wr["order_calls"])
        rec["wires_order_desc"] = int(wr["order_desc"])
        rec["wires_expand_rows"] = int(wr["expand_rows"])
        rec["wires_order_s"] = float(wr["order_s"])
    ret = one(lines_pref(text, "RANGE_FRAG_RETAIN"))
    if ret:
        rec["slot_cap"] = int(ret["slot_cap"])
        rec["retained_ranges"] = int(ret["retained_ranges"])
        rec["nonretained_ranges"] = int(ret["nonretained_ranges"])
        rec["replayed"] = int(ret["replayed"])
        rec["replay_rows"] = int(ret["replay_rows"])
    run = one(lines_pref(text, "RANGE_FRAG_RUN"))
    if run:
        rec["run_ranges"] = int(run["ranges"])
        rec["run_rows"] = int(run.get("rows", 0))
        rec["run_expand_rows"] = int(run.get("expand_rows", 0))
        rec["run_wall_s"] = float(run.get("wall_s", 0.0))
        rec["run_order_calls"] = int(run.get("order_calls", 0))
        rec["run_order_desc"] = int(run.get("order_desc", 0))
    sess = one(lines_pref(text, "RANGE_FRAG_SESSION_PHASES"))
    if sess:
        rec["session_plan_s"] = float(sess["plan_s"])
        rec["session_wires_s"] = float(sess["wires_s"])
        rec["session_run_s"] = float(sess["run_s"])
        rec["session_wall_s"] = float(sess["session_wall_s"])
    rb = one(lines_pref(text, "RANGE_FRAG_ROUTE_BUILD"))
    if rb:
        rec["route_build_wall_s"] = float(rb.get("wall_s", 0.0))
    self_ = one(lines_pref(text, "RANGE_NATIVE_SELF"))
    if self_:
        rec["self_wall_s"] = float(self_["wall_s"])
        rec["self_user_s"] = float(self_["user_s"])
        rec["self_sys_s"] = float(self_["sys_s"])
        rec["self_maxrss_kib"] = int(self_["maxrss_kib"])
    scans = lines_pref(text, "RANGE_FRAG_SCAN")
    emits = lines_pref(text, "RANGE_FRAG_RANGE")
    rec["scan_lines"] = len(scans)
    rec["emit_lines"] = len(emits)
    rec["scan_wall_sum_log"] = sum(float(x["wall_s"]) for x in scans)
    rec["emit_wall_sum_log"] = sum(float(x["wall_s"]) for x in emits)
    if rec.get("mode") == "base" and scans and rec.get("oversize_scan_s", 0) > 0:
        eff = rec.get("wires_lanes", rec.get("effective_lanes", 0))
        rec["effective_lanes"] = eff
        rec["base_scan_occupancy"] = rec["scan_wall_sum_log"] / (eff * rec["oversize_scan_s"]) if eff else 0.0
        if rec.get("run_wall_s", 0) > 0:
            rec["base_emit_occupancy"] = rec["emit_wall_sum_log"] / (eff * rec["run_wall_s"])
    if rec.get("mode") == "retained_fallback" or (rec.get("mode") == "base" and rec.get("retained_ranges", 0) > 0):
        eff = rec.get("wires_lanes", 0)
        if eff and rec.get("retained_scan_s", 0) > 0:
            rec["base_scan_occupancy"] = rec["scan_wall_sum_log"] / (eff * rec["retained_scan_s"])
        if eff and rec.get("replay_s", 0) > 0:
            rec["base_emit_occupancy"] = rec["emit_wall_sum_log"] / (eff * rec["replay_s"])
    wires_run = rec.get("wires_stage_s", 0.0)
    if rec.get("mode") == "base":
        wires_run += rec.get("run_wall_s", 0.0)
    elif rec.get("mode") == "stream":
        wires_run = rec.get("wires_stage_s", 0.0)
    else:
        wires_run = rec.get("wires_stage_s", 0.0)
    rec["wires_run_phase_s"] = wires_run
    rec["session_wires_run_s"] = rec.get("session_wires_s", 0.0) + rec.get("session_run_s", 0.0)
    if rec.get("wall_s") and (rec.get("gnu_user_s") or rec.get("gnu_sys_s")):
        try:
            cpu = float(rec.get("gnu_user_s", 0) or 0) + float(rec.get("gnu_sys_s", 0) or 0)
            rec["gnu_cpu_s"] = cpu
            rec["gnu_avg_cores"] = cpu / rec["wall_s"] if rec["wall_s"] else 0.0
        except ValueError:
            pass
    return rec


def main():
    rows = [parse_arm(n, r) for n, r in ARMS]
    # plan-10g has no summary.json: add plan metrics
    plan = ROOT / "plan-10g" / "stages.stderr"
    if plan.is_file():
        text = plan.read_text(errors="replace")
        for r in rows:
            if r["arm"] == "plan-10g/overlap":
                fp = one(lines_pref(text, "RANGE_FRAG_PLAN"))
                r["plan_n"] = int(fp.get("n", 0)) if fp else 0
                r["plan_jobs"] = int(fp.get("jobs", 0)) if fp else 0
                r["plan_ranges"] = int(fp.get("ranges", 0)) if fp else 0
                r["plan_sha256"] = (ROOT / "plan-10g" / "plan.sha256").read_text().split()[0]
                r["mode"] = "plan_only"
                t = (ROOT / "plan-10g" / "time.txt").read_text(errors="replace")
                for line in t.splitlines():
                    if "Elapsed (wall clock)" in line:
                        m = re.search(r"\):\s*([0-9:.]+)", line)
                        if m:
                            r["gnu_elapsed"] = m.group(1)
                            parts = r["gnu_elapsed"].split(":")
                            if len(parts) == 3:
                                r["wall_s"] = round(int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2]), 3)
                            elif len(parts) == 2:
                                r["wall_s"] = round(int(parts[0]) * 60 + float(parts[1]), 3)
    (ROOT / "metrics" / "arms.json").write_text(json.dumps(rows, indent=2) + "\n")
    # TSV of a stable column set
    cols = ["arm", "mode", "rc", "pin_ok", "groups", "workers", "lanes", "effective_lanes",
            "plan_ranges", "ready_credit", "scan_window", "wall_s", "gnu_user_s", "gnu_sys_s",
            "gnu_avg_cores", "gnu_maxrss_kib", "pss_peak_kib", "pss_anon_peak_kib",
            "pss_file_peak_kib", "cert_threads", "cert_cpu_s", "cert_wall_s",
            "wires_stage_s", "run_wall_s", "wires_run_phase_s", "session_wires_run_s",
            "stream_wall_s", "lane_occupancy", "phase_avg_cores", "overlap_s",
            "emit_before_all_scans", "pending_peak", "ready_queue_peak", "credit_hits",
            "scan_inflight_peak", "wires_order_calls", "wires_order_desc", "wires_expand_rows",
            "emit_order_calls", "emit_order_desc", "emit_expand_rows",
            "base_scan_occupancy", "base_emit_occupancy", "load_before", "load_after"]
    out = ["\t".join(cols)]
    for r in rows:
        vals = []
        for c in cols:
            v = r.get(c, "")
            if isinstance(v, float):
                v = f"{v:.6f}"
            vals.append(str(v))
        out.append("\t".join(vals))
    (ROOT / "metrics" / "arms.tsv").write_text("\n".join(out) + "\n")

    # Paired deltas for same geometry.
    by = {r["arm"]: r for r in rows}
    pairs = [
        ("100m-wide256-retained", "full-100m/base", "full-100m/overlap"),
        ("1g-wide256-retained", "full-1g/base", "full-1g/overlap"),
        ("1g-wide256-stream-lowgrant", "full-1g-lowgrant/base", "full-1g-lowgrant/overlap"),
        ("1g-g16-oversize", "full-1g-oversize/base", "full-1g-oversize/overlap"),
        ("100m-g4-oversize", "full-100m-g4/base", "full-100m-g4/overlap"),
    ]
    deltas = []
    for name, b, o in pairs:
        if b not in by or o not in by:
            continue
        rb, ro = by[b], by[o]
        rec = {"pair": name,
               "base_wall_s": rb.get("wall_s"), "overlap_wall_s": ro.get("wall_s"),
               "base_wires_run_phase_s": rb.get("wires_run_phase_s"),
               "overlap_wires_run_phase_s": ro.get("wires_run_phase_s"),
               "base_session_wires_run_s": rb.get("session_wires_run_s"),
               "overlap_session_wires_run_s": ro.get("session_wires_run_s"),
               "base_cert_cpu_s": rb.get("cert_cpu_s"), "overlap_cert_wall_s": ro.get("cert_wall_s"),
               "overlap_cert_cpu_s": ro.get("cert_cpu_s_parallel"),
               "overlap_s": ro.get("overlap_s"), "emit_before_all_scans": ro.get("emit_before_all_scans"),
               "pending_peak": ro.get("pending_peak"), "credit_hits": ro.get("credit_hits"),
               "lane_occupancy": ro.get("lane_occupancy")}
        if rb.get("wires_run_phase_s") and ro.get("wires_run_phase_s"):
            rec["wires_run_phase_ratio"] = ro["wires_run_phase_s"] / rb["wires_run_phase_s"]
        if rb.get("session_wires_run_s") and ro.get("session_wires_run_s"):
            rec["session_wires_run_ratio"] = ro["session_wires_run_s"] / rb["session_wires_run_s"]
        if rb.get("cert_cpu_s") and ro.get("cert_wall_s"):
            rec["cert_wall_speedup"] = rb["cert_cpu_s"] / ro["cert_wall_s"]
        deltas.append(rec)
    (ROOT / "metrics" / "deltas.json").write_text(json.dumps(deltas, indent=2) + "\n")
    dcols = ["pair", "base_wall_s", "overlap_wall_s", "base_wires_run_phase_s",
             "overlap_wires_run_phase_s", "wires_run_phase_ratio",
             "base_session_wires_run_s", "overlap_session_wires_run_s",
             "session_wires_run_ratio", "base_cert_cpu_s", "overlap_cert_wall_s",
             "overlap_cert_cpu_s", "cert_wall_speedup", "overlap_s",
             "emit_before_all_scans", "pending_peak", "credit_hits", "lane_occupancy"]
    tout = ["\t".join(dcols)]
    for d in deltas:
        tout.append("\t".join(
            (f"{d.get(c):.6f}" if isinstance(d.get(c), float) else str(d.get(c, "")))
            for c in dcols))
    (ROOT / "metrics" / "deltas.tsv").write_text("\n".join(tout) + "\n")

    # W47 100 GB projection (analytic from the W47 phase decomposition and
    # measured parallel-cert / overlap ratios).
    w47 = {
        "wires_s": 4205.450186, "run_s": 3461.098321,
        "oversize_scan_s": 2622.288114, "compose_s": 0.508333,
        "save_s": 1.391476, "lane_prepare_s": 0.056266,
        "cert_cpu_s": 1567.331822,
        "scan_wall_sum": 582662.789, "emit_wall_sum": 786800.285,
        "wires_order_s": 320602.960045, "run_order_s": 311453.962844,
        "run_expand_s": 465906.686209, "lanes": 256, "budget_s": 6606.0,
    }
    w47["wires_run_s"] = w47["wires_s"] + w47["run_s"]
    w47["cert_serial_wall_est_s"] = w47["wires_s"] - (
        w47["oversize_scan_s"] + w47["compose_s"] + w47["save_s"] + w47["lane_prepare_s"])
    w47["body_s"] = w47["oversize_scan_s"] + w47["run_s"]
    w47["task_lane_s"] = w47["scan_wall_sum"] + w47["emit_wall_sum"]
    w47["ideal_body_s"] = w47["task_lane_s"] / w47["lanes"]
    proj = {
        "w47": w47,
        "measured": {
            "cert_wall_speedup_100m_retained": by["full-100m/base"].get("cert_cpu_s", 0) / max(by["full-100m/overlap"].get("cert_wall_s", 1e-9), 1e-9),
            "cert_wall_speedup_1g_retained": by["full-1g/base"].get("cert_cpu_s", 0) / max(by["full-1g/overlap"].get("cert_wall_s", 1e-9), 1e-9),
            "cert_wall_speedup_1g_stream": by["full-1g-lowgrant/base"].get("cert_cpu_s", 0) / max(by["full-1g-lowgrant/overlap"].get("cert_wall_s", 1e-9), 1e-9),
            "stream_body_delta_1g_lowgrant": (by["full-1g-lowgrant/overlap"].get("stream_wall_s", 0.0) /
                                              (by["full-1g-lowgrant/base"].get("oversize_scan_s", 0.0) +
                                               by["full-1g-lowgrant/base"].get("run_wall_s", 0.0))),
            "stream_wires_run_delta_1g_lowgrant": (by["full-1g-lowgrant/overlap"].get("wires_run_phase_s", 0.0) /
                                                   by["full-1g-lowgrant/base"].get("wires_run_phase_s", 0.0)),
        },
        "projection_100g": {},
    }
    cert_speed = max(1.0, proj["measured"]["cert_wall_speedup_1g_stream"])
    for label, body_ratio, cert_speed_use in [
        ("conservative_no_body_gain", 1.0, 10.0),
        ("measured_1g_body_ratio_cert10x", proj["measured"]["stream_body_delta_1g_lowgrant"], 10.0),
        ("ideal_occupancy_cert20x", w47["ideal_body_s"] / w47["body_s"], 20.0),
        ("ideal_occupancy_cert_measured", w47["ideal_body_s"] / w47["body_s"], cert_speed),
    ]:
        cert_wall = w47["cert_serial_wall_est_s"] / cert_speed_use
        body = w47["body_s"] * body_ratio
        total = cert_wall + body + w47["compose_s"] + w47["save_s"] + w47["lane_prepare_s"]
        proj["projection_100g"][label] = {
            "cert_wall_s": round(cert_wall, 1),
            "body_s": round(body, 1),
            "wires_run_s": round(total, 1),
            "ratio_vs_w47": round(total / w47["wires_run_s"], 4),
            "ratio_vs_budget_5000_target": round(total / 5000.0, 4),
            "ratio_vs_one_day_budget": round(total / w47["budget_s"], 4),
        }
    (ROOT / "metrics" / "projection.json").write_text(json.dumps(proj, indent=2) + "\n")
    print("ARMS_PASS", len(rows), "DELTAS", len(deltas))


if __name__ == "__main__":
    main()
