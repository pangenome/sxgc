#!/usr/bin/env bash
# REPORTING MUSTs of docs/agent-requirements.md: §7.1/§7.4 (per-depth cost),
# §9.2 (the journal names the container, asserted on resume), §9.3 (a resumed
# run is byte-identical to an uninterrupted one), §5.2 (top-k is exact) and
# §8.3 (a deep answer carries its document-exclusion state).
#
#   usage: requirements_reporting.sh XSA CONTAINER CORPUS [WORKDIR] [CORES]
#
# Small by construction: one depth-axis walk, one 120-position pair of consult
# runs, one 40-window kill/resume pair and one branch histogram. Everything the
# clauses need is in the receipts printed, so a failure names the clause.
set -uo pipefail

XSA=${1:?xsa binary}
CONTAINER=${2:?container}
CORPUS=${3:?corpus}
WORK=${4:-/tmp/req_reporting}
CORES=${5:-4,5,6,7}
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
mkdir -p "$WORK"
RUN=(taskset -c "$CORES")

fail() { echo "GATE_FAIL: $*"; exit 1; }
sha() { sha256sum "$1" | cut -d' ' -f1; }
pin() { "${RUN[@]}" timeout 300 "$@"; }

# ---------------------------------------------------------------------------
echo "=== (a) §7.1/§7.4: the per-depth cost axis of one cursor walk"
pin "$XSA" trie-member cursor "$CONTAINER" --text "$CORPUS" --limit 3000 \
  > "$WORK/a_cursor.txt" 2>&1 || fail "cursor exited $?"
grep -E '^PER_DEPTH ' "$WORK/a_cursor.txt"
grep -E '^PER_DEPTH_THIN ' "$WORK/a_cursor.txt" || fail "no too-few-samples note in the output"
grep -E '^PER_DEPTH_AXIS ' "$WORK/a_cursor.txt"
DEPTHS=$(grep -c '^PER_DEPTH ' "$WORK/a_cursor.txt")
[ "$DEPTHS" -ge 2 ] || fail "the cursor reported $DEPTHS depth bucket(s): not an axis"
echo "A_PER_DEPTH depths=$DEPTHS thin_notes=$(grep -c '^PER_DEPTH_THIN ' "$WORK/a_cursor.txt")"

# ---------------------------------------------------------------------------
echo "=== (a2) §7.1/§7.4: a node operation states its own depth (real block decodes)"
pin "$XSA" trie-member sample "$CONTAINER" --text hex:706974 --k 10 \
  > "$WORK/a_sample.txt" 2>&1 || fail "sample exited $?"
grep -E '^SAMPLE node=' "$WORK/a_sample.txt"
grep -E '^PER_DEPTH ' "$WORK/a_sample.txt"
grep -q 'block_decodes_source=container_block_cache' "$WORK/a_sample.txt" \
  || fail "the sample's block decodes are not the container cache's"

# ---------------------------------------------------------------------------
echo "=== (e)/(b): a deep window, exclusion OFF then ON, and the journal identity"
echo '{"doc":0,"base":0,"start":4000,"len":120,"left":64}' > "$WORK/wsmall.jsonl"
for tag in off on; do
  extra=()
  [ "$tag" = on ] && extra=(--exclude-doc-source)
  rm -f "$WORK/rows_$tag" "$WORK/rows_$tag.journal"
  pin "$XSA" consult --container "$CONTAINER" --corpus "$CORPUS" \
    --windows "$WORK/wsmall.jsonl" --output "$WORK/rows_$tag" --rss-gb 4 -j 4 "${extra[@]}" \
    > "$WORK/rows_$tag.out" 2>&1 || fail "consult ($tag) exited $?"
done
grep -h '^CONSULT_EXCLUSION' "$WORK/rows_on.journal"
grep -h '^CONSULT_DEEP_EXCLUSION' "$WORK/rows_on.journal"
grep '^CONSULT_OPEN' "$WORK/rows_off.journal" | tr ' ' '\n' \
  | grep -E '^(container_sha|container_size|container_bytes|population_docs|population_text|exclusion_mode)='
python3 "$HERE/consult_deep_flags.py" "$WORK/rows_off" "$WORK/rows_on" \
  || fail "§8.3: the deep rows do not carry their document-exclusion state"
SHA=$(grep '^CONSULT_OPEN' "$WORK/rows_off.journal" | sed -n 's/.*container_sha=\([0-9a-f]*\).*/\1/p' | head -1)
[ -n "$SHA" ] || fail "CONSULT_OPEN carries no container_sha"

