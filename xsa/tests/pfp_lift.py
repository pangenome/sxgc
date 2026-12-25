"""ID-level qualification: real parse + top sort + lift vs direct and brute rank.

Usage: python3 -BE pfp_lift.py BUNDLE_DIR. No raw bytes or corpus row producer.
"""
from array import array
import os
from pathlib import Path
import random
import re
import struct
import sys
import tempfile
from unittest.mock import patch
from pfp_parse import (model, run, trigger, pack_ids, unpack_ids, pack_type,
                       unpack_type, pack_inv, unpack_inv, col_width, HEADER)

ROOM = 64 << 20


def u64(path):
    return unpack_inv(path.read_bytes())


def check(tools, values, *, vary=False, shared=False, refuse=False, parallel=False):
    assert sys.byteorder == 'little' and array('Q').itemsize == 8
    values = tuple(values); n = len(values)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory); p = root/'parent'; q = root/'child'; q.mkdir()
        k_lower = max(values) + 1
        p.write_bytes(pack_ids(values, k_lower))
        run([tools/'pfp_parse', 'ids', p, q, 1, ROOM, ROOM])
        tape, refs = model(values)
        owned = sum(s for _, s, _ in refs)
        k = len(refs)
        assert unpack_ids((q/'parse.u64').read_bytes()) == list(tape)
        terminal = max(i for i, (st, w, _) in enumerate(refs) if st + w == n)
        assert unpack_type((q/'typemeta').read_bytes()) == (
            k, len(tape), n, terminal, [w for _, w, _ in refs], [c for _, _, c in refs])
        assert struct.unpack('<5Q', (q/'census').read_bytes()) == (n, len(tape), len(refs), owned, max(values))
        run([tools/'stream_rank', 'inverse', q/'parse.u64', q/'inverse', 1, ROOM])
        run([tools/'stream_rank', 'inverse', p, root/'direct', 1, ROOM])
        direct = u64(root/'direct')
        if n <= 1000:
            assert [direct[j] for j in sorted(range(n),key=lambda j:values[j:])] == list(range(1,n+1))
        inv_bytes = HEADER + n * col_width(n)
        cap = 16*owned+inv_bytes

        def lift(name, workers, mem, bucketed=False):
            out = root/name
            with patch.dict(os.environ):
                if bucketed is None: os.environ.pop('XSA_PFP_LIFT_BUCKETS', None)
                else: os.environ['XSA_PFP_LIFT_BUCKETS'] = str(int(bucketed))
                log = run([tools/'pfp_lift', p, q, out, workers, mem, cap])
            shape, = [s for s in log.splitlines() if s.startswith(b'XSA_SHAPE site=lift ')]
            fields = dict(x.split(b'=') for x in shape.split()[1:])
            # The resident destination slab stores one U per ordinal (8L bytes),
            # independent of the packed inverse width.
            assert int(fields[b'footprint']) == 8 * n
            if bucketed is None:
                bucketed = 8 * n > mem - int(fields[b'margin'])
                assert fields[b'reason'] == (b'footprint_exceeds_grant' if bucketed else b'footprint_fits_grant')
            else:
                assert (b'reason=forced_buckets' if bucketed else b'reason=forced_resident') in shape
            assert (b'PFP_LIFT_BUCKETS ' in log) == bucketed
            assert u64(out) == direct
            counts = dict((k.decode(),int(v)) for k,v in re.findall(rb'([a-z_]+)=(\d+)',log))
            assert counts['counted'] == counts['routed'] == counts['ordered'] == owned
            assert counts['upper'] == len(tape) and counts['lower'] == counts['ranks'] == n
            assert counts['array_bound'] <= mem and counts['posting_bytes'] == 16*owned
            needed = (n + 511) // 512
            assert counts['slab_pages_needed'] == needed
            if bucketed:
                assert counts['slab_pages'] == 0 and counts['slab_complete'] == 0
                bucket_line, = [s for s in log.splitlines() if s.startswith(b'PFP_LIFT_BUCKETS ')]
                bfields = dict(x.split(b'=') for x in bucket_line.split()[1:])
                assert int(fields[b'sink_arrays']) == int(bfields[b'buffer_bytes']) + int(bfields[b'packed_bytes'])
            else:
                assert counts['slab_pages'] >= needed and counts['slab_complete'] == 1
                assert counts['slab_evictions'] == 0 and counts['slab_reloads'] == 0
            assert not (q/'lift.offsets').exists()
            return counts

        one = lift('result', 1, ROOM)
        bucketed = lift('bucketed', 1, ROOM, bucketed=True)
        assert (root/'bucketed').read_bytes() == (root/'result').read_bytes()
        assert bucketed['placement_bytes'] == n * col_width(n)
        if shared: assert one['shared_groups'] > 0, one
        if parallel and len(os.sched_getaffinity(0)) >= 2:
            width = min(4, len(os.sched_getaffinity(0)))
            # The complete resident slab scatters disjoint ranges in parallel;
            # output bytes and tie/merge semantics must match the serial slab.
            wide = lift('parallel-resident', width, ROOM)
            assert (root/'parallel-resident').read_bytes() == (root/'result').read_bytes()
            assert wide['shared_groups'] == one['shared_groups'] == bucketed['shared_groups']
            assert wide['slab_complete'] == 1 and wide['slab_evictions'] == 0 and wide['slab_reloads'] == 0
            assert wide['expand_lanes_max'] <= width
            if wide['ranges'] >= width:
                assert wide['expand_lanes_max'] == width and wide['expand_team_sum'] >= width
            # Forced destination buckets expand concurrently into disjoint
            # per-lane reservations; output bytes and tie/merge semantics match.
            wide_bucket = lift('parallel-bucketed', width, ROOM, bucketed=True)
            assert (root/'parallel-bucketed').read_bytes() == (root/'result').read_bytes()
            assert wide_bucket['expand_lanes_max'] <= width
            if wide_bucket['ranges'] >= width:
                assert wide_bucket['expand_lanes_max'] == width and wide_bucket['expand_team_sum'] >= width
            assert wide_bucket['shared_groups'] == one['shared_groups']
        if vary:
            # The cut scan overlaps by whole ID symbols (not bytes); compare
            # the actual alphabet, counts and text-order tape across the seam.
            team = min(4, len(os.sched_getaffinity(0)))
            parallel = root/'parallel-parse'; parallel.mkdir()
            run([tools/'pfp_parse', 'ids', p, parallel, team, ROOM, ROOM])
            for column in ('parse.u64', 'typemeta', 'census'):
                assert (parallel/column).read_bytes() == (q/column).read_bytes()
            more = lift('small', 1, 320<<10, bucketed=None)
            assert 'batch_slots' not in lift('auto-resident', 1, ROOM, bucketed=None)
            tight = lift('small-bucketed', 1, 320<<10, bucketed=True)
            assert tight['buckets'] > 1 and n % tight['block_slots']  # short final block
            assert (root/'small-bucketed').read_bytes() == (root/'small').read_bytes()
            assert more['ranges'] > one['ranges'] and one['shared_groups'] == more['shared_groups']
            # A forced resident slab that cannot complete refuses instead of
            # evicting and reloading pages on every collision.
            with patch.dict(os.environ):
                os.environ['XSA_PFP_LIFT_BUCKETS'] = '0'
                refused = run([tools/'pfp_lift', p, q, root/'incomplete', 1, 320<<10, cap], False)
            assert b'incomplete ID inverse scatter slab' in refused and not (root/'incomplete').exists()
            if len(os.sched_getaffinity(0)) >= 2:
                # The 192 KB tape fits two lanes' combined read grant, not one lane's share.
                parallel = lift('parallel', 2, 1<<20)
                assert parallel['lower_resident_bytes'] == HEADER + n * col_width(k_lower - 1)
            print(f"ranges {one['ranges']} -> {more['ranges']}; {owned} offsets counted/routed/ordered; {n} ranks identical")
        if refuse:
            def bad(mem, scratch):
                return run([tools/'pfp_lift', p, q, root/'absent', 1, mem, scratch], False)
            assert b'postings + lower inverse' in bad(ROOM,cap-1)
            assert b'budget' in bad(1024,cap)
            qi=u64(q/'inverse'); qi[0]=0; (q/'inverse').write_bytes(pack_inv(qi))
            assert b'upper rank' in bad(ROOM,cap)
            assert not (root/'absent').exists() and not (q/'lift.offsets').exists()


