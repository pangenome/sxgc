#!/usr/bin/env python3
"""W53 Pile disk ledger and single-path direct-assembly accounting.

All byte figures are decimal bytes/GB/TB.

Inputs:
  inputs/w47-components.json - exact read-only measurement of the accepted
      W47 full 100 GB arm (scripts/measure_w47_components.py).
  inputs/host-free.json      - measured free space on nvme1n1/nvme2n1.

Outputs (under metrics/):
  ledger.json, ledger-100g.tsv, ledger-pile.tsv, savings.tsv,
  lifetimes.tsv, peaks.tsv, placement.tsv, verification.txt

The model is an accounting projection, not a completed run.  Every projected
ratio cites its measured source below.  No accepted artifact is modified.
"""
import argparse
import json
import os
import sys

IN100 = 100_000_000_000            # W47 raw bytes
INPILE = 1_307_910_000_000         # W31 Pile input bytes
R = INPILE / IN100                 # 13.0791

# Measured W30 1 GB directory/temporary ratios (shape-radix-directory/README).
COLS_1G = 1_951_645_641
DIR_FULL_RATIO_COLS = 203_776_000 / COLS_1G       # full XSRDIR01 / columns
DIR_TEMP_RATIO_INPUT = 400_804_270 / 1_000_000_665  # build temp lists / input
# Projected census-only directory (block head table + sparse 2-byte children).
# W30 capped 1 GB config 34,283,520 B minus its measured 8,082,476 B dispatch
# section = 26,201,044 B.  This is a component-floor projection, not a new
# measured W30 build.
CENSUS_DIR_BYTES_1G = 26_201_044
CENSUS_DIR_RATIO_COLS = CENSUS_DIR_BYTES_1G / COLS_1G

# Measured W39 100 MB per-input-byte ratios (superband-selection-rank-cache).
W39_INPUT = 100_000_503
SEL_RATIO = 145_032_347 / W39_INPUT       # compact XSBANDS2
SEL_V1_RATIO = 1_329_240_017 / W39_INPUT  # uncompact XSBANDS1
CACHE_RATIO = 146_677_760 / W39_INPUT
LOCAL_POST_RATIO = 68_467_792 / W39_INPUT
LOCAL_META_PER_ROW = 525_725_408 / 9_918_952  # W39 max band metadata / rows

