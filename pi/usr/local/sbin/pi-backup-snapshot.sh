#!/usr/bin/env bash
# At boot, before rsync: a read-only btrbk snapshot of @hb, then prune unless the
# newest .hbk shrank by more than 20 % (the shrink guard keeps every snapshot then).
# The outcome goes to the journal and to $STATE_DIR (status: ok or fail, plus the
# log), which pi-backup-snapshot-report.service sends to Healthchecks.io once the
# network is up. The exit code stays 0 for every handled case, so rsync still runs.
set -euo pipefail

POOL="${POOL:-/mnt/pool}"
SNAP_DIR="${POOL}/.snapshots"
CONF="/etc/btrbk/btrbk.conf"
BTRBK="${BTRBK:-/usr/bin/btrbk}"
STATE_DIR="${STATE_DIR:-/run/pi-backup-snapshot}"

mkdir -p "${STATE_DIR}"
LOG="${STATE_DIR}/log"
: >"${LOG}"
echo running >"${STATE_DIR}/status"

note() {
  local msg=$1 prio=${2:-info}
  echo "${msg}" | tee -a "${LOG}" | logger -t pi-backup-snapshot -p "user.${prio}"
}
finish() { echo "$1" >"${STATE_DIR}/status"; exit 0; }
# A command that fails under set -e leaves "fail" behind for the report.
# shellcheck disable=SC2329 # called by the EXIT trap
on_exit() {
  local rc=$?
  if [ "${rc}" -ne 0 ]; then
    note "snapshot script failed (exit ${rc})" warning
    echo fail >"${STATE_DIR}/status"
  fi
}
trap on_exit EXIT

if ! mountpoint -q "${POOL}" || [ ! -d "${POOL}/@hb" ]; then
  note "${POOL} or @hb not available; skipping snapshot" warning
  finish fail
fi

mkdir -p "${SNAP_DIR}"
chmod 700 "${SNAP_DIR}"

# Always take the read-only snapshot before checking shrink guard or pruning
"${BTRBK}" -c "${CONF}" snapshot

# Collect snapshots sorted oldest -> newest (timestamp_format long = YYYYMMDDTHHMM)
mapfile -t SNAPS < <(find "${SNAP_DIR}" -maxdepth 1 -mindepth 1 -type d -name '@hb.*' | sort)

if [ "${#SNAPS[@]}" -lt 2 ]; then
  note "Fewer than 2 snapshots (${#SNAPS[@]}); running prune"
  "${BTRBK}" -c "${CONF}" prune
  finish ok
fi

PREV_SNAP="${SNAPS[-2]}"
NEW_SNAP="${SNAPS[-1]}"

target_path() {
  local snap="$1"
  local hbk
  hbk=$(find "${snap}" -maxdepth 1 -mindepth 1 -type d -name '*.hbk' | head -n 1 || true)
  if [ -n "${hbk}" ]; then
    echo "${hbk}"
  else
    echo "${snap}"
  fi
}

PREV_BYTES=$(du -sb "$(target_path "${PREV_SNAP}")" | awk '{print $1}')
NEW_BYTES=$(du -sb "$(target_path "${NEW_SNAP}")" | awk '{print $1}')

if [ "${PREV_BYTES}" -gt 0 ] && [ $((NEW_BYTES * 100)) -lt $((PREV_BYTES * 80)) ]; then
  note "SHRINK GUARD TRIPPED: new=${NEW_BYTES} prev=${PREV_BYTES} (>20% drop from ${PREV_SNAP} to ${NEW_SNAP}); skipping prune" warning
  finish fail
fi

note "Shrink guard OK (new=${NEW_BYTES}, prev=${PREV_BYTES}); running prune"
"${BTRBK}" -c "${CONF}" prune
finish ok
