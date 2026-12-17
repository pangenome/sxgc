#!/usr/bin/env python3
"""Deleting the public link must not replay vocab (including on legal delimiter paths)."""
import hashlib
import json
import os
import random
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

xsa = Path(sys.argv[1]).resolve()
assert sys.argv[2:] in ([], ['--naming=typed'])
typed = bool(sys.argv[2:])
naming = ['--naming=typed', '--typed-scratch', '256M'] if typed else []
workers = str(min(4, len(os.sched_getaffinity(0))))
with tempfile.TemporaryDirectory(prefix='pfp;"resume%-') as tmp:
    root = Path(tmp)
    raw, out = root/'raw', root/'out'
    raw.write_bytes(b'banana bandana\0\n' * 120)
    (root/'seps.bin').write_bytes(struct.pack('<4sIII4QIQ', b'XSEP', 1, 0, 1, 1, raw.stat().st_size, 1, 0, 0, 0))
    cmd = [xsa, 'build', '--pfp', raw, '--docs-map', root, '-o', out, '-j', workers, '-m', '256M', '-v', *naming]
    def build(ok=True):
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        assert (p.returncode == 0) == ok, p.stderr
        return p.stderr
    first = build()
    assert 'PFP_VOCAB k=' in first
    if typed:
        assert all(first.count(f'build --pfp: typed {stage} ') == 1 for stage in ('scan', 'name', 'types', 'tape', 'vocab'))
        assert 'PFP_VOCAB_GATHER' not in first
    sha = hashlib.sha256(out.read_bytes()).digest()
    out.unlink()
    again = build()
    assert 'build --pfp: typed' not in again and 'PFP_VOCAB_GATHER' not in again
    assert 'PFP_VOCAB k=' not in again, 'second vocab invocation: '+again
    assert [line.split()[1] for line in again.splitlines() if line.startswith('RESUME_ADOPT ')] == [
        'stage=parse', 'stage=rank', 'stage=vocab', 'stage=emit'], again
    unit = 'rows+emit' if typed else 'range-fragment'
    assert f'RESUME_UNIT stage=emit unit={unit}' in again and 'BUILD_DONE' in again
    assert hashlib.sha256(out.read_bytes()).digest() == sha
    journal, = root.glob('.xsa-pfp-*/checkpoint.journal')
    original = journal.read_text()
    out.unlink()
    # A visibly present but malformed last receipt may not fall back to an
    # older valid one. Nor may an apparently valid row omit a required input.
    with journal.open('a') as f:
        f.write('PFP_STAGE\tvocab\tk=1\ttruncated')
    assert 'stage=vocab field=unreadable_receipt' in build(False)
    lines = original.splitlines(keepends=True)
    i = next(i for i, l in enumerate(lines) if l.startswith('PFP_STAGE\tvocab\t'))
    fields = lines[i].split('\t')
    fields[3] = fields[3].split(';')[0]
    lines[i] = '\t'.join(fields)
    journal.write_text(''.join(lines))
    assert 'stage=vocab field=input_unrecorded' in build(False)
    if typed:
        # A typed parse owns vocab; a writer switch in that receipt is not
        # permission to silently recreate/bless a different proof.
        lines = original.splitlines(keepends=True)
        fields = lines[i].split('\t')
        fields[2] += ';writer=buckets'
        lines[i] = '\t'.join(fields)
        journal.write_text(''.join(lines))
        assert 'stage=vocab field=writer' in build(False)
    journal.write_text(original + 'PFP_BEGIN\trows+emit\n')
    assert 'field=durable_container_prefix_missing' in build(False)
    assert not out.exists()
print('pfp resume: delimiter path adopted without a second vocab invocation; missing proofs refused')

# Stop before the outer lift, after the inner lift/leaf have committed. No
# signals, timing races, or stage outputs fabricated by the test.
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    text = (''.join(random.Random(9).choices('ABC', k=8192)) * 24).encode()
    raw, out = root/'raw', root/'index'
    raw.write_bytes(text)
    (root/'seps.bin').write_bytes(struct.pack('<4sIII4QIQ', b'XSEP', 1, 0, 1, 1, len(text), 1, 0, 0, 0))
    # The first build above populated the binary's verified cache.
    bundle = json.loads(subprocess.check_output([xsa, 'version', '--json']))['bundle']
    cached = Path(os.getenv('XDG_CACHE_HOME', Path.home()/'.cache'))/'xsa'/bundle
    tools = root/'tools'
    tools.mkdir()
    for tool in ('pfp_parse', 'stream_rank', 'typed_tape'):
        (tools/tool).symlink_to(cached/tool)
    lift = tools/'pfp_lift'
    lift.write_text('#!/bin/sh\ncase "$3" in */columns/inverse) exit 31;; esac\nexec "$REAL_LIFT" "$@"\n')
    lift.chmod(0o700)
    cmd = [xsa, 'build', '--pfp', raw, '--docs-map', root, '-o', out, '-j', workers, '-m', '256M', '-v', *naming]
    failed = subprocess.run(cmd, capture_output=True, text=True, timeout=120,
                            env=dict(os.environ, XSA_PFP_TOOLS=str(tools), REAL_LIFT=str(cached/'pfp_lift')))
    assert failed.returncode and 'exited 31' in failed.stderr and not out.exists(), failed.stderr
    journal, = root.glob('.xsa-pfp-*/checkpoint.journal')
    before = journal.read_text()
    for stage in ('id-parse.1', 'id-parse.2', 'leaf.3', 'lift.2', 'rank.2'):
        assert f'PFP_STAGE\t{stage}\t' in before, before
    assert 'PFP_STAGE\tlift.1\t' not in before
    if typed:
        # Parked vocab is a parse output even before its ordinary vocab
        # receipt exists. A damaged copy cannot be blessed on reissue.
        vocab = journal.parent/'columns/vocab'
        saved = vocab.read_bytes()
        vocab.write_bytes(bytes([saved[0]^1])+saved[1:])
        bad = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        assert bad.returncode and 'stage=parse field=output_sha256' in bad.stderr and str(vocab) in bad.stderr
        vocab.write_bytes(saved)
        # Lowering just the typed grant on resume must not loan the parked
        # vocab's bytes to the unchanged recursive rank scheduler.
        small = cmd.copy()
        small[small.index('--typed-scratch')+1] = '1K'
        refused = subprocess.run(small, capture_output=True, text=True, timeout=120)
        assert refused.returncode and 'typed naming downstream does not fit' in refused.stderr
    log = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=120).stderr
    assert 'build --pfp: typed ' not in log
    assert all(f'RESUME_ADOPT stage={s} ' in log for s in ('parse', 'id-parse.1', 'rank.2')), log
    assert log.count('PFP_LIFT_TIME ') == 1 and 'PFP_LEAF level=' not in log, log
    assert 'PFP_STAGE\tlift.1\t' in journal.read_text()
    assert hashlib.sha256(out.read_bytes()).hexdigest() == '25582b709f03a9595c943a614bc259157d821c5ef4ef212018b949a8e27460af'
print('recursive resume: journaled inner lift and leaf retained; only outer lift executed on restart')

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    raw, out = root/'document', root/'index'
    raw.write_bytes(b'one document')
    cmd = [xsa, 'build', '--input', raw, '-o', out, '-j', workers, '-v']
    subprocess.run(cmd, capture_output=True, check=True, timeout=120)
    out.unlink()
    log = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=120).stderr
    assert 'RESUME_ADOPT stage=dataset ' in log and 'DATASET dir=' not in log, log