# Band geometry: 40M rows/band -> ~2.12 GB local metadata RAM per active band.
BAND_ROWS = 40_000_000
ACTIVE_BANDS = 64
N_ROWS_100 = 100_000_000_001
N_ROWS_PILE = 1_307_910_000_001
BANDS_100 = -(-N_ROWS_100 // BAND_ROWS)
BANDS_PILE = -(-N_ROWS_PILE // BAND_ROWS)

# W19 compact carry projection: 4.15 GB at 65,000 ranges.
CARRY_65000 = 4_150_000_000
CARRY_MIN_BYTES = 8_336  # W47 measured compact carry.g per range

# W31 Pile stocktake floors (decimal bytes).
PILE_COLUMNS = 2_861_000_000_000
PILE_VIEW_SCRATCH = 1_183_000_000_000
PILE_POSTING_EXTENT = 2_181_000_000_000

# Target final-member sizes are identical to W47 container member sizes
# (byte identity); they are measured in w47-components.json.
TARGET_M13_L2_NOTE = "m13 staging is final member bytes (24 B/entry + l2/header)"


def gb(x):
    return x / 1e9


def tb(x):
    return x / 1e12


class Ledger:
    def __init__(self, w47, host):
        self.w47 = w47
        self.host = host
        self.checks = []
        self.sources = {
            "w47": "gates/receipts/.../boundary-fragment/full-100g-wide256-accounting/",
            "w37": "gates/receipts/.../boundary-fragment/full-100g-combined/",
            "w45": "gates/receipts/.../boundary-fragment/full-100g-wide256-controls/",
            "w31": "gates/receipts/.../boundary-fragment/plan100g-1g-w27/",
            "w26": "gates/receipts/.../boundary-fragment/plan100g-1g-parity/",
            "w30": "gates/receipts/.../boundary-fragment/shape-radix-directory/",
            "w33_w39": "gates/receipts/.../boundary-fragment/superband-selection-rank-cache/",
            "w19": "gates/receipts/.../boundary-fragment/repair-ledger/",
            "astra": "gates/receipts/.../boundary-fragment/astra-stocktake/04_pile_disk_occupancy.md",
            "machine_law": "MACHINE_LAW.md",
            "tape_vision": "TAPE_VISION.md",
        }

    def check(self, name, ok, detail):
        self.checks.append({"name": name, "ok": bool(ok), "detail": detail})
        if not ok:
            raise AssertionError("%s: %s" % (name, detail))

    def build(self):
        w = self.w47
        inp = w["inputs"]
        work = w["work"]
        fr = w["fragments"]
        members = {m["id"]: m for m in w["container"]["members"]}
        out_bytes = w["container"]["file_bytes"]

        # --- measured W47 checks -------------------------------------------
        self.check("work_parts_sum",
                   sum(work["parts"].values()) == work["total"],
                   "parts=%d total=%d" % (sum(work["parts"].values()), work["total"]))
        self.check("fragment_subcomponents_sum",
                   fr["block_records"] + fr["block_heads"] + fr["block_lengths"] +
                   fr["fragment_headers"] + fr["m11_records"] + fr["m12_records"] +
                   fr["m13_records"] == fr["fragments"],
                   "sum=%d fragments=%d" % (
                       fr["block_records"] + fr["block_heads"] + fr["block_lengths"] +
                       fr["fragment_headers"] + fr["m11_records"] + fr["m12_records"] +
                       fr["m13_records"], fr["fragments"]))
        self.check("member_sum_plus_trailing",
                   sum(m["bytes"] for m in members.values()) + w["container"]["trailing_bytes"] == out_bytes,
                   "members+trailing=%d file=%d" % (
                       sum(m["bytes"] for m in members.values()) + w["container"]["trailing_bytes"],
                       out_bytes))
        self.check("work_total_matches_w47_receipt",
                   work["total"] == 114_312_836_871,
                   "work_total=%d" % work["total"])

        m1 = members[1]["bytes"]
        m5 = members[5]["bytes"]
        m11 = members[11]["bytes"]
        m12 = members[12]["bytes"]
        m13 = members[13]["bytes"]
        m15 = members[15]["bytes"]
        m20 = members[20]["bytes"]
        self.check("m1_payload_dir_reconciles",
                   m1 == 29_738_280_736 and members[1]["count"] == 31_381_597_694,
                   "m1=%d count=%d" % (m1, members[1]["count"]))
        self.check("m5_matches_union",
                   m5 == 12_194_502_226 and members[5]["count"] == 24_185_339_204,
                   "m5=%d count=%d" % (m5, members[5]["count"]))

        # --- baseline 100 GB components ------------------------------------
        def comp(name, category, lifetime, volume, b100, bpile, basis):
            return {
                "name": name, "category": category, "lifetime": lifetime,
                "volume": volume, "bytes_100g": int(round(b100)),
                "bytes_pile": int(round(bpile)), "basis": basis,
            }

        base_route_dir = 209_059_840
        base_route_cons = 379_985_920
        work_total = work["total"]
        baseline100 = [
            comp("raw", "input", "persistent", "nvme2", inp["raw"], INPILE, "W47 raw"),
            comp("map_dir", "input", "persistent", "nvme2", inp["map_dir"], inp["map_dir"] * R,
                 "W47 docs-map dir (seps 66,494,092 + meta/names/titles)"),
            comp("columns", "input", "persistent", "nvme2", inp["columns_dir"], PILE_COLUMNS,
                 "W47 m5-100g columns; Pile stocktake 2.861 TB"),
            comp("view_scratch", "route", "route", "nvme2", 74_363_693_677, PILE_VIEW_SCRATCH,
                 "W47 PFP_VIEW_SCRATCH; Pile stocktake 1.183 TB"),
            comp("posting_extent", "route", "route", "nvme1", 162_447_153_728, PILE_POSTING_EXTENT,
                 "W47 peak posting extent; Pile stocktake 2.181 TB"),
            comp("route_directory_store", "route", "route", "nvme1", base_route_dir, base_route_dir * R,
                 "W47 paged directory file_bytes 209,059,840"),
            comp("route_construction_store", "route", "route", "nvme1", base_route_cons,
                 base_route_cons * R, "W47 construction file_extent 379,985,920"),
            comp("fragment_block_records", "emit", "emit_to_assembly", "nvme1",
                 fr["block_records"], fr["block_records"] * R, "W47 56 B/block segment"),
            comp("fragment_block_heads", "emit", "emit_to_assembly", "nvme1",
                 fr["block_heads"], fr["block_heads"] * R, "W47 fragment head bitstreams"),
            comp("fragment_block_lengths", "emit", "emit_to_assembly", "nvme1",
                 fr["block_lengths"], fr["block_lengths"] * R, "W47 fragment length bitstreams"),
            comp("fragment_headers", "emit", "emit_to_assembly", "nvme1",
                 fr["fragment_headers"], fr["fragment_headers"] * R, "W47 2304 B/range"),
            comp("fragment_m11", "emit", "emit_to_assembly", "nvme1",
                 fr["m11_records"], fr["m11_records"] * R, "W47 16 B/sample (run,tail)"),
            comp("fragment_m12", "emit", "emit_to_assembly", "nvme1",
                 fr["m12_records"], fr["m12_records"] * R, "W47 16 B/sample (run,row)"),
            comp("fragment_m13", "emit", "emit_to_assembly", "nvme1",
                 fr["m13_records"], fr["m13_records"] * R, "W47 32 B/entry (run,cum,occ,code)"),
            comp("chi_chunks", "emit", "emit_to_assembly", "nvme1",
                 work["full"]["chi"], work["full"]["chi"] * R,
                 "W47 369,287 EF chunks; 5.038x smaller than raw chi 193.483 GB"),
            comp("tail_partials", "emit", "emit_to_fold", "nvme1",
                 work["full"]["tail"], work["full"]["tail"] * R, "W47 512 tail-v2 partials"),
            comp("trailer", "fold", "fold_to_assembly", "nvme1",
                 work["parts"]["trailer"], work["parts"]["trailer"] * R,
                 "W47 fold output (m20 2,269,656,072 + m15 36,165,080 once)"),
            comp("carry_compact", "emit", "emit", "nvme1",
                 work["carries"]["compact"], work["carries"]["compact"] * R,
                 "W47 carries/carry.g 8,336 B/range"),
            comp("carry_full", "emit", "emit", "nvme1",
                 work["carries"]["full"], work["carries"]["full"] * R,
                 "W47 carries/full.g cumulative repair copy"),
            comp("chi_carry", "emit", "emit", "nvme1",
                 work["full"]["chi_carry"], work["full"]["chi_carry"] * R,
                 "W47 full/range.g/chi-carry duplicate cumulative copy"),
            comp("writer_carry", "emit", "emit", "nvme1",
                 work["full"]["writer_carry"], work["full"]["writer_carry"] * R,
                 "W47 full/range.g/writer-carry duplicate cumulative copy"),
            comp("wires", "emit", "emit", "nvme1",
                 work["parts"]["wires"], work["parts"]["wires"] * R, "W47 local wires"),
            comp("full_range_logs", "emit", "emit", "nvme1",
                 work["full"]["logs"], work["full"]["logs"] * R, "W47 per-range stderr/stdout"),
            comp("work_logs_root", "emit", "emit", "nvme1",
                 work["parts"]["logs"] + work["parts"]["root_files"],
                 (work["parts"]["logs"] + work["parts"]["root_files"]) * R,
                 "W47 logs/ + journal/groups/range-plan/ranges"),
            comp("output", "output", "assembly_to_final", "nvme1", out_bytes, out_bytes * R,
                 "W47 canonical container pin 312958d1"),
        ]
        self.check("baseline100_work_matches",
                   sum(c["bytes_100g"] for c in baseline100
                       if c["name"] in ("fragment_block_records", "fragment_block_heads",
                                        "fragment_block_lengths", "fragment_headers",
                                        "fragment_m11", "fragment_m12", "fragment_m13")) == fr["fragments"],
                   "fragment rows sum")

        # Baseline M5-definition (W37/W47): columns + View + posting + work + output.
        diag = {c["name"]: c for c in baseline100}
        base_m5_100 = (diag["columns"]["bytes_100g"] + diag["view_scratch"]["bytes_100g"] +
                       diag["posting_extent"]["bytes_100g"] +
                       work_total + out_bytes)
        base_m5_pile = (diag["columns"]["bytes_pile"] + diag["view_scratch"]["bytes_pile"] +
                        diag["posting_extent"]["bytes_pile"] +
                        work_total * R + out_bytes * R)
        self.check("w47_m5_definition_100g",
                   abs(base_m5_100 - 638_641_074_869) == 0,
                   "W47 M5-def=%d (%.3f GB, %.3fx)" % (base_m5_100, gb(base_m5_100), base_m5_100 / IN100))
        self.check("w37_m5_definition_100g_reconciles",
                   abs((114_314_409_468 + 69_146_841_904 + diag["columns"]["bytes_100g"] +
                        diag["view_scratch"]["bytes_100g"] + 166_727_913_296) -
                       642_923_407_034) == 0,
                   "W37 posting 166,727,913,296 + W37 work 114,314,409,468 -> 642.923 GB")

        # --- target 100 GB components --------------------------------------
        sel_w = ACTIVE_BANDS * SEL_RATIO * BAND_ROWS
        sel_temp = SEL_V1_RATIO * BAND_ROWS
        cache_w = ACTIVE_BANDS * CACHE_RATIO * BAND_ROWS
        post_w = ACTIVE_BANDS * LOCAL_POST_RATIO * BAND_ROWS
        # W47 wires per input byte is a measured upper bound for local wires.
        wire_w = ACTIVE_BANDS * work["parts"]["wires"] * (BAND_ROWS / IN100)
        census_dir_100 = CENSUS_DIR_RATIO_COLS * diag["columns"]["bytes_100g"]
        census_dir_pile = CENSUS_DIR_RATIO_COLS * PILE_COLUMNS
        full_dir_100 = DIR_FULL_RATIO_COLS * diag["columns"]["bytes_100g"]
        full_dir_pile = DIR_FULL_RATIO_COLS * PILE_COLUMNS
        dir_temp_100 = DIR_TEMP_RATIO_INPUT * IN100
        dir_temp_pile = DIR_TEMP_RATIO_INPUT * INPILE
        carry_target_100 = CARRY_65000 * (BANDS_100 / 65000)
        carry_target_pile = CARRY_65000 * (BANDS_PILE / 65000)

        def scaled(x):
            return x * R

        target100 = [
            comp("raw", "input", "persistent", "nvme2", inp["raw"], INPILE, "unchanged"),
            comp("map_dir", "input", "persistent", "nvme2", inp["map_dir"], scaled(inp["map_dir"]), "unchanged"),
            comp("columns", "input", "persistent", "nvme2", diag["columns"]["bytes_100g"], PILE_COLUMNS,
                 "unchanged; Pile stocktake"),
            comp("shape_dir_census_only", "plan", "census_to_selection", "nvme1",
                 census_dir_100, census_dir_pile,
                 "projected W30 block+census floor (26,201,044 B at 1 GB; no EF dispatch lists)"),
            comp("selection_window", "band_window", "band_window", "nvme1",
                 sel_w, sel_w, "%d active bands x compact XSBANDS2 per band (W39 ratio %.4f B/input B)"
                 % (ACTIVE_BANDS, SEL_RATIO)),
            comp("selection_temp", "band_window", "band_window", "nvme1",
                 sel_temp, sel_temp, "one band uncompact TypeSel temp during streamed compact finalize"),
            comp("rank_cache_window", "band_window", "band_window", "nvme1",
                 cache_w, cache_w, "%d active bands x per-band XSRKMC01 (W39 ratio %.4f B/input B)"
                 % (ACTIVE_BANDS, CACHE_RATIO)),
            comp("local_postings_window", "band_window", "band_window", "nvme1",
                 post_w, post_w, "%d active bands x local postings (W39 ratio %.4f B/input B)"
                 % (ACTIVE_BANDS, LOCAL_POST_RATIO)),
            comp("local_wires_window", "band_window", "band_window", "nvme1",
                 wire_w, wire_w, "%d active bands x W47 wires ratio" % ACTIVE_BANDS),
            comp("m1_direct_stream", "output_memo", "emit_to_final", "nvme1",
                 m1, scaled(m1), "counted inside output; direct canonical m1 payload+directory into container (not added to union)"),
            comp("m11_staging", "emit", "emit_to_assembly", "nvme1",
                 m11, scaled(m11), "final 8 B/sample staging; replaces 16 B fragment m11"),
            comp("m12_staging", "emit", "emit_to_assembly", "nvme1",
                 m12, scaled(m12), "final m12 rows staging; replaces 16 B fragment m12"),
            comp("m13_staging", "emit", "emit_to_assembly", "nvme1",
                 m13, scaled(m13), TARGET_M13_L2_NOTE),
            comp("chi_chunks", "emit", "emit_to_assembly", "nvme1",
                 work["full"]["chi"], scaled(work["full"]["chi"]),
                 "unchanged EF chunks; bounded fan-in merge"),
            comp("tail_partials", "emit", "emit_to_fold", "nvme1",
                 work["full"]["tail"], scaled(work["full"]["tail"]), "tail-v2 partials"),
            comp("trailer", "fold", "fold_to_assembly", "nvme1",
                 work["parts"]["trailer"], scaled(work["parts"]["trailer"]), "m20+m15 once"),
            comp("carry_ledger", "emit", "emit", "nvme1",
                 carry_target_100, carry_target_pile,
                 "one compact carry per band (W19 4.15 GB/65k projection); no cumulative copies"),
            comp("output", "output", "assembly_to_final", "nvme1", out_bytes, scaled(out_bytes),
                 "canonical output pin"),
        ]
        # m1_direct_stream is already included inside output bytes; do NOT add it
        # to the union again.  Mark it as a memo row excluded from union sum.
        union_target100 = sum(c["bytes_100g"] for c in target100 if c["name"] != "m1_direct_stream")
        union_targetpile = sum(c["bytes_pile"] for c in target100 if c["name"] != "m1_direct_stream")

        # --- savings / deltas ----------------------------------------------
        def find(seq, name):
            for c in seq:
                if c["name"] == name:
                    return c
            raise KeyError(name)

        def delta(name, b100, bpile, b_basis, t100_override=None, tpile_override=None):
            return {"name": name, "bytes_100g_saved": int(round(b100)), "bytes_pile_saved": int(round(bpile)),
                    "basis": b_basis}

        d_view = delta("remove_global_view_scratch",
                       diag["view_scratch"]["bytes_100g"], PILE_VIEW_SCRATCH,
                       "lexical-superband local View is RAM; global View scratch (W47) removed")
        d_post = delta("remove_global_posting_extent",
                       diag["posting_extent"]["bytes_100g"] - post_w,
                       PILE_POSTING_EXTENT - post_w,
                       "replace global posting extent with per-active-band local postings")
        d_frag = delta("direct_final_member_encoding",
                       fr["fragments"] - (m11 + m12 + m13),
                       (fr["fragments"] - (m11 + m12 + m13)) * R,
                       "fragments 66.807 GB -> final-format staging m11+m12+m13 24.908 GB; m1 streams directly into output; removes assembly re-encode")
        d_carry = delta("dedup_compact_carries",
                        (diag["carry_full"]["bytes_100g"] + diag["chi_carry"]["bytes_100g"] +
                         diag["writer_carry"]["bytes_100g"] + diag["carry_compact"]["bytes_100g"]) -
                        carry_target_100,
                        (diag["carry_full"]["bytes_pile"] + diag["chi_carry"]["bytes_pile"] +
                         diag["writer_carry"]["bytes_pile"] + diag["carry_compact"]["bytes_pile"]) -
                        carry_target_pile,
                        "one compact carry per band + one W19 ledger; remove 3 cumulative copies")
        d_shape = delta("census_only_directory",
                        (full_dir_100 + dir_temp_100) - census_dir_100,
                        (full_dir_pile + dir_temp_pile) - census_dir_pile,
                        "avoid full W30 dispatch directory + build temp; census-only plan metadata")
        d_chi_vs_raw = delta("compressed_chi_chunks_vs_raw",
                             193_482_713_632 - work["full"]["chi"],
                             (193_482_713_632 - work["full"]["chi"]) * R,
                             "already active in W47: 193.483 GB raw chi -> 38.404 GB EF chunks (5.038x), no raw assembly runs")
        d_tail_vs_m5 = delta("tail_v2_once_m15",
                             22_770_000_000 - (work["full"]["tail"] + work["parts"]["trailer"]),
                             (22_770_000_000 - (work["full"]["tail"] + work["parts"]["trailer"])) * R,
                             "already active in W47: repeated m15 18.517 GB removed; m15 once (36.165 MB); m20 partials 4.254->2.306")
        d_sel_compact = delta("compact_selection_window",
                              ACTIVE_BANDS * (SEL_V1_RATIO - SEL_RATIO) * BAND_ROWS,
                              ACTIVE_BANDS * (SEL_V1_RATIO - SEL_RATIO) * BAND_ROWS,
                              "XSBANDS2 9.165x smaller than XSBANDS1, applied inside the bounded %d-band window" % ACTIVE_BANDS)
        savings = [d_view, d_post, d_frag, d_carry, d_shape, d_chi_vs_raw, d_tail_vs_m5,
                   d_sel_compact]
        # Note: local windows are already in target union; expose as its own row.
        local_added = {"name": "band_local_windows_added",
                       "bytes_100g_added": int(round(sel_w + sel_temp + cache_w + post_w + wire_w)),
                       "bytes_pile_added": int(round(sel_w + sel_temp + cache_w + post_w + wire_w)),
                       "basis": "new bounded in-flight band scratch; already included in target union"}

        # --- lifetime / peak simulation ------------------------------------
        # Each scenario has phases; a component is listed in every phase where
        # its lifetime can coexist with the phase state.  This is a conservative
        # envelope: every component included is live in that phase.
        def by_name(seq):
            return {c["name"]: c for c in seq}

        b = by_name(baseline100)
        t = by_name(target100)
        persistent_base = ["raw", "map_dir", "columns"]
        route_base = persistent_base + ["view_scratch", "posting_extent",
                                        "route_directory_store", "route_construction_store"]
        emit_base = persistent_base + [
            "fragment_block_records", "fragment_block_heads", "fragment_block_lengths",
            "fragment_headers", "fragment_m11", "fragment_m12", "fragment_m13",
            "chi_chunks", "tail_partials", "carry_compact", "carry_full",
            "chi_carry", "writer_carry", "wires", "full_range_logs", "work_logs_root"]
        fold_base = emit_base + ["trailer"]
        final_base = persistent_base + [
            "fragment_block_records", "fragment_block_heads", "fragment_block_lengths",
            "fragment_headers", "fragment_m11", "fragment_m12", "fragment_m13",
            "chi_chunks", "tail_partials", "trailer", "carry_compact", "carry_full",
            "chi_carry", "writer_carry", "wires", "full_range_logs", "work_logs_root",
            "output"]
        base_phases = {
            "route": route_base,
            "emit": emit_base,
            "fold": fold_base,
            "assembly_final": final_base,
        }
        persistent_target = ["raw", "map_dir", "columns"]
        band_emit = persistent_target + [
            "shape_dir_census_only", "selection_window", "selection_temp",
            "rank_cache_window", "local_postings_window", "local_wires_window",
            "m11_staging", "m12_staging", "m13_staging", "chi_chunks",
            "tail_partials", "carry_ledger", "output"]  # output here is only m1 bytes
        # For band_emit use m1 bytes, not full output.
        target_phases_bytes = {
            "census": persistent_target + ["shape_dir_census_only", "selection_temp"],
            "band_emit": None,
            "fold": persistent_target + [
                "m11_staging", "m12_staging", "m13_staging", "chi_chunks",
                "tail_partials", "trailer", "carry_ledger", "output"],
            "assembly_start": persistent_target + [
                "m11_staging", "m12_staging", "m13_staging", "chi_chunks",
                "trailer", "carry_ledger", "output"],
        }

        def sum_phase(seq, names):
            d = by_name(seq)
            return sum(d[n]["bytes_100g"] for n in names)

        # Build target phase values explicitly (m1 output in emit; final output in assembly).
        census_names = target_phases_bytes["census"]
        census_100 = sum(t[n]["bytes_100g"] for n in census_names)
        band_emit_100 = (sum(t[n]["bytes_100g"] for n in persistent_target) +
                         sum(t[n]["bytes_100g"] for n in [
                             "shape_dir_census_only", "selection_window", "selection_temp",
                             "rank_cache_window", "local_postings_window", "local_wires_window",
                             "m11_staging", "m12_staging", "m13_staging", "chi_chunks",
                             "tail_partials", "carry_ledger"]) +
                         t["m1_direct_stream"]["bytes_100g"])
        fold_100_target = (sum(t[n]["bytes_100g"] for n in persistent_target) +
                           sum(t[n]["bytes_100g"] for n in [
                               "m11_staging", "m12_staging", "m13_staging", "chi_chunks",
                               "tail_partials", "trailer", "carry_ledger"]) +
                           t["m1_direct_stream"]["bytes_100g"])
        asm_100_target = (sum(t[n]["bytes_100g"] for n in persistent_target) +
                          sum(t[n]["bytes_100g"] for n in [
                              "m11_staging", "m12_staging", "m13_staging", "chi_chunks",
                              "trailer", "carry_ledger"]) +
                          t["m1_direct_stream"]["bytes_100g"] + m5)
        final_100_target = sum(t[n]["bytes_100g"] for n in persistent_target) + out_bytes
        target_phases_100 = {
            "census": census_100,
            "band_emit": band_emit_100,
            "fold": fold_100_target,
            "assembly_m5": asm_100_target,
            "final": final_100_target,
        }

        # Pile lifetime uses the same component names with Pile byte columns.
        def sum_phase_pile(seq, names):
            d = by_name(seq)
            return sum(d[n]["bytes_pile"] for n in names)

        base_phases_pile = {
            "route": route_base,
            "emit": emit_base,
            "fold": fold_base,
            "assembly_final": final_base,
        }
        baseline_phases = {}
        baseline_phases_pile = {}
        for ph, names in base_phases.items():
            baseline_phases[ph] = sum_phase(baseline100, names)
            baseline_phases_pile[ph] = sum_phase_pile(baseline100, names)
        # Add m1+m5 at assembly start for baseline? baseline final already includes output.
        census_pile = sum(t[n]["bytes_pile"] for n in census_names)
        band_emit_pile = (sum(t[n]["bytes_pile"] for n in persistent_target) +
                          sum(t[n]["bytes_pile"] for n in [
                              "shape_dir_census_only", "selection_window", "selection_temp",
                              "rank_cache_window", "local_postings_window", "local_wires_window",
                              "m11_staging", "m12_staging", "m13_staging", "chi_chunks",
                              "tail_partials", "carry_ledger"]) +
                          t["m1_direct_stream"]["bytes_pile"])
        fold_pile_target = (sum(t[n]["bytes_pile"] for n in persistent_target) +
                            sum(t[n]["bytes_pile"] for n in [
                                "m11_staging", "m12_staging", "m13_staging", "chi_chunks",
                                "tail_partials", "trailer", "carry_ledger"]) +
                            t["m1_direct_stream"]["bytes_pile"])
        asm_pile_target = (sum(t[n]["bytes_pile"] for n in persistent_target) +
                           sum(t[n]["bytes_pile"] for n in [
                               "m11_staging", "m12_staging", "m13_staging", "chi_chunks",
                               "trailer", "carry_ledger"]) +
                           t["m1_direct_stream"]["bytes_pile"] + m5 * R)
        final_pile_target = sum(t[n]["bytes_pile"] for n in persistent_target) + out_bytes * R
        target_phases_pile = {
            "census": census_pile,
            "band_emit": band_emit_pile,
            "fold": fold_pile_target,
            "assembly_m5": asm_pile_target,
            "final": final_pile_target,
        }

        baseline_union_100 = sum(c["bytes_100g"] for c in baseline100)
        baseline_union_pile = sum(c["bytes_pile"] for c in baseline100)
        baseline_peak_100 = max(baseline_phases.values())
        baseline_peak_pile = max(baseline_phases_pile.values())
        target_peak_100 = max(target_phases_100.values())
        target_peak_pile = max(target_phases_pile.values())

        self.check("target_peak_le_union",
                   target_peak_100 <= union_target100 and target_peak_pile <= union_targetpile,
                   "target peak %.3f/%.3f <= union %.3f/%.3f" % (
                       gb(target_peak_100), gb(target_peak_pile),
                       gb(union_target100), gb(union_targetpile)))
        self.check("baseline_peak_le_union",
                   baseline_peak_100 <= baseline_union_100 and baseline_peak_pile <= baseline_union_pile,
                   "baseline peak %.3f/%.3f <= union %.3f/%.3f" % (
                       gb(baseline_peak_100), gb(baseline_peak_pile),
                       gb(baseline_union_100), gb(baseline_union_pile)))

        # Bound checks.  Full-volume union includes immutable raw+map.
        self.check("baseline_within_hard_bound",
                   baseline_union_100 <= 8 * IN100 and baseline_union_pile <= 8 * INPILE,
                   "baseline full union %.3fx/%.3fx <= 8x" % (
                       baseline_union_100 / IN100, baseline_union_pile / INPILE))
        self.check("target_within_target_band",
                   4.6 <= union_target100 / IN100 <= 5.4 and
                   4.6 <= union_targetpile / INPILE <= 5.4,
                   "target full union %.3fx/%.3fx in 4.6..5.4x" % (
                       union_target100 / IN100, union_targetpile / INPILE))
        self.check("target_below_baseline",
                   union_target100 < baseline_union_100 and union_targetpile < baseline_union_pile,
                   "target union %.3f GB/%.3f TB < baseline %.3f GB/%.3f TB" % (
                       gb(union_target100), tb(union_targetpile),
                       gb(baseline_union_100), tb(baseline_union_pile)))

        # Full W30 directory + build temp variant (conservative sensitivity).
        variant_full_dir = {
            "name": "full_w30_directory_plus_build_temp",
            "bytes_100g": int(round(union_target100 - census_dir_100 + full_dir_100 + dir_temp_100)),
            "bytes_pile": int(round(union_targetpile - census_dir_pile + full_dir_pile + dir_temp_pile)),
            "ratio_100g": (union_target100 - census_dir_100 + full_dir_100 + dir_temp_100) / IN100,
            "ratio_pile": (union_targetpile - census_dir_pile + full_dir_pile + dir_temp_pile) / INPILE,
            "note": "W30 measured full XSRDIR01 + 0.4008 B/input build temp; still inside 4.6..5.4x",
        }
        variant_no_cache = {
            "name": "no_per_band_rank_cache",
            "bytes_100g": int(round(union_target100 - cache_w)),
            "bytes_pile": int(round(union_targetpile - cache_w)),
            "ratio_100g": (union_target100 - cache_w) / IN100,
            "ratio_pile": (union_targetpile - cache_w) / INPILE,
            "note": "delete the rank-cache window; recompute rank maps per band (W35 wall cost)",
        }
        self.check("full_dir_variant_within_hard_bound",
                   variant_full_dir["ratio_100g"] <= 8 and variant_full_dir["ratio_pile"] <= 8,
                   "variant ratios %.3fx/%.3fx" % (
                       variant_full_dir["ratio_100g"], variant_full_dir["ratio_pile"]))

        # --- placement -----------------------------------------------------
        free1 = self.host["nvme1n1"]["available_bytes"]
        free2 = self.host["nvme2n1"]["available_bytes"]
        size1 = self.host["nvme1n1"]["size_bytes"]
        size2 = self.host["nvme2n1"]["size_bytes"]

        def pm_row(scenario, scale, inputs_nvme2, view_nvme2, route_nvme1, end_nvme1, note):
            # Lifetime maxima per volume; route and end are different phases.
            nvme2_peak = inputs_nvme2 + view_nvme2
            nvme1_peak = max(route_nvme1, end_nvme1)
            total_peak = max(inputs_nvme2 + view_nvme2 + route_nvme1,
                             inputs_nvme2 + end_nvme1)
            return {
                "scenario": scenario, "scale": scale, "note": note,
                "nvme2_peak_bytes": int(round(nvme2_peak)),
                "nvme2_peak_ratio": nvme2_peak / free2,
                "nvme2_free_after_bytes": int(round(free2 - nvme2_peak)),
                "nvme2_reserve_ratio": (free2 - nvme2_peak) / free2,
                "nvme1_peak_bytes": int(round(nvme1_peak)),
                "nvme1_route_bytes": int(round(route_nvme1)),
                "nvme1_end_bytes": int(round(end_nvme1)),
                "nvme1_peak_ratio": nvme1_peak / free1,
                "nvme1_free_after_bytes": int(round(free1 - nvme1_peak)),
                "nvme1_reserve_ratio": (free1 - nvme1_peak) / free1,
                "total_peak_bytes": int(round(total_peak)),
            }

        target_inputs_100 = inp["raw"] + inp["map_dir"] + inp["columns_dir"]
        target_inputs_pile = INPILE + scaled(inp["map_dir"]) + PILE_COLUMNS
        target_work_100 = target_peak_100 - target_inputs_100
        target_work_pile = target_peak_pile - target_inputs_pile
        base_in_100 = inp["raw"] + inp["map_dir"] + inp["columns_dir"]
        base_in_pile = INPILE + scaled(inp["map_dir"]) + PILE_COLUMNS
        base_route_meta_100 = (diag["route_directory_store"]["bytes_100g"] +
                               diag["route_construction_store"]["bytes_100g"])
        base_route_meta_pile = (base_route_dir + base_route_cons) * R
        base_end_100 = baseline_phases["assembly_final"] - base_in_100
        base_end_pile = baseline_phases_pile["assembly_final"] - base_in_pile
        placement = [
            pm_row("baseline_w47_as_run", "100g", base_in_100,
                   diag["view_scratch"]["bytes_100g"],
                   diag["posting_extent"]["bytes_100g"] + base_route_meta_100,
                   base_end_100, "W47 placement: inputs+View on nvme2, posting/work/output on nvme1"),
            pm_row("baseline_w47_as_run", "pile", base_in_pile, PILE_VIEW_SCRATCH,
                   PILE_POSTING_EXTENT + base_route_meta_pile, base_end_pile,
                   "W47 placement extrapolated: nvme2 inputs+View exceeds measured free space"),
            pm_row("baseline_w47_resplit", "100g", base_in_100, 0,
                   diag["view_scratch"]["bytes_100g"] + diag["posting_extent"]["bytes_100g"] + base_route_meta_100,
                   base_end_100, "move View scratch to nvme1 with postings; route and end phases do not overlap"),
            pm_row("baseline_w47_resplit", "pile", base_in_pile, 0,
                   PILE_VIEW_SCRATCH + PILE_POSTING_EXTENT + base_route_meta_pile,
                   base_end_pile, "inputs on nvme2; View+posting+route metadata and work/output on nvme1"),
            pm_row("target_single_path", "100g", target_inputs_100, 0, 0, target_work_100,
                   "no global View/postings; all band/assembly scratch and output on nvme1"),
            pm_row("target_single_path", "pile", target_inputs_pile, 0, 0, target_work_pile,
                   "inputs on nvme2; bounded band windows/staging/output on nvme1"),
        ]
        for row in placement:
            row["fits_with_15pct_reserve"] = (row["nvme1_reserve_ratio"] >= 0.15 and
                                              row["nvme2_reserve_ratio"] >= 0.15)
        self.check("target_fits_placement",
                   all(r["fits_with_15pct_reserve"] for r in placement
                       if r["scenario"] == "target_single_path"),
                   "target placement reserves: " + ", ".join(
                       "%s/%s nvme1=%.1f%% nvme2=%.1f%%" % (
                           r["scenario"], r["scale"], 100 * r["nvme1_reserve_ratio"],
                           100 * r["nvme2_reserve_ratio"]) for r in placement
                       if r["scenario"] == "target_single_path"))
        self.check("baseline_resplit_fits_placement",
                   all(r["fits_with_15pct_reserve"] for r in placement
                       if r["scenario"] == "baseline_w47_resplit"),
                   "resplit baseline placement reserves: " + ", ".join(
                       "%s/%s nvme1=%.1f%% nvme2=%.1f%%" % (
                           r["scenario"], r["scale"], 100 * r["nvme1_reserve_ratio"],
                           100 * r["nvme2_reserve_ratio"]) for r in placement
                       if r["scenario"] == "baseline_w47_resplit"))
        self.check("baseline_as_run_pile_does_not_fit",
                   [r for r in placement if r["scenario"] == "baseline_w47_as_run"
                    and r["scale"] == "pile"][0]["nvme2_peak_ratio"] > 1.0,
                   "W47 as-run placement on nvme2 at Pile = %.1f%% of free" % (
                       100 * [r for r in placement if r["scenario"] == "baseline_w47_as_run"
                              and r["scale"] == "pile"][0]["nvme2_peak_ratio"]))

        # --- assemble result ----------------------------------------------
        def defn(seq, key="bytes_100g"):
            return sum(c[key] for c in seq
                       if c["name"] not in ("raw", "map_dir", "m1_direct_stream"))

        # Reconcile baseline full union to target full union component by
        # component.  Positive deltas are additions; negative are removals.
        reconciliation = [
            {"name": "inputs_raw_map_columns", "bytes_100g_delta": 0, "bytes_pile_delta": 0,
             "basis": "unchanged read-only inputs"},
            {"name": "view_scratch_to_local_ram",
             "bytes_100g_delta": -diag["view_scratch"]["bytes_100g"],
             "bytes_pile_delta": -PILE_VIEW_SCRATCH,
             "basis": "global View scratch removed; band View is RAM"},
            {"name": "posting_extent_to_local_postings",
             "bytes_100g_delta": post_w - diag["posting_extent"]["bytes_100g"],
             "bytes_pile_delta": post_w - PILE_POSTING_EXTENT,
             "basis": "global posting extent removed; %d-band local postings window" % ACTIVE_BANDS},
            {"name": "route_metadata_to_plan_directory",
             "bytes_100g_delta": census_dir_100 - (base_route_dir + base_route_cons),
             "bytes_pile_delta": census_dir_pile - (base_route_dir + base_route_cons) * R,
             "basis": "paged route directory replaced by census-only plan directory"},
            {"name": "fragments_to_final_format_staging",
             "bytes_100g_delta": (m11 + m12 + m13) - fr["fragments"],
             "bytes_pile_delta": ((m11 + m12 + m13) - fr["fragments"]) * R,
             "basis": "direct final member encoding/streaming; m1 direct; m11/m12/m13 final-format staging"},
            {"name": "carry_dedup",
             "bytes_100g_delta": carry_target_100 - (diag["carry_compact"]["bytes_100g"] +
                                                      diag["carry_full"]["bytes_100g"] +
                                                      diag["chi_carry"]["bytes_100g"] +
                                                      diag["writer_carry"]["bytes_100g"]),
             "bytes_pile_delta": carry_target_pile - (diag["carry_compact"]["bytes_pile"] +
                                                      diag["carry_full"]["bytes_pile"] +
                                                      diag["chi_carry"]["bytes_pile"] +
                                                      diag["writer_carry"]["bytes_pile"]),
             "basis": "one compact carry/band + W19 ledger replaces three cumulative copies"},
            {"name": "wires_logs_to_local_wires",
             "bytes_100g_delta": wire_w - (diag["wires"]["bytes_100g"] +
                                           diag["full_range_logs"]["bytes_100g"] +
                                           diag["work_logs_root"]["bytes_100g"]),
             "bytes_pile_delta": wire_w - (diag["wires"]["bytes_pile"] +
                                           diag["full_range_logs"]["bytes_pile"] +
                                           diag["work_logs_root"]["bytes_pile"]),
             "basis": "per-band ephemeral wires; global per-range logs removed"},
            {"name": "new_band_windows",
             "bytes_100g_delta": sel_w + sel_temp + cache_w,
             "bytes_pile_delta": sel_w + sel_temp + cache_w,
             "basis": "bounded selection window + one selection temp + rank-cache window"},
            {"name": "chi_tail_trailer_output_unchanged",
             "bytes_100g_delta": 0, "bytes_pile_delta": 0,
             "basis": "chi chunks, tail-v2 partials/trailer and canonical output unchanged in target"},
        ]
        rec_100 = sum(x["bytes_100g_delta"] for x in reconciliation)
        rec_pile = sum(x["bytes_pile_delta"] for x in reconciliation)
        self.check("reconciliation_identity",
                   abs(rec_100 - (union_target100 - baseline_union_100)) <= 16 and
                   abs(rec_pile - (union_targetpile - baseline_union_pile)) <= 16,
                   "reconciliation 100g=%d pile=%d vs leftover 100g=%d pile=%d" % (
                       rec_100, rec_pile, union_target100 - baseline_union_100,
                       union_targetpile - baseline_union_pile))

        result = {
            "units": "decimal bytes; GB=1e9; TB=1e12",
            "model": {
                "band_rows": BAND_ROWS,
                "active_bands": ACTIVE_BANDS,
                "bands_100g": BANDS_100,
                "bands_pile": BANDS_PILE,
                "local_metadata_bytes_per_band_100g": LOCAL_META_PER_ROW * BAND_ROWS,
                "local_metadata_bytes_active_100g": LOCAL_META_PER_ROW * BAND_ROWS * ACTIVE_BANDS,
                "pile_ratio_vs_100g": R,
                "ratios": {
                    "w30_full_dir_per_cols": DIR_FULL_RATIO_COLS,
                    "w30_dir_temp_per_input": DIR_TEMP_RATIO_INPUT,
                    "w30_census_only_dir_per_cols": CENSUS_DIR_RATIO_COLS,
                    "w39_compact_selection_per_input": SEL_RATIO,
                    "w39_v1_selection_per_input": SEL_V1_RATIO,
                    "w39_cache_per_input": CACHE_RATIO,
                    "w39_local_postings_per_input": LOCAL_POST_RATIO,
                    "w39_local_metadata_per_row": LOCAL_META_PER_ROW,
                },
                "sources": self.sources,
            },
            "baseline_100g": baseline100,
            "target_100g": target100,
            "per_band_geometry": {
                "rows": BAND_ROWS,
                "bytes": BAND_ROWS,
                "local_metadata_ram_bytes": int(round(LOCAL_META_PER_ROW * BAND_ROWS)),
                "compact_selection_bytes": int(round(SEL_RATIO * BAND_ROWS)),
                "uncompact_selection_temp_bytes": int(round(sel_temp)),
                "rank_cache_bytes": int(round(CACHE_RATIO * BAND_ROWS)),
                "local_postings_bytes": int(round(LOCAL_POST_RATIO * BAND_ROWS)),
                "local_wires_bytes": int(round(work["parts"]["wires"] * (BAND_ROWS / IN100))),
                "output_m1_bytes": m1,
            },
            "totals": {
                "baseline_100g_work_plus_output": work_total + out_bytes,
                "baseline_100g_m5_definition": base_m5_100,
                "baseline_100g_full_union": baseline_union_100,
                "baseline_100g_full_union_ratio": baseline_union_100 / IN100,
                "baseline_pile_m5_definition": base_m5_pile,
                "baseline_pile_full_union": baseline_union_pile,
                "baseline_pile_full_union_ratio": baseline_union_pile / INPILE,
                "baseline_100g_lifetime_peak": baseline_peak_100,
                "baseline_pile_lifetime_peak": baseline_peak_pile,
                "target_100g_union": union_target100,
                "target_100g_union_ratio": union_target100 / IN100,
                "target_pile_union": union_targetpile,
                "target_pile_union_ratio": union_targetpile / INPILE,
                "target_100g_m5_definition": defn(target100),
                "target_100g_m5_definition_ratio": defn(target100) / IN100,
                "target_pile_m5_definition": defn(target100, "bytes_pile"),
                "target_pile_m5_definition_ratio": defn(target100, "bytes_pile") / INPILE,
                "target_100g_lifetime_peak": target_peak_100,
                "target_pile_lifetime_peak": target_peak_pile,
                "target_100g_lifetime_peak_ratio": target_peak_100 / IN100,
                "target_pile_lifetime_peak_ratio": target_peak_pile / INPILE,
                "target_100g_net_saved_vs_baseline": baseline_union_100 - union_target100,
                "target_pile_net_saved_vs_baseline": baseline_union_pile - union_targetpile,
            },
            "savings": savings,
            "local_windows_added": local_added,
            "reconciliation": reconciliation,
            "variants": [variant_full_dir, variant_no_cache],
            "lifetimes": {
                "baseline_100g": baseline_phases,
                "baseline_pile": baseline_phases_pile,
                "target_100g": target_phases_100,
                "target_pile": target_phases_pile,
            },
            "placement": placement,
            "host": self.host,
            "checks": self.checks,
        }
        return result


def write_tsvs(res, outdir):
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "ledger.json"), "w") as f:
        json.dump(res, f, indent=1, sort_keys=True)
        f.write("\n")
    for scale, key in (("100g", "bytes_100g"), ("pile", "bytes_pile")):
        path = os.path.join(outdir, "ledger-%s.tsv" % scale)
        with open(path, "w") as f:
            f.write("scenario\tname\tcategory\tlifetime\tvolume\tbytes\tGB\tinput_ratio\tbasis\n")
            for scen, rows in (("baseline_w47", res["baseline_100g"]),
                               ("target_single_path", res["target_100g"])):
                for c in rows:
                    b = c.get(key, 0)
                    denom = IN100 if scale == "100g" else INPILE
                    f.write("%s\t%s\t%s\t%s\t%s\t%d\t%.6f\t%.6f\t%s\n" % (
                        scen, c["name"], c["category"], c["lifetime"], c["volume"],
                        b, gb(b), b / denom, c["basis"]))
    with open(os.path.join(outdir, "savings.tsv"), "w") as f:
        f.write("measure\tbytes_100g_saved\tGB_100g\tbytes_pile_saved\tTB_pile\tbasis\n")
        for s in res["savings"]:
            f.write("%s\t%d\t%.6f\t%d\t%.6f\t%s\n" % (
                s["name"], s["bytes_100g_saved"], gb(s["bytes_100g_saved"]),
                s["bytes_pile_saved"], tb(s["bytes_pile_saved"]), s["basis"]))
        w = res["local_windows_added"]
        f.write("%s\t%d\t%.6f\t%d\t%.6f\t%s\n" % (
            w["name"], w["bytes_100g_added"], gb(w["bytes_100g_added"]),
            w["bytes_pile_added"], tb(w["bytes_pile_added"]), w["basis"]))
    with open(os.path.join(outdir, "reconciliation.tsv"), "w") as f:
        f.write("reconcile_step\tbytes_100g_delta\tGB_100g_delta\tbytes_pile_delta\tTB_pile_delta\tbasis\n")
        for x in res["reconciliation"]:
            f.write("%s\t%d\t%.6f\t%d\t%.6f\t%s\n" % (
                x["name"], x["bytes_100g_delta"], gb(x["bytes_100g_delta"]),
                x["bytes_pile_delta"], tb(x["bytes_pile_delta"]), x["basis"]))
    with open(os.path.join(outdir, "lifetimes.tsv"), "w") as f:
        f.write("scenario\tscale\tphase\tbytes\tGB\tinput_ratio\n")
        for scen in ("baseline_100g", "target_100g", "baseline_pile", "target_pile"):
            phases = res["lifetimes"][scen]
            denom = IN100 if scen.endswith("100g") else INPILE
            for ph, b in phases.items():
                f.write("%s\t%s\t%s\t%d\t%.6f\t%.6f\n" % (
                    scen.split("_")[0], scen.split("_")[1], ph, b, gb(b), b / denom))
    with open(os.path.join(outdir, "placement.tsv"), "w") as f:
        f.write("scenario\tscale\tnvme2_peak_bytes\tnvme2_used_of_free\tnvme2_free_after\t"
                "nvme1_peak_bytes\tnvme1_route_bytes\tnvme1_end_bytes\tnvme1_used_of_free\t"
                "nvme1_free_after\ttotal_peak_bytes\tfits_15pct\tnote\n")
        for r in res["placement"]:
            f.write("%s\t%s\t%d\t%.4f\t%d\t%d\t%d\t%d\t%.4f\t%d\t%d\t%s\t%s\n" % (
                r["scenario"], r["scale"], r["nvme2_peak_bytes"], r["nvme2_peak_ratio"],
                r["nvme2_free_after_bytes"], r["nvme1_peak_bytes"], r["nvme1_route_bytes"],
                r["nvme1_end_bytes"], r["nvme1_peak_ratio"], r["nvme1_free_after_bytes"],
                r["total_peak_bytes"], r["fits_with_15pct_reserve"], r["note"]))
    with open(os.path.join(outdir, "peaks.tsv"), "w") as f:
        f.write("metric\tvalue\n")
        t = res["totals"]
        for k in sorted(t):
            f.write("%s\t%s\n" % (k, t[k]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--w47", default="inputs/w47-components.json")
    ap.add_argument("--host", default="inputs/host-free.json")
    ap.add_argument("--outdir", default="metrics")
    ap.add_argument("--verify-out", default="logs/verification.txt")
    a = ap.parse_args()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    w47_path = a.w47 if os.path.isabs(a.w47) else os.path.join(root, a.w47)
    host_path = a.host if os.path.isabs(a.host) else os.path.join(root, a.host)
    outdir = a.outdir if os.path.isabs(a.outdir) else os.path.join(root, a.outdir)
    verify_out = a.verify_out if os.path.isabs(a.verify_out) else os.path.join(root, a.verify_out)
    with open(w47_path) as f:
        w47 = json.load(f)
    with open(host_path) as f:
        host = json.load(f)
    lg = Ledger(w47, host)
    res = lg.build()
    write_tsvs(res, outdir)
    t = res["totals"]
    lines = [
        "W53_PILE_LEDGER_PASS checks=%d" % len(res["checks"]),
        "baseline_100g work+output=%.6f GB m5_def=%.6f GB (%.4fx) full_union=%.6f GB (%.4fx) "
        "lifetime_peak=%.6f GB (%.4fx)" % (
            gb(t["baseline_100g_work_plus_output"]), gb(t["baseline_100g_m5_definition"]),
            t["baseline_100g_m5_definition"] / IN100, gb(t["baseline_100g_full_union"]),
            t["baseline_100g_full_union_ratio"], gb(t["baseline_100g_lifetime_peak"]),
            t["baseline_100g_lifetime_peak"] / IN100),
        "baseline_pile m5_def=%.6f TB (%.4fx) full_union=%.6f TB (%.4fx) lifetime_peak=%.6f TB (%.4fx)" % (
            tb(t["baseline_pile_m5_definition"]), t["baseline_pile_m5_definition"] / INPILE,
            tb(t["baseline_pile_full_union"]), t["baseline_pile_full_union_ratio"],
            tb(t["baseline_pile_lifetime_peak"]), t["baseline_pile_lifetime_peak"] / INPILE),
        "target_100g union=%.6f GB (%.4fx) m5_def=%.6f GB (%.4fx) lifetime_peak=%.6f GB (%.4fx)" % (
            gb(t["target_100g_union"]), t["target_100g_union_ratio"],
            gb(t["target_100g_m5_definition"]), t["target_100g_m5_definition_ratio"],
            gb(t["target_100g_lifetime_peak"]), t["target_100g_lifetime_peak_ratio"]),
        "target_pile union=%.6f TB (%.4fx) m5_def=%.6f TB (%.4fx) lifetime_peak=%.6f TB (%.4fx)" % (
            tb(t["target_pile_union"]), t["target_pile_union_ratio"],
            tb(t["target_pile_m5_definition"]), t["target_pile_m5_definition_ratio"],
            tb(t["target_pile_lifetime_peak"]), t["target_pile_lifetime_peak_ratio"]),
        "net_saved_100g=%.6f GB net_saved_pile=%.6f TB" % (
            gb(t["target_100g_net_saved_vs_baseline"]), tb(t["target_pile_net_saved_vs_baseline"])),
        "band_geometry rows=%d bands_100g=%d bands_pile=%d active=%d local_meta_per_band=%.6f GB active_meta=%.6f GB" % (
            res["model"]["band_rows"], res["model"]["bands_100g"], res["model"]["bands_pile"],
            res["model"]["active_bands"],
            gb(res["model"]["local_metadata_bytes_per_band_100g"]),
            gb(res["model"]["local_metadata_bytes_active_100g"])),
    ]
    for c in res["checks"]:
        lines.append("CHECK %s ok=%d %s" % (c["name"], 1 if c["ok"] else 0, c["detail"]))
    for v in res["variants"]:
        lines.append("VARIANT %s 100g=%.4fx pile=%.4fx %s" % (
            v["name"], v["ratio_100g"], v["ratio_pile"], v["note"]))
    txt = "\n".join(lines) + "\n"
    with open(verify_out, "w") as f:
        f.write(txt)
    print(txt, end="")


if __name__ == "__main__":
    main()
