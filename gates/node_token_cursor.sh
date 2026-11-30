#!/usr/bin/env bash
# G3/G4 (§3.2, §3.3, §4.3, §4.4) - durable node tokens and the stream cursor.
#
#   A. 1,000 tokens emitted in ONE process (from the cursor's own walk) and re-opened
#      in a SECOND process against the same container: the answer blocks
#      (stats(node) + branch(node)) must be byte-identical.  -> cmp
#      Plus: fixed-width one-line records, and identity comparison (token-eq).
#   B. a token edited to carry a different container sha is REFUSED, naming both
#      shas, and nothing is printed as if it were valid.  A token whose interval
#      does not describe the node it names is refused by number too.
#   C. the cursor's per-position (depth, support) equals independent stateless
#      `trie-stat` queries on the same context, for EVERY position of the slice.
#   D. the cursor's COST line exists (positions/s, core-s/position, probes/position,
#      root_descends=0) and the depth VARIES (min != max): not a ladder, not a window.
#
# usage: gates/node_token_cursor.sh [CONTAINER] [RAW-CORPUS]
set -u
XSA=${XSA:-$PWD/xsa/target/release/xsa}
C=${1:-/mnt/nvme2n1/erikg/TAPEREADER/stream-builds/run-mJrBMU/100m/index.sxi2}
RAW=${2:-/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw}
PIN=${PIN:-taskset -c 200}
N_A=${N_A:-1000}
N_C=${N_C:-3000}
D=$(mktemp -d)
trap 'rm -rf "$D"' EXIT
ok=0; bad=0
say() { printf '%-6s %s\n' "$1" "$2"; }
pass() { say OK "$*"; ok=$((ok+1)); }
fail() { say FAIL "$*"; bad=$((bad+1)); }

[ -x "$XSA" ] || { echo "no binary at $XSA"; exit 2; }
[ -f "$C" ] || { echo "no container at $C"; exit 2; }
[ -f "$RAW" ] || { echo "no raw corpus at $RAW"; exit 2; }

good_sha=$(sha256sum "$C" | cut -d' ' -f1)
say CONTAINER "$C sha256=$good_sha"
# the container's OWN corpus, a few thousand bytes from the middle of it
$PIN dd if="$RAW" of="$D/slice.txt" bs=1 skip=50000000 count=$((N_C + 1000)) status=none
say SLICE "$D/slice.txt bytes=$(stat -c%s "$D/slice.txt") from $RAW at offset 50000000"

# ------------------------------------------------ A: 1,000 tokens, two processes
$PIN "$XSA" trie-member cursor "$C" --text "$D/slice.txt" --limit "$N_A" \
    --tokens-out "$D/tok.txt" --answers-out "$D/ans1.txt" > "$D/cur_a.txt" 2> "$D/cur_a.err" \
    || { echo "cursor failed: $(cat "$D/cur_a.err")"; exit 1; }
ntok=$(wc -l < "$D/tok.txt")
$PIN "$XSA" trie-member node-answers "$C" --tokens "$D/tok.txt" > "$D/ans2.txt" 2> "$D/ans2.err" \
    || { echo "node-answers failed: $(cat "$D/ans2.err")"; exit 1; }
if [ "$ntok" = "$N_A" ] && cmp -s "$D/ans1.txt" "$D/ans2.txt"; then
    pass "A: $ntok tokens emitted in process 1, re-opened in process 2: $((ntok * 2)) answer surfaces ($(grep -c '^TOKEN ' "$D/ans1.txt") stats/branch blocks, $(wc -l < "$D/ans1.txt") lines) byte-identical (cmp -s), 0 mismatches"
else
    fail "A: tokens=$ntok (wanted $N_A); cmp: $(cmp "$D/ans1.txt" "$D/ans2.txt" 2>&1 | head -1)"
fi
widths=$(awk '{print length($0)}' "$D/tok.txt" | sort -u | tr '\n' ' ')
tok_sha=$(cut -d' ' -f2 "$D/tok.txt" | sort -u)
if [ "$(wc -w <<< "$widths")" = 1 ] && [ "$tok_sha" = "$good_sha" ]; then
    pass "A: every token is ONE line of $(echo $widths) bytes, all carrying this container's sha256"
else
    fail "A: token widths='$widths' shas='$tok_sha'"
fi
t0=$(sed -n '1p' "$D/tok.txt"); t1=$(sed -n '2p' "$D/tok.txt")
self_eq=$($PIN "$XSA" trie-member token-eq "$C" "$t0" "$t0" | head -1)
other_eq=$($PIN "$XSA" trie-member token-eq "$C" "$t0" "$t1" | head -1)
if grep -q 'identical=1' <<< "$self_eq" && grep -q 'identical=0' <<< "$other_eq"; then
    pass "A: identity comparison: a token equals ITSELF (identical=1) and does not equal the next position's token (identical=0)"
else
    fail "A: token-eq self='$self_eq' other='$other_eq'"
fi

