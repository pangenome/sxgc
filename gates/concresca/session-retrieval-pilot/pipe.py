"""One generated ASCII phrase per synchronous pipe RTT (NOT a product codec)."""
import csv
from pathlib import Path
import random
import subprocess as sp
import sys
from time import perf_counter_ns

text = Path('session.bin').read_bytes()


def terms(name):
    return [tuple(map(int, line.split())) for line in Path(name+'.txt').read_text().splitlines()]


rng = random.Random(491)
solo = terms('sweep')*8
rng.shuffle(solo)
facts = terms('facts')
unique = {text[pos:pos+k]: (pos, k) for pos, k in facts}
assert len(unique) == 285
groups = [('full12', [t]) for t in solo]
groups += [('question', rng.sample(list(unique.values()), 8)) for _ in range(128)]
# Saturated upper bracket: eight DISTINCT 32-byte terms x twelve real positions.
long_terms = [t for t in terms('sweep') if t[1]==32]
groups += [('saturated', rng.sample(long_terms, 8)) for _ in range(128)]
records, questions = [], []
with sp.Popen(['taskset', '-c', '32', sys.argv[1], 'term-pipe'], stdin=sp.PIPE, stdout=sp.PIPE) as p:
    try:
        assert p.stdout.readline() == b'READY\n'
        for group, (kind, g) in enumerate(groups):
            # Preselected terms: charge framing, not selection/extraction or the scan.
            requests = [text[pos:pos+k] for pos, k in g]
            group_replies = []
            t0 = perf_counter_ns()
            for q in requests:
                t = perf_counter_ns()
                p.stdin.write(q+b'\n'); p.stdin.flush()
                line = p.stdout.readline()
                rx = perf_counter_ns()
                lo, hi, count, *positions = map(int, line.split())
                group_replies.append(((rx-t)/1000, lo, hi, count, positions))
            group_us = (perf_counter_ns()-t0)/1000
            if len(g)==8:
                questions.append((kind, group, group_us, sum(len(r[-1]) for r in group_replies)))
            for (pos, k), reply in zip(g, group_replies):
                records.append((kind, group, pos, k, *reply))
        p.stdin.close(); assert p.wait(timeout=10)==0
    finally:
        if p.poll() is None:
            p.kill()

with open('pipe.csv','w') as f:
    w = csv.writer(f); w.writerow('kind id source_pos k rtt_us lo hi count got absolute_positions phrase_hex'.split())
    for kind, group, pos, k, us, lo, hi, count, positions in records:
        q = text[pos:pos+k]
        hits = set(); start=0
        while (hit := text.find(q, start)) != -1:
            hits.add(hit); start=hit+1
        assert len(hits)==count==hi-lo
        assert len(set(positions))==len(positions)==min(12, count) and set(positions)<=hits
        assert kind=='question' or len(positions)==12
        w.writerow((kind, group, pos, k, f'{us:.3f}', lo, hi, count, len(positions), ';'.join(map(str, positions)), q.hex()))
with open('pipe-questions.csv','w') as f:
    w = csv.writer(f); w.writerow(('kind','id','us','positions'))
    w.writerows((kind, gid, f'{us:.3f}', n) for kind, gid, us, n in questions)
print(f'pipe PASS {len(records)} phrase replies byte-scanned, {len(questions)} timed 8-request questions')
