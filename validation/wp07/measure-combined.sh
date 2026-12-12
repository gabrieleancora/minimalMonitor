#!/usr/bin/env bash
# Bound the controlled release-profile test and record process/cgroup memory.
set -euo pipefail
project=$(pwd -P)
[[ "$project" == /home/gabriele/rust-develop/minimalMonitor/validation/wp07/run-* ]]
binary=$(realpath "${1:?pass the release-profile test executable}")
[[ "$binary" == "$project"/target/release/deps/wp07_combined_notifications-* && -x "$binary" ]]
stamp=$(date -u +%Y%m%d-%H%M%S)
out="$project/evidence/combined-measure-$stamp"
mkdir "$out"
systemd-run --user --scope --quiet --unit="minimalmonitor-wp07-combined-$stamp" \
  -p MemoryHigh=96M -p MemoryMax=128M -p MemorySwapMax=0 \
  setpriv --no-new-privs /bin/bash -c '
    set +e
    /usr/bin/time -v -o "$2/time.txt" "$1" --exact fifteen_monitor_transitions_survive_telegram_outage_and_rate_limit --nocapture > "$2/test.log" 2>&1
    code=$?
    cg=$(cut -d: -f3 /proc/self/cgroup)
    if [[ "$cg" != /* ]]; then exit 90; fi
    for file in memory.max memory.high memory.peak memory.swap.max memory.swap.current memory.events; do
      printf "%s\n" "$file" >> "$2/cgroup.txt"
      cat "/sys/fs/cgroup$cg/$file" >> "$2/cgroup.txt" || exit 91
    done
    grep "^NoNewPrivs:" /proc/self/status >> "$2/cgroup.txt"
    exit "$code"
  ' -- "$binary" "$out"
cat "$out/test.log"
cat "$out/time.txt"
cat "$out/cgroup.txt"
