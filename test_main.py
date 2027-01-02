"""Tests for main.py without Healthchecks.io, the RTC or a shutdown.

Run with: python -m unittest -v
dotenv and requests are replaced by stubs, and subprocess.run is always
patched where main() runs, so nothing here can halt the machine.
"""
import datetime as dt
import sys
import types
import unittest
from unittest import mock

for name in ("dotenv", "requests"):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["dotenv"].load_dotenv = lambda *a, **k: None


class RequestException(Exception):
    pass


sys.modules["requests"].RequestException = RequestException
sys.modules["requests"].get = None

import main  # noqa: E402

TZ = dt.timezone(dt.timedelta(hours=8))
AT_0430 = dt.datetime(2026, 12, 4, 4, 30, tzinfo=TZ)
AT_0715 = dt.datetime(2026, 12, 4, 7, 15, tzinfo=TZ)


def response(last_ping):
    checks = [{"name": "nas-rsync-to-offsite-pi", "last_ping": last_ping}]
    return mock.Mock(raise_for_status=lambda: None, json=lambda: {"checks": checks})


class HaltReason(unittest.TestCase):
    def reason(self, current, ping=None, busy=False, scrubbing=False, unit=False, key="ro-key"):
        get = mock.Mock(return_value=response(ping))
        with mock.patch.object(main, "hc_api_key", key), \
                mock.patch.object(main.requests, "get", get, create=True), \
                mock.patch.object(main, "rsync_busy", return_value=busy), \
                mock.patch.object(main, "scrub_busy", return_value=scrubbing), \
                mock.patch.object(main, "scrub_unit_busy", return_value=unit):
            return main.halt_reason(current), get

    def test_todays_report_but_scrub_unit_still_running_waits(self):
        # The scrub itself has finished; the unit still has SMART and its ping to do.
        reason, _ = self.reason(AT_0430, "2026-12-03T20:12:00+00:00", unit=True)
        self.assertIsNone(reason)

    def test_deadline_but_scrub_unit_still_running_waits(self):
        reason, _ = self.reason(AT_0715, None, unit=True)
        self.assertIsNone(reason)

    def test_todays_report_halts(self):
        reason, get = self.reason(AT_0430, "2026-12-03T20:12:00+00:00")  # 04:12 in UTC+8
        self.assertIn("reported today's backup at 04:12", reason)
        self.assertEqual(get.call_args.kwargs["params"], {"slug": "nas-rsync-to-offsite-pi"})
        self.assertEqual(get.call_args.kwargs["headers"], {"X-Api-Key": "ro-key"})

    def test_todays_report_but_rsync_busy_waits(self):
        reason, _ = self.reason(AT_0430, "2026-12-03T20:12:00+00:00", busy=True)
        self.assertIsNone(reason)

    def test_todays_report_but_scrub_busy_waits(self):
        reason, _ = self.reason(AT_0430, "2026-12-03T20:12:00+00:00", scrubbing=True)
        self.assertIsNone(reason)

    def test_yesterdays_report_waits(self):
        reason, _ = self.reason(AT_0430, "2026-12-02T20:12:00+00:00")
        self.assertIsNone(reason)

    def test_report_before_wait_since_waits(self):
        reason, _ = self.reason(AT_0430, "2026-12-03T19:30:00+00:00")  # 03:30 local
        self.assertIsNone(reason)

    def test_no_ping_yet_waits(self):
        reason, _ = self.reason(AT_0430, None)
        self.assertIsNone(reason)

    def test_deadline_and_idle_halts(self):
        reason, _ = self.reason(AT_0715, None, busy=False)
        self.assertIn("no report by 07:00", reason)

    def test_deadline_but_rsync_busy_waits(self):
        reason, _ = self.reason(AT_0715, None, busy=True)
        self.assertIsNone(reason)

    def test_deadline_but_scrub_busy_waits(self):
        reason, _ = self.reason(AT_0715, None, scrubbing=True)
        self.assertIsNone(reason)

    def test_no_key_falls_back_to_the_deadline(self):
        reason, get = self.reason(AT_0430, "2026-12-03T20:12:00+00:00", key=None)
        self.assertIsNone(reason)
        get.assert_not_called()

    def test_healthchecks_unreachable_waits(self):
        get = mock.Mock(side_effect=RequestException("timeout"))
        with mock.patch.object(main, "hc_api_key", "ro-key"), \
                mock.patch.object(main.requests, "get", get, create=True), \
                mock.patch.object(main, "rsync_busy", return_value=False), \
                mock.patch.object(main, "scrub_busy", return_value=False):
            self.assertIsNone(main.halt_reason(AT_0430))


