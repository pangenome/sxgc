#!/usr/bin/env python3
"""W83 updated Pile disk ledger and next direct-m1/band-local seam accounting.

All byte figures are decimal bytes/GB/TB.  No 100 GB or Pile run is claimed:
the baseline is the accepted W76 ordinary-default full 100 GB arm measured
read-only by scripts/measure_w76_components.py; Pile figures are projections
at the W31 1.30791 TB input ratio (13.0791x) with the Astra stocktake Pile
sensitivities for columns/View/posting where noted.

Inputs:
  inputs/w76-components.json - exact read-only measurement of W76.
  inputs/host-free.json      - read-only host free-space snapshot.

Outputs (under metrics/):
  ledger.json, ledger-100g.tsv, ledger-pile.tsv, savings.tsv, amendment.json,
  reconciliation.tsv, lifetimes.tsv, peaks.tsv, placement.tsv,
  next-seam.json; logs/verification.txt
"""
import argparse
import json
import os
import sys

IN100 = 100_000_000_000
INPILE = 1_307_910_000_000
R = INPILE / IN100

# W53 published reference (pile-ledger-w53 receipt) for the comparison.
W53_BASELINE_UNION_100G = 740_700_721_460
W53_BASELINE_UNION_PILE = 9_959_335_808_393
W53_TARGET_UNION_100G = 471_710_920_486
W53_TARGET_UNION_PILE = 6_056_638_711_716
W53_SELECTION_WINDOW = 3_712_809_408
W53_RANK_CACHE_WINDOW = 3_754_931_769
W53_LOCAL_POSTINGS_WINDOW = 1_752_766_659
W53_LOCAL_WIRES_WINDOW = 7_668_355
W53_SELECTION_TEMP = 531_693_332
W53_CARRY_TARGET_100G = 159_679_231
W53_CARRY_TARGET_PILE = 2_087_641_538
W53_CENSUS_PLAN_DIR_100G = 2_931_647_136
W53_CENSUS_PLAN_DIR_PILE = 38_409_220_050