def main(tools):
    tr = next((0,)*7+(i,) for i in range(256) if trigger((0,)*7+(i,)))
    for n in [1,7,8,9]: check(tools,[256]*n)
    check(tools,[44]*135,refuse=True)  # every window, including overlapping and final hits
    check(tools,tr+tr,parallel=True)
    # Numeric order differs from LE byte order; no reserved ID or u32 truncation.
    wide = [0,1,255,256,65536,2**32,2**48+1,2**63-1]
    rng = random.Random(447)
    check(tools,[rng.choice(wide) for _ in range(611)])
    tail=(3,1,4,1,5,9,2,6)
    check(tools,sum((tr+(i,)+tail for i in range(1,18)),())*3+tr,shared=True,parallel=True)
    for _ in range(16): check(tools,[rng.randrange(4) for _ in range(rng.randint(23,390))])
    check(tools,[rng.randrange(1<<14) for _ in range(24000)],vary=True,parallel=True)  # crosses 8192-ID scan pages
    # Compact lower tapes (width 4/5) have fewer lower-tape cache pages than
    # the Scatter IdPages their occurrences need: 2*needed for lw=4 and
    # needed*8/5 for lw=5. Width 8 has equal counts. The slab must still cover
    # every ordinal and stay complete, with exact inverse output.
    width_rng = random.Random(6800)
    for shift, width in ((1<<16, 4), (1<<32, 5), (1<<48, 8)):
        values = [shift + width_rng.randrange(4) for _ in range(2048)]
        assert col_width(max(values)) == width
        lower_pages = (len(values)*width + 4095) // 4096
        needed = (len(values) + 511) // 512
        assert (needed > lower_pages) == (width < 8)
        check(tools, values, parallel=True)
    print('PASS overlapping integer names, full inverse lift, END, wide IDs, continuation ties, disjoint ranges, parallel expand, compact slab and refusal')


if __name__=='__main__': main(Path(sys.argv[1]).resolve())
