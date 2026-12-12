#!/usr/bin/env bash
# Isolated tmpfs /run and /var/log; never connect to the host journal.
set -euo pipefail
project=$(pwd -P)
[[ "$project" == /home/gabriele/rust-develop/minimalMonitor/validation/wp07/run-* ]]
base=/home/gabriele/rust-develop/minimalMonitor/validation/wp06
rootfs="$base/containers/vfs/dir/751c91248eb36e119c62b5baf06359f39ce3b7073cc5045ce17108d7610f5807"
mkdir -p target evidence
work=$(mktemp -d "$project/target/wp07-journal-XXXXXXXX")
mkdir "$work/etc"
cp -r sandbox-etc/. "$work/etc/"
chmod u+w "$work/etc/machine-id"
printf '0123456789abcdef0123456789abcdef\n' > "$work/etc/machine-id"
mkdir -p "$work/etc/systemd/journald@minimalmonitor.conf.d"
cp deploy/systemd/journald.conf "$work/etc/systemd/journald@minimalmonitor.conf.d/limits.conf"
exec bwrap --unshare-user --uid 0 --gid 0 --unshare-pid --unshare-net --die-with-parent \
  --ro-bind "$rootfs" / --ro-bind "$work/etc" /etc --ro-bind /sys /sys --dev /dev --proc /proc \
  --size 33554432 --tmpfs /run --size 536870912 --tmpfs /var/log \
  --size 67108864 --tmpfs /tmp --size 67108864 --tmpfs /var/tmp \
  --bind "$project" /mnt --chdir /mnt /usr/bin/python3 validation/wp07/journal-flood.py
