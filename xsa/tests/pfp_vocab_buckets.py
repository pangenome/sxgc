#!/usr/bin/env python3
"""Exercise both axes, a word spanning windows, and the terminal-overlap seam."""
from pathlib import Path
import os
import random
import struct
import subprocess
import sys
import tempfile
from pfp_parse import pack_ids, pack_type


def u64(xs):
    return b''.join(struct.pack('<Q', x) for x in xs)


def check(parse):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # Synthetic parser columns. The first two starts name the same word;
        # the last nonterminal's overlap reaches EOF but MUST NOT be omitted.
        width = [1, 1, 11, 5_500_000, 3, 8]
        raw = b'x' * 13 + (b'ab\x00cd' * 1_100_000) + b'zzZ' + b'terminal'
        assert len(raw) == sum(width)
        (root/'raw').write_bytes(raw)
        words, position = [], 0
        for stride in width:
            end = position + stride
            words.append((raw[position:end+(0 if end == len(raw) else 8)], end == len(raw)))
            position = end
        lexical = sorted(set(words))
        ids = [lexical.index(w) for w in words]
        refs = []
        for w in lexical:
            j = words.index(w)
            refs.extend((sum(width[:j]), width[j], words.count(w)))
        terminal = max(i for i, (st, w, _) in enumerate(
            ((refs[3*i], refs[3*i+1], refs[3*i+2]) for i in range(len(lexical)))) if st + w == len(raw))
        meta = pack_type(len(lexical), len(ids), len(raw), terminal,
                         [refs[3*i+1] for i in range(len(lexical))],
                         [refs[3*i+2] for i in range(len(lexical))])
        (root/'typemeta').write_bytes(meta)
        (root/'parse.u64').write_bytes(pack_ids(ids))
        offsets = [8*(len(lexical)+1)]
        for word, _ in lexical:
            offsets.append(offsets[-1]+len(word))
        expected = u64(offsets) + b''.join(word for word, _ in lexical)
        workers = '4' if len(os.sched_getaffinity(0)) >= 4 else '2'
        for mode in ('vocab', 'vocab-buckets'):
            for tail in ([str(4<<20)], [str(4<<20), workers]):
                result = subprocess.run([parse, mode, root/'raw', root, *tail], capture_output=True, check=True)
                assert (root/'vocab').read_bytes() == expected
                (root/'vocab').unlink()
                shape, = [line for line in result.stderr.splitlines() if line.startswith(b'XSA_SHAPE site=vocab ')]
                fields = dict(part.split(b'=') for part in shape.split()[1:])
                assert int(fields[b'footprint']) == len(meta) + len(expected)
                assert int(fields[b'sequential_footprint']) > int(fields[b'footprint'])
                if mode == 'vocab':
                    assert fields[b'choice'] == b'resident' and fields[b'reason'] == b'sequential_footprint_exceeds_resident'
                    detail, = [line for line in result.stderr.splitlines() if line.startswith(b'PFP_VOCAB_GATHER ')]
                    fields = dict(part.split(b'=') for part in detail.split()[1:])
                    assert fields[b'workers'] == (workers.encode() if len(tail) == 2 else b'1')
                else:
                    assert fields[b'reason'] == b'forced_buckets'
                    detail, = [line for line in result.stderr.splitlines() if line.startswith(b'PFP_VOCAB_BUCKETS ')]
                    fields = dict(part.split(b'=') for part in detail.split()[1:])
                    assert int(fields[b'source_ranges']) > 1 and int(fields[b'target_ranges']) == 3
                    assert int(fields[b'fragments']) > len(lexical)
                    if len(tail) == 2:
                        assert int(fields[b'groups']) > 1
        assert sorted(p.name for p in root.iterdir()) == ['parse.u64', 'raw', 'typemeta']
        # Refuse malformed representative geometry (zero stride), even with valid totals.
        # Rebuild via pack_type with one zero stride.
        good_meta = meta
        terminal = max(i for i in range(len(lexical)) if refs[3*i] + refs[3*i+1] == len(raw))
        (root/'typemeta').write_bytes(pack_type(len(lexical), len(ids), len(raw), terminal,
                                               [0 if i == ids[2] else refs[3*i+1] for i in range(len(lexical))],
                                               [refs[3*i+2] for i in range(len(lexical))]))
        for mode in ('vocab', 'vocab-buckets'):
            failed = subprocess.run([parse,mode,root/'raw',root,str(4<<20),workers], capture_output=True)
            assert failed.returncode and b'vocab reference' in failed.stderr
            if (root/'vocab').exists(): (root/'vocab').unlink()
        (root/'typemeta').write_bytes(good_meta)
        # Refuse a packed tape ID outside the typemeta alphabet in both writers
        # and both worker widths (single-threaded and chunk-parallel).
        good_ids = (root/'parse.u64').read_bytes()
        bad = bytearray(good_ids)
        bad[64] = len(lexical)  # width(k-1)=1; value k is outside [0,k)
        (root/'parse.u64').write_bytes(bytes(bad))
        for mode in ('vocab', 'vocab-buckets'):
            for w in ('1', workers):
                failed = subprocess.run([parse,mode,root/'raw',root,str(4<<20),w], capture_output=True)
                assert failed.returncode and b'vocab parse ID' in failed.stderr
                if (root/'vocab').exists(): (root/'vocab').unlink()
        (root/'parse.u64').write_bytes(good_ids)


