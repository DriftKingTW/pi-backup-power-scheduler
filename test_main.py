"""Tests for main.py without DSM, the RTC or a shutdown.

Run with: python -m unittest -v
The third-party modules are replaced by stubs, and subprocess.run is always
patched, so nothing here can halt the machine.
"""
import sys
import types
import unittest
from unittest import mock

# Stub the third-party modules before importing main.
for name in ("dotenv", "synology_api", "pyotp", "requests"):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["dotenv"].load_dotenv = lambda *a, **k: None
sys.modules["synology_api"].core_backup = types.SimpleNamespace(Backup=None)
sys.modules["pyotp"].TOTP = lambda secret: types.SimpleNamespace(now=lambda: "000000")


class RequestException(Exception):
    pass


sys.modules["requests"].RequestException = RequestException
sys.modules["requests"].post = None

import main  # noqa: E402

TODAY = "2026/12/03"


def result(outcome="done", success="2026/12/03 04:18:02"):
    return {"last_bkp_result": outcome, "last_bkp_success_time": success, "last_bkp_error": ""}


class FakeBackup:
    def __init__(self, statuses, last_result):
        self.statuses = list(statuses)
        self.last_result = last_result

    def __call__(self, *args, **kwargs):
        return self

    def backup_task_status(self, taskid):
        return {"data": {"status": self.statuses.pop(0), "progress": {"progress": 50}}}

    def backup_task_result(self, taskid):
        return {"data": self.last_result}


class BackupSucceededToday(unittest.TestCase):
    def test_done_today(self):
        self.assertTrue(main.backup_succeeded_today(result(), TODAY))

    def test_done_but_last_success_yesterday(self):
        self.assertFalse(main.backup_succeeded_today(result(success="2026/12/02 04:18:02"), TODAY))

    def test_failed_or_partial(self):
        for outcome in ("fail", "partial", "suspend", "none"):
            self.assertFalse(main.backup_succeeded_today(result(outcome=outcome), TODAY))

    def test_missing_fields(self):
        self.assertFalse(main.backup_succeeded_today({}, TODAY))


class Main(unittest.TestCase):
    def run_main(self, backup, raises=None):
        pings = []
        post = mock.Mock(side_effect=lambda url, data, timeout: pings.append(url))
        with mock.patch.object(main, "hc_ping_url", "https://hc.example.com/pi"), \
                mock.patch.object(main.requests, "post", post, create=True), \
                mock.patch.object(main.core_backup, "Backup", backup), \
                mock.patch.object(main.time, "strftime", return_value=TODAY), \
                mock.patch.object(main.time, "sleep"), \
                mock.patch.object(main.subprocess, "run") as run:
            if raises:
                with self.assertRaises(raises):
                    main.main()
            else:
                main.main()
        return pings, run

    def test_success_pings_and_halts(self):
        pings, run = self.run_main(FakeBackup(["none"], result()))
        self.assertEqual(pings, ["https://hc.example.com/pi/start", "https://hc.example.com/pi"])
        self.assertEqual(run.call_args_list[-1].args[0], "sudo halt")

    def test_waits_for_a_running_backup(self):
        backup = FakeBackup(["backup", "backup", "none"], result())
        pings, _ = self.run_main(backup)
        self.assertEqual(backup.statuses, [])
        self.assertEqual(pings[-1], "https://hc.example.com/pi")

    def test_failed_backup_pings_fail_and_still_halts(self):
        pings, run = self.run_main(FakeBackup(["none"], result(outcome="fail")))
        self.assertEqual(pings[-1], "https://hc.example.com/pi/fail")
        self.assertEqual(run.call_args_list[-1].args[0], "sudo halt")

    def test_no_backup_today_pings_fail(self):
        pings, _ = self.run_main(FakeBackup(["none"], result(success="2026/12/02 04:18:02")))
        self.assertEqual(pings[-1], "https://hc.example.com/pi/fail")

    def test_dsm_unreachable_pings_fail_and_stays_on(self):
        def unreachable(*args, **kwargs):
            raise ConnectionError("no route to host")

        pings, run = self.run_main(unreachable, raises=ConnectionError)
        self.assertEqual(pings, ["https://hc.example.com/pi/start", "https://hc.example.com/pi/fail"])
        run.assert_not_called()


class HcPing(unittest.TestCase):
    def test_no_url_sends_nothing(self):
        post = mock.Mock()
        with mock.patch.object(main, "hc_ping_url", None), \
                mock.patch.object(main.requests, "post", post, create=True):
            main.hc_ping("/start")
        post.assert_not_called()

    def test_a_failed_ping_is_not_fatal(self):
        post = mock.Mock(side_effect=RequestException("timeout"))
        with mock.patch.object(main, "hc_ping_url", "https://hc.example.com/pi"), \
                mock.patch.object(main.requests, "post", post, create=True):
            main.hc_ping("/start")
        post.assert_called_once()


if __name__ == "__main__":
    unittest.main()
