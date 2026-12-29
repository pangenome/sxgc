#!/usr/bin/env python3
"""Unit tests for the W131-P5 token-path stage profiler pure helpers."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import token_path_stage_profiler as tpp  # noqa: E402

SYNTH_STDERR = "\n".join([
    "TOKEN_BUILD_OPEN source=builtin_tokenizer_local_direct docs=2 tokens=900 tokenize_ms=5000.0",
    "TOKEN_BUILD_PLAN format=xstk3_v3 docs=2 tokens=900 symbol_count=901 virtual_end_count=1 boundary_policy=token_virtual_end_document_table_v1 internal_end_code=0 internal_symbol_bias=1 internal_sigma=100279 word_bits=17",
    "PFP_ID_PARSE symbols=1000 scan_s=0.1 root_s=0.2 radix_s=0.3 gather_s=0.4 name_s=0.0 workers=8 root_workers=8",
    "PFP_GATHER tied_occurrences=5 tail_bytes=100 page_faults_maj=2",
    "PFP_LIFT_TIME view=0.0 count=0.0 plan=0.0 route=0.1 sort=0.1 expand=0.8 finish=0.0 total=1.0 waves=2 expand_lanes_max=1 slots=10 extent=10 ranges=2 workers=8",
    "PFP_LIFT_LANES wave=1 requested=8 lanes=8 slots=10 ranges=2 wave_units=10 nonempty_lanes=8 lane_wall_max=0.1 lane_wall_mean=0.1 sort_wall=0.1 expand_wall=0.8 expand_lanes=1 expand_team=1",
    "TOKEN_BUILD_STATS out=x out_bytes=1000 out_sha256=aa logical_index_sha256=bb wall_s=10.0 "
    "peak_rss_kb=100 docs=2 tokens=900 symbol_count=901 virtual_end_count=1 stored_separators=0 stored_terminators=0 execution_range_count=0 "
    "exec_range_ranks=0 pfp_levels=3 expansion_total_ms=4000 expansion_ms=1000 verification_ms=0 "
    "pack_ms=100 index_validation_ms=200 tokenize_ms=5000 tier1_open_ms=0.0",
])

SYNTH_QUERY = "\n".join([
    "TOKEN_VIEW_OPEN source=token_index token_index=/tmp/a3.xstk3 format=xstk3 header_version=3 logical_index_sha256=bb docs=2 tokens=900 symbols=901 "
    "virtual_end_count=1 stored_separator_count=0 stored_terminator_count=0 internal_end_code=0 internal_symbol_bias=1 internal_sigma=100279 word_bits=17 "
    "index_open_validation_ms=35000.0 startup_ms=45000.0 direct_binding=true span_source=direct_tokenizer",
    "TOKEN_VIEW_INDEX_QUERY pattern_id=0 op=query global_index_queries=1 global_interval_rows=10 rows_located=10 support=10 query_us_cold=5000000 "
    "token_lf_steps=10 max_token_lf_steps=5 document_table_touches=10 span_source=direct_tokenizer",
    "TOKEN_VIEW_STATS source=token_index patterns=2 repeat=1 query_total_ms=60000.0 "
    "index_open_validation_ms=35000.0 max_rss_kb=8000000 direct_docs_tokenized=20 "
    "direct_tokens_read=1000000 span_source=direct_tokenizer",
])


class StageProfilerTest(unittest.TestCase):
    def test_parse_and_derive_build_stage_attribution(self):
        parsed = tpp.parse_build_stderr(SYNTH_STDERR)
        self.assertEqual(parsed["stats"]["symbol_count"], "901")
        self.assertEqual(parsed["plan"]["format"], "xstk3_v3")
        attr = tpp.derive_build_stage_attribution(parsed)
        self.assertAlmostEqual(attr["S1_tokenize_s"], 5.0)
        self.assertAlmostEqual(attr["S2_pfp_tool_clock_s_lower_bound"], 2.0)
        self.assertAlmostEqual(attr["S2_parse_sections_s"], 1.0)
        self.assertAlmostEqual(attr["S2_lift_total_s"], 1.0)
        self.assertAlmostEqual(attr["S2_largest_lift"]["expand_s"], 0.8)
        self.assertAlmostEqual(attr["S2_largest_lift"]["waves"], 2)
        self.assertAlmostEqual(attr["S3_expand_s"], 1.0)
        self.assertAlmostEqual(attr["S4_wavelet_lf_derived_s"], 1.0)
        self.assertAlmostEqual(attr["S5_pack_s"], 0.1)
        self.assertAlmostEqual(attr["S6_validate_s"], 0.2)
        self.assertAlmostEqual(attr["S1_other_residual_s"], 0.7)
        self.assertAlmostEqual(attr["ns_per_symbol"]["S1_tokenize"], 5_000_000_000.0 / 901.0)
        self.assertAlmostEqual(attr["S4_wavelet_lf_derived_share"], 0.1)

    def test_classify_build_phase_sequence(self):
        empty = {"partial_stable_count": 0, "wchar_delta_total": 0,
                 "decoded_mtime_changed": False}
        self.assertEqual(tpp.classify_build_phase({}, {}, empty), "S1_pre")
        self.assertEqual(
            tpp.classify_build_phase({}, {"S_pak_exists": True}, empty),
            "S1_tokenize")
        self.assertEqual(
            tpp.classify_build_phase({}, {"Q_ids_exists": True}, empty),
            "S1_finish")
        self.assertEqual(
            tpp.classify_build_phase({"plan_seen": True}, {}, empty), "S2_pfp")
        self.assertEqual(
            tpp.classify_build_phase({"plan_seen": True},
                                     {"s3_dir_exists": True}, empty),
            "S3_prelude")
        self.assertEqual(
            tpp.classify_build_phase({"plan_seen": True},
                                     {"s3_dir_exists": True,
                                      "samples_exists": True}, empty),
            "S3_expand_main")
        self.assertEqual(
            tpp.classify_build_phase({"plan_seen": True},
                                     {"wavelet_exists": True}, empty),
            "S4_wavelet")
        self.assertEqual(
            tpp.classify_build_phase({"plan_seen": True},
                                     {"bwt_dec_a_exists": True}, empty),
            "S4_inverse")
        build_state = dict(empty, wchar_delta_total=4096)
        self.assertEqual(
            tpp.classify_build_phase({"plan_seen": True},
                                     {"bwt_decoded_exists": True}, build_state),
            "S4_inverse")
        self.assertEqual(
            tpp.classify_build_phase({"plan_seen": True},
                                     {"bwt_decoded_exists": True}, empty),
            "S4_inverse")
        self.assertNotIn("S4_lf_build", tpp.PHASE_ORDER)
        self.assertNotIn("S4_lf_walk", tpp.PHASE_ORDER)
        self.assertEqual(
            tpp.classify_build_phase({"plan_seen": True},
                                     {"partial_exists": True}, empty),
            "S5_pack")
        self.assertEqual(
            tpp.classify_build_phase(
                {"plan_seen": True}, {"partial_exists": True},
                dict(empty, partial_stable_count=1)),
            "S6_validate")
        self.assertEqual(
            tpp.classify_build_phase({"plan_seen": True},
                                     {"out_exists": True}, empty),
            "S7_publish_out_hash")

    def test_classify_query_phase(self):
        self.assertEqual(tpp.classify_query_phase({}), "open_and_startup")
        self.assertEqual(tpp.classify_query_phase({"open_seen": True}), "query")

    def test_parse_and_derive_query_profile(self):
        parsed = tpp.parse_query_stderr(SYNTH_QUERY)
        self.assertEqual(parsed["open"]["span_source"], "direct_tokenizer")
        self.assertEqual(parsed["stats"]["patterns"], "2")
        self.assertEqual(parsed["per_pattern"][0]["document_table_touches"], 10)
        derived = tpp.derive_query_profile(parsed)
        self.assertAlmostEqual(derived["query_total_s"], 60.0)
        self.assertAlmostEqual(derived["index_open_validation_s"], 35.0)
        self.assertAlmostEqual(derived["startup_s"], 45.0)
        self.assertAlmostEqual(derived["span_source_open_s"], 10.0)
        self.assertEqual(derived["direct_docs_tokenized"], 20)
        self.assertEqual(derived["direct_tokens_read"], 1_000_000)
        self.assertAlmostEqual(derived["tokens_per_s_retokenize"], 1_000_000 / 60.0)
        self.assertAlmostEqual(derived["docs_per_s_retokenize"], 20 / 60.0)

    def test_safe_work_dir_guard(self):
        tpp.assert_safe_work_dir(Path("/mnt/nvme2n1/erikg/w131-p5-profiler/test"))
        with self.assertRaises(SystemExit):
            tpp.assert_safe_work_dir(Path("/tmp/w131-p5"))
        with self.assertRaises(SystemExit):
            tpp.assert_safe_work_dir(
                Path("/mnt/nvme2n1/erikg/xstk2-100gb-gate/scratch"))

    def test_select_low_support_patterns(self):
        base = Path("/mnt/nvme2n1/erikg/w131-p5-profiler")
        base.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(base)) as td:
            p = Path(td) / "oracle.jsonl"
            rows = [
                {"pattern": [1, 2], "support": 5},
                {"pattern": [3, 4], "support": 50},
                {"pattern": [5, 6], "support": 75},
                {"pattern": [7, 8], "support": 500},
            ]
            p.write_text("".join(json.dumps(r) + "\n" for r in rows))
            picked = tpp.select_low_support_patterns(
                p, min_support=50, max_support=100, take=2)
            self.assertEqual(picked, [[3, 4], [5, 6]])


if __name__ == "__main__":
    unittest.main()
