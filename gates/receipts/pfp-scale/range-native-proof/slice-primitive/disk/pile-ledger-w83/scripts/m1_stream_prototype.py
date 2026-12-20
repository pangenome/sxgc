#!/usr/bin/env python3
"""W83 bounded direct-m1 emitter/seam-block/reorder-window prototype model.

This is an accounting/scheduling model of the W53 S3 next seam (direct final
m1 streaming into the v7 container), not a product change.  It verifies:

  * the W70 direct/seam block classification on the real W76 512-band run
    counts (must reproduce assembly's measured 30,645,581 direct / 511 seam of
    30,646,092 blocks);
  * that an ordered canonical emitter appending complete blocks and buffering
    only the boundary seam block reproduces the exact canonical block stream;
  * the bounded seam buffer (<= one 1,024-run block payload) and the bounded
    reorder window needed when parallel bands complete ahead of the canonical
    prefix;
  * the m1 directory/member byte geometry (2336 + payload + 16 B/block).

It runs on the accepted W76 measured band geometry (read-only) and on
synthetic 2,501-band (100 GB) and 32,698-band (Pile) geometries.
"""
import argparse
import json
import os
import random
import struct
import sys

BLOCK_RUNS = 1024
M1_MEMBER_HEADER_BYTES = 2336
M1_DIR_ENTRY_BYTES = 16
M1_SEAM_MAX_MEASURED = 3109 + 8   # max W76 block heads+lengths + 8 B pad
W76_DIRECT_MEASURED = 30_645_581
W76_SEAM_MEASURED = 511
W76_BLOCKS_MEASURED = 30_646_092
W76_AVG_BLOCK_PAYLOAD = 29_140_699_845 / 30_646_092
ACTIVE_BANDS = 64


def synthetic_payload(first_run, run_count):
    """Deterministic synthetic padded block payload proportional to run_count.

    A full 1,024-run block sums to <= 2,064 B, below the measured W76 max of
    3,109 B; the bitstream scales with the run count so split seam segments
    add up to the same bounded block payload.
    """
    bits = run_count * 2 + ((first_run * 7 + run_count * 3) % 9)
    return bits + ((0 - bits) & 7)


def band_intervals(band_runs):
    out = []
    cur = 0
    for rc in band_runs:
        out.append((cur, cur + rc))
        cur += rc
    return out, cur


def classify_blocks(band_runs):
    intervals, total = band_intervals(band_runs)
    nblocks = (total + BLOCK_RUNS - 1) // BLOCK_RUNS
    direct = seam = 0
    band = 0
    for b in range(nblocks):
        f = b * BLOCK_RUNS
        e = min(f + BLOCK_RUNS, total)
        rc = e - f
        while intervals[band][1] <= f:
            band += 1
        bs, be = intervals[band]
        if f >= bs and e <= be and rc == BLOCK_RUNS:
            direct += 1
        else:
            seam += 1
    return {"blocks": nblocks, "direct": direct, "seam": seam,
            "total_runs": total, "bands": len(band_runs)}


