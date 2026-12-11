#!/usr/bin/env python3
"""Public range scanner vs single-chain product, with rare/long/multidoc runs."""
import os
import random
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

xsa = Path(sys.argv[1]).resolve()
rng = random.Random(20261210)
# A rare code can cross many m13 sample gaps; repeated blocks create runs
# of length >1 with an interior LCP distinct from their head LCP.
block = bytes(rng.choices(b'ACGTZ', weights=[100, 100, 100, 100, 1], k=97000))
text = block + b'T' * 251 + block[400:81000] + block[:57000]
with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    (root/'raw').write_bytes(text)
    cuts = [0, 7, 113, 136, 32000, 97109, len(text)-333]
    (root/'seps.bin').write_bytes(struct.pack('<4sIII4Q', b'XSEP', 1, 0, 1, len(cuts), len(text), len(cuts), 0)
                                 + struct.pack('<7I', *(v-p for v,p in zip(cuts, [0,*cuts])))
                                 + struct.pack('<7Q', *cuts))
    def build(arm, flags, ok=True, env=None):
        p = subprocess.run([xsa, 'build', '--pfp', root/'raw', '--docs-map', root, '-j', '2', '-m', '256M',
                            '-T', root/f'scratch.{arm}', '-o', root/arm, '-v', *flags],
                           env={**os.environ, **(env or {})}, capture_output=True, timeout=90)
        assert (p.returncode == 0) == ok, p.stderr.decode()
        if not ok:
            assert not (root/arm).exists()
        return p.stderr
    build('single', [])
    reference = (root/'single').read_bytes()
    for k in (2, 3, 4):
        log = build(str(k), ['--scanners', str(k)])
        assert f'XSA_RANGE_FINISH scanners={k} '.encode() in log, log
        assert f'XSA_ASSEMBLE groups={k} '.encode() in log, log
        journal, = (root/f'scratch.{k}').glob('.xsa-pfp-*/checkpoint.journal')
        shape, = [s for s in journal.read_text().splitlines() if s.startswith('XSA_SHAPE site=chi ')]
        assert 'grant=268435456' in shape and 'margin=16777216' in shape, shape
        assert (root/str(k)).read_bytes() == reference, k
        assert not list((root/f'scratch.{k}').rglob('scan-ranges'))
    # This flag is rejected by the scanner finisher after the producer has
    # exited successfully. Reissue without the diagnostic: the finished row
    # spools, not a second row producer, must feed the container.
    build('row-resume', ['--scanners', '2'], False, {'XSA_FINISH_CHI_DUMP': '1'})
    log = build('row-resume', ['--scanners', '2'])
    assert b'RESUME_ADOPT stage=rows ' in log and b'PFP_CHILD_USAGE stage=pfp_rows ' not in log, log
    assert (root/'row-resume').read_bytes() == reference
    # A forced off-grid/in-run cut must never publish. Retrying the SAME
    # scratch refuses the orphan spool rather than silently rebuilding it.
    build('retry', ['--scanners', '2'], False, {'XSA_PFP_CUT_INSIDE_RUN': '1'})
    log = build('retry', ['--scanners', '2'], False)
    assert b'stage=rows field=no_receipt path=' in log, log
    build('retry', ['--scanners', '2', '--no-resume'])
    assert (root/'retry').read_bytes() == reference
    for arm, flags in [('single10', []), ('ranges10', ['--scanners', '3'])]:
        build(arm, flags, env={'XSA_SA_STRIDE': '10'})
    assert (root/'single10').read_bytes() == (root/'ranges10').read_bytes()
    for flags in (['--scanners', '0'], ['--scanners', '2', '--consumers', '1'],
                  ['--scanners', '2', '--shards', '2']):
        assert b'--scanners' in build('refused', flags, False)
print('range-finish: 2/3/4 scanners matched the single-chain container; invalid schedules refused')
