from dotenv import load_dotenv
import os
from synology_api import core_backup
import pyotp
import requests
import time
import subprocess

load_dotenv()

dsm_ip = os.getenv("DSM_IP")
dsm_port = os.getenv("DSM_PORT")
dsm_account = os.getenv("DSM_ACCOUNT")
dsm_password = os.getenv("DSM_PASSWORD")
dsm_totp_secret = os.getenv("DSM_TOTP_SECRET")
next_boot_time = os.getenv("NEXT_BOOT_TIME")
# Optional Healthchecks.io ping URL: alerts when the Pi never wakes, DSM cannot
# be reached, or today's backup did not succeed.
hc_ping_url = os.getenv("HC_PING_URL")

BACKUP_TASK_ID = 1


def hc_ping(suffix="", body=""):
    """Ping Healthchecks.io; never let a failed ping stop the shutdown."""
    if not hc_ping_url:
        return
    try:
        requests.post(hc_ping_url + suffix, data=body.encode(), timeout=10)
    except requests.RequestException as error:
        print(f"Healthchecks.io ping failed: {error}")


def backup_succeeded_today(result, today):
    """True when the task's last run succeeded on `today` ("YYYY/MM/DD").

    A backup that did not run today keeps yesterday's success time, so a
    missed run counts as a failure too.
    """
    return result.get("last_bkp_result") == "done" and str(
        result.get("last_bkp_success_time", "")
    ).startswith(today)


def summarize(result):
    return (
        f"result={result.get('last_bkp_result')} "
        f"last_success={result.get('last_bkp_success_time')} "
        f"error={result.get('last_bkp_error') or '-'}"
    )


def main():
    hc_ping("/start")

    try:
        # Calculate TOTP
        totp = pyotp.TOTP(dsm_totp_secret)

        # Login to DSM
        backup_service = core_backup.Backup(
            dsm_ip,
            dsm_port,
            dsm_account,
            dsm_password,
            secure=True,
            cert_verify=False,
            dsm_version=7,
            debug=True,
            otp_code=totp.now(),
        )

        # Get backup task status
        backup_task_status = backup_service.backup_task_status(taskid=BACKUP_TASK_ID)

        # Check if backup is running, if so wait until it's done
        while backup_task_status["data"]["status"] == "backup":
            progress = backup_task_status["data"]["progress"]["progress"]
            print(f"Backup Running! Progress: {progress}")
            time.sleep(30)
            backup_task_status = backup_service.backup_task_status(taskid=BACKUP_TASK_ID)

        result = backup_service.backup_task_result(taskid=BACKUP_TASK_ID)["data"]
    except Exception as error:
        # Leave the Pi running, as before, so it can be looked at.
        hc_ping("/fail", f"could not read the backup from DSM: {error}")
        raise

    if backup_succeeded_today(result, time.strftime("%Y/%m/%d")):
        hc_ping("", summarize(result))
    else:
        hc_ping("/fail", summarize(result))

    # Clear wakealarm
    print("Not running, setting RTC wakealarm and shutting down the pi.")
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
