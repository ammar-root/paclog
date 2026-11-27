"""Tests for paclog. Run with: python3 -m unittest -v"""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

import paclog


FIXTURE = """\
[2024-04-28T21:10:02+0200] [PACMAN] Running 'pacman -Syu'
[2024-04-28T21:10:02+0200] [PACMAN] synchronizing package lists
[2024-04-28T21:10:09+0200] [ALPM] transaction started
[2024-04-28T21:10:09+0200] [ALPM] upgraded glibc (2.39-1 -> 2.39-2)
[2024-04-28T21:10:09+0200] [ALPM] upgraded bash (5.2.026-1 -> 5.2.026-2)
[2024-04-28T21:10:10+0200] [ALPM] installed python-pytest (8.2.0-1)
[2024-04-28T21:10:11+0200] [ALPM] transaction completed
[2024-05-01T10:22:31+0200] [ALPM] transaction started
[2024-05-01T10:22:31+0200] [ALPM] upgraded glibc (2.39-2 -> 2.39-3)
[2024-05-01T10:22:32+0200] [ALPM] upgraded python (3.12.2-1 -> 3.12.3-1)
[2024-05-01T10:22:32+0200] [ALPM] removed python-pytest (8.2.0-1)
[2024-05-01T10:22:33+0200] [ALPM] transaction completed
[2024-05-03T08:00:00+0200] [ALPM] upgraded glibc (2.39-3 -> 2.39-4)
[2024-05-03T08:00:01+0200] [ALPM] warning: /etc/pacman.conf installed as /etc/pacman.conf.pacnew
not a log line at all
"""


class ParseTests(unittest.TestCase):
    def test_parse_counts_actions(self):
        events = paclog.parse_log(FIXTURE)
        self.assertEqual(len(events), 7)
        self.assertEqual(sum(1 for e in events if e.action == "upgraded"), 5)
        self.assertEqual(sum(1 for e in events if e.action == "installed"), 1)
        self.assertEqual(sum(1 for e in events if e.action == "removed"), 1)

    def test_parse_ignores_pacman_section_and_noise(self):
        events = paclog.parse_log(FIXTURE)
        names = [event.name for event in events]
        self.assertNotIn("Running 'pacman -Syu'", names)
        self.assertNotIn("transaction", names)

    def test_versions_are_captured(self):
        events = paclog.parse_log(FIXTURE)
        first = events[0]
        self.assertEqual(first.name, "glibc")
        self.assertEqual(first.old_version, "2.39-1")
        self.assertEqual(first.new_version, "2.39-2")
        self.assertEqual(first.version, "2.39-2")

    def test_timestamp_has_timezone(self):
        events = paclog.parse_log(FIXTURE)
        self.assertEqual(events[0].timestamp.utcoffset().total_seconds(), 7200)

    def test_broken_timestamp_is_skipped(self):
        events = paclog.parse_log("[not-a-date] [ALPM] upgraded x (1 -> 2)\n")
        self.assertEqual(events, [])

    def test_parse_timestamp(self):
        stamp = paclog.parse_timestamp("2024-05-01T10:22:31+0200")
        self.assertEqual(stamp.year, 2024)
        self.assertEqual(stamp.minute, 22)


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.events = paclog.parse_log(FIXTURE)

    def test_summarize(self):
        data = paclog.summarize(self.events)
        self.assertEqual(data["events"], 7)
        self.assertEqual(data["upgraded"], 5)
        self.assertEqual(data["installed"], 1)
        self.assertEqual(data["removed"], 1)
        self.assertEqual(data["unique_packages"], 4)
        self.assertTrue(data["first"].startswith("2024-04-28"))
        self.assertTrue(data["last"].startswith("2024-05-03"))

    def test_summarize_empty(self):
        data = paclog.summarize([])
        self.assertEqual(data["events"], 0)
        self.assertIsNone(data["first"])

    def test_top_packages_orders_by_count(self):
        rows = paclog.top_packages(self.events, limit=3)
        self.assertEqual(rows[0], {"package": "glibc", "count": 3})
        self.assertEqual(len(rows), 3)

    def test_top_packages_filters_by_action(self):
        rows = paclog.top_packages(self.events, limit=5, action="removed")
        self.assertEqual(rows, [{"package": "python-pytest", "count": 1}])

    def test_recent_returns_last_events(self):
        rows = paclog.recent(self.events, limit=2)
        self.assertEqual([row.name for row in rows], ["python-pytest", "glibc"])

    def test_recent_with_zero_limit(self):
        self.assertEqual(paclog.recent(self.events, limit=0), [])

    def test_filter_since(self):
        since = datetime(2024, 5, 1, tzinfo=timezone.utc).astimezone()
        filtered = paclog.filter_since(self.events, since)
        self.assertTrue(all(event.timestamp >= since for event in filtered))
        self.assertEqual(len(filtered), 4)

    def test_filter_since_none_returns_all(self):
        self.assertEqual(len(paclog.filter_since(self.events, None)), 7)

    def test_parse_since(self):
        self.assertIsNone(paclog.parse_since(None))
        parsed = paclog.parse_since("2024-05-01")
        self.assertEqual((parsed.year, parsed.month, parsed.day), (2024, 5, 1))
        self.assertIsNotNone(parsed.tzinfo)


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = Path(self.tmp.name) / "pacman.log"
        self.log.write_text(FIXTURE)

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = paclog.main(["--log", str(self.log), *args])
        return code, buffer.getvalue()

    def test_summary_text(self):
        code, out = self.run_cli("summary")
        self.assertEqual(code, 0)
        self.assertIn("upgraded        5", out)

    def test_summary_json(self):
        code, out = self.run_cli("summary", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["events"], 7)

    def test_top_json(self):
        code, out = self.run_cli("top", "--limit", "2", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)[0]["package"], "glibc")

    def test_recent_text(self):
        code, out = self.run_cli("recent", "--limit", "1")
        self.assertEqual(code, 0)
        self.assertIn("glibc", out)
        self.assertIn("2.39-3 -> 2.39-4", out)

    def test_since_filter(self):
        code, out = self.run_cli("summary", "--since", "2024-05-02", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["events"], 1)

    def test_bad_since_is_rejected(self):
        code, _ = self.run_cli("summary", "--since", "02/05/2024")
        self.assertEqual(code, 2)

    def test_missing_log_is_reported(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = paclog.main(["--log", str(Path(self.tmp.name) / "nope.log")])
        self.assertEqual(code, 2)

    def test_default_command_is_summary(self):
        code, out = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("events", out)


if __name__ == "__main__":
    unittest.main()
