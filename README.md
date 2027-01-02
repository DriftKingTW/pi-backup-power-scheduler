# Pi Backup Power Scheduler

## Description

This script is a backup power scheduler for Raspberry Pi 5 (or older Pi w/ RTC module) running as a backup server for DSM HyperBackup. It lets you shut down your Raspberry Pi to save energy after the backup is done and then automatically start it up before the next backup event.

The Pi never logs in to DSM. Instead, a job on the NAS reads the backup's result after it finishes and pings a [Healthchecks.io](https://healthchecks.io) check (see [nas-gdrive-backup](https://github.com/DriftKingTW/nas-gdrive-backup)'s `check-hyperbackup.sh`; that repo is private, the idea is simple). The Pi polls that check with a **read-only** API key and halts once today's ping has arrived, success or failure. If no ping has come by `HALT_DEADLINE` (07:00 by default), it halts anyway as soon as no rsync connection, `btrfs scrub` or `pi-backup-scrub.service` is running. So the off-site Pi holds no NAS credentials, and a password change on the NAS cannot keep it running.

## System files on the Pi

The Pi's own setup around this script (read-only snapshots at boot with a shrink guard, both the snapshot and the monthly scrub reported to Healthchecks.io, the rsync daemon) lives in [`pi/`](pi/README.md), with paths that mirror the Pi's filesystem.

## Installation

1. Creat a `Scripts` folder under `$HOME`

   ```shell
   mkdir ~/Scripts && cd ./Scripts
   ```

2. Clone the repository:

   ```shell
   git clone https://github.com/driftkingtw/pi-backup-power-scheduler.git
   ```

3. Create and activate a Python virtual environment:

   ```shell
   cd pi-backup-power-scheduler/
   python -m venv venv
   source venv/bin/activate
   ```

4. Install the required dependencies:

   ```shell
   pip install -r requirements.txt
   ```

5. Add `.env` configuration

   ```shell
   cp .env.example .env
   ```

6. Configure environment variables in the `.env` file.

   ```shell
   nano .env
   ```

   ```dotenv
   NEXT_BOOT_TIME=LINUX_DATE_STRING (Like 'tomorrow 03:50')
   HC_API_KEY_READONLY=READ_ONLY_API_KEY_FROM_THE_HEALTHCHECKS_PROJECT
   HC_CHECK_SLUG=SLUG_OF_THE_CHECK_THE_NAS_PINGS (default nas-rsync-to-offsite-pi)
   WAIT_SINCE=04:00     # a ping after this time today counts as today's report
   HALT_DEADLINE=07:00  # without a report, halt from this time once rsync and scrub are idle
   BTRFS_POOL_PATH=/mnt/pool  # mountpoint checked for an active btrfs scrub (optional)
   SCRUB_UNIT=pi-backup-scrub.service  # unit whose SMART check and ping must finish before a halt (optional)
   ```


7. Run script

   ```shell
   python main.py
   ```

## Usage

1. Configure HyperBackup service and backup schedule in DSM
2. Follwing the [Pi Official RTC Guide](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#real-time-clock-rtc) to enable the low-power mode for wakealarm on Pi
3. (Optional) Connect RTC backup battery
4. Edit crontab

   ```shell
   crontab -e
   ```

5. Add cron task (replace `USERNAME` with your username and adjust cron schedule to your liking, ex: set it to run 30 minutes after the scheduled backup starts)

   ```shell
   HOME=/home/USERNAME

   30 4 * * * /bin/bash -c 'source $HOME/Scripts/pi-backup-power-scheduler/venv/bin/activate && python $HOME/Scripts/pi-backup-power-scheduler/main.py'
   ```

6. Make sure your script has executable permissions

   ```shell
   chmod +x ~/Scripts/pi-backup-power-scheduler/main.py
   ```

7. Check crontab task with `crontab -l`

## Tests

```shell
python -m unittest -v
```

The tests stub Healthchecks.io, the RTC and the shutdown, so they are safe to run anywhere.

## License

This project is licensed under the MIT License. See the LICENSE.md file for more details.
