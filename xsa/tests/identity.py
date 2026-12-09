#!/usr/bin/env python3
"""Public CLI identity gates. Add --pin-inputs DIR and --rebuild for release qualification."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('xsa', type=Path)
parser.add_argument('--pin-inputs', type=Path, help='100 MB pin directory containing raw and map/')
parser.add_argument('--rebuild', action='store_true', help='compile independently in a fresh target directory')
args = parser.parse_args()
xsa = args.xsa.resolve()


def run(argv, *, ok=True, cwd=ROOT/'xsa', extra=None, seconds=90):
    p = subprocess.run(argv, cwd=cwd, env={**env, **(extra or {})}, capture_output=True, timeout=seconds)
    assert (p.returncode == 0) == ok, (argv, p.returncode, p.stdout[-2000:], p.stderr[-4000:])
    return p


def sha(data):
    return hashlib.sha256(data).hexdigest()


with tempfile.TemporaryDirectory(prefix='xsa-identity-') as tmp:
    d = Path(tmp)
    env = {k: v for k, v in os.environ.items() if not k.startswith('XSA_')}
    env['XDG_CACHE_HOME'] = str(d/'cache')
    version = json.loads(run([xsa, 'version', '--json']).stdout)
    assert version == json.loads(run([xsa, '--version', '--json']).stdout)
    for k in ('version', 'git', 'source_sha256', 'bundle', 'features', 'stage_hash_count'):
        assert k in version, k
    assert version['version'] and type(version['git']['dirty']) is bool
    assert re.fullmatch('[0-9a-f]{40,64}', version['git']['sha'])
    assert all(re.fullmatch('[0-9a-f]{64}', version[k]) for k in ('source_sha256', 'bundle'))
    expected = dict(naming='msd_radix', vocab='present', rows='file_backed', session='present',
                    consumers='present', resume='present', shards='present', plans='present')
    features = version['features']
    for k, v in expected.items():
        origin = 'stage_bytes:' if k in ('naming', 'vocab', 'rows', 'session') else 'launcher_source:'
        assert features[k]['value'] == v and features[k]['derived_from'].startswith(origin), features[k]

    bindir = d/'bin'
    bindir.mkdir()
    (bindir/'xsa').write_bytes(b'untouched')
    run([xsa, 'install', '--versioned', bindir])
    installed = bindir/('xsa-' + version['git']['sha'][:12])
    assert installed.read_bytes() == xsa.read_bytes()
    sidecar = installed.with_suffix('.manifest.sha256')
    manifest = sidecar.read_bytes()
    assert sha(manifest) == version['bundle']
    files = json.loads(manifest)['files']
    assert version['stage_hash_count'] == sum('/' not in name for name in files) > 0
    assert json.loads(run([installed, 'version', '--json']).stdout) == version
    assert b'no overwrite' in run([xsa, 'install', '--versioned', '--prefix', bindir], ok=False).stderr
    assert (bindir/'xsa').read_bytes() == b'untouched' and sidecar.read_bytes() == manifest
    print('PASS version fields; versioned executable and exact manifest; no overwrite')

    def patch(name, old, new):
        # Patch only the JSON in the executable. Do not alter stages, hashes or cache.
        binary = xsa.read_bytes()
        assert len(old) == len(new) and manifest.count(old) == binary.count(manifest) == 1
        path = d/name
        path.write_bytes(binary.replace(manifest, manifest.replace(old, new)))
        path.chmod(0o755)
        return path

    text = b'banana bandana\n'*160
    raw = d/'raw'
    raw.write_bytes(text)
    (d/'seps.bin').write_bytes(struct.pack('<4sIII4QIQ', b'XSEP', 1, 1, 64, 1, len(text), 1, 0, 0, 0))
    def build(name):
        return ['build', '--pfp', raw, '--docs-map', d, '-T', d/(name+'-scratch'), '-o', d/name, '-j', '1']

    embedded = version['source_sha256'].encode()
    bogus = b'0'*64
    stale = patch('stale', embedded, bogus)
    pair = b'embedded_source_sha256=' + bogus + b' checkout_source_sha256=' + embedded
    refused = run([stale, *build('refused')], ok=False).stderr
    assert b'XSA_IDENTITY' in refused and b'XSA_STALE_SOURCE_REFUSED ' + pair in refused, refused
    assert not (d/'refused-scratch').exists() and not (d/'refused').exists()
    for name, flags, extra in [('flag', ['--allow-stale-source'], {}), ('env', [], {'XSA_ALLOW_STALE_SOURCE': '1'})]:
        run([stale, *build(name), *flags], extra=extra)
        assert (d/name).read_bytes()[:4] == b'SXI2'
        journal, = (d/(name+'-scratch')).glob('*/checkpoint.journal')
        records = journal.read_bytes().splitlines()
        assert sum(line.startswith(b'XSA_IDENTITY ') for line in records) == 1
        assert b'XSA_STALE_ACCEPTED ' + pair in records
    print('PASS stale source refused before scratch; both opt-ins journal both digests and finish')

    for k in ('naming', 'vocab', 'rows'):
        # Select this feature's value only: present also occurs in other entries.
        part = manifest.split(f'"{k}": {{'.encode(), 1)[1].split(b'}', 1)[0]
        old = f'"{k}": {{'.encode() + part
        value = features[k]['value'].encode()
        new = old.replace(b'"value": "' + value + b'"', b'"value": "' + b'x'*len(value) + b'"')
        bad = patch('missing-'+k, old, new)
        msg = run([bad, *build('missing'), '--allow-stale-source'], ok=False).stderr
        assert b'this binary predates ' + k.encode() + b'=' + value in msg and b'XSA_IDENTITY' in msg
        assert not (d/'missing-scratch').exists()
    print('PASS each missing PFP capability refused by name, even with the override')

    if args.pin_inputs:
        inputs = args.pin_inputs.resolve()
        pin = run(['git', 'grep', '-h', '-oE', 'ee8d83b1[0-9a-f]{56}', '--',
                   'gates/receipts/pfp-scale/PINS.md'], cwd=ROOT).stdout.decode().strip()
        cmd = [xsa, 'build', '--pfp', inputs/'raw', '--docs-map', inputs/'map', '-T', d/'pin-scratch',
               '-o', d/'pin', '-m', '1G', '-j', '8', '-v']
        run(cmd, seconds=420)
        digest = sha((d/'pin').read_bytes())
        assert digest == pin, (digest, pin)
        print(f'PASS 100 MB: {(d/"pin").stat().st_size} bytes sha256={digest}')

    if args.rebuild:
        run(['cargo', 'build', '--release', '--offline', '--locked', '-j', '8', '--manifest-path', 'xsa/Cargo.toml'],
            cwd=ROOT, extra={'CARGO_TARGET_DIR': str(d/'target-χ')}, seconds=570)
        second = json.loads(run([d/'target-χ/release/xsa', 'version', '--json']).stdout)
        assert second == version, (second, version)
        print('PASS independent clean build: bundle=' + second['bundle'])
