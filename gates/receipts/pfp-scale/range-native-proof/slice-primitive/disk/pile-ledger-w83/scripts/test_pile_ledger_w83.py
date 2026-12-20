#!/usr/bin/env python3
"""Unit checks for the W83 updated Pile disk ledger and m1-seam prototype model."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import pile_ledger_w83 as pl  # noqa: E402
import m1_stream_prototype as mp  # noqa: E402


class PileLedgerW83Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "inputs", "w76-components.json")) as f:
            cls.w76 = json.load(f)
        with open(os.path.join(ROOT, "inputs", "host-free.json")) as f:
            cls.host = json.load(f)
        cls.res = pl.Ledger(cls.w76, cls.host).build()

    def test_w76_measurement_reconciles(self):
        w = self.w76
        self.assertEqual(w["work"]["total"], 101_008_097_212)
        self.assertEqual(w["container"]["file_bytes"], 69_146_841_904)
        self.assertEqual(w["inputs"]["columns_dir"], 161_981_264_102)
        fr = w["fragments"]
        self.assertEqual(fr["versions"], [3])
        self.assertEqual(
            fr["block_records"] + fr["block_heads"] + fr["block_lengths"] +
            fr["fragment_headers"] + fr["m11_records"] + fr["m12_records"] +
            fr["m13_records"] + fr["m13_stage_dir"], fr["fragments"])
        self.assertEqual(fr["fragments"], 55_738_673_421)
        self.assertEqual(sum(fr["band_run_counts"]), 31_381_597_694)

    def test_w76_container_members(self):
        c = self.w76["container"]
        self.assertEqual(c["file_bytes"], 69_146_841_904)
        self.assertEqual(sum(m["bytes"] for m in c["members"]) + c["trailing_bytes"],
                         c["file_bytes"])
        by_id = {m["id"]: m for m in c["members"]}
        self.assertEqual(by_id[1]["bytes"], 29_738_280_736)
        self.assertEqual(by_id[11]["bytes"], 3_922_699_728)
        self.assertEqual(by_id[12]["bytes"], 248_999_568)
        self.assertEqual(by_id[13]["bytes"], 20_736_537_752)
        self.assertEqual(by_id[5]["bytes"], 12_194_502_226)

    def test_baseline_reconciliation(self):
        t = self.res["totals"]
        self.assertEqual(t["baseline_100g_work_plus_output"], 170_154_939_116)
        self.assertEqual(t["baseline_100g_m5_definition"], 568_947_050_623)
        self.assertEqual(t["baseline_100g_full_union"], 671_006_697_214)
        self.assertAlmostEqual(t["baseline_100g_full_union_ratio"], 6.7101, places=3)
        self.assertAlmostEqual(t["baseline_pile_full_union_linear_columns_ratio"], 6.9140, places=3)
        self.assertAlmostEqual(t["baseline_pile_full_union_old_floor_columns_ratio"], 7.4816, places=3)

    def test_w53_comparison_and_gaps(self):
        t = self.res["totals"]
        self.assertEqual(t["w53_baseline_pile_union"], 9_959_335_808_393)
        self.assertAlmostEqual(t["w53_baseline_pile_ratio"], 7.615, places=2)
        self.assertAlmostEqual(t["w53_target_pile_ratio"], 4.631, places=2)
        # updated baseline Pile is lower than W53 baseline, still under 8x
        self.assertLess(t["baseline_pile_full_union_linear_columns"], t["w53_baseline_pile_union"])
        self.assertLess(t["baseline_pile_full_union_old_floor_columns"], t["w53_baseline_pile_union"])
        self.assertLess(t["baseline_pile_full_union_old_floor_columns_ratio"], 8.0)
        # gaps stated
        b100 = t["baseline_100g_gap"]
        self.assertGreater(b100["headroom_to_8x_ratio"], 0)
        self.assertGreater(b100["excess_over_5_4x_ratio"], 0)
        bp = t["baseline_pile_floor_gap"]
        self.assertGreater(bp["headroom_to_8x_ratio"], 0)
        self.assertGreater(bp["excess_over_5_4x_ratio"], 0)

    def test_baseline_lifetime_peak(self):
        lt = self.res["lifetimes"]["baseline_100g"]
        self.assertEqual(max(lt, key=lt.get), "route")
        self.assertEqual(lt["route"], self.res["totals"]["baseline_100g_lifetime_peak"])
        self.assertAlmostEqual(self.res["totals"]["baseline_100g_lifetime_peak_ratio"], 5.0085, places=3)

    def test_corrected_target_and_amendment(self):
        t = self.res["totals"]
        self.assertEqual(t["target_no_store_100g_union"], 410_103_771_226)
        self.assertAlmostEqual(t["target_no_store_100g_union_ratio"], 4.1010, places=3)
        self.assertAlmostEqual(t["target_no_store_pile_union_ratio"], 4.0307, places=3)
        self.assertEqual(t["target_uniform_100g_union"], 628_552_828_458)
        self.assertAlmostEqual(t["target_uniform_100g_union_ratio"], 6.2855, places=3)
        self.assertAlmostEqual(t["target_uniform_pile_union_ratio"], 6.2158, places=3)
        self.assertEqual(t["target_mixed_100g_union"], 572_296_652_330)
        self.assertAlmostEqual(t["target_mixed_100g_union_ratio"], 5.7230, places=3)
        # all corrected targets below 8x hard bound; persisted-store variants exceed 4.6-5.4x
        self.assertLess(t["target_no_store_100g_union_ratio"], 4.6)
        self.assertLess(t["target_uniform_100g_union_ratio"], 8.0)
        self.assertGreater(t["target_uniform_100g_union_ratio"], 5.4)
        self.assertGreater(t["target_mixed_100g_union_ratio"], 5.4)
        # amendment names the max persistent store for <=5.4x
        a = self.res["amendment"]
        self.assertEqual(a["corrected_target"]["with_shared_store_uniform_fb8"]["union_100g_bytes"],
                         628_552_828_458)
        self.assertTrue(any("129.896 GB" in s for s in a["explicit_amendment"]))

    def test_reconciliation_identity(self):
        rec = self.res["reconciliation"]
        self.assertEqual(
            sum(x["bytes_100g_delta"] for x in rec),
            self.res["totals"]["target_no_store_100g_union"] -
            self.res["totals"]["baseline_100g_full_union"])
        self.assertEqual(
            sum(x["bytes_pile_delta"] for x in rec),
            self.res["totals"]["target_no_store_pile_union"] -
            self.res["totals"]["baseline_pile_full_union_linear_columns"])

    def test_target_peak_le_union(self):
        peaks = {"target_no_store_100g": ("target_no_store_100g_union",
                                         "target_no_store_100g_lifetime_peak"),
                 "target_uniform_100g": ("target_uniform_100g_union",
                                         "target_uniform_100g_lifetime_peak"),
                 "target_mixed_100g": ("target_mixed_100g_union",
                                       "target_mixed_100g_lifetime_peak")}
        for scen, (union_key, peak_key) in peaks.items():
            lt = self.res["lifetimes"][scen]
            peak = max(lt.values())
            self.assertEqual(peak, self.res["totals"][peak_key])
            self.assertLessEqual(peak, self.res["totals"][union_key])

    def test_placement(self):
        rows = {(r["scenario"], r["scale"]): r for r in self.res["placement"]}
        self.assertTrue(rows[("target_no_store", "pile")]["fits_with_15pct_reserve"])
        self.assertTrue(rows[("w76_basis_inputs_nvme2", "pile_old_floor_columns")]["fits_with_15pct_reserve"])
        self.assertTrue(rows[("target_shared_uniform", "pile")]["fits_with_15pct_reserve"])
        # W76 as run puts columns in scratch on nvme1: Pile nvme1 reserve < 15%
        self.assertFalse(rows[("w76_as_run_columns_nvme1", "pile_linear_columns")]["fits_with_15pct_reserve"])
        self.assertFalse(rows[("w76_as_run_columns_nvme1", "pile_old_floor_columns")]["fits_with_15pct_reserve"])

    def test_next_seam_bytes(self):
        ns = self.res["next_seam"]
        self.assertEqual(ns["w53_s3_remaining"]["m1_fragment_staging_100g"], 30_856_909_557)
        self.assertEqual(ns["w53_s3_remaining"]["m1_directory_bytes"], 490_337_472)
        pb = ns["projected_bytes"]
        self.assertEqual(pb["net_m1_removed_dir_staged_100g"], 30_366_568_968)
        self.assertAlmostEqual(pb["post_m1_union_100g_ratio"], 6.4064, places=3)
        self.assertAlmostEqual(pb["post_m1_and_band_local_windows_100g_ratio"], 4.0566, places=3)

    def test_prototype_matches_w76_assembly(self):
        real_runs = self.w76["fragments"]["band_run_counts"]
        c = mp.classify_blocks(real_runs)
        self.assertEqual(c["blocks"], 30_646_092)
        self.assertEqual(c["direct"], 30_645_581)
        self.assertEqual(c["seam"], 511)
        s = mp.simulate_ordered_append(real_runs)
        self.assertTrue(s["order_is_canonical"])
        self.assertTrue(s["max_seam_buffer_bytes"] <= mp.M1_SEAM_MAX_MEASURED)
        self.assertEqual(s["directory_bytes"], 490_337_472)


if __name__ == "__main__":
    unittest.main(verbosity=2)
