import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import main


class ScheduleIconParsingTests(unittest.TestCase):
    def load_lines(self, lines):
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        schedule_path = Path(temporary_directory.name) / "schedule.txt"
        schedule_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        with patch.object(main, "SCHEDULE_FILE", schedule_path):
            return main.load_schedule()

    def test_existing_daily_entry_uses_default_icon(self):
        entry = self.load_lines(["13:45 The afternoon has started"])[0]
        self.assertIsNone(entry.weekday)
        self.assertIsNone(entry.icon)
        self.assertEqual(entry.message, "The afternoon has started")

    def test_legacy_bare_weekday_remains_supported(self):
        entry = self.load_lines(["08:00 1 Monday reminder"])[0]
        self.assertEqual(entry.weekday, 1)
        self.assertIsNone(entry.icon)

    def test_bracketed_weekday_and_static_icon(self):
        entry = self.load_lines(["08:00 [1] [i8879] Monday reminder"])[0]
        self.assertEqual(entry.weekday, 1)
        self.assertEqual(entry.icon, "i8879")
        self.assertEqual(entry.message, "Monday reminder")

    def test_daily_animated_icon_without_weekday(self):
        entry = self.load_lines(["10:30 [a1234] Animated reminder"])[0]
        self.assertIsNone(entry.weekday)
        self.assertEqual(entry.icon, "a1234")
        self.assertEqual(entry.message, "Animated reminder")


if __name__ == "__main__":
    unittest.main()
