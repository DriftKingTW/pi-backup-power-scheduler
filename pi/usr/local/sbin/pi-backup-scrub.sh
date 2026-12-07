#!/usr/bin/env bash
# Monthly btrfs scrub + NVMe SMART check, reported to Healthchecks.io:
# /start when it begins, success when everything is clean, /fail with the
# log otherwise. Without HC_PING_URL it only logs to the journal.
set -uo pipefail

POOL=/mnt/pool
DEV=/dev/nvme0
LOG=$(mktemp)
trap 'rm -f "$LOG"' EXIT
failed=0

note() { echo "$*" | tee -a "$LOG" | logger -t pi-backup-scrub; }
fail() { note "FAIL: $*"; failed=1; }
ping_hc() {
  [ -n "${HC_PING_URL:-}" ] || return 0
  curl -fsS -m 10 --retry 5 -o /dev/null --data-binary @"$LOG" "${HC_PING_URL}$1" \
    || logger -t pi-backup-scrub -p user.warning "Healthchecks.io ping ($1) failed"
}

ping_hc /start

if ! mountpoint -q "$POOL"; then
  fail "$POOL is not mounted"
else
  note "btrfs scrub start -B $POOL"
  out=$(/usr/bin/btrfs scrub start -B "$POOL" 2>&1); rc=$?
  echo "$out" >>"$LOG"
  [ "$rc" -eq 0 ] || fail "btrfs scrub exited $rc"
  grep -qE '^Error summary: +no errors found' <<<"$out" || fail "btrfs scrub found errors"

  stats=$(/usr/bin/btrfs device stats --check "$POOL" 2>&1); rc=$?
  echo "$stats" >>"$LOG"
  [ "$rc" -eq 0 ] || fail "btrfs device stats are not all zero"
fi

if [ ! -e "$DEV" ]; then
  fail "$DEV is missing"
else
  smart=$(/usr/sbin/smartctl -H -A "$DEV" 2>&1); rc=$?
  echo "$smart" >>"$LOG"
  # smartctl exit bits 0-4: could not read the device, or it is failing.
  (( rc & 0x1F )) && fail "smartctl exited $rc"
  media=$(awk -F: '/Media and Data Integrity Errors/ {gsub(/[ ,]/, "", $2); print $2}' <<<"$smart")
  crit=$(awk -F: '/Critical Warning/ {gsub(/ /, "", $2); print $2}' <<<"$smart")
  note "NVMe SMART: media errors=${media:-unknown}, critical warning=${crit:-unknown}"
  [ "${media:-}" = 0 ] || fail "media and data integrity errors: ${media:-unknown}"
  [ "${crit:-}" = 0x00 ] || fail "critical warning: ${crit:-unknown}"
fi

if [ "$failed" -eq 0 ]; then
  note "scrub and SMART clean"
  ping_hc ""
else
  ping_hc /fail
  exit 1
fi