def check_many(parse):
    """A many-type fixture spans several put/get buffer flushes and both the
    single-target direct mapping and the multi-target spool merge."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        k, width = 100_000, 20
        n = k * width
        raw = random.Random(17).randbytes(n)
        (root/'raw').write_bytes(raw)
        ids = list(range(k))
        terminal = k - 1
        (root/'typemeta').write_bytes(pack_type(k, k, n, terminal, [width]*k, [1]*k))
        (root/'parse.u64').write_bytes(pack_ids(ids))
        header = 8 * (k + 1)
        offsets = [header]
        for i in range(k):
            offsets.append(offsets[-1] + width + (0 if i == terminal else 8))
        payload = b''.join(raw[i*width:min(n, i*width + width + (0 if i == terminal else 8))]
                           for i in range(k))
        expected = u64(offsets) + payload
        workers = '4' if len(os.sched_getaffinity(0)) >= 4 else '2'
        for memory, targets in ((4 << 20, 2), (8 << 20, 1), (64 << 20, 1)):
            result = subprocess.run([parse, 'vocab-buckets', root/'raw', root,
                                     str(memory), workers], capture_output=True, check=True)
            assert (root/'vocab').read_bytes() == expected
            (root/'vocab').unlink()
            detail, = [line for line in result.stderr.splitlines()
                       if line.startswith(b'PFP_VOCAB_BUCKETS ')]
            fields = dict(part.split(b'=') for part in detail.split()[1:])
            assert int(fields[b'target_ranges']) == targets, fields
            assert (int(fields[b'payload_spool']) > 0) == (targets > 1), fields
            if targets > 1:
                assert int(fields[b'payload_spool']) > 0
            if memory == 64 << 20:
                # A grant larger than the corpus still gives the one target
                # window one source range per worker, not one serial group.
                assert int(fields[b'source_ranges']) == int(workers), fields
                assert int(fields[b'groups']) == int(workers), fields
        assert sorted(p.name for p in root.iterdir()) == ['parse.u64', 'raw', 'typemeta']


def check_duplicates(parse):
    """Repeated IDs across parallel chunks exercise first-occurrence claims and
    the post-pass seen count; the one-target bucket writer must use the whole
    team even when the corpus is smaller than its grant."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        k, width, m = 1_000, 16, 100_000
        block = random.Random(23).randbytes(width)
        raw = block * m
        terminal = k - 1
        ids = [(j * 7) % terminal for j in range(m - 1)] + [terminal]
        counts = [ids.count(i) for i in range(k)]
        (root/'raw').write_bytes(raw)
        (root/'typemeta').write_bytes(pack_type(k, m, len(raw), terminal,
                                               [width] * k, counts))
        (root/'parse.u64').write_bytes(pack_ids(ids, k))
        word = block + block[:8]
        header = 8 * (k + 1)
        offsets = [header]
        for i in range(k):
            offsets.append(offsets[-1] + (width if i == terminal else width + 8))
        payload = b''.join(block if i == terminal else word for i in range(k))
        expected = u64(offsets) + payload
        workers = '4' if len(os.sched_getaffinity(0)) >= 4 else '2'
        for mode, memory, targets in (('vocab', 8 << 20, 1), ('vocab-buckets', 64 << 20, 1)):
            result = subprocess.run([parse, mode, root/'raw', root, str(memory), workers],
                                    capture_output=True, check=True)
            assert (root/'vocab').read_bytes() == expected
            (root/'vocab').unlink()
            if mode == 'vocab-buckets':
                detail, = [line for line in result.stderr.splitlines()
                           if line.startswith(b'PFP_VOCAB_BUCKETS ')]
                fields = dict(part.split(b'=') for part in detail.split()[1:])
                assert int(fields[b'source_ranges']) == int(workers), fields
                assert int(fields[b'groups']) == int(workers), fields
                assert int(fields[b'target_ranges']) == targets, fields
        assert sorted(p.name for p in root.iterdir()) == ['parse.u64', 'raw', 'typemeta']


if __name__ == '__main__':
    check(str(Path(sys.argv[1]).resolve()))
    check_many(str(Path(sys.argv[1]).resolve()))
    check_duplicates(str(Path(sys.argv[1]).resolve()))
    print('vocab-buckets: full words, overlap, duplicates, range splits, buffer flushes and refusal passed')
