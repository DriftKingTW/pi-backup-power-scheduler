#!/usr/bin/env bash
set -euo pipefail

POOL="/mnt/pool"
SNAP_DIR="${POOL}/.snapshots"
CONF="/etc/btrbk/btrbk.conf"

if ! mountpoint -q "${POOL}" || [ ! -d "${POOL}/@hb" ]; then
  logger -t pi-backup-snapshot -p user.warning "${POOL} or @hb not available; skipping snapshot"
  exit 0
fi

mkdir -p "${SNAP_DIR}"
chmod 700 "${SNAP_DIR}"

# Always take the read-only snapshot before checking shrink guard or pruning
/usr/bin/btrbk -c "${CONF}" snapshot

# Collect snapshots sorted oldest -> newest (timestamp_format long = YYYYMMDDTHHMM)
mapfile -t SNAPS < <(find "${SNAP_DIR}" -maxdepth 1 -mindepth 1 -type d -name '@hb.*' | sort)

if [ "${#SNAPS[@]}" -lt 2 ]; then
  logger -t pi-backup-snapshot "Fewer than 2 snapshots (${#SNAPS[@]}); running prune"
  /usr/bin/btrbk -c "${CONF}" prune
  exit 0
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
  logger -t pi-backup-snapshot -p user.warning "SHRINK GUARD TRIPPED: new=${NEW_BYTES} prev=${PREV_BYTES} (>20% drop from ${PREV_SNAP} to ${NEW_SNAP}); skipping prune"
  exit 0
fi

logger -t pi-backup-snapshot "Shrink guard OK (new=${NEW_BYTES}, prev=${PREV_BYTES}); running prune"
/usr/bin/btrbk -c "${CONF}" prune