class Main(unittest.TestCase):
    def test_waits_then_sets_the_alarm_and_halts(self):
        reasons = iter([None, None, "the NAS reported today's backup at 04:12"])
        with mock.patch.object(main, "halt_reason", side_effect=lambda current: next(reasons)), \
                mock.patch.object(main.time, "sleep") as sleep, \
                mock.patch.object(main.subprocess, "run") as run:
            main.main()
        self.assertEqual(sleep.call_count, 2)
        commands = [c.args[0] for c in run.call_args_list]
        self.assertIn("wakealarm", commands[1])
        self.assertEqual(commands[-1], "sudo halt")


class RsyncBusy(unittest.TestCase):
    def test_reads_established_connections_on_873(self):
        with mock.patch.object(main.subprocess, "run", return_value=mock.Mock(stdout="ESTAB 0 0 ...\n")) as run:
            self.assertTrue(main.rsync_busy())
        self.assertEqual(run.call_args.args[0], ["ss", "-Htn", "state", "established", "( sport = :873 )"])
        with mock.patch.object(main.subprocess, "run", return_value=mock.Mock(stdout="")):
            self.assertFalse(main.rsync_busy())


class ScrubBusy(unittest.TestCase):
    def test_detects_running_and_finished_scrub(self):
        running = mock.Mock(returncode=0, stdout="UUID: abc\nStatus:           running\n")
        with mock.patch.object(main.subprocess, "run", return_value=running) as run:
            self.assertTrue(main.scrub_busy())
        self.assertEqual(run.call_args.args[0], ["sudo", "btrfs", "scrub", "status", "/mnt/pool"])

        finished = mock.Mock(returncode=0, stdout="UUID: abc\nStatus:           finished\n")
        with mock.patch.object(main.subprocess, "run", return_value=finished):
            self.assertFalse(main.scrub_busy())

    def test_ignores_errors_or_missing_btrfs(self):
        failed = mock.Mock(returncode=1, stdout="")
        with mock.patch.object(main.subprocess, "run", return_value=failed):
            self.assertFalse(main.scrub_busy())
        with mock.patch.object(main.subprocess, "run", side_effect=FileNotFoundError):
            self.assertFalse(main.scrub_busy())


class ScrubUnitBusy(unittest.TestCase):
    def state(self, value):
        return mock.Mock(returncode=0, stdout=value + "\n")

    def test_busy_while_the_unit_runs(self):
        with mock.patch.object(main.subprocess, "run", return_value=self.state("activating")) as run:
            self.assertTrue(main.scrub_unit_busy())
        self.assertEqual(
            run.call_args.args[0],
            ["systemctl", "show", "--property=ActiveState", "--value", "pi-backup-scrub.service"],
        )

    def test_idle_once_the_oneshot_has_ended(self):
        for value in ("inactive", "failed", ""):
            with mock.patch.object(main.subprocess, "run", return_value=self.state(value)):
                self.assertFalse(main.scrub_unit_busy(), value)

    def test_ignores_missing_systemctl(self):
        with mock.patch.object(main.subprocess, "run", side_effect=FileNotFoundError):
            self.assertFalse(main.scrub_unit_busy())


if __name__ == "__main__":
    unittest.main()
