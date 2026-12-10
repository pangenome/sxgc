#!/usr/bin/env bash
# One arm at a time, fresh scratch, verified products. Only the pinned 1 GB
# corpus. Run on an otherwise idle box; the process check is necessary but
# not sufficient for an uncontended wall. No cache dropping or process kills.
set -euo pipefail
if [[ $# != 2 ]]; then echo "usage: $0 PATH/TO/xsa NEW_RECEIPT_DIR" >&2; exit 2; fi
idle() { if pgrep -f '[p]ile-head100' >/dev/null; then echo '100 GB build active; refusing performance run' >&2; exit 75; fi; }
idle
xsa=$(realpath "$1")
root=$(realpath -m "$2")
gitroot=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
pin=$(git -C "$gitroot" grep -h -oE '5aa10bac[0-9a-f]{56}' -- gates/receipts/pfp-scale/PINS.md)
input=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in
[[ -x $xsa && $(stat -c %s "$input/raw") == 1000000665 ]]
mkdir "$root"
for arm in consumers8 scanners2 scanners4 scanners8; do
    idle
    mkdir "$root/$arm"
    if [[ $arm == consumers8 ]]; then flag=(--consumers 8); else flag=(--scanners "${arm#scanners}"); fi
    (
        cd "$root/$arm"
        export XSA_SA_STRIDE=6
        /usr/bin/time -f 'wall_s=%e maxrss_kib=%M' -o time.log taskset -c 48-55 "$xsa" build \
            --pfp "$input/raw" --docs-map "$input/map" -T scratch -o index -m 8G -j 8 -v "${flag[@]}" >build.log 2>&1
        idle
        printf '%s  index\n' "$pin" | taskset -c 48-55 sha256sum -c - | tee pin.log
        if [[ $arm == consumers8 ]]; then
            grep -qF 'XSA_RUN_ENCODERS consumers=8 ' build.log
        else
            grep -qF "XSA_RANGE_FINISH scanners=${arm#scanners} " build.log
        fi
        cat time.log
        grep -E 'XSA_(IDENTITY|RANGE_FINISH|FINISH_TIME)|build --pfp: (rows|emit) ' build.log > phases.log
    )
done
