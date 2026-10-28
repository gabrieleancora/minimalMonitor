#!/usr/bin/env bash
# WP06-R1 correction validation in a fresh approved directory; no production access.
set -euo pipefail
project=$(pwd -P)
[ "$project" = /home/gabriele/rust-develop/minimalMonitor/validation/wp06/r1-20261027 ]
base=/home/gabriele/rust-develop/minimalMonitor/validation/wp06
mkdir -p .tmp .cargo evidence
container() { podman --root "$base/containers" --runroot "$base/run" --tmpdir "$project/.tmp" --storage-driver vfs --events-backend=file "$@"; }
image=$(container image inspect --format '{{.Id}}' localhost/minimalmonitor-wp06-builder)
printf '%s\n' "$image" > evidence/builder-image.txt
container run --rm --cap-drop all --security-opt no-new-privileges \
    --sysctl 'net.ipv4.ping_group_range=1000 1000' --userns keep-id --user 1000:1000 \
    -v "$project:/work:z" -v "$base/workspace/.cargo:/work/.cargo:z" \
    -e CARGO_NET_OFFLINE=true -e WP06_BUILDER_IMAGE="$image" \
    -e WP06_SOURCE_REVISION="${WP06_SOURCE_REVISION:?record source base}" \
    -e WP06_PACKAGE_ROOT=target/wp06-r1-review localhost/minimalmonitor-wp06-builder \
    bash -c 'set -euo pipefail; rustup component add --toolchain 1.98.1 rustfmt clippy; rustc -Vv; getconf GNU_LIBC_VERSION; id; bash deploy/build/build.sh; python3 validation/wp06/test-preflight.py' \
    > evidence/debian-r1.log 2>&1
printf 'WP06_R1_DEBIAN_PASS\n'
