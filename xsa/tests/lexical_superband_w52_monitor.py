#!/usr/bin/env python3
"""Sample a process tree's RSS/PSS/CPU and tag active phase/band per sample."""
import json, os, sys, time, signal
root_pid = int(sys.argv[1]); out_path = sys.argv[2]
interval = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0
CLK = os.sysconf(os.sysconf_names['SC_CLK_TCK'])
start = time.time()

def descendants(pid):
    children = {}
    for d in os.listdir('/proc'):
        if not d.isdigit(): continue
        try:
            with open(f'/proc/{d}/stat','rb') as f:
                data = f.read().decode('latin1')
            rp = data.rfind(')')
            rest = data[rp+2:].split()
            children.setdefault(int(rest[1]), []).append(int(d))
        except Exception:
            continue
    out, stack = [], [pid]
    while stack:
        p = stack.pop(); out.append(p); stack.extend(children.get(p, []))
    return out

def read_proc(pid):
    info = {'rss_kb': 0, 'pss_kb': 0, 'cpu': 0.0, 'cmd': ''}
    try:
        with open(f'/proc/{pid}/stat','rb') as f:
            data = f.read().decode('latin1')
        rp = data.rfind(')')
        rest = data[rp+2:].split()
        info['cpu'] = (int(rest[11]) + int(rest[12])) / CLK
    except Exception:
        return None
    try:
        with open(f'/proc/{pid}/cmdline','rb') as f:
            info['cmd'] = f.read().replace(b'\0', b' ').decode('latin1').strip()
    except Exception:
        pass
    try:
        with open(f'/proc/{pid}/status') as f:
            for line in f:
                if line.startswith('VmRSS:'):
                    info['rss_kb'] = int(line.split()[1]); break
    except Exception:
        pass
    try:
        with open(f'/proc/{pid}/smaps_rollup') as f:
            for line in f:
                if line.startswith('Pss:'):
                    info['pss_kb'] = int(line.split()[1]); break
    except Exception:
        info['pss_kb'] = info['rss_kb']
    return info

def phase_of(cmd):
    if 'emit-local' in cmd: return 'emit-local'
    if 'emit-global' in cmd: return 'emit-global'
    if 'select-all' in cmd: return 'select-all'
    if 'build-rank-cache-from-selection' in cmd: return 'cache-build'
    if 'stitch-groups' in cmd: return 'stitch'
    if '--assemble' in cmd: return 'assemble'
    if 'range-fold' in cmd: return 'range-fold'
    if 'stream-context' in cmd: return 'stream-context'
    if 'xsa_finish' in cmd: return 'finish-writer'
    if 'lexical_superband_full_lab' in cmd: return 'lab-other'
    if 'lexical_superband_lab' in cmd: return 'lab-other'
    if 'shape_radix_directory_lab' in cmd: return 'srdir'
    if 'chi_witness_chunks_test' in cmd: return 'chi-convert'
    if 'lexical_superband_full_gate.py' in cmd: return 'gate-driver'
    return 'other'

BAND_PHASES = ('emit-local', 'lab-other', 'finish-writer', 'chi-convert',
               'stream-context', 'range-fold', 'stitch', 'assemble')


def band_of(cmd):
    for pat in ('selection-{}.bin', '/emit-{}'):
        for i in range(128):
            if pat.format(i) in cmd: return i
    for pat in ('/manifest-{}', '/chi-{}', '/tail-{}'):
        for i in range(128):
            if pat.format(i) in cmd: return i
    for i in range(128):
        if f'/art-{i}/group' in cmd or f'/art-{i}/chi' in cmd: return i
    return None

peaks = {'rss_kb': 0, 'pss_kb': 0, 'procs': 0}
phases = {}; bands = {}; last_cpu = {}
running = True
def on_term(sig, frame):
    global running; running = False
signal.signal(signal.SIGTERM, on_term); signal.signal(signal.SIGINT, on_term)
with open(out_path, 'w') as out:
    while running:
        t = time.time()
        pids = descendants(root_pid)
        tot_rss = tot_pss = tot_cpu = 0
        leaves = []
        cur_cpu = {}
        for pid in pids:
            info = read_proc(pid)
            if not info: continue
            tot_rss += info['rss_kb']; tot_pss += info['pss_kb']; tot_cpu += info['cpu']
            ph = phase_of(info['cmd']); b = band_of(info['cmd'])
            cur_cpu[(pid, ph, b)] = info['cpu']
            p = phases.setdefault(ph, {'cpu_s': 0.0, 'peak_pss_kb': 0, 'peak_rss_kb': 0,
                                       'samples': 0, 'wall_s': 0.0, 'since': None, 'last': None})
            p['peak_pss_kb'] = max(p['peak_pss_kb'], info['pss_kb'])
            p['peak_rss_kb'] = max(p['peak_rss_kb'], info['rss_kb'])
            p['samples'] += 1
            p['last'] = t
            if p['since'] is None: p['since'] = t
            if b is not None and ph in BAND_PHASES:
                bd = bands.setdefault(b, {'peak_pss_kb': 0, 'peak_rss_kb': 0, 'cpu_s': 0.0,
                                          'first_t': t, 'last_t': t})
                bd['peak_pss_kb'] = max(bd['peak_pss_kb'], info['pss_kb'])
                bd['peak_rss_kb'] = max(bd['peak_rss_kb'], info['rss_kb'])
                bd['last_t'] = t
            if ph in ('emit-local','emit-global','lab-other','finish-writer','chi-convert','stream-context','range-fold','stitch','assemble','cache-build','select-all'):
                leaves.append({'phase': ph, 'band': b, 'rss_kb': info['rss_kb'], 'pss_kb': info['pss_kb']})
        for key, cpu in cur_cpu.items():
            pid, ph, b = key
            prev = last_cpu.get(key)
            if prev is not None and cpu >= prev:
                d = cpu - prev
                phases[ph]['cpu_s'] += d
                if b is not None and b in bands: bands[b]['cpu_s'] += d
        last_cpu = cur_cpu
        for ph, p in phases.items():
            if p['since'] is not None and p['last'] is not None:
                p['wall_s'] += 0.0
        peaks['rss_kb'] = max(peaks['rss_kb'], tot_rss)
        peaks['pss_kb'] = max(peaks['pss_kb'], tot_pss)
        peaks['procs'] = max(peaks['procs'], len(pids))
        out.write(json.dumps({'t': round(t - start, 3), 'rss_kb': tot_rss, 'pss_kb': tot_pss,
                              'cpu_s': round(tot_cpu, 2), 'procs': len(pids), 'active': leaves}) + '\n')
        out.flush()
        time.sleep(interval)
    total_wall = time.time() - start
    for p in phases.values():
        if p['since'] is not None and p['last'] is not None:
            p['active_wall_s'] = p['last'] - p['since']
            p['avg_cores'] = p['cpu_s'] / p['active_wall_s'] if p['active_wall_s'] > 0 else 0
    res = {'elapsed_s': total_wall, 'peak_sum_rss_kb': peaks['rss_kb'],
           'peak_sum_pss_kb': peaks['pss_kb'], 'peak_tree_procs': peaks['procs'],
           'phases': phases, 'bands': bands}
    with open(out_path + '.summary.json', 'w') as f:
        json.dump(res, f, indent=1, sort_keys=True)
