#!/usr/bin/env python3
"""Build W47 full-100g wide256 with W46 wide-lane accounting metrics from raw arm logs (read-only)."""
import argparse, json, re, struct
from pathlib import Path

MAGIC = b"XSCHIWC1"

def fields(line):
    out = {}
    for tok in line.split()[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out

def lines_with(text, prefix):
    return [l for l in text.splitlines() if l == prefix or l.startswith(prefix + " ")]

def last(text, prefix):
    ls = lines_with(text, prefix)
    return fields(ls[-1]) if ls else {}

def parse_time_v(path):
    tv = {}
    if not path.is_file():
        return tv
    for line in path.read_text(errors="replace").splitlines():
        if ": " in line:
            k, v = line.rsplit(": ", 1)
            tv[k.strip()] = v.strip()
    return tv

def elapsed_s(v):
    parts = v.split(":")
    if len(parts) == 3:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    if len(parts) == 2:
        return int(parts[0]) * 60 + float(parts[1])
    return float(v)

def chunk_header(path):
    head = open(path, "rb").read(192)
    assert head[:8] == MAGIC, (path, head[:8])
    raw, unique = struct.unpack_from("<QQ", head, 40)
    (chunks,) = struct.unpack_from("<Q", head, 72)
    return raw, unique, chunks

def stats(vals):
    if not vals:
        return {}
    s = sorted(vals)
    n = len(s)
    med = s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
    return {"count": n, "min": s[0], "median": med, "max": s[-1], "sum": round(sum(s), 6)}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", type=Path, required=True)
    ap.add_argument("--outdir", type=Path, required=True)
    ap.add_argument("--label", default="100g-wide256-accounting")
    a = ap.parse_args()
    a.outdir.mkdir(parents=True, exist_ok=True)
    W = a.arm
    rf = W / "work" / "range-fragment"
    stages = (rf / "logs" / "stages.stderr").read_text(errors="replace")
    asmp = rf / "logs" / "assemble.stderr"
    asm = asmp.read_text(errors="replace") if asmp.is_file() else ""
    foldtxt = (rf / "logs" / "fold.stderr").read_text(errors="replace") if (rf / "logs" / "fold.stderr").is_file() else ""
    drv = (W / "logs" / "arm-stderr.log").read_text(errors="replace")
    tv = parse_time_v(W / "logs" / "arm-time.txt")

    rc = int((W / "logs" / "arm-rc.txt").read_text().strip()) if (W / "logs" / "arm-rc.txt").is_file() else None
    m = {"arm": a.label, "rc": rc, "time_v": tv}
    if "Elapsed (wall clock) time (h:mm:ss or m:ss)" in tv:
        el = elapsed_s(tv["Elapsed (wall clock) time (h:mm:ss or m:ss)"])
        user = float(tv.get("User time (seconds)", 0))
        sys_ = float(tv.get("System time (seconds)", 0))
        m["wall_s"] = el
        m["user_s"] = user
        m["sys_s"] = sys_
        m["cpu_s"] = user + sys_
        m["avg_cores"] = (user + sys_) / el if el else None
        m["maxrss_kib"] = int(tv.get("Maximum resident set size (kbytes)", 0))
        m["fs_input_blocks"] = int(tv.get("File system inputs", 0))
        m["fs_output_blocks"] = int(tv.get("File system outputs", 0))
        m["minor_faults"] = int(tv.get("Minor (reclaiming a frame) page faults", 0))
        m["major_faults"] = int(tv.get("Major (requiring I/O) page faults", 0))

    # journal
    jp = rf / "journal.json"
    journal = json.loads(jp.read_text()) if jp.is_file() else {}
    m["journal"] = {k: journal.get(k) for k in ("format", "state", "ranges", "writer_mode",
                    "tail_contract", "plan_sha256", "basis_plan_sha256", "identity")}
    m["journal_groups_count"] = (journal.get("groups") or {}).get("count")
    gl = rf / "groups.ndjson"
    if gl.is_file():
        entries = [json.loads(x) for x in gl.read_text().splitlines() if x.strip()]
        m["groups_records"] = len(entries)
        m["groups_indices_0_to_N"] = sorted(e.get("g") for e in entries) == list(range(len(entries)))
        m["groups_writer_mode_chi_only"] = all(e.get("record", {}).get("writer_mode") == "chi-only" for e in entries)
        m["groups_no_group_artifact"] = not list(rf.glob("full/range.*/group"))

    # stages core lines
    for key, pref in [
        ("route_build", "RANGE_FRAG_ROUTE_BUILD"), ("route_phases", "RANGE_FRAG_ROUTE_PHASES"),
        ("view_phases", "PFP_VIEW_PHASES"), ("view_scratch", "PFP_VIEW_SCRATCH"),
        ("radix", "PFP_RADIX"), ("radix_phases", "PFP_RADIX_PHASES"),
        ("plan", "RANGE_FRAG_PLAN"), ("plan_phases", "RANGE_FRAG_PLAN_PHASES"),
        ("session_phases", "RANGE_FRAG_SESSION_PHASES"),
        ("wires", "RANGE_FRAG_WIRES"), ("wires_phases", "RANGE_FRAG_WIRES_PHASES"),
        ("retain", "RANGE_FRAG_RETAIN"), ("run", "RANGE_FRAG_RUN"),
        ("lookahead", "PFP_ROUTE_LOOKAHEAD"), ("parallel", "PFP_ROUTE_PARALLEL"),
        ("shared_plan", "RANGE_NATIVE_SHARED_PLAN"), ("payload", "PFP_PAYLOAD"),
        ("native_self_helper", "RANGE_NATIVE_SELF"), ("one_expansion_grid", "ONE_EXPANSION_GRID"),
        ("one_expansion_grid_cert", "ONE_EXPANSION_GRID_CERT"),
        ("plan_capacity", "RANGE_NATIVE_PLAN_CAPACITY"), ("capacity", "RANGE_NATIVE_CAPACITY"),
        ("plan_refine", "RANGE_NATIVE_PLAN_REFINE"), ("pool", "RANGE_NATIVE_POOL"),
        ("wide_lane_policy", "PFP_WIDE_LANE_POLICY"),
        ("construction_policy", "PFP_ROUTE_CONSTRUCTION_POLICY"),
    ]:
        m[key] = last(stages, pref)
    m["wide_lane_policy_lines"] = len(lines_with(stages, "PFP_WIDE_LANE_POLICY"))
    m["construction_policy_lines"] = len(lines_with(stages, "PFP_ROUTE_CONSTRUCTION_POLICY"))
    m["route_build_count"] = len(lines_with(stages, "RANGE_FRAG_ROUTE_BUILD"))
    m["refusal_or_fallback_lines"] = [l for l in stages.splitlines() if any(
        l.startswith(p) for p in ("PFP_ROUTE_PARALLEL_FALLBACK", "PFP_ROUTE_REFINE_REFUSED",
        "PFP_ROUTE_DIRECTORY_REFUSED", "PFP_ROUTE_CONSTRUCTION_REFUSED",
        "PFP_ROUTE_LOOKAHEAD_REFUSED", "ONE_EXPANSION_GRID_FALLBACK",
        "ONE_EXPANSION_GRID_UNSUPPORTED"))]

    # paged directory publish/final + construction
    for l in lines_with(stages, "PFP_ROUTE_DIRECTORY"):
        f = fields(l)
        if f.get("phase") in ("publish", "final"):
            m["route_directory_" + f["phase"]] = f
    m["construction_lines"] = lines_with(stages, "PFP_ROUTE_CONSTRUCTION")
    m["construction_total_lines"] = len(m["construction_lines"])
    m["construction_final"] = fields(m["construction_lines"][-1]) if m["construction_lines"] else {}
    m["construction_window_lines"] = sum(1 for l in m["construction_lines"] if "page_bands=" in l)
    floors = lines_with(stages, "PFP_ROWS_FLOOR")
    fr = [fields(l) for l in floors if "phase=route" in l]
    fe = [fields(l) for l in floors if "phase=emit" in l]
    m["rows_floor_route_lines"] = len(fr)
    m["rows_floor_route_with_construction"] = sum(1 for f in fr if "construction_window" in f)
    m["rows_floor_emit_lines"] = len(fe)
    m["rows_floor_route_max_anonymous_bytes"] = max((int(f.get("anonymous_bytes", 0)) for f in fr), default=0)
    m["rows_floor_emit_max_anonymous_bytes"] = max((int(f.get("anonymous_bytes", 0)) for f in fe), default=0)

    # per-range scan/range lines
    scans = [fields(l) for l in lines_with(stages, "RANGE_FRAG_SCAN")]
    ranges = [fields(l) for l in lines_with(stages, "RANGE_FRAG_RANGE")]
    m["scan_count"] = len(scans)
    m["range_count"] = len(ranges)
    m["scan_retained_all_zero"] = all(s.get("retained") == "0" for s in scans) if scans else None
    s_loads = [int(s["load"]) for s in scans if "load" in s]
    m["scan_load_min"] = min(s_loads) if s_loads else None
    m["scan_load_max"] = max(s_loads) if s_loads else None
    m["scan_slot_cap_values"] = sorted({s.get("slot_cap") for s in scans if "slot_cap" in s})
    m["scan_wall_s"] = stats([float(s["wall_s"]) for s in scans if "wall_s" in s])
    m["range_wall_s"] = stats([float(s["wall_s"]) for s in ranges if "wall_s" in s])
    m["range_rows_sum"] = sum(int(s.get("rows", 0)) for s in ranges)
    m["range_chi_bytes_sum"] = sum(int(s.get("chi_bytes", 0)) for s in ranges)
    m["range_tail_bytes_sum"] = sum(int(s.get("tail_bytes", 0)) for s in ranges)

    # one-expansion writer/merge and chunks
    writers = [fields(l) for l in lines_with(stages, "ONE_EXPANSION_WRITER")]
    merges = [fields(l) for l in lines_with(stages, "ONE_EXPANSION_CHUNK_MERGE")]
    wmap = {int(x["range_id"]): x for x in writers if "range_id" in x}
    mmap = {int(x["range_id"]): x for x in merges if "range_id" in x}
    m["one_expansion_writer_count"] = len(writers)
    m["one_expansion_merge_count"] = len(merges)
    m["one_expansion_writer_state_ok"] = sum(1 for x in writers if x.get("state_ok") == "1")
    m["one_expansion_writer_carry_ok"] = sum(1 for x in writers if x.get("carry_ok") == "1")
    totals = {k: 0 for k in ("events", "ordinary", "deferred", "finish", "total")}
    merge_raw = merge_unique = merge_chibytes = 0
    chunk_raw = chunk_unique = chunk_count = chunk_bytes = phase1_chunks = phase1_bytes = 0
    chunk_hdr_mismatches = []
    range_dirs = sorted((rf / "full").glob("range.*"), key=lambda p: int(p.name.split(".")[1])) if (rf / "full").exists() else []
    for g, d in enumerate(range_dirs):
        w, mg = wmap.get(g), mmap.get(g)
        if w:
            for k in totals:
                totals[k] += int(w.get(k, 0))
        if mg:
            merge_raw += int(mg.get("raw", 0)); merge_unique += int(mg.get("unique", 0)); merge_chibytes += int(mg.get("chi_bytes", 0))
        chi = d / "chi"
        wr = d / "writer.stderr"
        if wr.is_file():
            p1 = last(wr.read_text(errors="replace"), "XSA_FINISH_CHI_CHUNKS")
            if p1:
                phase1_chunks += int(p1.get("chunks", 0)); phase1_bytes += int(p1.get("bytes", 0))
        if chi.is_file():
            raw, unique, chunks = chunk_header(chi)
            chunk_raw += raw; chunk_unique += unique; chunk_count += chunks; chunk_bytes += chi.stat().st_size
            if mg and (raw != int(mg.get("raw", -1)) or unique != int(mg.get("unique", -1))):
                chunk_hdr_mismatches.append(g)
    m["one_expansion_totals"] = totals
    m["chunk_header_raw_sum"] = chunk_raw
    m["chunk_header_unique_sum"] = chunk_unique
    m["chunk_count_sum"] = chunk_count
    m["chunk_bytes_sum"] = chunk_bytes
    m["chunk_header_mismatches"] = chunk_hdr_mismatches
    m["phase1_chunks_sum"] = phase1_chunks
    m["phase1_bytes_sum"] = phase1_bytes
    m["merge_raw_sum"] = merge_raw
    m["merge_unique_sum"] = merge_unique
    m["merge_chi_bytes_sum"] = merge_chibytes

    # contexts
    ctx_zero = ctx_total = 0
    ctx_missing = []
    for g in range(len(range_dirs)):
        p = rf / "full" / f"range.{g}" / "context.stderr"
        if not p.is_file():
            ctx_missing.append(g); continue
        ctx_total += 1
        text = p.read_text(errors="replace")
        calls = re.findall(r"text_at_calls=(\d+)", text)
        if "SIDEBAND_TIME" in text and calls and all(int(x) == 0 for x in calls):
            ctx_zero += 1
    m["contexts_total_logs"] = ctx_total
    m["contexts_text_at_zero"] = ctx_zero
    m["contexts_missing"] = ctx_missing

    # forbidden scratch
    forbidden = []
    for pat in ("rows.*", "sideband.*", "*.transport", "*.runs", "*.chi-*", "*.merge-tmp", "*.tmp",
                "*.temp", "*.tmp-range-fragment", ".route-dir-*"):
        forbidden += [str(p) for p in rf.rglob(pat)]
    m["forbidden_scratch_files"] = forbidden
    state_files = [str(p) for p in (rf / "state").rglob("*") if p.is_file()] if (rf / "state").exists() else []
    m["state_files"] = state_files

    # assemble / fold / coordinator / hash
    for key, pref in [
        ("assemble_layout", "XSA_CHI_CHUNKS_LAYOUT"), ("assemble_chunk_merge", "XSA_CHI_CHUNK_MERGE"),
        ("assemble_chunk_union", "XSA_CHI_UNION_SORTED"), ("assemble_full_m5", "BOUNDARY_FULL_M5"),
        ("assemble_external", "XSA_CHI_UNION_EXTERNAL"), ("assemble_external_plan", "XSA_CHI_UNION_EXTERNAL_PLAN"),
        ("assemble_profile", "BOUNDARY_ASSEMBLE_PROFILE"), ("assemble_phases", "RANGE_FRAG_ASSEMBLE_PHASES"),
        ("assemble_native_self", "RANGE_NATIVE_SELF"),
    ]:
        m[key] = last(asm, pref)
    m["fold"] = last(foldtgt := foldtxt, "RANGE_FOLD")
    for key, pref in [("coordinator", "RANGE_FRAG_COORDINATOR"), ("assemble_hash", "RANGE_FRAG_ASSEMBLE_HASH"),
                      ("driver_plan", "RANGE_FRAG_PLAN"), ("helper_exit", "RANGE_FRAG_HELPER_EXIT")]:
        m[key] = last(drv, pref)
    m["driver_range_recorded_count"] = len(lines_with(drv, "RANGE_FRAG_RANGE_RECORDED"))

    # host samples
    sp = W / "logs" / "samples.tsv"
    samples = []
    if sp.is_file():
        ls = sp.read_text().splitlines()
        if ls:
            hdr = ls[0].split("\t")
            for ln in ls[1:]:
                vals = ln.split("\t")
                if len(vals) == len(hdr):
                    samples.append(dict(zip(hdr, vals)))
    m["samples_count"] = len(samples)
    load1s = []
    for s in samples:
        try: load1s.append(float(s["load"].split()[0]))
        except Exception: pass
    if load1s:
        m["sample_load1_peak"] = max(load1s)
        m["sample_load1_first"] = load1s[0]
        m["sample_load1_last"] = load1s[-1]
    rfs = [int(s["rf_rss_kib"]) for s in samples if s.get("rf_rss_kib", "").isdigit() and int(s["rf_rss_kib"]) > 0]
    xss = [int(s["xsa_rss_kib"]) for s in samples if s.get("xsa_rss_kib", "").isdigit() and int(s["xsa_rss_kib"]) > 0]
    if rfs: m["sample_rf_rss_peak_kib"] = max(rfs)
    if xss: m["sample_xsa_rss_peak_kib"] = max(xss)
    f1 = [int(s["free_nvme1n1"]) for s in samples if s.get("free_nvme1n1", "").isdigit()]
    if f1:
        m["free_nvme1n1_min_sample"] = min(f1)
        m["free_nvme1n1_first_sample"] = f1[0]
        m["free_nvme1n1_last_sample"] = f1[-1]

    for fn in ("free-before-arm.txt", "free-after-arm.txt", "load-before-arm.txt", "load-after-arm.txt",
               "concurrent-before-arm.txt", "concurrent-after-arm.txt", "start-utc.txt", "end-utc.txt"):
        p = W / "logs" / fn
        if p.is_file():
            m[fn.replace(".txt", "").replace("-", "_")] = p.read_text(errors="replace").strip()

    # dedicated smaps_rollup PSS sampler (30 s)
    psp = W / "logs" / "pss-samples.tsv"
    prows = []
    if psp.is_file():
        ls = psp.read_text().splitlines()
        if ls:
            hdr = ls[0].split("\t")
            for ln in ls[1:]:
                vals = ln.split("\t")
                if len(vals) == len(hdr):
                    prows.append(dict(zip(hdr, vals)))
    m["pss_samples_count"] = len(prows)
    for col, key in (("threads", "pss_threads_peak"), ("vmrss_kib", "pss_vmrss_peak_kib"),
                     ("vmhwm_kib", "pss_vmhwm_peak_kib"), ("pss_kib", "pss_peak_kib"),
                     ("pss_anon_kib", "pss_anon_peak_kib"), ("pss_file_kib", "pss_file_peak_kib"),
                     ("children", "pss_children_peak"), ("sum_children_rss_kib", "pss_sum_children_rss_peak_kib")):
        vals = [int(r[col]) for r in prows if r.get(col, "").isdigit()]
        if vals:
            m[key] = max(vals)

    # exact retained work-disk accounting
    def file_bytes(p):
        return p.stat().st_size if p.is_file() else 0
    def tree_bytes(d):
        return sum(file_bytes(p) for p in d.rglob("*")) if d.exists() else 0
    full = rf / "full"
    full_chi = sum(file_bytes(p) for p in full.glob("range.*/chi")) if full.exists() else 0
    full_tail = sum(file_bytes(p) for p in full.glob("range.*/tail")) if full.exists() else 0
    full_chi_carry = sum(file_bytes(p) for p in full.glob("range.*/chi-carry")) if full.exists() else 0
    full_writer_carry = sum(file_bytes(p) for p in full.glob("range.*/writer-carry")) if full.exists() else 0
    full_range_logs = 0
    for d in full.glob("range.*") if full.exists() else []:
        for p in d.rglob("*"):
            if p.is_file() and str(p.relative_to(d)) not in ("chi", "tail", "chi-carry", "writer-carry"):
                full_range_logs += file_bytes(p)
    root_files = sum(file_bytes(rf / f) for f in ("groups.ndjson", "journal.json", "range-plan.txt", "ranges.txt"))
    work = {
        "full": tree_bytes(full), "full_chi": full_chi, "full_tail": full_tail,
        "full_chi_carry": full_chi_carry, "full_writer_carry": full_writer_carry,
        "full_range_logs": full_range_logs, "fragments": tree_bytes(rf / "fragments"),
        "wires": tree_bytes(rf / "wires"), "carries": tree_bytes(rf / "carries"),
        "trailer": file_bytes(rf / "trailer"), "logs": tree_bytes(rf / "logs"),
        "state": tree_bytes(rf / "state"), "root_files": root_files,
        "work_total": sum(tree_bytes(p) for p in rf.iterdir() if p.is_dir()) +
                      sum(file_bytes(p) for p in rf.iterdir() if p.is_file()),
        "output_index": file_bytes(W / "out" / "index"),
    }
    work["retained_work_output"] = work["work_total"] + work["output_index"]
    m["work_disk"] = work
    m["work_disk_bytes"] = work["work_total"]
    m["output_bytes"] = work["output_index"]
    m["retained_work_output_bytes"] = work["retained_work_output"]
    m["plan_sha"] = (W / "logs/verify/plan-trailer.sha256").read_text().splitlines()[0].split()[0] if (W / "logs/verify/plan-trailer.sha256").is_file() else None
    m["plan_bytes"] = file_bytes(rf / "range-plan.txt")
    m["trailer_bytes"] = file_bytes(rf / "trailer")
    m["plan_sha_actual"] = m["plan_sha"]
    if (W / "logs/verify/plan-trailer.sha256").is_file():
        plines = (W / "logs/verify/plan-trailer.sha256").read_text().splitlines()
        if len(plines) > 1:
            m["trailer_sha"] = plines[1].split()[0]
    # verification artifact summaries
    vdir = W / "logs/verify"
    cv = vdir / "chunk-verify-matched.txt"
    cc = vdir / "chunk-convert-matched.txt"
    m["chunk_verify_matched_exact"] = sum(1 for l in cv.read_text().splitlines() if "exact=1" in l) if cv.is_file() else 0
    m["chunk_convert_matched_byte_identical"] = sum(1 for l in cc.read_text().splitlines() if "BYTE_IDENTICAL" in l) if cc.is_file() else 0
    sc = vdir / "chunk-selfcheck.txt"
    m["chunk_selfcheck_pass"] = bool(sc.is_file() and "CHUNK_SELFCHECK_PASS ranges=512" in sc.read_text())
    bs = vdir / "range-boundary-summary.txt"
    if bs.is_file():
        for line in bs.read_text().splitlines():
            if "=" in line and not line.startswith("matched_g"):
                k, v = line.split("=", 1)
                m[k] = int(v) if v.isdigit() else v

    (a.outdir / "metrics.json").write_text(json.dumps(m, indent=2, sort_keys=True) + "\n")
    # compact tsv of selected fields
    def flat(d, pre=""):
        rows = []
        for k, v in d.items():
            key = f"{pre}{k}"
            if isinstance(v, dict):
                rows += flat(v, key + ".")
            elif isinstance(v, list):
                rows.append((key, json.dumps(v)))
            else:
                rows.append((key, v))
        return rows
    with open(a.outdir / "metrics.tsv", "w") as f:
        for k, v in flat(m):
            f.write(f"{k}\t{v}\n")

if __name__ == "__main__":
    main()
