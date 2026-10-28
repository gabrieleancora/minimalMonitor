#!/usr/bin/env bash
# Authorized development workspace only; no shared tooling or host service edits.
set -euo pipefail
project=$(pwd -P)
[ "$project" = /home/gabriele/rust-develop/minimalMonitor/validation/wp06/workspace ]
mkdir -p .tmp evidence
container() {
    podman --root "$project/../containers" --runroot "$project/../run" \
        --tmpdir "$project/.tmp" --storage-driver vfs --events-backend=file "$@"
}
container build -f deploy/build/Containerfile -t minimalmonitor-wp06-builder . > evidence/builder-final.log 2>&1
image=$(container image inspect --format '{{.Id}}' localhost/minimalmonitor-wp06-builder)
printf '%s\n' "$image" > evidence/builder-image.txt
container run --rm --sysctl 'net.ipv4.ping_group_range=1000 1000' \
    --userns keep-id --user 1000:1000 -v "$project:/work:z" \
    -e WP06_BUILDER_IMAGE="$image" -e WP06_SOURCE_REVISION="${WP06_SOURCE_REVISION:?record source base revision}" \
    -e WP06_PACKAGE_ROOT="${WP06_PACKAGE_ROOT:-target/wp06-final}" \
    localhost/minimalmonitor-wp06-builder bash -c \
    'bash deploy/build/build.sh && /usr/bin/python3 validation/wp06/proxy.py target/release/minimalmonitor && python3 validation/wp06/test-pull.py target/release/minimalmonitor && python3 validation/wp06/test-preflight.py' \
    > evidence/debian-final.log 2>&1
binary=$(find target/debug/deps -maxdepth 1 -type f -executable -name 'probe_transports-*' | head -n 1)
[ -n "$binary" ]
container run --rm --cap-drop all --security-opt no-new-privileges \
    --sysctl 'net.ipv4.ping_group_range=1 0' --userns keep-id --user 1000:1000 \
    -v "$project:/work:z" localhost/minimalmonitor-wp06-builder \
    "/work/$binary" --exact native_ping_permission_is_a_local_fault --ignored > evidence/ping-denied.log 2>&1
container run --rm --cap-drop all --security-opt no-new-privileges \
    --sysctl 'net.ipv4.ping_group_range=1000 1000' --userns keep-id --user 1000:1000 \
    -v "$project:/work:z" localhost/minimalmonitor-wp06-builder \
    "/work/$binary" --exact native_ping_v4_v6_and_system_dns_are_real_platform_checks > evidence/ping-allowed.log 2>&1
container run --rm --userns keep-id --user 1000:1000 -v "$project:/work:z" -e WP06_PACKAGE_ROOT="${WP06_PACKAGE_ROOT:-target/wp06-final}" localhost/minimalmonitor-wp06-builder \
    bash -c 'rustc -Vv; getconf GNU_LIBC_VERSION; uname -mr; dpkg-query -W nginx systemd libc6; sha256sum target/release/minimalmonitor; stat -c "%s bytes" target/release/minimalmonitor; ldd target/release/minimalmonitor; cd "${WP06_PACKAGE_ROOT:-target/wp06-final}/minimalmonitor-0.1.0" && sha256sum -c SHA256SUMS' > evidence/artifact-final.log 2>&1
printf 'DEBIAN_LOCAL_CI_PASS\n'
