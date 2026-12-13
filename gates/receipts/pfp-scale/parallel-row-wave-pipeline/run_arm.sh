#!/usr/bin/env bash
# One pfp_rows arm at the canonical 1 GB geometry.
# usage: run_arm.sh MODE L OUTDIR [--sample]
set -euo pipefail
MODE=$1; L=$2; OUT=$3; SAMPLE=${4:-}
ROOT=/home/erikg/worktrees/sxgc/pi-worktree-7fc20f6d-b689-45ac-98bc-d75914979b3c-s0-0
TOOLS=${TOOLS:-$ROOT/xsa/target/release/build/xsa-2dfcfb6cbbc0de33/out/stages-gbwtt5gv/bundle}
RAW=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw
COLS_SRC=/tmp/newdirect-1g/cols
mkdir -p "$OUT/cols" "$OUT/out"
for f in parse.u64 phrases.ref inverse vocab histogram; do ln "$COLS_SRC/$f" "$OUT/cols/$f"; done
ENVV=(XSA_PFP_KEEP_COLUMNS=1)
if [ "$MODE" = direct ]; then ENVV+=(XSA_PFP_ROW_FUNNEL=direct)
elif [ "$MODE" = parallel ]; then ENVV+=(XSA_PFP_ROW_FUNNEL=parallel)
elif [ "$MODE" = control ]; then ENVV+=(XSA_PFP_ROW_FUNNEL=0)
else echo "bad mode $MODE" >&2; exit 2; fi
START=$(date -u +%FT%TZ); LOAD0=$(cat /proc/loadavg)
set +e
env "${ENVV[@]}" /usr/bin/time -v "$TOOLS/pfp_rows" "$RAW" "$OUT/cols" "$L" 4294967296 4294967296 \
  --band-sinks "$L" --band-sink-glob "$OUT/out/rows.%d" \
  --band-manifest "$OUT/out/bands.json" --band-sideband-glob "$OUT/out/sideband.%d" \
  > "$OUT/stdout" 2> "$OUT/stderr" &
PID=$!
if [ "$SAMPLE" = --sample ]; then
  python3 "$ROOT/gates/receipts/pfp-scale/parallelism-final10g/sched_sampler.py" \
    --root "$PID" --outdir "$OUT/sched" --interval 0.5 --duration 1800 \
    > "$OUT/sched.stdout" 2> "$OUT/sched.stderr" &
  SPID=$!
fi
wait "$PID"; RC=$?
if [ "$SAMPLE" = --sample ]; then kill "$SPID" 2>/dev/null || true; wait "$SPID" 2>/dev/null || true; fi
set -e
LOAD1=$(cat /proc/loadavg); END=$(date -u +%FT%TZ)
python3 - "$OUT" "$MODE" "$L" "$RC" "$START" "$END" "$LOAD0" "$LOAD1" <<'PY'
import hashlib,json,re,sys
from pathlib import Path
out=Path(sys.argv[1]); mode=sys.argv[2]; L=int(sys.argv[3]); rc=int(sys.argv[4])
start,end,load0,load1=sys.argv[5:9]
def field(pat,text,default=None):
    m=re.search(pat,text); return m.group(1) if m else default
stderr=(out/'stderr').read_text(errors='replace')
def num(name,cast=float):
    m=re.search(r'\b'+re.escape(name)+r'=([0-9.]+)',stderr)
    return cast(m.group(1)) if m else None
metrics={
 'mode':mode,'L':L,'rc':rc,'start_utc':start,'end_utc':end,
 'load_start':load0,'load_end':load1,
 'wall_s':num('Elapsed_wall_s'),'user_s':num('User_time_seconds'),
 'sys_s':num('System_time_seconds'),'maxrss_kib':num('Maximum_resident_set_size_kbytes',int),
 'voluntary_ctx':num('Voluntary_context_switches',int),
 'involuntary_ctx':num('Involuntary_context_switches',int),
 'row_time':{k:num(k) for k in ['aligned_s','count_s','plan_s','route_s','route_cpu_s','order_s','order_cpu_s','expand_pipe_s','expand_cpu_s','gather_cpu_s','sort_cpu_s']},
 'proc_io':{k:num(k,int) for k in ['rchar','wchar','read_bytes','write_bytes','cancelled_write_bytes']},
}
# /usr/bin/time labels are not key=value; parse them explicitly.
def time_field(label):
    m=re.search(re.escape(label)+r':\s*([0-9:.]+)',stderr)
    if not m: return None
    p=m.group(1).split(':')
    if len(p)==2: return int(p[0])*60+float(p[1])
    if len(p)==3: return int(p[0])*3600+int(p[1])*60+float(p[2])
    return float(p[0])
metrics['wall_s']=time_field('Elapsed (wall clock) time (h:mm:ss or m:ss)')
for key,label in [('user_s','User time (seconds)'),('sys_s','System time (seconds)'),
                  ('maxrss_kib','Maximum resident set size (kbytes)'),
                  ('voluntary_ctx','Voluntary context switches'),
                  ('involuntary_ctx','Involuntary context switches'),
                  ('fs_outputs','File system outputs')]:
    m=re.search(re.escape(label)+r':\s*([0-9]+)',stderr)
    metrics[key]=int(m.group(1)) if m else None
h=hashlib.sha256(); files=[]
for pat in ('rows.*','sideband.*','bands.json'): files+=list((out/'out').glob(pat))
for p in sorted(files,key=lambda p:p.name):
    h.update(p.name.encode()+b'\0')
    with p.open('rb') as f:
        while b:=f.read(1<<20): h.update(b)
    h.update(b'\0')
metrics['files']=len(files); metrics['digest']=h.hexdigest()
metrics['output_bytes']=sum(p.stat().st_size for p in (out/'out').iterdir() if p.is_file())
metrics['scratch_bytes']=sum(p.stat().st_size for p in (out/'cols').iterdir() if p.is_file())
if metrics['wall_s'] and metrics['user_s'] is not None:
    cpu=metrics['user_s']+metrics['sys_s']
    metrics['cpu_s']=cpu
    metrics['avg_cores']=cpu/metrics['wall_s']
    metrics['occupancy']=cpu/(metrics['wall_s']*L)
(out/'metrics.json').write_text(json.dumps(metrics,indent=2,sort_keys=True)+'\n')
print(json.dumps(metrics,indent=2,sort_keys=True))
PY
