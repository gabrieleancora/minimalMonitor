#!/usr/bin/env bash
# Development-only qualification. Never install or alter host services/sysctls.
set -euo pipefail
project=$(pwd -P)
[[ "$project" == /home/gabriele/rust-develop/minimalMonitor/validation/wp07/run-* ]]
base=/home/gabriele/rust-develop/minimalMonitor/validation/wp06
mkdir -p .tmp evidence target
container() { podman --root "$base/containers" --runroot "$base/run" --tmpdir "$project/.tmp" --storage-driver vfs --events-backend=file "$@"; }
image=$(container image inspect --format '{{.Id}}' localhost/minimalmonitor-wp06-builder)
printf '%s\n' "$image" > evidence/builder-image.txt
# Use only for an owner-assigned dependency update; no lockfile mutation.
if [[ "${WP07_FETCH:-0}" == 1 ]]; then
  container run --rm --cap-drop all --security-opt no-new-privileges \
    --userns keep-id --user 1000:1000 -v "$project:/work:z" -v "$base/workspace/.cargo:/work/.cargo:z" \
    "$image" cargo fetch --locked > evidence/fetch.log 2>&1
fi
container run --rm --cap-drop all --security-opt no-new-privileges \
  --sysctl 'net.ipv4.ping_group_range=1000 1000' --userns keep-id --user 1000:1000 \
  -v "$project:/work:z" -v "$base/workspace/.cargo:/work/.cargo:z" \
  -e CARGO_NET_OFFLINE=true "$image" bash -c '
set -euo pipefail
rustc -Vv
getconf GNU_LIBC_VERSION
uname -mr
id
for check in fmt clippy test release recovery interrupted proxy pull preflight; do
  case "$check" in
    fmt) cargo fmt --all -- --check ;;
    clippy) cargo clippy --locked --all-targets -- -D warnings ;;
    test) cargo test --locked ;;
    release) cargo build --release --locked ;;
    recovery) python3 validation/wp06/recovery.py target/release/minimalmonitor ;;
    interrupted) python3 validation/wp06/interrupted-restore.py target/release/minimalmonitor ;;
    proxy) /usr/bin/python3 validation/wp06/proxy.py target/release/minimalmonitor ;;
    pull) python3 validation/wp06/test-pull.py target/release/minimalmonitor ;;
    preflight) python3 validation/wp06/test-preflight.py ;;
  esac > "evidence/$check.log" 2>&1
  printf "%s PASS\n" "$check"
done
sha256sum target/release/minimalmonitor
stat -c "%s bytes" target/release/minimalmonitor
ldd target/release/minimalmonitor
' > evidence/linux-checks.log 2>&1
binary=$(find target/debug/deps -maxdepth 1 -type f -executable -name 'probe_transports-*' | head -n 1)
container run --rm --cap-drop all --security-opt no-new-privileges \
  --sysctl 'net.ipv4.ping_group_range=1 0' --userns keep-id --user 1000:1000 \
  -v "$project:/work:z" "$image" "/work/$binary" --exact native_ping_permission_is_a_local_fault --ignored > evidence/ping-denied.log 2>&1
container run --rm --cap-drop all --security-opt no-new-privileges \
  --sysctl 'net.ipv4.ping_group_range=1000 1000' --userns keep-id --user 1000:1000 \
  -v "$project:/work:z" "$image" "/work/$binary" --exact native_ping_v4_v6_and_system_dns_are_real_platform_checks > evidence/ping-allowed.log 2>&1
printf 'WP07_LINUX_CHECKS_PASS\n'
