#!/usr/bin/env bash
# Run from the worktree root against completed fresh private builds (see README).
set -euo pipefail
D=${1:?private gate root}
work=$(mktemp -d "$D/postings.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
scales=(100m 1g)
if (( $# == 2 )); then
    [[ $2 == 100m || $2 == 1g ]]; scales=("$2")
fi
for scale in "${scales[@]}"; do
    shipped=$D/shipped-$scale; split=$D/hash-split-$scale
    prefix=ee8d83b1; [[ $scale == 100m ]] || prefix=5aa10bac
    pin=$(git grep -h -oE "$prefix[0-9a-f]{56}" -- gates/receipts/pfp-scale/PINS.md)
    test ${#pin} = 64
    a=("$shipped"/scratch/.xsa-pfp-*/columns); b=("$split"/scratch/.xsa-pfp-*/columns)
    test "${#a[@]}:${#b[@]}" = '1:1'
    printf '\nscale=%s\n' "$scale"
    grep '^XSA_IDENTITY' "$shipped/log" "$split/log"
    grep -E '^PFP_PARSE .* naming=msd_radix ' "$shipped/log"
    grep -E '^PFP_(HASH_SORT|HASH_SPLIT) |^PFP_PARSE .* naming=hash-split |^PFP_CHILD_USAGE stage=pfp_parse ' "$split/log"
    grep -qE '^PFP_PARSE .* naming=hash-split ' "$split/log"
    for f in parse.u64 phrases.ref histogram inverse vocab; do
        cmp "$a/$f" "$b/$f"
        digest=$(sha256sum "$b/$f" | cut -d' ' -f1)
        printf 'cmp=equal file=%s bytes=%s sha256=%s\n' "$f" "$(stat -c%s "$b/$f")" "$digest"
    done
    k=$(( $(stat -c%s "$b/phrases.ref") / 24 )); size=$(stat -c%s "$b/vocab")
    marker="PFP_VOCAB k=$k bytes=$size sha=$digest"
    for col in "$a" "$b"; do grep -Fx "$marker" "$col/../checkpoint.journal"; done
    n=100000503; [[ $scale == 100m ]] || n=1000000665
    OPENBLAS_NUM_THREADS=1 python3 -B "$(dirname "$0")/posting_lists.py" "$a" "$work/shipped.$scale" "$n"
    OPENBLAS_NUM_THREADS=1 python3 -B "$(dirname "$0")/posting_lists.py" "$b" "$work/split.$scale" "$n"
    cmp "$work/shipped.$scale" "$work/split.$scale"
    printf 'cmp=equal file=derived_postings bytes=%s sha256=%s\n' "$(stat -c%s "$work/split.$scale")" "$(sha256sum "$work/split.$scale" | cut -d' ' -f1)"
    cmp "$shipped/index" "$split/index"
    test "$(sha256sum "$split/index" | cut -d' ' -f1)" = "$pin"
    printf 'cmp=equal file=index bytes=%s sha256=%s pin=exact\n' "$(stat -c%s "$split/index")" "$pin"
done
