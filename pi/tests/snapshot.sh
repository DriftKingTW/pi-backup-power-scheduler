#!/bin/bash
# Tests pi-backup-snapshot.sh and pi-backup-snapshot-report.sh with a fake btrbk and curl.
# Run from the repo root (needs Docker; nothing touches the Pi):
#   docker run --rm --tmpfs /mnt/pool -v "$PWD":/repo:ro debian:12-slim bash /repo/pi/tests/snapshot.sh
# Checks are single-quoted on purpose: check() evals them after each run.
# shellcheck disable=SC2016,SC2034
set -u
SNAP=/repo/pi/usr/local/sbin/pi-backup-snapshot.sh
REP=/repo/pi/usr/local/sbin/pi-backup-snapshot-report.sh
mkdir -p /tmp/fake
cat > /tmp/fake/btrbk <<'B'
#!/bin/bash
[ -z "${BTRBK_FAIL:-}" ] || exit 1
case "$3" in
  snapshot) d="$POOL/.snapshots/@hb.$(date +%Y%m%dT%H%M%S%N)"; mkdir -p "$d/x.hbk"; head -c "${NEWSIZE:-1000000}" /dev/zero > "$d/x.hbk/data" ;;
  prune) echo pruned >> /tmp/prune.log ;;
esac
B
cat > /tmp/fake/curl <<'C'
#!/bin/bash
for a in "$@"; do case "$a" in @*) cp "${a#@}" /tmp/curl.body ;; http*) echo "$a" > /tmp/curl.url ;; esac; done
C
chmod +x /tmp/fake/*
export PATH=/tmp/fake:$PATH BTRBK=/tmp/fake/btrbk STATE_DIR=/tmp/state
pass=0; fail=0
check() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fail=$((fail+1)); fi; }
prunes() { wc -l < /tmp/prune.log 2>/dev/null || echo 0; }
report() { rm -f /tmp/curl.url /tmp/curl.body; HC_SNAPSHOT_PING_URL=http://hc.example/abc bash "$REP"; }

POOL=/mnt/notmounted bash "$SNAP"; rc=$?
check "pool missing: exit 0" '[ $rc -eq 0 ]'
check "pool missing: status fail" '[ "$(cat /tmp/state/status)" = fail ]'
report; check "pool missing: pings /fail" '[ "$(cat /tmp/curl.url)" = http://hc.example/abc/fail ]'

export POOL=/mnt/pool; mkdir -p /mnt/pool/@hb
NEWSIZE=1000000 bash "$SNAP"; rc=$?
check "first snapshot: ok and pruned" '[ $rc -eq 0 ] && [ "$(cat /tmp/state/status)" = ok ] && [ "$(prunes)" -eq 1 ]'
NEWSIZE=950000 bash "$SNAP"; rc=$?
check "5% smaller: ok and pruned" '[ $rc -eq 0 ] && [ "$(cat /tmp/state/status)" = ok ] && [ "$(prunes)" -eq 2 ]'
report; check "ok: pings success" '[ "$(cat /tmp/curl.url)" = http://hc.example/abc ] && grep -q "status: ok" /tmp/curl.body'
NEWSIZE=500000 bash "$SNAP"; rc=$?
check "47% smaller: exit 0, status fail, no prune" '[ $rc -eq 0 ] && [ "$(cat /tmp/state/status)" = fail ] && [ "$(prunes)" -eq 2 ]'
report; check "guard: pings /fail with the log" '[ "$(cat /tmp/curl.url)" = http://hc.example/abc/fail ] && grep -q "SHRINK GUARD TRIPPED" /tmp/curl.body'
BTRBK_FAIL=1 bash "$SNAP"; rc=$?
check "btrbk error: non-zero exit, status fail" '[ $rc -ne 0 ] && [ "$(cat /tmp/state/status)" = fail ] && grep -q "snapshot script failed" /tmp/state/log'
rm -rf /tmp/state; report; check "no status: pings /fail" '[ "$(cat /tmp/curl.url)" = http://hc.example/abc/fail ] && grep -q "status: missing" /tmp/curl.body'
rm -f /tmp/curl.url; bash "$REP"; check "no URL: no ping" '[ ! -e /tmp/curl.url ]'
echo "passed $pass, failed $fail"; [ $fail -eq 0 ]
