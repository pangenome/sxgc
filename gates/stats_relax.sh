#!/usr/bin/env bash
# §5.3 (stats completeness) and §4.2 (relax ascent) over the CLI, cross-checked
# against `branch-of` - the two commands are separate readers of the same child
# column, so agreement is evidence and not a tautology.
#
#   usage: stats_relax.sh [CONTAINER] [XSA]
#
# Checks, each printing what it examined (a vacuous check fails):
#   S1  trie-stat carries depth, count(support), eof, max_count, entropy and its
#       own COST line (wall_s + core_s)
#   S2  max_count == the largest child count in `branch-of`, and eof == the END
#       entry's count, on a node with an END branch AND on one without
#   S3  relax --min-support N above the deepest node's support returns an
#       ancestor with support >= N, reports climbed >= 1, and that ancestor's
#       depth/support agrees with trie-stat on the same prefix
#   S4  relax --min-support above the root's support REFUSES (nonzero exit) with
#       the numbers that make it impossible
# Exits nonzero if any check fails. --cross-doc is never passed: every answer
# here is the non-crossing one (§1.2).
set -uo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(cd "$HERE/.." && pwd)
CONTAINER=${1:-/mnt/nvme2n1/erikg/TAPEREADER/stream-builds/run-mJrBMU/100m/index.sxi2}
XSA=${2:-${XSA:-$ROOT/xsa/target/release/xsa}}
[ -x "$XSA" ] || { echo "GATE_FAIL: no xsa binary at $XSA"; exit 1; }
[ -f "$CONTAINER" ] || { echo "GATE_FAIL: no container at $CONTAINER"; exit 1; }
echo "STATS_RELAX container=$CONTAINER bytes=$(stat -c %s "$CONTAINER") xsa=$XSA"

XSA="$XSA" CONTAINER="$CONTAINER" python3 -B - <<'PY'
import os, re, subprocess, sys

XSA = os.environ["XSA"]
C = os.environ["CONTAINER"]
fail = []

