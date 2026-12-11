#!/usr/bin/env python3
"""Exercise both axes, a word spanning windows, and the terminal-overlap seam."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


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
        (root/'phrases.ref').write_bytes(u64(refs))
        (root/'parse.u64').write_bytes(u64(ids))
        offsets = [8*(len(lexical)+1)]
        for word, _ in lexical:
            offsets.append(offsets[-1]+len(word))
        expected = u64(offsets) + b''.join(word for word, _ in lexical)
        for mode in ('vocab', 'vocab-buckets'):
            tail = [str(4<<20)]  # neither the refs + output nor the two spools fit
            result = subprocess.run([parse, mode, root/'raw', root, *tail], capture_output=True, check=True)
            assert (root/'vocab').read_bytes() == expected
            (root/'vocab').unlink()
            shape, = [line for line in result.stderr.splitlines() if line.startswith(b'XSA_SHAPE site=vocab ')]
            fields = dict(part.split(b'=') for part in shape.split()[1:])
            assert int(fields[b'footprint']) == len(refs)*8 + len(expected)
            assert int(fields[b'sequential_footprint']) > int(fields[b'footprint'])
            if mode == 'vocab':
                assert fields[b'choice'] == b'resident' and fields[b'reason'] == b'sequential_footprint_exceeds_resident'
            else:
                assert fields[b'reason'] == b'forced_buckets'
                detail, = [line for line in result.stderr.splitlines() if line.startswith(b'PFP_VOCAB_BUCKETS ')]
                fields = dict(part.split(b'=') for part in detail.split()[1:])
                assert int(fields[b'source_ranges']) > 1 and int(fields[b'target_ranges']) == 3
                assert int(fields[b'fragments']) > len(lexical)
        assert sorted(p.name for p in root.iterdir()) == ['parse.u64', 'phrases.ref', 'raw']
        # Refuse malformed overlapping representatives, even with valid totals.
        refs[3*ids[2]] = 0
        (root/'phrases.ref').write_bytes(u64(refs))
        failed = subprocess.run([parse,'vocab-buckets',root/'raw',root,str(4<<20)], capture_output=True)
        assert failed.returncode and b'overlapping vocab representatives' in failed.stderr


if __name__ == '__main__':
    check(str(Path(sys.argv[1]).resolve()))
    print('vocab-buckets: full words, overlap, duplicates, range splits and refusal passed')
