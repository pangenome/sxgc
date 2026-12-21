#!/usr/bin/env python3
"""30s smaps_rollup PSS sampler for range_fragment during the W116 arm."""
import os, time, datetime

W = '/mnt/nvme1n1/erikg/w116/100g-default'
OUT = W + '/logs/pss-samples.tsv'

def children_of(pid):
    ch = []
    try:
        for d in os.listdir('/proc'):
            if not d.isdigit(): continue
            try:
                with open(f'/proc/{d}/stat') as f:
                    st = f.read()
                i = st.rfind(')')
                rest = st[i + 2:].split()
                ppid = int(rest[1])
                if ppid == pid:
                    with open(f'/proc/{d}/status') as f:
                        for line in f:
                            if line.startswith('VmRSS:'):
                                ch.append((int(d), int(line.split()[1]))); break
            except Exception:
                continue
    except Exception:
        pass
    return ch

def find_rf():
    for d in os.listdir('/proc'):
        if not d.isdigit(): continue
        try:
            with open(f'/proc/{d}/stat') as f:
                st = f.read()
            i = st.rfind(')')
            comm = st[st.find('(') + 1:i]
            if comm == 'range_fragment':
                return int(d)
        except Exception:
            continue
    return None

def rollup(pid):
    vals = {}
    try:
        with open(f'/proc/{pid}/smaps_rollup') as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and parts[0].endswith(':'):
                    try: vals[parts[0][:-1]] = int(parts[1])
                    except Exception: pass
        with open(f'/proc/{pid}/status') as f:
            for line in f:
                if line.startswith('VmRSS:'): vals['VmRSS'] = int(line.split()[1])
                elif line.startswith('VmHWM:'): vals['VmHWM'] = int(line.split()[1])
                elif line.startswith('Threads:'): vals['Threads'] = int(line.split()[1])
    except Exception:
        return None
    return vals

def main():
    with open(OUT, 'w') as out:
        out.write('utc\tpid\tthreads\tvmrss_kib\tvmhwm_kib\tpss_kib\tpss_anon_kib\tpss_file_kib\tchildren\tsum_children_rss_kib\n')
        out.flush()
        while os.path.exists(W + '/logs/wrapper.pid'):
            wrapper = None
            try:
                wrapper = int(open(W + '/logs/wrapper.pid').read().strip())
            except Exception:
                pass
            if wrapper and not os.path.exists(f'/proc/{wrapper}'):
                break
            rf = find_rf()
            if rf:
                v = rollup(rf)
                if v:
                    ch = children_of(rf)
                    sum_rss = sum(r for _, r in ch)
                    utc = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
                    row = [utc, str(rf), str(v.get('Threads', 0)), str(v.get('VmRSS', 0)),
                           str(v.get('VmHWM', 0)), str(v.get('Pss', 0)), str(v.get('Pss_Anon', 0)),
                           str(v.get('Pss_File', 0)), str(len(ch)), str(sum_rss)]
                    out.write('\t'.join(row) + '\n'); out.flush()
            time.sleep(30.0)

if __name__ == '__main__':
    main()
