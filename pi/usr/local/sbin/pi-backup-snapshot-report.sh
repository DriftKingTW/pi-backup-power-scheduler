#!/usr/bin/env bash
# Sends the outcome of this boot's pi-backup-snapshot.service to Healthchecks.io:
# success, or /fail with the log when the shrink guard tripped, the pool was
# missing or the script failed. Runs once the network is up (the snapshot runs
# before it, at early boot). Without HC_SNAPSHOT_PING_URL it does nothing.
set -uo pipefail

STATE_DIR="${STATE_DIR:-/run/pi-backup-snapshot}"
[ -n "${HC_SNAPSHOT_PING_URL:-}" ] || exit 0

status=$(cat "${STATE_DIR}/status" 2>/dev/null || echo missing)
body=$(mktemp)
trap 'rm -f "${body}"' EXIT
{
  echo "status: ${status}"
  cat "${STATE_DIR}/log" 2>/dev/null || echo "no snapshot log for this boot"
} >"${body}"

case "${status}" in
  ok) suffix="" ;;
  *) suffix="/fail" ;;
esac

# Wi-Fi can take a while after network-online; retry for about two minutes.
curl -fsS -m 10 --retry 8 --retry-delay 15 --retry-all-errors -o /dev/null \
  --data-binary @"${body}" "${HC_SNAPSHOT_PING_URL}${suffix}" \
  || logger -t pi-backup-snapshot-report -p user.warning "Healthchecks.io ping (${status}) failed"