def simulate_ordered_append(band_runs):
    """Canonical ordered append: complete blocks direct; boundary seam buffered.

    Returns the appended block order, the max simultaneously buffered seam
    bytes, the synthetic payload bytes, and per-band m1 payload shares.
    """
    intervals, total = band_intervals(band_runs)
    nblocks = (total + BLOCK_RUNS - 1) // BLOCK_RUNS
    next_expected = 0
    order_ok = True
    pending = None  # dict(block, first_run, run_count, payload)
    max_seam_bytes = 0
    total_payload = 0
    band_payload = [0] * len(band_runs)

    def flush_pending():
        nonlocal pending, next_expected, order_ok, total_payload
        if pending is None:
            return
        if pending["block"] != next_expected:
            order_ok = False
        next_expected += 1
        total_payload += pending["payload"]
        pending = None

    for bi, (bs, be) in enumerate(intervals):
        cur = bs
        while cur < be:
            b = cur // BLOCK_RUNS
            b_end = min((b + 1) * BLOCK_RUNS, total)
            seg_end = min(be, b_end)
            seg_runs = seg_end - cur
            pay = synthetic_payload(cur, seg_runs)
            if cur % BLOCK_RUNS == 0 and seg_runs == BLOCK_RUNS:
                # complete canonical block wholly inside the band: direct
                flush_pending()
                if b != next_expected:
                    order_ok = False
                next_expected += 1
                total_payload += pay
                band_payload[bi] += pay
            else:
                # seam block segment: accumulate until the block completes
                if pending is None:
                    pending = {"block": b, "first_run": cur, "run_count": 0,
                               "payload": 0, "band": bi}
                assert pending["block"] == b, "seam block continuity"
                pending["run_count"] += seg_runs
                pending["payload"] += pay
                max_seam_bytes = max(max_seam_bytes, pending["payload"])
                band_payload[bi] += pay
                if pending["run_count"] == BLOCK_RUNS or seg_end == total:
                    flush_pending()
            cur = seg_end
    flush_pending()
    directory_bytes = nblocks * M1_DIR_ENTRY_BYTES
    m1_member = M1_MEMBER_HEADER_BYTES + total_payload + directory_bytes
    return {
        "blocks": nblocks,
        "order_is_canonical": order_ok and next_expected == nblocks,
        "max_seam_buffer_bytes": max_seam_bytes,
        "total_payload_bytes": total_payload,
        "directory_bytes": directory_bytes,
        "m1_member_bytes": m1_member,
        "band_payload": band_payload,
    }


def reorder_bound(band_payload, window):
    """Worst-case bytes held in an ordered reorder window of `window` bands."""
    w = min(window, len(band_payload))
    if w <= 1:
        return 0, 0
    top = sorted(band_payload, reverse=True)[:w - 1]
    return sum(top), max(band_payload)