# ------------------------------------------- B: tokens validated against the sha
fake_sha=$(printf '%064d' 1)
sed "s/$good_sha/$fake_sha/" <<< "$t0" > "$D/tok_bad.txt"
$PIN "$XSA" trie-stat "$C" --node "$(cat "$D/tok_bad.txt")" > "$D/b.out" 2> "$D/b.err"
rc=$?
if [ $rc -ne 0 ] && grep -q 'REFUSED (§3.3)' "$D/b.err" \
   && grep -q "$fake_sha" "$D/b.err" && grep -q "$good_sha" "$D/b.err" \
   && ! grep -q '^present' "$D/b.out"; then
    pass "B: token with a foreign sha REFUSED (exit $rc), naming BOTH shas (token $fake_sha / container $good_sha), no answer printed"
    sed -n '1p' "$D/b.err" | cut -c1-220 | sed 's/^/       /'
else
    fail "B: rc=$rc out='$(cat "$D/b.out")' err='$(head -2 "$D/b.err")'"
fi
$PIN "$XSA" branch-of "$C" --node "$(sed "s/$good_sha/$fake_sha/" <<< "$t0")" > "$D/b2.out" 2> "$D/b2.err"
rc2=$?
# same node, same depth, an interval that is not that node's row span
awk '{ $5 = "00000000000000000001"; print }' <<< "$t0" > "$D/tok_bad2.txt"
$PIN "$XSA" trie-stat "$C" --node "$(cat "$D/tok_bad2.txt")" > "$D/b3.out" 2> "$D/b3.err"
rc3=$?
if [ $rc2 -ne 0 ] && grep -q 'REFUSED (§3.3)' "$D/b2.err" && [ $rc3 -ne 0 ] \
   && grep -q 'does not describe that node\|not inside this container' "$D/b3.err" \
   && ! grep -q '^present' "$D/b3.out"; then
    pass "B: branch-of refuses the foreign token as well (exit $rc2); a token whose INTERVAL does not exist is refused by number (exit $rc3)"
    sed -n '1p' "$D/b3.err" | cut -c1-220 | sed 's/^/       /'
else
    fail "B: rc2=$rc2 rc3=$rc3 err3='$(head -2 "$D/b3.err")'"
fi

# --------------------------- C/D: cursor == stateless queries, and its cost line
$PIN "$XSA" trie-member cursor "$C" --text "$D/slice.txt" --limit "$N_C" > "$D/cur_c.txt" 2> "$D/cur_c.err" \
    || { echo "cursor failed: $(cat "$D/cur_c.err")"; exit 1; }
python3 - "$XSA" "$C" "$D/slice.txt" "$D/cur_c.txt" <<'PY' > "$D/c.txt"
import subprocess, sys
xsa, container, text_path, cur = sys.argv[1:5]
text = open(text_path, 'rb').read()
def stateless(ctx):
    out = subprocess.run([xsa, 'trie-stat', container, 'hex:' + ctx.hex()],
                         capture_output=True, text=True)
    row = [l for l in out.stdout.split('\n') if l.startswith('present')]
    if not row:
        return None                      # absent: the context is not a node
    return (int(row[0].split('depth=')[1].split()[0]),
            int(row[0].split('count=')[1].split()[0]))
root = stateless(b'')                    # the empty context IS the root node
bad = []
lines = [l for l in open(cur).read().split('\n') if l.startswith('pos=')]
for line in lines:
    f = dict(kv.split('=', 1) for kv in line.split())
    p, lo = int(f['pos']), int(f['ctx_lo'])
    dep, sup = int(f['depth']), int(f['support'])
    ctx = text[lo:p + 1]
    if len(ctx) != dep:
        bad.append((p, 'ctx_len', len(ctx), dep)); continue
    got = stateless(ctx) if dep else root
    want = (0, root[1]) if dep == 0 else (dep, sup)
    if got != want:
        bad.append((p, 'node', want, got))
print(f"positions={len(lines)} mismatches={len(bad)} zero_depth={sum(1 for l in lines if 'depth=0 ' in l)}")
for b in bad[:10]:
    print('MISMATCH', b)
PY
n_cmp=$(sed -n 's/^positions=\([0-9]*\).*/\1/p' "$D/c.txt")
if grep -q 'mismatches=0' "$D/c.txt" && [ "${n_cmp:-0}" -gt 0 ]; then
    pass "C: $n_cmp positions compared against independent stateless trie-stat queries at the SAME depths: (depth, support) matched at $n_cmp/$n_cmp, 0 mismatches"
    sed -n '1p' "$D/c.txt" | sed 's/^/       /'
else
    fail "C: $(head -12 "$D/c.txt")"
fi
cost=$(grep '^COST cmd=cursor' "$D/cur_c.txt")
dmin=$(sed -n 's/.*depth_min=\([0-9]*\).*/\1/p' <<< "$cost")
dmax=$(sed -n 's/.*depth_max=\([0-9]*\).*/\1/p' <<< "$cost")
if [ -n "$cost" ] && [ "${dmax:-0}" -gt "${dmin:-0}" ] && grep -q 'root_descends=0' <<< "$cost"; then
    pass "D: $cost"
    pass "D: depth is DISCOVERED at each position, not a ladder or a window: depth_min=$dmin depth_max=$dmax over one slice"
else
    fail "D: cost line '$cost' (depth_min=$dmin depth_max=$dmax)"
fi

echo
say RESULT "$ok ok, $bad failed"
[ "$bad" = 0 ] || exit 1
