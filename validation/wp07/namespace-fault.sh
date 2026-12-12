#!/usr/bin/env bash
# Development-only network namespace. The host network/firewall are never edited.
set -euo pipefail
project=$(pwd -P)
[[ "$project" == /home/gabriele/rust-develop/minimalMonitor/validation/wp07/run-* ]]
if [[ "${1:-}" != --inner ]]; then
  binary=$(realpath "${1:?pass the release binary}")
  mode=${2:-staggered}
  [[ "$mode" == staggered || "$mode" == synchronized ]]
  [[ "$binary" == "$project"/target/release/minimalmonitor && -x "$binary" ]]
  mkdir -p target evidence
  work=$(mktemp -d "$project/target/wp07-netns-XXXXXXXX")
  chmod 711 "$work"
  mkfifo -m 666 "$work/commands" "$work/acks"
  export WP07_PARENT_NETNS
  WP07_PARENT_NETNS=$(readlink /proc/self/ns/net)
  exec unshare --user --map-auto --map-current-user --setuid 0 --setgid 0 \
    --keep-caps --net --fork --kill-child bash "$0" --inner "$work" "$binary" "$mode"
fi
work=$2
binary=$3
mode=$4
[[ "$work" == "$project"/target/wp07-netns-* && "$binary" == "$project"/target/release/minimalmonitor ]]
[[ -n "${WP07_PARENT_NETNS:-}" && $(readlink /proc/self/ns/net) != "$WP07_PARENT_NETNS" ]]
ip link set lo up
printf '1000 1000' > /proc/sys/net/ipv4/ping_group_range
# The namespace has only loopback, and all other egress is rejected defensively.
nft add table inet wp07_guard
nft 'add chain inet wp07_guard output { type filter hook output priority -10; policy drop; }'
nft add rule inet wp07_guard output oifname lo accept
(
  while IFS= read -r command; do
    case "$command" in
      drop)
        if nft add table inet wp07_fault && \
           nft 'add chain inet wp07_fault input { type filter hook input priority 0; policy accept; }' && \
           nft add rule inet wp07_fault input ip daddr 127.0.0.2 drop; then answer=ok; else answer=error; fi ;;
      allow) if nft delete table inet wp07_fault; then answer=ok; else answer=error; fi ;;
      *) answer=error ;;
    esac
    printf '%s\n' "$answer" > "$work/acks"
  done < "$work/commands"
) &
helper=$!
trap 'kill "$helper" 2>/dev/null || true; wait "$helper" 2>/dev/null || true' EXIT
setpriv --reuid=1000 --regid=1000 --clear-groups --bounding-set=-all \
  --inh-caps=-all --ambient-caps=-all --no-new-privs \
  python3 validation/wp07/namespace-fault.py "$binary" "$work" "$mode"
