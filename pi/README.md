# System files on the Pi

Everything outside this script that makes the Pi a backup target: read-only snapshots of the backup at boot, a monthly scrub, and the rsync daemon. Paths below mirror the Pi's filesystem. Values that identify the network (IP addresses, the disk's UUID) are placeholders here; the real ones live only on the Pi.

| File | What it does |
| --- | --- |
| `usr/local/sbin/pi-backup-snapshot.sh` + `pi-backup-snapshot.service` | At boot, before `rsync.service`: a read-only `btrbk` snapshot of `@hb`, then prune, unless the newest `.hbk` shrank by more than 20 % (then it keeps every snapshot and logs a warning). Leaves `ok` or `fail` and its log in `/run/pi-backup-snapshot/` |
| `usr/local/sbin/pi-backup-snapshot-report.sh` + `pi-backup-snapshot-report.service` | Once the network is up: pings a Healthchecks.io check with that result, success or `/fail` with the log (shrink guard tripped, pool missing, script failed). A daily check, so a day without a boot alerts too |
| `etc/btrbk/btrbk.conf` | Snapshots in `/mnt/pool/.snapshots`, kept `14d 8w 6m` |
| `usr/local/sbin/pi-backup-scrub.sh` + `pi-backup-scrub.service` + `.timer` | Monthly `btrfs scrub` (in the foreground), `btrfs device stats` and NVMe SMART. Pings a Healthchecks.io check: `/start`, then success, or `/fail` with the log on any error. The timer starts it at every boot; it skips itself once this month's result has reached Healthchecks.io (the month is in `/mnt/pool/@system/pi-backup-scrub.last`), so a boot without network runs it again the next day |
| `etc/pi-backup/healthchecks.env.example` | The ping URLs for the scrub and snapshot checks |
| `tests/snapshot.sh`, `tests/scrub.sh` | Test the snapshot and scrub scripts in a Debian container with a fake `btrbk`, `btrfs`, `smartctl` and `curl` (see Install or update) |
| `etc/rsyncd.conf` | Module `backup` = `/mnt/backup` (`@hb`) only, chrooted, reachable only from the NAS |

## Layout these files expect

A btrfs filesystem on the NVMe with subvolumes `@hb` (the backup, the only thing rsync sees), `@system` (journal) and a `.snapshots` directory (`chmod 700`). `/etc/fstab`:

```text
UUID=<btrfs uuid> /mnt/pool   btrfs defaults,noatime,subvolid=5,nofail 0 0
UUID=<btrfs uuid> /mnt/backup btrfs defaults,noatime,subvol=@hb,nofail 0 0
/mnt/pool/@system/journal /var/log/journal none bind,nofail,x-systemd.requires-mounts-for=/mnt/pool 0 0
```

The root filesystem is a read-only overlay. `/boot/firmware/cmdline.txt` starts with `overlayroot=tmpfs:recurse=0`: without `recurse=0` the overlay also covers `/mnt/backup`, and backups are written to RAM and lost at the next boot. On a Pi 5 with the 4 KiB-page kernel (to match the 4 KiB btrfs sectors), `config.txt` ends with:

```text
kernel=kernel8.img
initramfs initramfs8 followkernel
```

Without the `initramfs` line the Pi 5 loads the 16 KiB-page initramfs, finds no overlay module and boots read-write. After any boot change, `findmnt -no FSTYPE /` must say `overlay`.

## Install or update

Changes in the overlay vanish at the next boot, so write them into the lower layer through `overlayroot-chroot`, which passes stdin through. From the Mac, in the repo root (list files, never directories, so tar does not touch the modes of `/etc` or `/usr`):

```bash
COPYFILE_DISABLE=1 tar --no-mac-metadata --no-xattrs -C pi -cf - \
  usr/local/sbin/pi-backup-snapshot.sh usr/local/sbin/pi-backup-snapshot-report.sh usr/local/sbin/pi-backup-scrub.sh \
  etc/systemd/system/pi-backup-snapshot.service etc/systemd/system/pi-backup-snapshot-report.service \
  etc/systemd/system/pi-backup-scrub.service etc/systemd/system/pi-backup-scrub.timer \
  etc/btrbk/btrbk.conf \
  | ssh pi-backup 'sudo overlayroot-chroot tar -xf - -C / --no-same-owner'
ssh pi-backup 'sudo overlayroot-chroot sh -c "ln -sf /dev/null /etc/systemd/system/btrbk.timer && systemctl enable pi-backup-snapshot.service pi-backup-snapshot-report.service pi-backup-scrub.timer && sync"'
ssh pi-backup 'sudo reboot'
```

The `btrbk.timer` mask matters: Debian's daily `btrbk run` prunes without the shrink guard. The ping URLs go in `/etc/pi-backup/healthchecks.env` (`HC_PING_URL=...` for the scrub, `HC_SNAPSHOT_PING_URL=...` for the snapshot; root, mode 600) in the lower layer; they are never committed. Without `HC_SNAPSHOT_PING_URL` the report does nothing.

Before installing a change to the snapshot or scrub scripts, run their tests from the repo root (Docker; nothing touches the Pi):

```bash
docker run --rm --tmpfs /mnt/pool -v "$PWD":/repo:ro debian:12-slim bash /repo/pi/tests/snapshot.sh
docker run --rm --tmpfs /mnt/pool -v "$PWD":/repo:ro debian:12-slim bash /repo/pi/tests/scrub.sh
```

**Why the scrub timer is not `OnCalendar=monthly`:** `Persistent=true` keeps its stamp in `/var/lib/systemd/timers`, which is in the tmpfs overlay and gone at every boot. Without the stamp, systemd does not catch up a run missed while the Pi was off (checked with systemd 252, Debian 12's version): it schedules the next one, always at midnight on the 1st, when the Pi is off. The January 2027 scrub never ran because of this. Check the lower layer read-only under `/media/root-ro`. When `overlayroot-chroot` exits it may say `[/media/root-ro] is still mounted read/write` (mount point busy): the files are written, and the reboot puts the lower layer back to read-only.

`rsyncd.conf` needs the NAS's addresses in `hosts allow` and a `/etc/rsyncd.secrets` (mode 600) that is not in this repo.

`main.py` itself runs from the user's crontab:

```text
30 4 * * * /bin/bash -c 'source $HOME/Scripts/pi-backup-power-scheduler/venv/bin/activate && python $HOME/Scripts/pi-backup-power-scheduler/main.py'
```

It never halts while `btrfs scrub` runs or `pi-backup-scrub.service` is still active, so the monthly scrub (about 40 minutes for 920 GiB), its SMART check and its Healthchecks.io ping all finish before the Pi shuts down.