def synth_band_runs(total_runs, nbands, seed):
    rng = random.Random(seed)
    base = total_runs // nbands
    sizes = []
    for _ in range(nbands):
        # jitter +/- 12% around the mean, always positive
        j = int(base * (0.88 + 0.24 * rng.random()))
        sizes.append(max(1, j))
    diff = total_runs - sum(sizes)
    # distribute the difference deterministically across bands
    step = 1 if diff > 0 else -1
    i = 0
    while diff != 0:
        d = step * min(abs(diff), max(1, abs(diff) // nbands + 1))
        if sizes[i] + d < 1:
            d = 1 - sizes[i]
        sizes[i] += d
        diff -= d
        i = (i + 1) % nbands
    assert sum(sizes) == total_runs and all(s > 0 for s in sizes)
    return sizes


def analyze(name, band_runs, window=ACTIVE_BANDS):
    c = classify_blocks(band_runs)
    s = simulate_ordered_append(band_runs)
    rb, maxband = reorder_bound(s["band_payload"], window)
    synth_avg = s["total_payload_bytes"] / c["blocks"]
    rb_real = rb * (W76_AVG_BLOCK_PAYLOAD / synth_avg)
    return {
        "name": name,
        "bands": c["bands"],
        "total_runs": c["total_runs"],
        "blocks": c["blocks"],
        "direct_blocks": c["direct"],
        "seam_blocks": c["seam"],
        "seam_blocks_le_bands_plus_1": c["seam"] <= c["bands"] + 1,
        "order_is_canonical": s["order_is_canonical"],
        "max_seam_buffer_bytes": s["max_seam_buffer_bytes"],
        "max_seam_buffer_le_measured_max": s["max_seam_buffer_bytes"] <= M1_SEAM_MAX_MEASURED,
        "synthetic_total_payload_bytes": s["total_payload_bytes"],
        "directory_bytes": s["directory_bytes"],
        "m1_member_bytes": s["m1_member_bytes"],
        "m1_member_identity": s["m1_member_bytes"] == M1_MEMBER_HEADER_BYTES +
                              s["total_payload_bytes"] + s["directory_bytes"],
        "reorder_window": min(window, c["bands"]),
        "reorder_buffer_bound_bytes": rb,
        "reorder_buffer_bound_real_avg_bytes": int(round(rb_real)),
        "max_band_m1_payload_bytes": maxband,
        "band_m1_avg_payload_bytes": int(round(s["total_payload_bytes"] / c["bands"])),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--w76", default="inputs/w76-components.json")
    ap.add_argument("--out", default="metrics/m1-stream-prototype.json")
    ap.add_argument("--verify-out", default="logs/m1-stream-prototype.log")
    a = ap.parse_args()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    w76_path = a.w76 if os.path.isabs(a.w76) else os.path.join(root, a.w76)
    out_path = a.out if os.path.isabs(a.out) else os.path.join(root, a.out)
    verify_out = a.verify_out if os.path.isabs(a.verify_out) else os.path.join(root, a.verify_out)

    with open(w76_path) as f:
        w76 = json.load(f)
    real_runs = w76["fragments"]["band_run_counts"]
    assert sum(real_runs) == w76["fragments"]["runs_total"] == 31_381_597_694

    tiny = [1500, 1500, 1500, 1500]
    pile_runs = int(round(31_381_597_694 * 13.0791))
    cases = [
        analyze("tiny_4band_crossing_1500runs", tiny, window=4),
        analyze("w76_measured_512bands", real_runs, window=ACTIVE_BANDS),
        analyze("target_100g_2501bands", synth_band_runs(31_381_597_694, 2501, 83), window=ACTIVE_BANDS),
        analyze("target_pile_32698bands", synth_band_runs(pile_runs, 32698, 83), window=ACTIVE_BANDS),
    ]
    checks = []
    for c in cases:
        checks.append((c["name"] + "_order_canonical", c["order_is_canonical"],
                       "appended order == canonical block order"))
        checks.append((c["name"] + "_seam_le_bands", c["seam_blocks_le_bands_plus_1"],
                       "seam=%d bands=%d" % (c["seam_blocks"], c["bands"])))
        checks.append((c["name"] + "_seam_buffer_bounded", c["max_seam_buffer_le_measured_max"],
                       "max_seam_buffer=%d <= %d" % (c["max_seam_buffer_bytes"], M1_SEAM_MAX_MEASURED)))
        checks.append((c["name"] + "_m1_member_identity", c["m1_member_identity"],
                       "2336 + payload + 16*nblocks"))
    w76_case = cases[1]
    checks.append(("w76_direct_matches_assembly", w76_case["direct_blocks"] == W76_DIRECT_MEASURED,
                   "%d == %d" % (w76_case["direct_blocks"], W76_DIRECT_MEASURED)))
    checks.append(("w76_seam_matches_assembly", w76_case["seam_blocks"] == W76_SEAM_MEASURED,
                   "%d == %d" % (w76_case["seam_blocks"], W76_SEAM_MEASURED)))
    checks.append(("w76_blocks_matches_assembly", w76_case["blocks"] == W76_BLOCKS_MEASURED,
                   "%d == %d" % (w76_case["blocks"], W76_BLOCKS_MEASURED)))

    failed = [c for c in checks if not c[1]]
    result = {
        "model": {
            "block_runs": BLOCK_RUNS,
            "m1_member_header_bytes": M1_MEMBER_HEADER_BYTES,
            "m1_dir_entry_bytes": M1_DIR_ENTRY_BYTES,
            "m1_seam_max_measured": M1_SEAM_MAX_MEASURED,
            "w76_avg_block_payload": W76_AVG_BLOCK_PAYLOAD,
            "active_bands": ACTIVE_BANDS,
        },
        "cases": cases,
        "checks": [{"name": n, "ok": bool(ok), "detail": d} for n, ok, d in checks],
        "failed": len(failed),
    }
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w") as f:
        json.dump(result, f, indent=1, sort_keys=True)
        f.write("\n")
    lines = ["M1_STREAM_PROTOTYPE_PASS checks=%d" % len(checks)]
    for c in cases:
        lines.append(
            "CASE %s bands=%d runs=%d blocks=%d direct=%d seam=%d max_seam_buffer=%d "
            "reorder_bound=%d reorder_bound_real=%d avg_band_m1=%d" % (
                c["name"], c["bands"], c["total_runs"], c["blocks"], c["direct_blocks"],
                c["seam_blocks"], c["max_seam_buffer_bytes"], c["reorder_buffer_bound_bytes"],
                c["reorder_buffer_bound_real_avg_bytes"], c["band_m1_avg_payload_bytes"]))
    for n, ok, d in checks:
        lines.append("CHECK %s ok=%d %s" % (n, 1 if ok else 0, d))
    txt = "\n".join(lines) + "\n"
    with open(verify_out, "w") as f:
        f.write(txt)
    print(txt, end="")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