# Band geometry (W53): 40M rows/band, 64 active bands.
BAND_ROWS = 40_000_000
ACTIVE_BANDS = 64
N_ROWS_100 = 100_000_000_001
N_ROWS_PILE = 1_307_910_000_001
BANDS_100 = -(-N_ROWS_100 // BAND_ROWS)   # 2501
BANDS_PILE = -(-N_ROWS_PILE // BAND_ROWS)  # 32698

# Astra stocktake Pile floors (decimal bytes).  View/posting floors still apply
# to the W76 baseline (which still builds global View and posting extent).
PILE_COLUMNS_OLD_FLOOR = 2_861_000_000_000
PILE_VIEW_SCRATCH = 1_183_000_000_000
PILE_POSTING_EXTENT = 2_181_000_000_000

# W76 Route metadata (measured in the W76 receipt; same paged directory and
# construction extent as W47/W53).  freed before Wires/Run.
W76_ROUTE_DIRECTORY_BYTES = 209_059_840
W76_ROUTE_CONSTRUCTION_EXTENT = 379_985_920
W76_ROUTE_CONSTRUCTION_TOUCHED = 253_763_584

# W59/W61 accepted corrections.
W59_SELECTION_WINDOW = 5_684_348_440            # 64 x 40M rows, measured ratio
W59_SELECTION_TEMP_1G = 109_337_641             # W59 1 GB per-band temp peak
W59_SELECTION_1G_RAW = 1_000_000_665
W59_SELECTION_1G_BANDS = 23
W59_ONLINE_CENSUS_BUCKET_RAM = 1_052_672        # fixed RAM, not disk
W59_ONLINE_REFINE_BUCKET_RAM = 4_112            # per over-target prefix
W59_PERBAND_CLOSURE_WINDOW_MIN = 45_939_895_783  # not viable, 12.2x W53 window
W61_SHARED_STORE_UNIFORM_100G = 218_515_972_096
W61_SHARED_STORE_MIXED_100G = 162_259_795_968
W61_SHARED_STORE_PILE = 2_857_991_749_632
W61_RANK_CHUNK_DIR_100G = 194_000
W61_RANK_CHUNK_DIR_PILE = 2_537_280
W61_LEAF_WINDOW_BYTES = 10_485_760              # writer leaf window (RAM)
W61_PAGED_CACHE_CREDIT = 67_108_864             # 64 MiB bounded page credit
W61_MEASURED_WINDOW_PAGES = 13
W61_MEASURED_WINDOW_BYTES = 106_496

# W72 compact carry: one 8,336 B state per band (compact only).
CARRY_PER_BAND = 8_336
W72_CARRY_100G = BANDS_100 * CARRY_PER_BAND
W72_CARRY_PILE = BANDS_PILE * CARRY_PER_BAND

TARGET_BAND_LOW = 4.6
TARGET_BAND_HIGH = 5.4
HARD_BOUND = 8.0


def gb(x):
    return x / 1e9


def tb(x):
    return x / 1e12


class Ledger:
    def __init__(self, w76, host):
        self.w76 = w76
        self.host = host
        self.checks = []
        self.sources = {
            "w76": "gates/receipts/.../boundary-fragment/default-combined-full100g-w76/",
            "w53": "gates/receipts/.../disk/pile-ledger-w53/",
            "w70": "gates/receipts/.../boundary-fragment/direct-m1-m13-w70/",
            "w72": "gates/receipts/.../boundary-fragment/compact-carry-default-w72/",
            "w73": "gates/receipts/.../boundary-fragment/tail-fold-spill-w73/",
            "w75": "gates/receipts/.../online-tape-machine/prep-root-regression-w75/",
            "w79": "gates/receipts/.../boundary-fragment/route-encode-w79/",
            "w60": "gates/receipts/.../online-tape-machine/compact-parse-w60/",
            "w58": "gates/receipts/.../online-tape-machine/streaming-pfp-w58/",
            "w59": "gates/receipts/.../boundary-fragment/online-tape-machine/radix-rank-w59/",
            "w61": "gates/receipts/.../boundary-fragment/online-tape-machine/streamed-rank-w61/",
            "w77": "gates/receipts/.../architecture-b/token-index-design-w77/",
            "w80": "gates/receipts/.../online-tape-machine/view-parse-census-w80/",
            "w81": "gates/receipts/.../boundary-fragment/wires-run-overhead-w81/",
            "astra": "gates/receipts/.../astra-stocktake/04_pile_disk_occupancy.md",
            "machine_law": "MACHINE_LAW.md",
            "tape_vision": "TAPE_VISION.md",
        }

    def check(self, name, ok, detail):
        self.checks.append({"name": name, "ok": bool(ok), "detail": detail})
        if not ok:
            raise AssertionError("%s: %s" % (name, detail))

    def build(self):
        w = self.w76
        inp = w["inputs"]
        work = w["work"]
        fr = w["fragments"]
        members = {m["id"]: m for m in w["container"]["members"]}
        out_bytes = w["container"]["file_bytes"]

        # --- measured W76 checks -------------------------------------------
        self.check("w76_work_parts_sum",
                   sum(work["parts"].values()) == work["total"],
                   "parts=%d total=%d" % (sum(work["parts"].values()), work["total"]))
        self.check("w76_work_total_matches_receipt",
                   work["total"] == 101_008_097_212,
                   "work_total=%d" % work["total"])
        frag_parts = (fr["block_records"] + fr["block_heads"] + fr["block_lengths"] +
                      fr["fragment_headers"] + fr["m11_records"] + fr["m12_records"] +
                      fr["m13_records"] + fr["m13_stage_dir"])
        self.check("w76_fragment_v3_sum",
                   frag_parts == fr["fragments"] and fr["versions"] == [3],
                   "sum=%d fragments=%d versions=%s" % (frag_parts, fr["fragments"], fr["versions"]))
        self.check("w76_container_member_sum_plus_trailing",
                   sum(m["bytes"] for m in members.values()) + w["container"]["trailing_bytes"]
                   == out_bytes,
                   "file=%d" % out_bytes)
        self.check("w76_output_pin_matches",
                   out_bytes == 69_146_841_904, "output=%d" % out_bytes)
        self.check("w76_columns_compact_match",
                   inp["columns_dir"] == 161_981_264_102,
                   "columns=%d" % inp["columns_dir"])

        m1_output = members[1]["bytes"]
        m5 = members[5]["bytes"]
        m11_final = members[11]["bytes"]
        m12_final = members[12]["bytes"]
        m13_final = members[13]["bytes"]
        m15 = members[15]["bytes"]
        m20 = members[20]["bytes"]
        self.check("w76_m1_member",
                   m1_output == 29_738_280_736 and members[1]["count"] == 31_381_597_694,
                   "m1=%d count=%d" % (m1_output, members[1]["count"]))
        self.check("w76_m5_member",
                   m5 == 12_194_502_226 and members[5]["count"] == 24_185_339_204,
                   "m5=%d count=%d" % (m5, members[5]["count"]))
        self.check("w76_m1_directory_bytes",
                   members[1]["bytes"] == 2336 + 29_247_940_928 + 490_337_472,
                   "2336 + payload 29247940928 + dir 490337472")

        def comp(name, category, lifetime, volume, b100, bpile, basis):
            return {
                "name": name, "category": category, "lifetime": lifetime,
                "volume": volume, "bytes_100g": int(round(b100)),
                "bytes_pile": int(round(bpile)), "basis": basis,
            }

        # --- W76 actual baseline 100 GB components -------------------------
        route_dir = W76_ROUTE_DIRECTORY_BYTES
        route_cons = W76_ROUTE_CONSTRUCTION_EXTENT
        m1_staging_100 = fr["block_records"] + fr["block_heads"] + fr["block_lengths"]
        self.check("w76_m1_fragment_staging",
                   m1_staging_100 == 30_856_909_557,
                   "m1 fragment staging=%d" % m1_staging_100)

        def p(x):
            return x * R

        baseline100 = [
            comp("raw", "input", "persistent", "nvme2", inp["raw"], INPILE, "W76 raw (W31 Pile input)"),
            comp("map_dir", "input", "persistent", "nvme2", inp["map_dir"], p(inp["map_dir"]),
                 "W76 docs-map dir (seps + meta/names/titles/MANIFEST)"),
            comp("columns", "input", "persistent", "nvme2", inp["columns_dir"], p(inp["columns_dir"]),
                 "W60 compact columns (XSCIDS01/XSCTYP01/XSCINV01/vocab); Pile linear projection; old-representation floor 2.861 TB"),
            comp("view_scratch", "route", "route", "nvme1", 74_363_693_677, PILE_VIEW_SCRATCH,
                 "W76 PFP_VIEW_SCRATCH; Pile stocktake 1.183 TB"),
            comp("posting_extent", "route", "route", "nvme1", 162_447_153_728, PILE_POSTING_EXTENT,
                 "W76 peak posting extent; Pile stocktake 2.181 TB; W79 maps it MAP_SHARED (same extent)"),
            comp("route_directory_store", "route", "route", "nvme1", route_dir, p(route_dir),
                 "W76 PFP_ROUTE_DIRECTORY file_bytes 209,059,840"),
            comp("route_construction_store", "route", "route", "nvme1", route_cons, p(route_cons),
                 "W76 PFP_ROUTE_CONSTRUCTION file_extent_bytes 379,985,920"),
            comp("fragment_block_records", "emit", "emit_to_assembly", "nvme1",
                 fr["block_records"], p(fr["block_records"]), "W76 56 B/block segment"),
            comp("fragment_block_heads", "emit", "emit_to_assembly", "nvme1",
                 fr["block_heads"], p(fr["block_heads"]), "W76 fragment head bitstreams (final form)"),
            comp("fragment_block_lengths", "emit", "emit_to_assembly", "nvme1",
                 fr["block_lengths"], p(fr["block_lengths"]), "W76 fragment length bitstreams (final form)"),
            comp("fragment_headers", "emit", "emit_to_assembly", "nvme1",
                 fr["fragment_headers"], p(fr["fragment_headers"]), "W76 v3 2312 B/range"),
            comp("fragment_m11", "emit", "emit_to_assembly", "nvme1",
                 fr["m11_records"], p(fr["m11_records"]), "W76 W63 final 8 B/sample tails"),
            comp("fragment_m12", "emit", "emit_to_assembly", "nvme1",
                 fr["m12_records"], p(fr["m12_records"]), "W76 W63 final 8 B/sample run-start rows"),
            comp("fragment_m13", "emit", "emit_to_assembly", "nvme1",
                 fr["m13_records"], p(fr["m13_records"]), "W76 W70 final 24 B/entry (cum,run,stride)"),
            comp("fragment_m13_stage_dir", "emit", "emit_to_assembly", "nvme1",
                 fr["m13_stage_dir"], p(fr["m13_stage_dir"]), "W76 W70 6144 B/fragment m13 staging dir"),
            comp("chi_chunks", "emit", "emit_to_assembly", "nvme1",
                 work["full"]["chi"], p(work["full"]["chi"]),
                 "W76 369,287 EF chunks; 5.038x smaller than raw chi"),
            comp("tail_partials", "emit", "emit_to_fold", "nvme1",
                 work["full"]["tail"], p(work["full"]["tail"]), "W76 512 tail-v2 partials"),
            comp("trailer", "fold", "fold_to_assembly", "nvme1",
                 work["parts"]["trailer"], p(work["parts"]["trailer"]),
                 "W76 m20 2,269,656,072 + m15 36,165,080 once (W73 fold)"),
            comp("carry_compact", "emit", "emit", "nvme1",
                 work["carries"]["compact"], p(work["carries"]["compact"]),
                 "W76 W72 compact carry only (512 x 8,336 B); no cumulative copies"),
            comp("wires", "emit", "emit", "nvme1",
                 work["parts"]["wires"], p(work["parts"]["wires"]), "W76 local wires"),
            comp("full_range_logs", "emit", "emit", "nvme1",
                 work["full"]["logs"], p(work["full"]["logs"]), "W76 per-range writer/context stderr"),
            comp("work_logs", "emit", "emit", "nvme1",
                 work["parts"]["logs"], p(work["parts"]["logs"]),
                 "W76 range-fragment logs (stages/fold/assemble)"),
            comp("work_root_files", "emit", "emit", "nvme1",
                 work["parts"]["root_files"], p(work["parts"]["root_files"]),
                 "W76 journal/groups/range-plan/ranges"),
            comp("output", "output", "assembly_to_final", "nvme1", out_bytes, p(out_bytes),
                 "W76 canonical container pin 312958d1 (same members as W47)"),
        ]
        self.check("baseline_fragment_rows_sum",
                   sum(c["bytes_100g"] for c in baseline100
                       if c["name"] in ("fragment_block_records", "fragment_block_heads",
                                        "fragment_block_lengths", "fragment_headers",
                                        "fragment_m11", "fragment_m12", "fragment_m13",
                                        "fragment_m13_stage_dir")) == fr["fragments"],
                   "fragment rows sum")
        work_rows = [c for c in baseline100 if c["category"] in ("emit", "fold")]
        self.check("baseline_work_rows_sum",
                   sum(c["bytes_100g"] for c in work_rows) == work["total"],
                   "work rows %d vs %d" % (sum(c["bytes_100g"] for c in work_rows), work["total"]))

        baseline_union_100 = sum(c["bytes_100g"] for c in baseline100)
        baseline_union_pile = sum(c["bytes_pile"] for c in baseline100)
        # Conservative Pile columns variant (old 2.861 TB stocktake floor).
        baseline_union_pile_floor = baseline_union_pile - p(inp["columns_dir"]) + PILE_COLUMNS_OLD_FLOOR

        b = {c["name"]: c for c in baseline100}
        base_m5_100 = (b["columns"]["bytes_100g"] + b["view_scratch"]["bytes_100g"] +
                       b["posting_extent"]["bytes_100g"] + work["total"] + out_bytes)
        base_m5_pile = (b["columns"]["bytes_pile"] + b["view_scratch"]["bytes_pile"] +
                        b["posting_extent"]["bytes_pile"] + p(work["total"]) + p(out_bytes))
        self.check("baseline_union_100g",
                   baseline_union_100 == 671_006_697_214,
                   "baseline union=%d" % baseline_union_100)

        # --- corrected target components (W53 target + W60/W59/W61/W72) ----
        sel_w = W59_SELECTION_WINDOW
        sel_temp = W59_SELECTION_TEMP_1G * float(BAND_ROWS) / (W59_SELECTION_1G_RAW / W59_SELECTION_1G_BANDS)
        page_win = W61_PAGED_CACHE_CREDIT
        local_post = W53_LOCAL_POSTINGS_WINDOW
        local_wire = W53_LOCAL_WIRES_WINDOW

        def target_rows(shared_store_100=None, shared_store_pile=None, chunk_dir=None):
            rows = [
                comp("raw", "input", "persistent", "nvme2", inp["raw"], INPILE, "unchanged"),
                comp("map_dir", "input", "persistent", "nvme2", inp["map_dir"], p(inp["map_dir"]), "unchanged"),
                comp("columns", "input", "persistent", "nvme2", inp["columns_dir"], p(inp["columns_dir"]),
                     "W60 compact columns; Pile linear projection"),
                comp("selection_window", "band_window", "band_window", "nvme1",
                     sel_w, sel_w,
                     "W59 corrected %d-band x 40M-row compact XSBANDS2 window (5.684 GB; 1.53x W53 3.713 GB)" % ACTIVE_BANDS),
                comp("selection_temp", "band_window", "band_window", "nvme1",
                     sel_temp, sel_temp,
                     "W59 online per-band selection temp scaled to 40M rows (100.6 MB); W53 uncompact temp 531.7 MB is the upper bound"),
                comp("local_postings_window", "band_window", "band_window", "nvme1",
                     local_post, local_post,
                     "%d active bands x local postings (W53/W39 window)" % ACTIVE_BANDS),
                comp("local_wires_window", "band_window", "band_window", "nvme1",
                     local_wire, local_wire, "%d active bands x W47 wires ratio" % ACTIVE_BANDS),
                comp("m1_direct_stream", "output_memo", "emit_to_final", "nvme1",
                     m1_output, p(m1_output),
                     "counted inside output; direct canonical m1 payload+directory into container (not added to union)"),
                comp("m11_staging", "emit", "emit_to_assembly", "nvme1",
                     m11_final, p(m11_final), "final 8 B/sample staging; W76 fragment m11 3,922,699,712"),
                comp("m12_staging", "emit", "emit_to_assembly", "nvme1",
                     m12_final, p(m12_final), "final m12 rows staging; W76 fragment m12 245,168,736"),
                comp("m13_staging", "emit", "emit_to_assembly", "nvme1",
                     m13_final, p(m13_final), "final 24 B/entry staging; W76 fragment m13 20,709,565,944 + 3,145,728 dir"),
                comp("chi_chunks", "emit", "emit_to_assembly", "nvme1",
                     work["full"]["chi"], p(work["full"]["chi"]),
                     "unchanged EF chunks; bounded fan-in merge (W74)"),
                comp("tail_partials", "emit", "emit_to_fold", "nvme1",
                     work["full"]["tail"], p(work["full"]["tail"]),
                     "tail-v2 partials; bounded balanced fold (W73)"),
                comp("trailer", "fold", "fold_to_assembly", "nvme1",
                     work["parts"]["trailer"], p(work["parts"]["trailer"]), "m20+m15 once"),
                comp("carry_ledger", "emit", "emit", "nvme1",
                     W72_CARRY_100G, W72_CARRY_PILE,
                     "W72 one compact 8,336 B carry per band (%d/%d bands); no cumulative copies" % (BANDS_100, BANDS_PILE)),
                comp("output", "output", "assembly_to_final", "nvme1", out_bytes, p(out_bytes),
                     "canonical output pin 312958d1 (m1 direct inside)"),
            ]
            if shared_store_100 is not None:
                rows.insert(6, comp(
                    "shared_rank_store", "band_window", "emit_to_assembly", "nvme1",
                    shared_store_100, shared_store_pile,
                    "W61 minimal shared occurrence-rank store (4 fields; field_bytes_for selects 8 B); bounded paged access"))
                rows.insert(7, comp(
                    "rank_chunk_directory", "band_window", "band_window", "nvme1",
                    chunk_dir[0], chunk_dir[1],
                    "W61 rank-chunk directory (262,144 ranks/chunk); replaces dense m*4 slot array"))
            else:
                rows.insert(6, comp(
                    "rank_inline_window", "band_window", "band_window", "nvme1",
                    page_win, page_win,
                    "no persisted shared store: inline occurrence-stream routing + bounded 64 MiB raw LCE page cache (W61)"))
            return rows

        def union_of(rows):
            return sum(c["bytes_100g"] for c in rows if c["name"] != "m1_direct_stream"), \
                   sum(c["bytes_pile"] for c in rows if c["name"] != "m1_direct_stream")

        target_no_store = target_rows()
        target_uniform = target_rows(W61_SHARED_STORE_UNIFORM_100G, W61_SHARED_STORE_PILE,
                                     (W61_RANK_CHUNK_DIR_100G, W61_RANK_CHUNK_DIR_PILE))
        target_mixed = target_rows(W61_SHARED_STORE_MIXED_100G, W61_SHARED_STORE_PILE,
                                   (W61_RANK_CHUNK_DIR_100G, W61_RANK_CHUNK_DIR_PILE))

        u_ns_100, u_ns_pile = union_of(target_no_store)
        u_un_100, u_un_pile = union_of(target_uniform)
        u_mx_100, u_mx_pile = union_of(target_mixed)
        self.check("target_no_store_union",
                   u_ns_100 == 410_103_771_226, "no-store union=%d" % u_ns_100)
        self.check("target_shared_store_uniform_union",
                   u_un_100 == 628_552_828_458, "uniform union=%d" % u_un_100)
        self.check("target_shared_store_mixed_union",
                   u_mx_100 == 572_296_652_330, "mixed union=%d" % u_mx_100)

        # --- lifetimes ------------------------------------------------------
        def by_name(rows):
            return {c["name"]: c for c in rows}

        persistent_base = ["raw", "map_dir", "columns"]
        route_base = persistent_base + ["view_scratch", "posting_extent",
                                        "route_directory_store", "route_construction_store"]
        emit_base = persistent_base + [
            "fragment_block_records", "fragment_block_heads", "fragment_block_lengths",
            "fragment_headers", "fragment_m11", "fragment_m12", "fragment_m13",
            "fragment_m13_stage_dir", "chi_chunks", "tail_partials", "carry_compact",
            "wires", "full_range_logs", "work_logs", "work_root_files"]
        fold_base = emit_base + ["trailer"]
        final_base = persistent_base + [
            "fragment_block_records", "fragment_block_heads", "fragment_block_lengths",
            "fragment_headers", "fragment_m11", "fragment_m12", "fragment_m13",
            "fragment_m13_stage_dir", "chi_chunks", "tail_partials", "trailer",
            "carry_compact", "wires", "full_range_logs", "work_logs", "work_root_files",
            "output"]
        base_phases = {"route": route_base, "run_end": emit_base,
                       "fold": fold_base, "assembly_final": final_base}

        def sum_phase(rows, names, key):
            d = by_name(rows)
            return sum(d[n][key] for n in names)

        baseline_phases = {ph: sum_phase(baseline100, names, "bytes_100g")
                           for ph, names in base_phases.items()}
        baseline_phases_pile = {ph: sum_phase(baseline100, names, "bytes_pile")
                                for ph, names in base_phases.items()}
        baseline_peak_100 = max(baseline_phases.values())
        baseline_peak_pile = max(baseline_phases_pile.values())
        self.check("baseline_peak_is_route",
                   max(baseline_phases, key=baseline_phases.get) == "route",
                   "peak phase=%s" % max(baseline_phases, key=baseline_phases.get))

        def target_phases(rows):
            t = by_name(rows)
            ons = [c["name"] for c in rows]
            windows = [n for n in ("selection_window", "selection_temp", "local_postings_window",
                                   "local_wires_window", "rank_inline_window",
                                   "shared_rank_store", "rank_chunk_directory") if n in t]
            emit_names = persistent_base + windows + [
                "m11_staging", "m12_staging", "m13_staging", "chi_chunks",
                "tail_partials", "carry_ledger"]
            census_names = persistent_base + ["selection_temp"]
            fold_names = persistent_base + ["m11_staging", "m12_staging", "m13_staging",
                                            "chi_chunks", "tail_partials", "trailer",
                                            "carry_ledger"]
            asm_names = fold_names + ["output_memo_placeholder"]
            asm_names = persistent_base + ["m11_staging", "m12_staging", "m13_staging",
                                           "chi_chunks", "trailer", "carry_ledger"]
            out = {}
            out["census"] = sum(t[n]["bytes_100g"] for n in census_names)
            out["band_emit"] = (sum(t[n]["bytes_100g"] for n in emit_names) +
                                t["m1_direct_stream"]["bytes_100g"])
            out["fold"] = (sum(t[n]["bytes_100g"] for n in fold_names) +
                           t["m1_direct_stream"]["bytes_100g"])
            out["assembly_m5"] = (sum(t[n]["bytes_100g"] for n in asm_names) +
                                  t["m1_direct_stream"]["bytes_100g"] + m5)
            out["final"] = (sum(t[n]["bytes_100g"] for n in persistent_base) +
                            t["output"]["bytes_100g"])
            out_p = {
                "census": sum(t[n]["bytes_pile"] for n in census_names),
                "band_emit": (sum(t[n]["bytes_pile"] for n in emit_names) +
                              t["m1_direct_stream"]["bytes_pile"]),
                "fold": (sum(t[n]["bytes_pile"] for n in fold_names) +
                         t["m1_direct_stream"]["bytes_pile"]),
                "assembly_m5": (sum(t[n]["bytes_pile"] for n in asm_names) +
                                t["m1_direct_stream"]["bytes_pile"] + p(m5)),
                "final": sum(t[n]["bytes_pile"] for n in persistent_base) + t["output"]["bytes_pile"],
            }
            return out, out_p

        tp_ns_100, tp_ns_pile = target_phases(target_no_store)
        tp_un_100, tp_un_pile = target_phases(target_uniform)
        tp_mx_100, tp_mx_pile = target_phases(target_mixed)
        target_peak_ns_100 = max(tp_ns_100.values())
        target_peak_ns_pile = max(tp_ns_pile.values())
        target_peak_un_100 = max(tp_un_100.values())
        target_peak_un_pile = max(tp_un_pile.values())
        target_peak_mx_100 = max(tp_mx_100.values())
        target_peak_mx_pile = max(tp_mx_pile.values())

        self.check("target_peak_le_union",
                   target_peak_ns_100 <= u_ns_100 and target_peak_ns_pile <= u_ns_pile and
                   target_peak_un_100 <= u_un_100 and target_peak_un_pile <= u_un_pile,
                   "peaks <= unions")

        # --- amendment / gap analysis --------------------------------------
        def gap(union, denom, ratio_hard=HARD_BOUND, lo=TARGET_BAND_LOW, hi=TARGET_BAND_HIGH):
            r = union / denom
            return {
                "bytes": int(round(union)),
                "ratio": r,
                "headroom_to_8x_ratio": ratio_hard - r,
                "headroom_to_8x_bytes": int(round(ratio_hard * denom - union)),
                "excess_over_5_4x_ratio": r - hi,
                "excess_over_5_4x_bytes": int(round(union - hi * denom)),
                "excess_over_4_6x_ratio": r - lo,
                "excess_over_4_6x_bytes": int(round(union - lo * denom)),
            }

        amendment = {
            "w53_published": {
                "target_union_100g_bytes": W53_TARGET_UNION_100G,
                "target_union_100g_ratio": W53_TARGET_UNION_100G / IN100,
                "target_union_pile_bytes": W53_TARGET_UNION_PILE,
                "target_union_pile_ratio": W53_TARGET_UNION_PILE / INPILE,
                "note": "W53 target assumed a 3.755 GB per-band rank-cache window and old 218.371 GB columns.",
            },
            "w59_w61_rank_store_correction": {
                "per_band_independent_closure_window_64_bands": W59_PERBAND_CLOSURE_WINDOW_MIN,
                "per_band_closure_factor_vs_w53_window": W59_PERBAND_CLOSURE_WINDOW_MIN / W53_RANK_CACHE_WINDOW,
                "shared_store_uniform_100g": W61_SHARED_STORE_UNIFORM_100G,
                "shared_store_mixed_100g": W61_SHARED_STORE_MIXED_100G,
                "shared_store_pile": W61_SHARED_STORE_PILE,
                "paged_access_window": {
                    "cache_credit_bytes": W61_PAGED_CACHE_CREDIT,
                    "measured_window_ranks": 4096,
                    "measured_page_loads": W61_MEASURED_WINDOW_PAGES,
                    "measured_bytes": W61_MEASURED_WINDOW_BYTES,
                    "rank_chunk_dir_100g": W61_RANK_CHUNK_DIR_100G,
                    "rank_chunk_dir_pile": W61_RANK_CHUNK_DIR_PILE,
                    "leaf_window_ram": W61_LEAF_WINDOW_BYTES,
                },
                "note": "W61 field_bytes_for() selects 8 B when n/m/k >= 2^32; 100 GB n=1e11 requires 8 B fields; Pile requires 8 B for all fields. Per-band independent closure repeats the type universe (98-99% of types split across bands), so a shared store or inline stream is required.",
            },
            "corrected_target": {
                "no_persisted_shared_store": {
                    "union_100g_bytes": u_ns_100, "union_100g_ratio": u_ns_100 / IN100,
                    "union_pile_bytes": u_ns_pile, "union_pile_ratio": u_ns_pile / INPILE,
                    "gap_100g": gap(u_ns_100, IN100),
                    "gap_pile": gap(u_ns_pile, INPILE),
                    "verdict_100g": "below 4.6-5.4x target band (better); well below 8x",
                    "verdict_pile": "below 4.6-5.4x target band (better); well below 8x",
                },
                "with_shared_store_uniform_fb8": {
                    "union_100g_bytes": u_un_100, "union_100g_ratio": u_un_100 / IN100,
                    "union_pile_bytes": u_un_pile, "union_pile_ratio": u_un_pile / INPILE,
                    "gap_100g": gap(u_un_100, IN100),
                    "gap_pile": gap(u_un_pile, INPILE),
                    "verdict_100g": "EXCEEDS 4.6-5.4x target band; still < 8x hard bound",
                    "verdict_pile": "EXCEEDS 4.6-5.4x target band; still < 8x hard bound",
                },
                "with_shared_store_mixed_width": {
                    "union_100g_bytes": u_mx_100, "union_100g_ratio": u_mx_100 / IN100,
                    "union_pile_bytes": u_mx_pile, "union_pile_ratio": u_mx_pile / INPILE,
                    "gap_100g": gap(u_mx_100, IN100),
                    "gap_pile": gap(u_mx_pile, INPILE),
                    "verdict_100g": "EXCEEDS 5.4x target band; still < 8x hard bound",
                    "verdict_pile": "EXCEEDS 4.6-5.4x target band (Pile has no mixed-width saving); still < 8x",
                },
            },
            "explicit_amendment": [
                "W53 target 4.717x (100 GB) / 4.631x (Pile) is exceeded when the W61 corrected shared occurrence-rank store is persisted: 6.286x uniform / 5.723x mixed at 100 GB and 6.216x at Pile.",
                "All persisted-store variants remain inside the <=8x hard bound (gap 1.72x uniform / 2.28x mixed at 100 GB; 1.78x at Pile) but exceed the 4.6-5.4x target band.",
                "The W83 recommended target avoids persisting the full shared store: inline occurrence-stream routing to band-local postings with rank/position/successor/PLCP reconstructed from columns + bounded raw LCE gives 4.101x (100 GB) / 4.031x (Pile), below the 4.6-5.4x band (better than target).",
                "If a persistent shared store is required, holding <=5.4x requires the store <= %d B (%.3f GB) at 100 GB and <= %d B (%.3f TB) at Pile: a reduction of %d B (%.3f GB) vs uniform or %d B (%.3f GB) vs mixed at 100 GB, and %d B (%.3f TB) vs Pile uniform." % (
                    int(round(TARGET_BAND_HIGH * IN100 - u_ns_100)),
                    gb(TARGET_BAND_HIGH * IN100 - u_ns_100),
                    int(round(TARGET_BAND_HIGH * INPILE - u_ns_pile)),
                    tb(TARGET_BAND_HIGH * INPILE - u_ns_pile),
                    int(round(W61_SHARED_STORE_UNIFORM_100G - (TARGET_BAND_HIGH * IN100 - u_ns_100))),
                    gb(W61_SHARED_STORE_UNIFORM_100G - (TARGET_BAND_HIGH * IN100 - u_ns_100)),
                    int(round(W61_SHARED_STORE_MIXED_100G - (TARGET_BAND_HIGH * IN100 - u_ns_100))),
                    gb(W61_SHARED_STORE_MIXED_100G - (TARGET_BAND_HIGH * IN100 - u_ns_100)),
                    int(round(W61_SHARED_STORE_PILE - (TARGET_BAND_HIGH * INPILE - u_ns_pile))),
                    tb(W61_SHARED_STORE_PILE - (TARGET_BAND_HIGH * INPILE - u_ns_pile))),
            ],
            "what_must_change_to_reach_target_without_weakening_exactness": [
                "Avoid materialising the full shared store: route the single sequential occurrence stream (type_id, rank, position) directly into the active-band postings ring (W59 §4); compute PLCP inline with a bounded raw LCE page window (W61 64 MiB credit); derive successor/head groups from the exact frequency prefix sums and inverse/parse columns already in the compact columns.",
                "If random-access rank persistence is required, store only irreducible deltas: ordinal/position are a permutation reconstructable from the packed inverse/parse columns (12.725 GB each at 100 GB) with one bounded pass; successor is derivable from rank group intervals (head..head+freq) and PLCP; compress PLCP (delta/varint) so the persisted store stays <= ~129.9 GB at 100 GB / <= ~1.79 TB at Pile.",
                "Keep band-local postings (1.753 GB window) and View removal: W58 confirmed the global View is removable for key census (online vocab+typemeta census, 1.05 MB RAM) and band-local emission replaces global View RAM (53 B/row) and the 162.447 GB posting extent; W59 confirmed per-band independent closure is not viable (45.94 GB window, 23 passes at 1 GB), so postings must be fed from the shared occurrence stream, not per-band closure rebuild.",
                "Do not replace the χ chunk merge with a random-RMW bitmap (MACHINE_LAW); keep W74 bounded fan-in <=64 and W73 bounded balanced fold.",
            ],
        }

        # --- savings vs W76 baseline ---------------------------------------
        # Relative to the W76 baseline (not the W47 baseline the W53 savings used).
        savings = []

        def add_saving(name, b100, bpile, basis):
            savings.append({"name": name, "bytes_100g_saved": int(round(b100)),
                            "bytes_pile_saved": int(round(bpile)), "basis": basis})

        # W60 compact columns vs W53's W47 columns measurement is a separate
        # comparison; the W76 baseline already includes W60 columns.  Report the
        # W47->W76 measured deltas plus W53/W83 target deltas.
        add_saving("w70_m13_24B_plus_m12_final",
                   (27_612_754_592 - fr["m13_records"]) + (490_337_472 - fr["m12_records"]) - fr["m13_stage_dir"],
                   ((27_612_754_592 - fr["m13_records"]) + (490_337_472 - fr["m12_records"]) - fr["m13_stage_dir"]) * R,
                   "W47 32 B m13 / 16 B m12 -> W76 24 B m13 + 6144 B/fragment dir / 8 B m12")
        add_saving("w72_carry_dedup",
                   (744_596_256 + 744_596_256 + 747_437_440),
                   (744_596_256 + 744_596_256 + 747_437_440) * R,
                   "W47 full.g/chi-carry/writer-carry cumulative copies removed (compact 8,336 B/band only)")
        add_saving("w59_w60_columns_vs_w47",
                   218_370_548_689 - inp["columns_dir"],
                   (218_370_548_689 - inp["columns_dir"]) * R,
                   "W60 compact columns vs W47 columns (already in the W76 baseline)")
        add_saving("target_remove_global_view",
                   b["view_scratch"]["bytes_100g"], PILE_VIEW_SCRATCH,
                   "global View scratch removed; band View is RAM (W58/W59)")
        add_saving("target_remove_global_posting_extent",
                   b["posting_extent"]["bytes_100g"] - (local_post + local_wire + page_win),
                   PILE_POSTING_EXTENT - (local_post + local_wire + page_win),
                   "global posting extent removed; %d-band local postings + wires + bounded page window" % ACTIVE_BANDS)
        add_saving("target_direct_final_m1_streaming",
                   m1_staging_100,
                   m1_staging_100 * R,
                   "m1 complete-block staging (30.857 GB) streamed directly to container; directory/seam bounded")
        add_saving("target_remove_route_metadata",
                   route_dir + route_cons,
                   (route_dir + route_cons) * R,
                   "paged Route directory + construction extent replaced by online census (RAM bucket)")
        add_saving("target_carry_band_state",
                   b["carry_compact"]["bytes_100g"] - W72_CARRY_100G,
                   b["carry_compact"]["bytes_pile"] - W72_CARRY_PILE,
                   "one compact carry per band (2,501/32,698 bands)")
        add_saving("target_band_windows_added_cost",
                   -(sel_w + sel_temp),
                   -(sel_w + sel_temp),
                   "W59 corrected selection window 5.684 GB + per-band selection temp (100.6 MB); local postings/wires counted net above")
        # W53 census-dir and rank-cache differences as informational deltas.
        add_saving("w53_target_census_dir_removed",
                   W53_CENSUS_PLAN_DIR_100G, W53_CENSUS_PLAN_DIR_PILE,
                   "W59 online census removes the W53 census-only plan directory (2.932 GB / 38.409 GB)")
        add_saving("w53_target_rank_cache_window_replaced",
                   W53_RANK_CACHE_WINDOW, W53_RANK_CACHE_WINDOW,
                   "W53 per-band rank-cache window removed; replaced per variant (no-store inline vs shared store)")

        # --- reconciliation W76 baseline -> target (no-store primary) -------
        def sum_names(rows, names, key):
            d = by_name(rows)
            return sum(d[n][key] for n in names)

        def rec(name, bnames, tnames, basis, target=target_no_store):
            return {
                "name": name,
                "bytes_100g_delta": sum_names(target, tnames, "bytes_100g") - sum_names(baseline100, bnames, "bytes_100g"),
                "bytes_pile_delta": sum_names(target, tnames, "bytes_pile") - sum_names(baseline100, bnames, "bytes_pile"),
                "basis": basis,
            }

        fnames = ["fragment_block_records", "fragment_block_heads", "fragment_block_lengths",
                  "fragment_headers", "fragment_m11", "fragment_m12", "fragment_m13",
                  "fragment_m13_stage_dir"]
        reconciliation = [
            rec("inputs", ["raw", "map_dir", "columns"], ["raw", "map_dir", "columns"],
                "unchanged read-only inputs"),
            rec("view_scratch_to_band_ram", ["view_scratch"], [],
                "global View scratch removed; band View is RAM"),
            rec("posting_extent_to_local_postings", ["posting_extent"],
                ["local_postings_window", "rank_inline_window"],
                "global posting extent -> %d-band local postings + bounded page window" % ACTIVE_BANDS),
            rec("route_metadata_to_online_census", ["route_directory_store", "route_construction_store"], [],
                "paged route directory + construction extent -> W59 online census (RAM bucket)"),
            rec("fragments_to_final_format_staging", fnames,
                ["m11_staging", "m12_staging", "m13_staging"],
                "m1 streams directly; W76 already final-format m11/m12/m13"),
            rec("carry_band_state", ["carry_compact"], ["carry_ledger"],
                "one compact carry per band at target band count"),
            rec("wires_logs_root_to_band_local", ["wires", "full_range_logs", "work_logs", "work_root_files"],
                ["local_wires_window"],
                "per-band ephemeral wires; global range logs/root files removed/absorbed"),
            rec("new_band_windows", [], ["selection_window", "selection_temp"],
                "W59 corrected selection window + per-band selection temp"),
            rec("unchanged_chi_tail_trailer_output",
                ["chi_chunks", "tail_partials", "trailer", "output"],
                ["chi_chunks", "tail_partials", "trailer", "output"],
                "chi chunks, tail partials, trailer and canonical output unchanged"),
        ]
        rec_100 = sum(x["bytes_100g_delta"] for x in reconciliation)
        rec_pile = sum(x["bytes_pile_delta"] for x in reconciliation)
        self.check("reconciliation_identity",
                   abs(rec_100 - (u_ns_100 - baseline_union_100)) <= 16 and
                   abs(rec_pile - (u_ns_pile - baseline_union_pile)) <= 16,
                   "reconciliation 100g=%d pile=%d vs leftover 100g=%d pile=%d" % (
                       rec_100, rec_pile, u_ns_100 - baseline_union_100,
                       u_ns_pile - baseline_union_pile))

        # --- placement ------------------------------------------------------
        free1 = self.host["nvme1n1"]["available_bytes"]
        free2 = self.host["nvme2n1"]["available_bytes"]

        def pm_row(scenario, scale, inputs_nvme2, route_nvme1, end_nvme1, note):
            nvme2_peak = inputs_nvme2
            nvme1_peak = max(route_nvme1, end_nvme1)
            total_peak = nvme2_peak + nvme1_peak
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

        inputs_100 = inp["raw"] + inp["map_dir"] + inp["columns_dir"]
        inputs_pile_lin = INPILE + p(inp["map_dir"]) + p(inp["columns_dir"])
        inputs_pile_floor = INPILE + p(inp["map_dir"]) + PILE_COLUMNS_OLD_FLOOR
        nvme2_rawo_map_100 = inp["raw"] + inp["map_dir"]
        nvme2_rawo_map_pile = INPILE + p(inp["map_dir"])
        base_route_meta_100 = route_dir + route_cons
        base_route_meta_pile = p(route_dir + route_cons)
        # W76 as run generated columns into scratch on nvme1 (-T path), so all of
        # columns + View + posting + route metadata + work + output lived on nvme1.
        w76_run_route_100 = inp["columns_dir"] + 74_363_693_677 + 162_447_153_728 + base_route_meta_100
        w76_run_end_100 = inp["columns_dir"] + work["total"] + out_bytes
        w76_run_route_pile_lin = p(inp["columns_dir"]) + PILE_VIEW_SCRATCH + PILE_POSTING_EXTENT + base_route_meta_pile
        w76_run_route_pile_floor = PILE_COLUMNS_OLD_FLOOR + PILE_VIEW_SCRATCH + PILE_POSTING_EXTENT + base_route_meta_pile
        w76_run_end_pile_lin = p(inp["columns_dir"]) + p(work["total"]) + p(out_bytes)
        w76_run_end_pile_floor = PILE_COLUMNS_OLD_FLOOR + p(work["total"]) + p(out_bytes)
        # W53 placement rule: immutable inputs (raw+map+columns) on nvme2, all
        # working/output on nvme1.
        base_route_nvme1_100 = 74_363_693_677 + 162_447_153_728 + base_route_meta_100
        base_route_nvme1_pile = PILE_VIEW_SCRATCH + PILE_POSTING_EXTENT + base_route_meta_pile
        base_end_nvme1_100 = work["total"] + out_bytes
        base_end_nvme1_pile = p(work["total"]) + p(out_bytes)

        def target_nvme1(phases_100, phases_pile, inputs100, inputspile):
            route_100 = max(phases_100["census"], phases_100["band_emit"]) - inputs100
            end_100 = max(phases_100["fold"], phases_100["assembly_m5"], phases_100["final"]) - inputs100
            route_p = max(phases_pile["census"], phases_pile["band_emit"]) - inputspile
            end_p = max(phases_pile["fold"], phases_pile["assembly_m5"], phases_pile["final"]) - inputspile
            return route_100, end_100, max(route_100, end_100), route_p, end_p, max(route_p, end_p)

        ns_r100, ns_e100, ns_pk100, ns_rp, ns_ep, ns_pkp = target_nvme1(
            tp_ns_100, tp_ns_pile, inputs_100, inputs_pile_lin)
        un_r100, un_e100, un_pk100, un_rp, un_ep, un_pkp = target_nvme1(
            tp_un_100, tp_un_pile, inputs_100, inputs_pile_lin)
        placement = [
            pm_row("w76_as_run_columns_nvme1", "100g", nvme2_rawo_map_100,
                   w76_run_route_100, w76_run_end_100,
                   "W76 as run: columns generated in scratch on nvme1 (-T); raw+map on nvme2"),
            pm_row("w76_as_run_columns_nvme1", "pile_linear_columns", nvme2_rawo_map_pile,
                   w76_run_route_pile_lin, w76_run_end_pile_lin,
                   "W76 as run extrapolated: columns+View+posting+route meta+work+output on nvme1 (linear W60 columns)"),
            pm_row("w76_as_run_columns_nvme1", "pile_old_floor_columns", nvme2_rawo_map_pile,
                   w76_run_route_pile_floor, w76_run_end_pile_floor,
                   "W76 as run extrapolated: columns+View+posting+route meta+work+output on nvme1 (old 2.861 TB floor)"),
            pm_row("w76_basis_inputs_nvme2", "100g", inputs_100, base_route_nvme1_100,
                   base_end_nvme1_100, "W53 placement rule: inputs (raw+map+columns) on nvme2; View+posting+route meta and work/output on nvme1"),
            pm_row("w76_basis_inputs_nvme2", "pile_linear_columns", inputs_pile_lin,
                   base_route_nvme1_pile, base_end_nvme1_pile,
                   "W53 placement rule extrapolated to Pile (linear W60 columns)"),
            pm_row("w76_basis_inputs_nvme2", "pile_old_floor_columns", inputs_pile_floor,
                   base_route_nvme1_pile, base_end_nvme1_pile,
                   "W53 placement rule extrapolated to Pile (old 2.861 TB columns floor)"),
            pm_row("target_no_store", "100g", inputs_100, ns_r100, ns_e100,
                   "no global View/posting; band windows + staging + output on nvme1 (lifetime phases minus inputs)"),
            pm_row("target_no_store", "pile", inputs_pile_lin, ns_rp, ns_ep,
                   "no global View/posting; bounded band windows/staging/output on nvme1 (lifetime phases minus inputs)"),
            pm_row("target_shared_uniform", "100g", inputs_100, un_r100, un_e100,
                   "shared rank store persisted on nvme1 (uniform 8 B); band_emit peak"),
            pm_row("target_shared_uniform", "pile", inputs_pile_lin, un_rp, un_ep,
                   "shared rank store persisted on nvme1 (Pile 2.858 TB); band_emit peak"),
        ]
        for row in placement:
            row["fits_with_15pct_reserve"] = (row["nvme1_reserve_ratio"] >= 0.15 and
                                              row["nvme2_reserve_ratio"] >= 0.15)

        # --- next-seam design accounting ------------------------------------
        m1_dir_bytes = members[1]["bytes"] - 2336 - 29_247_940_928
        seam_one_block_max = 3109 + 8  # max measured heads+lengths + 8 B pad
        seam_bound_2501 = BANDS_100 * seam_one_block_max
        seam_bound_pile = BANDS_PILE * seam_one_block_max
        remaining_fragments_100 = fr["fragments"] - m1_staging_100
        net_m1_removed_dir_staged = m1_staging_100 - m1_dir_bytes - seam_one_block_max
        post_m1_union_100 = baseline_union_100 - net_m1_removed_dir_staged
        post_m1_union_pile = baseline_union_pile - net_m1_removed_dir_staged * R
        post_m1_union_pile_floor = baseline_union_pile_floor - net_m1_removed_dir_staged * R
        post_m1_and_windows_100 = post_m1_union_100 - (b["view_scratch"]["bytes_100g"] +
                                                       b["posting_extent"]["bytes_100g"]) + (
                                                       local_post + local_wire + page_win)
        post_m1_and_windows_pile = post_m1_union_pile - (b["view_scratch"]["bytes_pile"] +
                                                         b["posting_extent"]["bytes_pile"]) + (
                                                         local_post + local_wire + page_win)
        next_seam = {
            "w53_s3_remaining": {
                "m1_fragment_staging_100g": m1_staging_100,
                "m1_fragment_staging_pile": int(round(m1_staging_100 * R)),
                "m1_block_records": fr["block_records"],
                "m1_block_heads": fr["block_heads"],
                "m1_block_lengths": fr["block_lengths"],
                "m1_blocks": fr["counts"]["blocks"],
                "m1_runs": members[1]["count"],
                "m1_output_member_100g": m1_output,
                "m1_output_member_pile": int(round(m1_output * R)),
                "m1_member_header_bytes": 2336,
                "m1_payload_bytes": 29_247_940_928,
                "m1_directory_bytes": m1_dir_bytes,
                "m1_directory_pile": int(round(m1_dir_bytes * R)),
                "w70_direct_blocks_measured": 30_645_581,
                "w70_seam_blocks_measured": 511,
                "remaining_fragments_after_m1_100g": remaining_fragments_100,
            },
            "ordered_emitter_design": {
                "canonical_m1_first_in_v7": True,
                "m1_offset": 64,
                "m1_member_layout": "64 B v7 reserve | 2336 B m1 member header | m1 payload | m1 directory (16 B/block) | m5 ...",
                "seam_block_max_bytes_measured": seam_one_block_max,
                "seam_block_avg_bytes": round((fr["block_heads"] + fr["block_lengths"]) / fr["counts"]["blocks"], 3),
                "seam_blocks_bound_100g": BANDS_100,
                "seam_blocks_bound_pile": BANDS_PILE,
                "seam_buffer_bound_100g": seam_bound_2501,
                "seam_buffer_bound_pile": seam_bound_pile,
                "ordered_commit": "emit bands in canonical lexical/run order; hold completed ahead-of-prefix band m1 pieces in a bounded reorder window (<= active_range_cap/lookahead); append contiguous prefix; at most one trailing seam block pending at the prefix boundary",
                "output_extent": "open output once; write 64 B v7 header; append m1 member header (patched with final count/bytes/crc at end); append complete canonical blocks in run order with fallocate/fstat growth; append m1 directory after payload; then m5/m7/m11/m12/m13/m20/m15 and trailing directory; ftruncate to exact size; fsync",
                "no_temp_row_spool": "m1 payload writes directly into the container extent; only bounded seam buffer (<= 1 block, <= ~3.1 KB) and bounded m1 directory staging (or in-place with upper-bound gap + copy-down) are transient; no row spool",
                "architecture_blockers": [
                    "Emission is cost-ordered and parallel (W62 job pipeline); direct canonical m1 append needs an ordered commit/reorder window rather than the current arbitrary range completion order.",
                    "The output container path is chosen only at assembly today; direct m1 streaming requires the container extent (or a growable m1 region + final redirect) to be open during emit.",
                    "The m1 directory (16 B/block, 490.3 MB at 100 GB) sits after the payload in the m1 member; its final offset depends on the final payload size, which is unknown until every seam block is complete. Resolve with bounded directory staging (490 MB) or an upper-bound payload preallocation + copy-down.",
                    "m5, m11/m12/m13 and the m20/m15 trailer append after m1 and depend on global distinct-χ/counts produced after Run/fold; m1 streaming must not block their staging (m11/m12/m13 final-format staging remains 24.881/24.908 GB).",
                    "W79 maps the Route posting payload MAP_SHARED (same 162.447 GB extent, ~+110-120 GB projected mapped RSS at 100 GB): this is an RSS/placement concern, not extra disk bytes, but it must be in the concurrency budget when band-local Route replaces the global extent.",
                ],
            },
            "projected_bytes": {
                "net_m1_removed_dir_staged_100g": net_m1_removed_dir_staged,
                "net_m1_removed_dir_staged_pile": int(round(net_m1_removed_dir_staged * R)),
                "m1_removed_upper_bound_100g": m1_staging_100,
                "m1_removed_upper_bound_pile": int(round(m1_staging_100 * R)),
                "post_m1_union_100g": post_m1_union_100,
                "post_m1_union_100g_ratio": post_m1_union_100 / IN100,
                "post_m1_union_pile_linear": int(round(post_m1_union_pile)),
                "post_m1_union_pile_linear_ratio": post_m1_union_pile / INPILE,
                "post_m1_union_pile_floor": int(round(post_m1_union_pile_floor)),
                "post_m1_union_pile_floor_ratio": post_m1_union_pile_floor / INPILE,
                "post_m1_and_band_local_windows_100g": int(round(post_m1_and_windows_100)),
                "post_m1_and_band_local_windows_100g_ratio": post_m1_and_windows_100 / IN100,
                "post_m1_and_band_local_windows_pile": int(round(post_m1_and_windows_pile)),
                "post_m1_and_band_local_windows_pile_ratio": post_m1_and_windows_pile / INPILE,
            },
            "projected_time": {
                "w76_assembly_total_s": 811.643,
                "w76_ingest_block_s": 298.379,
                "w76_encode_sum_s": 417.872,
                "w76_m1_dir_s": 0.281,
                "w76_m11_s": 7.565,
                "w76_m12_s": 0.556,
                "w76_m13_entries_s": 5.473,
                "w76_chi_count_s": 60.630,
                "w76_chi_encode_s": 115.323,
                "direct_m1_absorbed_read_s": 298.379 + 0.281,
                "note": "W70 removed bit-concatenation/re-encode for 30,645,581/30,646,092 blocks; the remaining staged m1 read/copy at assembly is ingest_block_s 298.379 s + m1_dir_s 0.281 s, plus the 30.857 GB fragment write + read round-trip. Moving m1 append to emit removes the assembly read and one staging write, projecting assembly ~300-420 s lower (assembly 811.6 s -> ~400-510 s); emission still writes ~29.7 GB to the container once. Shared-host W76 timings are directional.",
            },
            "band_local_postings_view_reassessment": {
                "w58_finding": "online vocab+typemeta root census exact with 1.6 MiB anon and no View/postings; global View removable for key census; full refined posting partition (162.447 GB) not removed by census; row emission still needs positions/successor ranks.",
                "w59_finding": "per-band independent rank closure repeats almost the whole type universe (98.30%/98.92% of types split across bands); 64-band minimal window ~45.94 GB (12.2x W53 3.755 GB) and 23 passes at 1 GB. Do not implement per-band closure without bounded sharing.",
                "w61_finding": "shared minimal store is 218.52 GB uniform / 162.26 GB mixed at 100 GB and 2.858 TB at Pile; bounded paged access (8 pages/64 KiB credit, 13 page loads/106,496 B for a 4,096-rank window) and rank-chunk/64-bit addressing (194,000 B dir 100 GB / 2.537 MB Pile) replace dense m*4.",
                "w77_w77c_finding": "Architecture B token-space index is a separate optional derived XSTK1 container built by an authorized same-machine local pipeline; modes (a)/(b) validated against accepted Tier1; it is not a substitute for the file-index disk target and no 100 GB/Pile build is authorized.",
                "w79_finding": "Route root/refine encode uses mapped payload writes (MAP_SHARED) and adaptive rung: same 162.447 GB posting extent, syscalls 3.45M -> 120 at 10 GB, projected +110-120 GB mapped RSS at 100 GB. Disk unchanged; concurrency/placement must budget the mapped pages.",
                "w80_w81_finding": "View compact-typemeta census parallelized (10 GB 5.14 -> 0.68 s) and parse root scatter capped at 8 lanes; W81 Wires+Run overhead reduced (tiles -81%, projected Wires+Run 3.4-4.6 ks at 100 GB). Neither changes disk component sizes; W81 does not remove the m1 staging or the rank store.",
                "verdict": "Band-local postings + View removal remain the right target direction and are already counted in the target rows; the open blocker is rank/position/successor/PLCP availability without a per-band universe rebuild or a 218.52 GB/2.858 TB persisted store. Inline occurrence-stream routing (recommended) keeps the 4.101x/4.031x target; persisting the full shared store moves the target to 6.286x/6.216x (uniform).",
            },
            "implementation_order": [
                "1. Ordered m1 emitter seam (W83 next): bounded reorder window + seam-block buffer + direct m1 payload append into the v7 container extent (first member at offset 64) with bounded m1 directory staging; exact 100 MB/1 GB pins and member byte identity; removes 30.857 GB at 100 GB / 403.6 GB at Pile and ~300 s of assembly read/copy.",
                "2. Inline shared occurrence-stream routing into band-local postings (W59/W61 fold): emit (type_id, rank, position) events from the PFP rank/lift stage once, compute PLCP through a bounded raw LCE window, route to active-band postings; delete per-band scratch after emit; no persisted 218.52 GB/2.858 TB store; removes the global posting extent and global View.",
                "3. Band-local View/Route/Emit with one compact carry chain (W53 S2 with W72/W73 defaults): per-active-band View RAM (53 B/row), local postings window, per-band Wires, W59 online census/selection into the band ring, compact carry per band; bound C=64/R_band=40M rows and refuse over metadata/credit budgets by number.",
                "4. Bounded chi fan-in merge (W74 already default <=64) and bounded tail-v2 fold (W73 already default <=16 workers, list transport, spill credit); keep exact.",
                "5. Placement/admission governor for Pile: inputs on nvme2 (raw+map+columns), all working/output on nvme1; count unlinked extents and the >=15% reserve before launch; validate 100 MB/1 GB/10 GB pins before any 100 GB/Pile launch.",
            ],
            "small_prototype_test_plan": [
                "scripts/m1_stream_prototype.py models the band/run/block geometry and verifies: canonical concatenation of direct + seam blocks equals the run-order block stream; seam block count <= bands; bounded reorder window and seam buffer; m1 directory placement after payload. Run on synthetic band geometries (512 ranges 100 GB-like counts and 2,501/32,698 band geometry) and assert.",
                "C++ unit/integration (future authorized lane): synthetic 2-4 band fixture with a block straddling a boundary, ordered reorder window, and a growable container extent; assert byte-identical m1 member hash/directory vs the current assembly; assert no temp/row spool; exact 100 MB/128-band and 1 GB pins ee8d83b1/5aa10bac with cmp_rc=0.",
                "No new product flag, compile gate or alternate builder; the seam is folded into the single default build.",
            ],
        }

        # --- assemble result ------------------------------------------------
        totals = {
            "baseline_100g_work_plus_output": work["total"] + out_bytes,
            "baseline_100g_m5_definition": base_m5_100,
            "baseline_100g_m5_definition_ratio": base_m5_100 / IN100,
            "baseline_100g_full_union": baseline_union_100,
            "baseline_100g_full_union_ratio": baseline_union_100 / IN100,
            "baseline_pile_m5_definition": base_m5_pile,
            "baseline_pile_m5_definition_ratio": base_m5_pile / INPILE,
            "baseline_pile_full_union_linear_columns": int(round(baseline_union_pile)),
            "baseline_pile_full_union_linear_columns_ratio": baseline_union_pile / INPILE,
            "baseline_pile_full_union_old_floor_columns": int(round(baseline_union_pile_floor)),
            "baseline_pile_full_union_old_floor_columns_ratio": baseline_union_pile_floor / INPILE,
            "baseline_100g_lifetime_peak": baseline_peak_100,
            "baseline_100g_lifetime_peak_ratio": baseline_peak_100 / IN100,
            "baseline_pile_lifetime_peak_linear": int(round(baseline_peak_pile)),
            "baseline_pile_lifetime_peak_linear_ratio": baseline_peak_pile / INPILE,
            "baseline_pile_lifetime_peak_old_floor": int(round(
                baseline_phases_pile["route"] - p(inp["columns_dir"]) + PILE_COLUMNS_OLD_FLOOR)),
            "baseline_pile_lifetime_peak_old_floor_ratio": (
                baseline_phases_pile["route"] - p(inp["columns_dir"]) + PILE_COLUMNS_OLD_FLOOR) / INPILE,
            "target_no_store_100g_union": u_ns_100,
            "target_no_store_100g_union_ratio": u_ns_100 / IN100,
            "target_no_store_pile_union": int(round(u_ns_pile)),
            "target_no_store_pile_union_ratio": u_ns_pile / INPILE,
            "target_no_store_100g_lifetime_peak": target_peak_ns_100,
            "target_no_store_100g_lifetime_peak_ratio": target_peak_ns_100 / IN100,
            "target_no_store_pile_lifetime_peak": int(round(target_peak_ns_pile)),
            "target_no_store_pile_lifetime_peak_ratio": target_peak_ns_pile / INPILE,
            "target_uniform_100g_union": u_un_100,
            "target_uniform_100g_union_ratio": u_un_100 / IN100,
            "target_uniform_pile_union": int(round(u_un_pile)),
            "target_uniform_pile_union_ratio": u_un_pile / INPILE,
            "target_uniform_100g_lifetime_peak": target_peak_un_100,
            "target_uniform_100g_lifetime_peak_ratio": target_peak_un_100 / IN100,
            "target_uniform_pile_lifetime_peak": int(round(target_peak_un_pile)),
            "target_uniform_pile_lifetime_peak_ratio": target_peak_un_pile / INPILE,
            "target_mixed_100g_union": u_mx_100,
            "target_mixed_100g_union_ratio": u_mx_100 / IN100,
            "target_mixed_pile_union": int(round(u_mx_pile)),
            "target_mixed_pile_union_ratio": u_mx_pile / INPILE,
            "target_mixed_100g_lifetime_peak": target_peak_mx_100,
            "target_mixed_100g_lifetime_peak_ratio": target_peak_mx_100 / IN100,
            "target_mixed_pile_lifetime_peak": int(round(target_peak_mx_pile)),
            "target_mixed_pile_lifetime_peak_ratio": target_peak_mx_pile / INPILE,
            "w53_baseline_100g_union": W53_BASELINE_UNION_100G,
            "w53_baseline_pile_union": W53_BASELINE_UNION_PILE,
            "w53_baseline_pile_ratio": W53_BASELINE_UNION_PILE / INPILE,
            "w53_target_100g_union": W53_TARGET_UNION_100G,
            "w53_target_pile_union": W53_TARGET_UNION_PILE,
            "w53_target_pile_ratio": W53_TARGET_UNION_PILE / INPILE,
            "delta_pile_baseline_linear_vs_w53": int(round(baseline_union_pile - W53_BASELINE_UNION_PILE)),
            "delta_pile_baseline_floor_vs_w53": int(round(baseline_union_pile_floor - W53_BASELINE_UNION_PILE)),
            "target_no_store_net_saved_vs_baseline_100g": baseline_union_100 - u_ns_100,
            "target_no_store_net_saved_vs_baseline_pile_linear": int(round(baseline_union_pile - u_ns_pile)),
            "baseline_100g_gap": gap(baseline_union_100, IN100),
            "baseline_pile_linear_gap": gap(baseline_union_pile, INPILE),
            "baseline_pile_floor_gap": gap(baseline_union_pile_floor, INPILE),
        }

        result = {
            "units": "decimal bytes; GB=1e9; TB=1e12",
            "model": {
                "band_rows": BAND_ROWS,
                "active_bands": ACTIVE_BANDS,
                "bands_100g": BANDS_100,
                "bands_pile": BANDS_PILE,
                "pile_ratio_vs_100g": R,
                "carry_per_band_bytes": CARRY_PER_BAND,
                "w59_selection_window": sel_w,
                "w59_selection_temp_40m": int(round(sel_temp)),
                "w61_paged_cache_credit": page_win,
                "w61_shared_store_uniform_100g": W61_SHARED_STORE_UNIFORM_100G,
                "w61_shared_store_mixed_100g": W61_SHARED_STORE_MIXED_100G,
                "w61_shared_store_pile": W61_SHARED_STORE_PILE,
                "sources": self.sources,
            },
            "baseline_100g": baseline100,
            "target_no_store_100g": target_no_store,
            "target_uniform_100g": target_uniform,
            "target_mixed_100g": target_mixed,
            "totals": totals,
            "amendment": amendment,
            "savings": savings,
            "reconciliation": reconciliation,
            "lifetimes": {
                "baseline_100g": baseline_phases,
                "baseline_pile_linear": baseline_phases_pile,
                "target_no_store_100g": tp_ns_100,
                "target_no_store_pile": tp_ns_pile,
                "target_uniform_100g": tp_un_100,
                "target_uniform_pile": tp_un_pile,
                "target_mixed_100g": tp_mx_100,
                "target_mixed_pile": tp_mx_pile,
            },
            "placement": placement,
            "next_seam": next_seam,
            "host": self.host,
            "checks": self.checks,
        }
        return result


def write_tsvs(res, outdir):
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "ledger.json"), "w") as f:
        json.dump(res, f, indent=1, sort_keys=True)
        f.write("\n")
    with open(os.path.join(outdir, "amendment.json"), "w") as f:
        json.dump(res["amendment"], f, indent=1, sort_keys=True)
        f.write("\n")
    with open(os.path.join(outdir, "next-seam.json"), "w") as f:
        json.dump(res["next_seam"], f, indent=1, sort_keys=True)
        f.write("\n")
    for scale, key in (("100g", "bytes_100g"), ("pile", "bytes_pile")):
        path = os.path.join(outdir, "ledger-%s.tsv" % scale)
        denom = IN100 if scale == "100g" else INPILE
        with open(path, "w") as f:
            f.write("scenario\tname\tcategory\tlifetime\tvolume\tbytes\tGB\tinput_ratio\tbasis\n")
            for scen, rows in (("baseline_w76", res["baseline_100g"]),
                               ("target_no_store", res["target_no_store_100g"]),
                               ("target_uniform", res["target_uniform_100g"]),
                               ("target_mixed", res["target_mixed_100g"])):
                for c in rows:
                    b = c.get(key, 0)
                    f.write("%s\t%s\t%s\t%s\t%s\t%d\t%.6f\t%.6f\t%s\n" % (
                        scen, c["name"], c["category"], c["lifetime"], c["volume"],
                        b, gb(b), b / denom, c["basis"]))
    with open(os.path.join(outdir, "savings.tsv"), "w") as f:
        f.write("measure\tbytes_100g_saved\tGB_100g\tbytes_pile_saved\tTB_pile\tbasis\n")
        for s in res["savings"]:
            f.write("%s\t%d\t%.6f\t%d\t%.6f\t%s\n" % (
                s["name"], s["bytes_100g_saved"], gb(s["bytes_100g_saved"]),
                s["bytes_pile_saved"], tb(s["bytes_pile_saved"]), s["basis"]))
    with open(os.path.join(outdir, "reconciliation.tsv"), "w") as f:
        f.write("reconcile_step\tbytes_100g_delta\tGB_100g_delta\tbytes_pile_delta\tTB_pile_delta\tbasis\n")
        for x in res["reconciliation"]:
            f.write("%s\t%d\t%.6f\t%d\t%.6f\t%s\n" % (
                x["name"], x["bytes_100g_delta"], gb(x["bytes_100g_delta"]),
                x["bytes_pile_delta"], tb(x["bytes_pile_delta"]), x["basis"]))
    with open(os.path.join(outdir, "lifetimes.tsv"), "w") as f:
        f.write("scenario\tscale\tphase\tbytes\tGB\tinput_ratio\n")
        for scen, phases in res["lifetimes"].items():
            denom = IN100 if "100g" in scen else INPILE
            for ph, b in phases.items():
                f.write("%s\t%s\t%s\t%d\t%.6f\t%.6f\n" % (
                    scen, ph, ph, int(round(b)), gb(b), b / denom))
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
        for k in sorted(res["totals"]):
            v = res["totals"][k]
            if isinstance(v, dict):
                continue
            f.write("%s\t%s\n" % (k, v))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--w76", default="inputs/w76-components.json")
    ap.add_argument("--host", default="inputs/host-free.json")
    ap.add_argument("--outdir", default="metrics")
    ap.add_argument("--verify-out", default="logs/verification.txt")
    a = ap.parse_args()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    w76_path = a.w76 if os.path.isabs(a.w76) else os.path.join(root, a.w76)
    host_path = a.host if os.path.isabs(a.host) else os.path.join(root, a.host)
    outdir = a.outdir if os.path.isabs(a.outdir) else os.path.join(root, a.outdir)
    verify_out = a.verify_out if os.path.isabs(a.verify_out) else os.path.join(root, a.verify_out)
    with open(w76_path) as f:
        w76 = json.load(f)
    with open(host_path) as f:
        host = json.load(f)
    lg = Ledger(w76, host)
    res = lg.build()
    write_tsvs(res, outdir)
    t = res["totals"]
    lines = [
        "W83_PILE_LEDGER_PASS checks=%d" % len(res["checks"]),
        "baseline_w76_100g work+output=%.6f GB m5_def=%.6f GB (%.4fx) full_union=%.6f GB (%.4fx) "
        "lifetime_peak=%.6f GB (%.4fx)" % (
            gb(t["baseline_100g_work_plus_output"]), gb(t["baseline_100g_m5_definition"]),
            t["baseline_100g_m5_definition_ratio"], gb(t["baseline_100g_full_union"]),
            t["baseline_100g_full_union_ratio"], gb(t["baseline_100g_lifetime_peak"]),
            t["baseline_100g_lifetime_peak_ratio"]),
        "baseline_w76_pile m5_def=%.6f TB (%.4fx) full_union_linear=%.6f TB (%.4fx) "
        "full_union_old_floor=%.6f TB (%.4fx) lifetime_peak_linear=%.6f TB (%.4fx) "
        "lifetime_peak_old_floor=%.6f TB (%.4fx)" % (
            tb(t["baseline_pile_m5_definition"]), t["baseline_pile_m5_definition_ratio"],
            tb(t["baseline_pile_full_union_linear_columns"]), t["baseline_pile_full_union_linear_columns_ratio"],
            tb(t["baseline_pile_full_union_old_floor_columns"]), t["baseline_pile_full_union_old_floor_columns_ratio"],
            tb(t["baseline_pile_lifetime_peak_linear"]), t["baseline_pile_lifetime_peak_linear_ratio"],
            tb(t["baseline_pile_lifetime_peak_old_floor"]), t["baseline_pile_lifetime_peak_old_floor_ratio"]),
        "w53_ref baseline_pile=%.6f TB (%.4fx) target_100g=%.6f GB (%.4fx) target_pile=%.6f TB (%.4fx)" % (
            tb(t["w53_baseline_pile_union"]), t["w53_baseline_pile_ratio"],
            gb(t["w53_target_100g_union"]), t["w53_target_100g_union"] / IN100,
            tb(t["w53_target_pile_union"]), t["w53_target_pile_ratio"]),
        "target_no_store_100g=%.6f GB (%.4fx) pile=%.6f TB (%.4fx) peak_100g=%.6f GB (%.4fx)" % (
            gb(t["target_no_store_100g_union"]), t["target_no_store_100g_union_ratio"],
            tb(t["target_no_store_pile_union"]), t["target_no_store_pile_union_ratio"],
            gb(t["target_no_store_100g_lifetime_peak"]), t["target_no_store_100g_lifetime_peak_ratio"]),
        "target_uniform_100g=%.6f GB (%.4fx) pile=%.6f TB (%.4fx)" % (
            gb(t["target_uniform_100g_union"]), t["target_uniform_100g_union_ratio"],
            tb(t["target_uniform_pile_union"]), t["target_uniform_pile_union_ratio"]),
        "target_mixed_100g=%.6f GB (%.4fx) pile=%.6f TB (%.4fx)" % (
            gb(t["target_mixed_100g_union"]), t["target_mixed_100g_union_ratio"],
            tb(t["target_mixed_pile_union"]), t["target_mixed_pile_union_ratio"]),
        "next_seam m1_removed_dir_staged_100g=%.6f GB pile=%.6f TB post_m1_union_100g=%.4fx "
        "post_m1_pile_floor=%.4fx" % (
            gb(res["next_seam"]["projected_bytes"]["net_m1_removed_dir_staged_100g"]),
            tb(res["next_seam"]["projected_bytes"]["net_m1_removed_dir_staged_pile"]),
            res["next_seam"]["projected_bytes"]["post_m1_union_100g_ratio"],
            res["next_seam"]["projected_bytes"]["post_m1_union_pile_floor_ratio"]),
    ]
    for c in res["checks"]:
        lines.append("CHECK %s ok=%d %s" % (c["name"], 1 if c["ok"] else 0, c["detail"]))
    txt = "\n".join(lines) + "\n"
    with open(verify_out, "w") as f:
        f.write(txt)
    print(txt, end="")


if __name__ == "__main__":
    main()
