from dotenv import load_dotenv
import datetime as dt
import os
import requests
import subprocess
import time

load_dotenv()

next_boot_time = os.getenv("NEXT_BOOT_TIME")
# The NAS, not the Pi, reads the backup's result: it pings a Healthchecks.io
# check once today's backup has finished (or failed). The Pi only needs a
# read-only API key to see that ping, and no DSM login at all.
hc_api_key = os.getenv("HC_API_KEY_READONLY")
hc_check_slug = os.getenv("HC_CHECK_SLUG", "nas-rsync-to-offsite-pi")
# A ping after this time today means the NAS has judged today's backup.
wait_since = os.getenv("WAIT_SINCE", "04:00")
# Without that ping, halt anyway from this time on, once rsync and scrub are idle.
halt_deadline = os.getenv("HALT_DEADLINE", "07:00")
# btrfs mountpoint to check for an active scrub before halting.
btrfs_pool_path = os.getenv("BTRFS_POOL_PATH", "/mnt/pool")
# The unit that runs the scrub, then the SMART check and its Healthchecks.io
# ping: the Pi must not halt in the seconds between the scrub and that ping.
scrub_unit = os.getenv("SCRUB_UNIT", "pi-backup-scrub.service")

HC_API = "https://healthchecks.io/api/v3/checks/"
POLL_SECONDS = 60


def now():
    return dt.datetime.now().astimezone()


def today_at(hhmm, current):
    hour, minute = (int(part) for part in hhmm.split(":"))
    return current.replace(hour=hour, minute=minute, second=0, microsecond=0)


def last_ping():
    """The check's last success or failure ping, or None if unknown."""
    if not hc_api_key:
        return None
    try:
        response = requests.get(
            HC_API, params={"slug": hc_check_slug}, headers={"X-Api-Key": hc_api_key}, timeout=15
        )
        response.raise_for_status()
        checks = response.json().get("checks", [])
    except (requests.RequestException, ValueError) as error:
        print(f"Could not read Healthchecks.io: {error}")
        return None
    if not checks or not checks[0].get("last_ping"):
        return None
    return dt.datetime.fromisoformat(checks[0]["last_ping"])


def rsync_busy():
    """True while the NAS has a connection open to the rsync daemon."""
    result = subprocess.run(
        ["ss", "-Htn", "state", "established", "( sport = :873 )"],
        capture_output=True,
        text=True,
    )
    return bool(result.stdout.strip())


def scrub_busy():
    """True while a btrfs scrub is actively running on the backup pool."""
    if not btrfs_pool_path:
        return False
    try:
        result = subprocess.run(
            ["sudo", "btrfs", "scrub", "status", btrfs_pool_path],
            capture_output=True,
            text=True,
        )
    except OSError:
        return False
    if result.returncode != 0:
        return False
    return any(
        line.strip().startswith("Status:") and "running" in line.lower()
        for line in result.stdout.splitlines()
    )


def scrub_unit_busy():
    """True while the scrub unit runs (scrub, SMART check, then its ping)."""
    if not scrub_unit:
        return False
    try:
        result = subprocess.run(
            ["systemctl", "show", "--property=ActiveState", "--value", scrub_unit],
            capture_output=True,
            text=True,
        )
    except OSError:
        return False
    return result.stdout.strip() in ("activating", "active", "deactivating", "reloading")


def halt_reason(current):
    """Why the Pi may halt now, or None to keep waiting."""
    # Never halt under an open rsync connection, an active btrfs scrub, or
    # while the scrub unit still has its SMART check or ping to do.
    if rsync_busy() or scrub_busy() or scrub_unit_busy():
        return None
    pinged = last_ping()
    if pinged is not None and pinged >= today_at(wait_since, current):
        return f"the NAS reported today's backup at {pinged.astimezone():%H:%M}"
    if current >= today_at(halt_deadline, current):
        return f"no report by {halt_deadline} and rsync/scrub are idle"
    return None


def main():
    while True:
        reason = halt_reason(now())
        if reason:
            print(f"Halting: {reason}.")
            break
        print("Waiting for the NAS to report today's backup...")
        time.sleep(POLL_SECONDS)

    # Clear wakealarm
    print("Setting RTC wakealarm and shutting down the pi.")
    subprocess.run("sudo sh -c 'echo 0 > /sys/class/rtc/rtc0/wakealarm'", shell=True)

    # Set wakealarm
    print("Setting wakealarm...")
    subprocess.run(
        f"date -d '{next_boot_time}' +'%s' | sudo tee /sys/class/rtc/rtc0/wakealarm",
        shell=True,
    )

    # Halt the system
    subprocess.run("sudo halt", shell=True)


if __name__ == "__main__":
    main()
