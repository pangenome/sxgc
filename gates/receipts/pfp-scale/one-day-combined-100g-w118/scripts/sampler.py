#!/usr/bin/env python3
"""60s process/load/free sampler for the W118 100 GB arm."""
import os, sys, time, datetime

W = '/mnt/nvme1n1/erikg/w118/100g-default'
OUT = W + '/logs/samples.tsv'
XSA_MATCH = '/tmp/w118-target-default/release/xsa build'
PREP_COMMS = {'pfp_parse', 'pfp_lift', 'pfp_rows', 'pfp_vocab', 'xsa_finish'}
RF_COMM = 'range_fragment'

def procs():
    out = []
    for d in os.listdir('/proc'):
        if not d.isdigit():
            continue
        try:
            with open(f'/proc/{d}/stat') as f:
                st = f.read()
            # comm may contain spaces/parens; split at last ')'
            i = st.rfind(')')
            comm = st[st.find('(') + 1:i]
            rest = st[i + 2:].split()
            ppid = int(rest[1])
            utime = int(rest[11]); stime = int(rest[12]); starttime = int(rest[19])
            with open(f'/proc/{d}/status') as f:
                status = f.read().splitlines()
            rss = 0; threads = 0
            for line in status:
                if line.startswith('VmRSS:'):
                    rss = int(line.split()[1])
                elif line.startswith('Threads:'):
                    threads = int(line.split()[1])
            with open(f'/proc/{d}/cmdline', 'rb') as f:
                cmd = f.read().replace(b'\0', b' ').decode('latin1').strip()
            out.append(dict(pid=int(d), comm=comm, ppid=ppid, rss=rss, threads=threads,
                            starttime=starttime, cmd=cmd))
        except Exception:
            continue
    return out

def find_ps(allp, wrapper_pid):
    desc = set([wrapper_pid])
    changed = True
    while changed:
        changed = False
        for p in allp:
            if p['ppid'] in desc and p['pid'] not in desc:
                desc.add(p['pid']); changed = True
    xsa = None; rf = None; prep = None
    for p in allp:
        if p['pid'] in desc or XSA_MATCH in p['cmd']:
            if XSA_MATCH in p['cmd'] and p['comm'] == 'xsa':
                xsa = p
        if p['comm'] == RF_COMM and (p['pid'] in desc or (xsa and p['ppid'] == xsa['pid'])):
            rf = p
    # more permissive search for range_fragment / prep children anywhere in tree
    if rf is None:
        for p in allp:
            if p['comm'] == RF_COMM and p['pid'] in desc:
                rf = p
    for p in allp:
        if p['comm'] in PREP_COMMS and (p['pid'] in desc or (xsa and p['ppid'] == xsa['pid'])):
            prep = p; break
    return xsa, rf, prep

def stat_fields(pid):
    if not pid:
        return (0, '-', 0, '-')
    try:
        with open(f'/proc/{pid}/stat') as f:
            st = f.read()
        i = st.rfind(')')
        rest = st[i + 2:].split()
        ticks = os.sysconf(os.sysconf_names['SC_CLK_TCK'])
        with open('/proc/uptime') as f:
            up = float(f.read().split()[0])
        stt = int(rest[19]) / ticks
        etime = max(0.0, up - stt)
        h = int(etime // 3600); m = int((etime % 3600) // 60); s = int(etime % 60)
        with open(f'/proc/{pid}/status') as f:
            status = f.read().splitlines()
        rss = 0; threads = 0; cpus = '-'
        for line in status:
            if line.startswith('VmRSS:'): rss = int(line.split()[1])
            elif line.startswith('Threads:'): threads = int(line.split()[1])
            elif line.startswith('Cpus_allowed_list:'): cpus = line.split()[1]
        return (rss, f'{h:02d}:{m:02d}:{s:02d}', threads, cpus)
    except Exception:
        return (0, '-', 0, '-')

def free_bytes(path):
    try:
        st = os.statvfs(path)
        return st.f_bavail * st.f_frsize
    except Exception:
        return 0

def main():
    wrapper_pid = None
    wp = W + '/logs/wrapper.pid'
    for _ in range(120):
        if os.path.isfile(wp):
            wrapper_pid = int(open(wp).read().strip()); break
        time.sleep(0.5)
    with open(OUT, 'w') as out:
        out.write('utc\tload\txsa_pid\txsa_rss_kib\txsa_etime\txsa_threads\txsa_cpus\t'
                  'rf_pid\trf_rss_kib\trf_etime\trf_threads\trf_cpus\t'
                  'prep_pid\tprep_comm\tprep_rss_kib\tprep_etime\tprep_threads\t'
                  'free_nvme1n1\tfree_nvme2n1\twrapper_alive\n')
        out.flush()
        while True:
            alive = os.path.exists(f'/proc/{wrapper_pid}') if wrapper_pid else 0
            allp = procs()
            xsa, rf, prep = find_ps(allp, wrapper_pid)
            xr, xe, xt, xc = stat_fields(xsa['pid'] if xsa else None)
            rr, re_, rt, rc = stat_fields(rf['pid'] if rf else None)
            pr, pe, pt, _ = stat_fields(prep['pid'] if prep else None)
            load = open('/proc/loadavg').read().split()[:3]
            utc = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            row = [utc, ' '.join(load),
                   str(xsa['pid'] if xsa else ''), str(xr), xe, str(xt), xc,
                   str(rf['pid'] if rf else ''), str(rr), re_, str(rt), rc,
                   str(prep['pid'] if prep else ''), prep['comm'] if prep else '', str(pr), pe, str(pt),
                   str(free_bytes('/mnt/nvme1n1')), str(free_bytes('/mnt/nvme2n1')), str(alive)]
            out.write('\t'.join(row) + '\n'); out.flush()
            if not alive:
                break
            time.sleep(60.0)

if __name__ == '__main__':
    main()
