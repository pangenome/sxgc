#!/usr/bin/env python3
"""Fresh private integration test on the small recursive fixture (no journal edits)."""
import argparse
import json
import os
from pathlib import Path
import shlex
import struct
import subprocess

from bridge import sha256


# The builder calls vocab after rank: park just that column until requested.
# Recursive whole-ID parses always use the real binary. Never reuse this
# private test journal as a production typed naming receipt.
SHIM = '''#!/bin/sh
set -eu
case "$1" in
  ids) exec "$TT_NATIVE" "$@" ;;
  vocab) test "$2" = "$TT_RAW"; mv "$TT_STASH/vocab" "$3/vocab" ;;
  "$TT_RAW") python3 -B "$TT_BRIDGE" "$TT_BINARY" "$1" "$TT_STASH" --leaf-bytes 1024
    for f in parse.u64 phrases.ref histogram; do mv "$TT_STASH/$f" "$2/$f"; done ;;
  *) echo "unexpected pfp_parse call: $*" >&2; exit 1 ;;
esac
'''


def gate(xsa, binary, raw, root):
    n = raw.stat().st_size
    if not 0 < n <= 1 << 20:
        raise ValueError('tiny integration fixtures only')
    root.mkdir()
    env = dict(os.environ, XDG_CACHE_HOME=str(root/'cache'))
    env.pop('XSA_PFP_TOOLS', None)
    commands = []

    def run(args):
        cmd = list(map(str, args))
        p = subprocess.run(cmd, env=env, check=True, capture_output=True, text=True)
        commands.append(dict(command=shlex.join(cmd), exit=p.returncode))
        return p

    info = json.loads(run([xsa, 'version', '--json']).stdout)
    (root/'seps.bin').write_bytes(struct.pack('<4sIII4QIQ', b'XSEP', 1, 0, 1, 1, n, 1, 0, 0, 0))

    def build(arm):
        scratch = root/(arm+'-scratch')
        scratch.mkdir()
        p = run([xsa, 'build', '--pfp', raw, '--docs-map', root, '-o', root/arm,
                 '-T', scratch, '-j', 4, '-m', '256M', '-v'])
        (root/(arm+'.log')).write_text(p.stderr)
        return [line for line in p.stderr.splitlines() if line.startswith(('PFP_LIFT_TIME', 'BUILD_DONE'))]

    baseline = build('baseline')
    cached = root/'cache/xsa'/info['bundle']
    tools = root/'tools'
    tools.mkdir()
    for member in cached.iterdir():
        if member.name != 'pfp_parse':
            (tools/member.name).symlink_to(member)
    shim = tools/'pfp_parse'
    shim.write_text(SHIM)
    shim.chmod(0o700)
    overrides = dict(XSA_PFP_TOOLS=str(tools), TT_NATIVE=str(cached/'pfp_parse'), TT_RAW=str(raw),
                     TT_BRIDGE=str(Path(__file__).with_name('bridge.py').resolve()), TT_BINARY=str(binary),
                     TT_STASH=str(root/'bridge'))
    env.update(overrides)
    projected = build('typed')
    if not any(line.startswith('PFP_LIFT_TIME') for line in projected):
        raise ValueError('fixture did not exercise recursive lift')
    run(['cmp', root/'baseline', root/'typed'])
    return dict(commands=commands, XDG_CACHE_HOME=env['XDG_CACHE_HOME'], typed_environment=overrides,
                xsa_version=info, raw_bytes=n, raw_sha256=sha256(raw), baseline_log=baseline,
                typed_log=projected, container_bytes=(root/'typed').stat().st_size,
                baseline_sha256=sha256(root/'baseline'), typed_sha256=sha256(root/'typed'))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ('xsa', 'binary', 'raw', 'fresh_root'):
        p.add_argument(arg, type=Path)
    a = p.parse_args()
    print(json.dumps(gate(a.xsa.resolve(), a.binary.resolve(), a.raw.resolve(), a.fresh_root.resolve()), indent=2))
