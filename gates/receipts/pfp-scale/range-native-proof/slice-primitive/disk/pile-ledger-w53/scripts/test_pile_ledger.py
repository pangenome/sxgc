#!/usr/bin/env python3
"""Unit checks for the W53 Pile disk ledger accounting model."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import pile_ledger as pl  # noqa: E402


class PileLedgerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "inputs", "w47-components.json")) as f:
            cls.w47 = json.load(f)
        with open(os.path.join(ROOT, "inputs", "host-free.json")) as f:
            cls.host = json.load(f)
        cls.res = pl.Ledger(cls.w47, cls.host).build()

    def test_w47_fragment_reconciles(self):
        fr = self.w47["fragments"]
        self.assertEqual(
            fr["block_records"] + fr["block_heads"] + fr["block_lengths"] +
            fr["fragment_headers"] + fr["m11_records"] + fr["m12_records"] +
            fr["m13_records"], fr["fragments"])
        self.assertEqual(fr["fragments"], 66_806_580_693)

    def test_w47_container_members(self):
        c = self.w47["container"]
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
        self.assertEqual(t["baseline_100g_work_plus_output"], 183_459_678_775)
        self.assertEqual(t["baseline_100g_m5_definition"], 638_641_074_869)
        self.assertAlmostEqual(t["baseline_100g_m5_definition"] / 1e9, 638.641, places=3)
        self.assertAlmostEqual(t["baseline_100g_full_union_ratio"], 7.407, places=3)
        self.assertAlmostEqual(t["baseline_pile_full_union_ratio"], 7.615, places=2)

    def test_target_bounds(self):
        t = self.res["totals"]
        self.assertGreaterEqual(t["target_100g_union_ratio"], 4.6)
        self.assertLessEqual(t["target_100g_union_ratio"], 5.4)
        self.assertGreaterEqual(t["target_pile_union_ratio"], 4.6)
        self.assertLessEqual(t["target_pile_union_ratio"], 5.4)
        self.assertLess(t["target_100g_union"], t["baseline_100g_full_union"])
        self.assertLess(t["target_pile_union"], t["baseline_pile_full_union"])
        self.assertLessEqual(t["target_100g_lifetime_peak"], t["target_100g_union"])
        self.assertLessEqual(t["target_pile_lifetime_peak"], t["target_pile_union"])

    def test_target_peak_is_band_emit_or_assembly(self):
        lt = self.res["lifetimes"]["target_100g"]
        self.assertEqual(max(lt.values()), self.res["totals"]["target_100g_lifetime_peak"])
        self.assertEqual(max(lt, key=lambda k: lt[k]), "band_emit")

    def test_savings_sum_reconciles(self):
        rec = self.res["reconciliation"]
        self.assertLessEqual(
            abs(sum(x["bytes_100g_delta"] for x in rec) -
                (self.res["totals"]["target_100g_union"] -
                 self.res["totals"]["baseline_100g_full_union"])), 16)
        self.assertLessEqual(
            abs(sum(x["bytes_pile_delta"] for x in rec) -
                (self.res["totals"]["target_pile_union"] -
                 self.res["totals"]["baseline_pile_full_union"])), 16)

    def test_placement(self):
        rows = {(r["scenario"], r["scale"]): r for r in self.res["placement"]}
        self.assertTrue(rows[("target_single_path", "pile")]["fits_with_15pct_reserve"])
        self.assertTrue(rows[("baseline_w47_resplit", "pile")]["fits_with_15pct_reserve"])
        self.assertFalse(rows[("baseline_w47_as_run", "pile")]["fits_with_15pct_reserve"])
        self.assertGreater(rows[("baseline_w47_as_run", "pile")]["nvme2_peak_ratio"], 1.0)

    def test_variants(self):
        vs = {v["name"]: v for v in self.res["variants"]}
        self.assertLessEqual(vs["full_w30_directory_plus_build_temp"]["ratio_pile"], 5.4)
        self.assertLess(vs["no_per_band_rank_cache"]["bytes_pile"],
                        self.res["totals"]["target_pile_union"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
