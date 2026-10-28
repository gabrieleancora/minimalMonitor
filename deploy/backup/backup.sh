#!/usr/bin/env bash
# Run only under an explicit production backup/scheduling assignment.
set -euo pipefail
[ "$(id -u)" = 0 ]
unit=minimalmonitor.service
state=$(systemctl show "$unit" -p ActiveState --value)
restart=false
case "$state" in
 active) restart=true ;;
 inactive|failed) ;;
 *) printf 'backup: service is transitioning\n' >&2; exit 1 ;;
esac
finish() {
    status=$?
    trap - EXIT
    if "$restart"; then
        if ! systemctl start "$unit"; then exit 1; fi
        ready=false
        for attempt in $(seq 1 50); do
            if curl --fail --silent --max-time 2 http://127.0.0.1:18080/health/ready >/dev/null; then ready=true; break; fi
            sleep .2
        done
        if ! "$ready"; then printf 'backup: restart not ready\n' >&2; exit 1; fi
    fi
    exit "$status"
}
trap finish EXIT
if "$restart"; then systemctl stop "$unit"; fi
runuser -u minimalmonitor -- /opt/minimalmonitor/current/minimalmonitor backup /etc/minimalmonitor/config.toml
sha256sum /var/lib/minimalmonitor/recovery.db
stat -c '%s snapshot bytes' /var/lib/minimalmonitor/recovery.db
