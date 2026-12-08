"""Plant literal content-word n-grams in the study's synthetic stream (no corpus)."""
from pathlib import Path
import random

BASE, TAIL = 2_500_000, 65_536
rng = random.Random(47191)
words = '''bay oak ore ash elm fir hay ice jet mud wax dew pea tea fox sea arc
lake reef pine dawn dusk moss silk sand rock rain wind wood coal gold mint reed
river maple shale coast amber peach chalk birch marsh coral pearl cedar quartz
summit valley meadow canyon copper basalt glacier prairie granite archive lantern
orchard chimney diagram circuit compass journal library transit borough cabinet
mountain hospital district vineyard fragment triangle boundary platform document
committee peninsula telescope blueprint satellite limestone sanctuary waterfall
navigation lighthouse expedition microscope foundation observatory manuscript
instrument collection watershed thermometer cartography chronometer archaeology
constellation conservation encyclopedia architecture precipitation'''.split()
used = []


def phrase(k):
    for _ in range(200_000):
        p = ' '.join(rng.choices(words, k=2 if k < 16 else rng.choice([2, 3]))).encode()
        if len(p) == k and not any(p in x or x in p for x in used):
            used.append(p)
            return p
    raise ValueError(k)


text = bytearray(Path('source.bin').read_bytes())
assert len(text) == BASE + TAIL
# A full-limit benchmark must actually retrieve twelve offsets. Spread 16
# copies of each query through the base, keeping the live tail independent.
sweep = [phrase(k) for k in (8, 16, 20, 28, 32) for _ in range(32)]
starts = rng.sample(range(64, BASE - 64, 64), len(sweep)*16)
with open('sweep.txt', 'w') as f:
    for p in sweep:
        for j in range(16):
            off = starts.pop()
            text[off-1:off+len(p)+1] = b' ' + p + b' '
            if j == 0:
                print(off, len(p), file=f)

# Match the measured 95-term bucket totals and quantiles, not a claimed
# reconstruction of the private consumer terms or their locations.
lens = ([11, 12, 13, 14, 15]*4 + [13, 14, 15, 15] +
        [16, 17, 18, 19]*5 + [20]*18 + [21, 22, 23]*8 + [24, 25, 26, 27, 28, 25, 26, 27, 28])
assert len(lens) == 95 and sorted(lens)[47] == 20 and sorted(lens)[85] == 23
pool = [phrase(k) for k in lens*3]
slots = (pool*8)[:TAIL//32]
rng.shuffle(slots)
with open('facts.txt', 'w') as f:
    for i, p in enumerate(slots):
        start = BASE + 32*i
        end = start+32 - 4*rng.randrange(1+min(4, (31-len(p))//4))
        text[start] = text[end-len(p)-1] = 32
        text[end-len(p):end] = p
        if end < start+32:
            text[end] = 32
        print(end-len(p), len(p), file=f)
Path('session.bin').write_bytes(text)
print(f'fixture: {len(sweep)} distinct full-limit terms x16 base occurrences, '
      f'{len(slots)} planted tail facts from {len(pool)} phrases; offsets 0-based from session start')
