#!/usr/bin/env python3
"""§5.2 gate: `branch(node, k)` is the EXACT top-k, never an approximation.

    usage: branch_topk_exact.py FULL.jsonl K5.jsonl

FULL is `xsa branches ... -k 256 --jsonl` (more than the node has children, so
it is the whole enumeration) and K5 the same context at `-k 5`. The check
sorts the FULL histogram independently (count descending, byte ascending) and
requires the k=5 answer to be its first five pairs, and requires
`other = width - eof - sum(kept)` - i.e. the list is TRUNCATED, and the
remainder is reported as a count rather than being silently dropped or
estimated.
"""
import json
import sys


def main():
    full = json.loads(open(sys.argv[1]).read().strip())
    k5 = json.loads(open(sys.argv[2]).read().strip())
    ordered = sorted(full['branches'], key=lambda x: (-x['count'], x['byte']))
    true5 = [(b['byte'], b['count']) for b in ordered[:5]]
    got5 = [(b['byte'], b['count']) for b in k5['branches']]
    kept = sum(c for _, c in got5)
    print('TOPK width=%d eof=%d children=%d kept=%d other=%d'
          % (full['width'], full['eof'], len(full['branches']), kept, k5['other']))
    print('TOPK true_top5 = %s' % (true5,))
    print('TOPK k5_output = %s' % (got5,))
    ok = (true5 == got5
          and k5['other'] == full['width'] - full['eof'] - kept
          and k5['l'] == full['l'] and k5['r'] == full['r'])
    print(('PASS ' if ok else 'FAIL ')
          + '§5.2: k=5 equals the true top-5 of the full enumeration (a truncation, not an estimate)')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
