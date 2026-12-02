#!/usr/bin/env python3
"""Public build, one ordered scanner: a repeat-rich yeast-alphabet fixture."""
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile

xsa = Path(sys.argv[1]).resolve()
rng = random.Random(9037)
chrom = bytes(rng.choices(b'ACGT', k=110000))
# Large copy blocks plus many unique, unsupported interior contexts.
text = chrom + chrom[1300:90000] + b'A'*93000 + chrom[:70000]
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root/'raw').write_bytes(text)
    cuts = [0, 6173, len(chrom), len(chrom)+15000, len(text)-5251]
    (root/'seps.bin').write_bytes(struct.pack('<4sIII4Q', b'XSEP', 1, 0, 1, len(cuts), len(text), len(cuts), 0)
                                  + struct.pack('<5I', *(c-p for c,p in zip(cuts,[0,*cuts]))) + struct.pack('<5Q', *cuts))
    for c in (1,2,4):
        arm = root/f'c{c}'
        cmd = [xsa, 'build','--pfp',root/'raw','--docs-map',root,'-T',arm,'-o',root/f'out.{c}',
               '-j','2','-m','256M','-v','--consumers',str(c)]
        p = subprocess.run(cmd, capture_output=True, timeout=60)
        assert p.returncode == 0, p.stderr
        if c != 1:
            assert f'XSA_RUN_ENCODERS consumers={c} '.encode() in p.stderr
            assert (root/f'out.{c}').read_bytes() == (root/'out.1').read_bytes()
print('run encoders: repeat-rich ACGT document build matched at C=1,2,4')
