#!/bin/bash
# Tests pi-backup-scrub.sh with a fake btrfs, smartctl and curl.
# Run from the repo root (needs Docker; nothing touches the Pi):
#   docker run --rm --tmpfs /mnt/pool -v "$PWD":/repo:ro debian:12-slim bash /repo/pi/tests/scrub.sh
# Checks are single-quoted on purpose: check() evals them after each run.
# shellcheck disable=SC2016,SC2034
set -u
SCRUB=/repo/pi/usr/local/sbin/pi-backup-scrub.sh
mkdir -p /tmp/fake
cat > /tmp/fake/btrfs <<'B'
#!/bin/bash
echo "btrfs $*" >> /tmp/btrfs.log
case "$1" in
  scrub) if [ -n "${SCRUB_ERRORS:-}" ]; then echo "Error summary:    csum=1"; else echo "Error summary:    no errors found"; fi ;;
  device) echo "[/dev/nvme0n1p1].write_io_errs 0" ;;
esac
B
cat > /tmp/fake/smartctl <<'S'
#!/bin/bash
echo "Critical Warning:                   0x00"
echo "Media and Data Integrity Errors:    0"
S
cat > /tmp/fake/curl <<'C'
#!/bin/bash
[ -z "${CURL_FAIL:-}" ] || exit 7
for a in "$@"; do case "$a" in @*) cp "${a#@}" /tmp/curl.body ;; http*) echo "$a" >> /tmp/curl.urls ;; esac; done
C
chmod +x /tmp/fake/*
touch /tmp/nvme0
export PATH=/tmp/fake:$PATH POOL=/mnt/pool DEV=/tmp/nvme0 BTRFS=/tmp/fake/btrfs SMARTCTL=/tmp/fake/smartctl
export HC_PING_URL=http://hc.example/abc
mkdir -p /mnt/pool/@system
STAMP=/mnt/pool/@system/pi-backup-scrub.last
MONTH=$(date +%Y-%m)
pass=0; fail=0
check() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fail=$((fail+1)); fi; }
run() { rm -f /tmp/curl.urls /tmp/curl.body /tmp/btrfs.log; bash "$SCRUB"; rc=$?; }
scrubs() { grep -c "scrub start" /tmp/btrfs.log 2>/dev/null || echo 0; }

run
check "first boot of the month: scrubs, exit 0" '[ $rc -eq 0 ] && [ "$(scrubs)" -eq 1 ]'
check "first boot: pings /start then success" '[ "$(paste -sd" " /tmp/curl.urls)" = "http://hc.example/abc/start http://hc.example/abc" ]'
check "first boot: stamps the month" '[ "$(cat $STAMP)" = "$MONTH" ]'

run
check "second boot: skips without scrub or ping" '[ $rc -eq 0 ] && [ "$(scrubs)" -eq 0 ] && [ ! -e /tmp/curl.urls ]'

echo 2026-12 > "$STAMP"; run
check "stamp from last month: scrubs again" '[ $rc -eq 0 ] && [ "$(scrubs)" -eq 1 ] && [ "$(cat $STAMP)" = "$MONTH" ]'

rm -f "$STAMP"; CURL_FAIL=1 run
check "no network: scrubs but leaves no stamp" '[ "$(scrubs)" -eq 1 ] && [ ! -e "$STAMP" ]'
run
check "next boot after no network: scrubs again" '[ "$(scrubs)" -eq 1 ] && [ "$(cat $STAMP)" = "$MONTH" ]'

rm -f "$STAMP"; SCRUB_ERRORS=1 run
check "scrub errors: exit 1, pings /fail with the log" '[ $rc -eq 1 ] && tail -1 /tmp/curl.urls | grep -qx "http://hc.example/abc/fail" && grep -q "FAIL: btrfs scrub found errors" /tmp/curl.body'
check "scrub errors: stamped, no retry every boot" '[ "$(cat $STAMP)" = "$MONTH" ]'

rm -f "$STAMP"; POOL=/mnt/notmounted run
check "pool missing: exit 1, pings /fail, no scrub" '[ $rc -eq 1 ] && tail -1 /tmp/curl.urls | grep -qx "http://hc.example/abc/fail" && [ "$(scrubs)" -eq 0 ]'

rm -f "$STAMP"; HC_PING_URL='' run
check "no URL: scrubs, no ping, stamps" '[ $rc -eq 0 ] && [ "$(scrubs)" -eq 1 ] && [ ! -e /tmp/curl.urls ] && [ "$(cat $STAMP)" = "$MONTH" ]'
echo "passed $pass, failed $fail"; [ $fail -eq 0 ]