echo "=== (b) §9.2: a journal naming another container is REFUSED by name"
cp "$WORK/rows_off" "$WORK/rows_tamper"
sed 's/container_sha=[0-9a-f]*/container_sha=deadbeef000000000000000000000000000000000000000000000000deadbeef/' \
  "$WORK/rows_off.journal" > "$WORK/rows_tamper.journal"
pin "$XSA" consult --container "$CONTAINER" --corpus "$CORPUS" \
  --windows "$WORK/wsmall.jsonl" --output "$WORK/rows_tamper" --rss-gb 4 -j 4 --resume \
  > "$WORK/b_tamper.txt" 2>&1
rc=$?
[ "$rc" -ne 0 ] || fail "a journal from another container was resumed into"
grep -q 'REFUSED (§9.2)' "$WORK/b_tamper.txt" || fail "the refusal does not name §9.2"
grep -E 'journal |this run |REFUSED' "$WORK/b_tamper.txt" | sed 's/^/  /'
echo "B_SHA_MISMATCH_REFUSED rc=$rc"

# ---------------------------------------------------------------------------
echo "=== (c) §9.3: straight run vs killed-and-resumed run, byte for byte"
python3 - "$WORK/w40.jsonl" <<'EOF'
import json, sys
open(sys.argv[1], 'w').write(''.join(
    json.dumps({'doc': 0, 'base': 0, 'start': i * 100, 'len': 100, 'left': 64}) + '\n'
    for i in range(40)))
EOF
rm -f "$WORK/straight" "$WORK/straight.journal" "$WORK/killed" "$WORK/killed.journal"
pin "$XSA" consult --container "$CONTAINER" --corpus "$CORPUS" --windows "$WORK/w40.jsonl" \
  --output "$WORK/straight" --rss-gb 4 -j 4 --chunk-rows 500 \
  > "$WORK/c_straight.out" 2>&1 || fail "the uninterrupted run exited $?"
# the kill lands mid-run: a commit has happened, the run has not finished
for attempt in 0.22 0.30 0.40 0.55; do
  rm -f "$WORK/killed" "$WORK/killed.journal"
  timeout -s TERM -k 5 "$attempt" "${RUN[@]}" "$XSA" consult --container "$CONTAINER" \
    --corpus "$CORPUS" --windows "$WORK/w40.jsonl" --output "$WORK/killed" --rss-gb 4 -j 4 \
    --chunk-rows 500 > "$WORK/c_kill.out" 2>&1
  [ "$(grep -c '^CONSULT_COMMIT ' "$WORK/killed.journal" 2>/dev/null)" -ge 1 ] && break
done
COMMITS=$(grep -c '^CONSULT_COMMIT ' "$WORK/killed.journal")
[ "$COMMITS" -ge 1 ] || fail "the killed run committed nothing: nothing to resume"
echo "C_KILL commits=$COMMITS output_bytes=$(stat -c %s "$WORK/killed")"
pin "$XSA" consult --container "$CONTAINER" --corpus "$CORPUS" --windows "$WORK/w40.jsonl" \
  --output "$WORK/killed" --rss-gb 4 -j 4 --resume > "$WORK/c_resume.out" 2>&1 \
  || fail "the resumed run exited $?"
grep -E '^CONSULT_RESUME' "$WORK/killed.journal"
S1=$(sha "$WORK/straight"); S2=$(sha "$WORK/killed")
cmp "$WORK/straight" "$WORK/killed" || fail "§9.3: the resumed bytes differ"
echo "C_RESUME_IDENTICAL straight=$S1 resumed=$S2"
[ "$S1" = "$S2" ] || fail "§9.3: sha mismatch"

# ---------------------------------------------------------------------------
echo "=== (d) §5.2: branch(node, k) is a TRUNCATION of the exact enumeration"
printf 'pit' > "$WORK/ctx.txt"
pin "$XSA" branches "$CONTAINER" --contexts "$WORK/ctx.txt" --corpus "$CORPUS" -k 256 --jsonl \
  > "$WORK/d_full.jsonl" 2>"$WORK/d_full.err" || fail "branches -k 256 exited $?"
pin "$XSA" branches "$CONTAINER" --contexts "$WORK/ctx.txt" --corpus "$CORPUS" -k 5 --jsonl \
  > "$WORK/d_k5.jsonl" 2>"$WORK/d_k5.err" || fail "branches -k 5 exited $?"
grep -h '^BRANCH_BOUNDARY' "$WORK/d_full.err"
python3 "$HERE/branch_topk_exact.py" "$WORK/d_full.jsonl" "$WORK/d_k5.jsonl" \
  || fail "§5.2: top-k is not the exact top-k"

echo "=== SUMMARY"
echo "REPORTING_OK per_depth=1 journal_identity=1 resume_identical=1 topk_exact=1 deep_exclusion=1"