def run(argv, timeout=180):
    p = subprocess.run([XSA] + argv, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr

def bad(msg):
    fail.append(msg)
    print("STATS_RELAX_FAIL " + msg)

def kv(line):
    return dict(re.findall(r"([A-Za-z_]+)=([^ ]+)", line))

# ---- S1: the five §5.3 quantities and the operation's own cost
rc, out, err = run(["trie-stat", C, " the "])
lines = out.strip().splitlines()
if rc != 0 or len(lines) < 2:
    bad("S1 trie-stat exited %d: %s" % (rc, (err or out).strip()[:200]))
else:
    row, cost = kv(lines[0]), kv(lines[1])
    need = ["depth", "count", "eof", "max_count", "entropy"]
    missing = [f for f in need if f not in row]
    if missing:
        bad("S1 missing fields %s in %r" % (missing, lines[0]))
    cost_ok = lines[1].startswith("COST ") and "wall_s" in cost and "core_s" in cost
    if not cost_ok:
        bad("S1 no COST wall_s/core_s line: %r" % lines[1])
    if not missing and cost_ok:
        print("S1_OK trie_stat=' the ' depth=%s support=%s eof=%s max_count=%s entropy=%s %s"
              % (row["depth"], row["count"], row["eof"], row["max_count"], row["entropy"], lines[1]))

# ---- S2: max_count / eof against the independent enumeration on the same node
for ctx, label in ((" the ", "content_branches"), ("hex:1e", "END_branch")):
    rc, stat_out, err = run(["trie-stat", C, ctx])
    rc2, br_out, err2 = run(["branch-of", C, ctx])
    if rc != 0 or rc2 != 0:
        bad("S2 %r exited trie-stat=%d branch-of=%d: %s" % (ctx, rc, rc2, (err + err2).strip()[:200]))
        continue
    s = kv(stat_out.strip().splitlines()[0])
    counts = [int(m) for m in re.findall(r"^child \S+ count=(\d+)", br_out, re.M)]
    eof = [int(m) for m in re.findall(r"^child END count=(\d+)", br_out, re.M)]
    if not counts:
        bad("S2 %r: branch-of enumerated no children" % ctx)
        continue
    want_max = max(counts)
    want_eof = eof[0] if eof else 0
    if int(s["max_count"]) != want_max:
        bad("S2 %r max_count=%s but largest enumerated child count=%d" % (ctx, s["max_count"], want_max))
    if int(s["eof"]) != want_eof:
        bad("S2 %r eof=%s but the END entry's count=%d" % (ctx, s["eof"], want_eof))
    if int(s["max_count"]) == want_max and int(s["eof"]) == want_eof:
        print("S2_OK %-16s ctx=%-8r children=%d max_count=%d eof=%d END_entry=%s"
              % (label, ctx, len(counts), want_max, want_eof, eof[0] if eof else "none(0)"))

# ---- S3: ascend to the nearest ancestor that satisfies the threshold
CTX = " the the "
rc, base, err = run(["relax", C, CTX])
if rc != 0:
    bad("S3 relax %r exited %d: %s" % (CTX, rc, err.strip()[:200]))
else:
    b = kv(base.strip().splitlines()[0])
    deepest = int(b["count"])
    reached = int(b["reached_depth"])
    thr = deepest + 1
    rc, out, err = run(["relax", C, CTX, "--min-support", str(thr)])
    if rc != 0:
        bad("S3 relax --min-support %d exited %d: %s" % (thr, rc, err.strip()[:200]))
    else:
        a = kv(out.strip().splitlines()[0])
        climbed, adepth, acount = int(a["climbed"]), int(a["ancestor_depth"]), int(a["ancestor_count"])
        if acount < thr:
            bad("S3 ancestor_count=%d does not satisfy min_support=%d" % (acount, thr))
        if climbed < 1:
            bad("S3 climbed=%d but the deepest node (%d) is below min_support=%d" % (climbed, deepest, thr))
        if adepth != reached - climbed:
            bad("S3 ancestor_depth=%d != reached_depth %d - climbed %d" % (adepth, reached, climbed))
        # the ancestor must be the SAME node re-read from the root, not a new one
        prefix = CTX[:adepth]
        rc3, pout, perr = run(["trie-stat", C, prefix])
        p = kv(pout.strip().splitlines()[0]) if rc3 == 0 else {}
        if rc3 != 0 or int(p.get("count", -1)) != acount or int(p.get("depth", -1)) != adepth:
            bad("S3 ancestor %r re-read as %r, relax said count=%d depth=%d"
                % (prefix, pout.strip()[:120], acount, adepth))
        # nearest: one level DEEPER than the ancestor must MISS the threshold
        if adepth + 1 <= reached:
            rc4, dout, _ = run(["trie-stat", C, CTX[:adepth + 1]])
            d = int(kv(dout.strip().splitlines()[0]).get("count", -1)) if rc4 == 0 else -1
            if d >= thr:
                bad("S3 not the NEAREST ancestor: depth %d already has count=%d >= %d" % (adepth + 1, d, thr))
            nearest = "nearest=1 (depth %d count=%d < %d)" % (adepth + 1, d, thr)
        else:
            nearest = "nearest=n/a (ancestor is the deepest node)"
        if not fail or all("S3" not in f for f in fail):
            print("S3_OK ctx=%r deepest_depth=%d deepest_count=%d min_support=%d ancestor_depth=%d "
                  "ancestor_count=%d climbed=%d %s" % (CTX, reached, deepest, thr, adepth, acount, climbed, nearest))

# ---- S4: an impossible threshold must refuse with the numbers
rc, root_out, err = run(["trie-stat", C, ""])
root_count = int(kv(root_out.strip().splitlines()[0]).get("count", -1)) if rc == 0 else -1
if root_count <= 0:
    bad("S4 could not read the root support: %s" % (err or root_out).strip()[:200])
else:
    thr = root_count + 1
    rc, out, err = run(["relax", C, " the ", "--min-support", str(thr)])
    nums = re.findall(r"(max_ancestor_count|root_count|min_support)=(\d+)", err)
    if rc == 0:
        bad("S4 relax --min-support %d was ACCEPTED (must refuse above the root's %d)" % (thr, root_count))
    elif not nums:
        bad("S4 refused but with no numbers: %s" % err.strip()[:200])
    else:
        print("S4_OK ctx=' the ' min_support=%d exit=%d stderr_numbers=%s"
              % (thr, rc, " ".join("%s=%s" % n for n in nums)))

if fail:
    print("STATS_RELAX_GATE_FAIL failures=%d" % len(fail))
    sys.exit(1)
print("STATS_RELAX_OK clauses=5.3,4.2 checks=4")
PY
rc=$?
[ $rc -eq 0 ] || { echo "GATE_FAIL: stats_relax.sh exited $rc"; exit 1; }
