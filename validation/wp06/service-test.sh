#!/usr/bin/env bash
# ONLY in the isolated WP-06 Debian systemd container. No host installation.
set -euo pipefail
[ "$(cat /proc/1/comm)" = systemd ]
[ -f /work/deploy/systemd/minimalmonitor.service ]
[ ! -e /opt/minimalmonitor ]
groupadd --gid 1100 minimalmonitor
useradd --uid 1100 --gid 1100 --no-create-home --shell /usr/sbin/nologin minimalmonitor
install -d -m 0755 /opt/minimalmonitor/current
install -m 0755 /work/target/release/minimalmonitor /opt/minimalmonitor/current/minimalmonitor
install -d -m 0750 -o root -g minimalmonitor /etc/minimalmonitor
install -m 0640 -o root -g minimalmonitor /work/deploy/config/production.toml /etc/minimalmonitor/config.toml
install -m 0644 /work/deploy/systemd/minimalmonitor.service /etc/systemd/system/minimalmonitor.service
install -d /etc/systemd/journald@minimalmonitor.conf.d
install -m 0644 /work/deploy/systemd/journald.conf /etc/systemd/journald@minimalmonitor.conf.d/limits.conf
systemd-analyze verify /etc/systemd/system/minimalmonitor.service
systemctl daemon-reload
systemctl start minimalmonitor.service
for attempt in $(seq 1 100); do
    if curl --fail --silent http://127.0.0.1:18080/health/ready >/dev/null; then break; fi
    sleep .1
done
curl --fail --silent http://127.0.0.1:18080/health/ready
systemctl show minimalmonitor.service -p ActiveState -p MainPID -p MemoryCurrent -p MemoryPeak -p MemoryMax -p MemorySwapMax -p TasksCurrent -p NRestarts
pid=$(systemctl show minimalmonitor.service -p MainPID --value)
grep -E '^(Uid|Gid|Cap(Inh|Prm|Eff|Bnd|Amb)|NoNewPrivs|VmRSS|VmHWM):' "/proc/$pid/status"
# Both paths remain usable with all installed sandbox controls.
runuser -u minimalmonitor -- /opt/minimalmonitor/current/minimalmonitor backup /etc/minimalmonitor/config.toml && exit 1
systemctl stop minimalmonitor.service
[ "$(systemctl show minimalmonitor.service -p ExecMainStatus --value)" = 0 ]
inode=$(stat -c %i /var/lib/minimalmonitor/owner.lock)
runuser -u minimalmonitor -- /opt/minimalmonitor/current/minimalmonitor backup /etc/minimalmonitor/config.toml
runuser -u minimalmonitor -- /opt/minimalmonitor/current/minimalmonitor restore /etc/minimalmonitor/config.toml
[ "$(stat -c %i /var/lib/minimalmonitor/owner.lock)" = "$inode" ]
systemctl start minimalmonitor.service
for attempt in $(seq 1 100); do
    if curl --fail --silent http://127.0.0.1:18080/health/ready >/dev/null; then break; fi
    sleep .1
done
curl --fail --silent http://127.0.0.1:18080/health/ready
systemctl stop minimalmonitor.service
[ "$(systemctl show minimalmonitor.service -p ExecMainStatus --value)" = 0 ]
journalctl --namespace=minimalmonitor --disk-usage
printf '\nSERVICE_REHEARSAL_PASS\n'
