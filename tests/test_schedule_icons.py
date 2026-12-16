import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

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


class NotificationRepetitionTests(unittest.TestCase):
    def test_notification_uses_message_repetitions_and_sound(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        with (
            patch.object(main, "LAMETRIC_DEVICE_IP", "192.0.2.1"),
            patch.object(main, "LAMETRIC_API_KEY", "test-key"),
            patch.object(main, "NAS_HOST", "192.0.2.2"),
            patch.object(main, "MESSAGE_REPETITIONS", 4),
            patch.object(main, "NOTIFICATION_INTERVAL_SECONDS", 30),
            patch("app.main.urlopen", return_value=response) as urlopen,
        ):
            main.send_notification("Test message", Path("test.mp3"))

        payload = json.loads(urlopen.call_args.args[0].data)
        self.assertEqual(payload["model"]["cycles"], 4)
        self.assertEqual(payload["model"]["frames"], [
            {"icon": main.ICON_ID, "text": "Test message"}
        ])
        self.assertEqual(payload["model"]["sound"]["url"], "http://192.0.2.2:8000/sounds/test.mp3")

    def test_interval_repeats_keep_sound_on_each_notification(self):
        entry = main.ScheduleEntry(1, 8, 0, None, "Test message")
        sound = Path("test.mp3")
        with (
            patch.object(main, "NOTIFICATION_REPETITIONS", 3),
            patch.object(main, "NOTIFICATION_INTERVAL_SECONDS", 30),
            patch.object(main, "send_notification") as send_notification,
            patch("app.main.time.sleep") as sleep,
        ):
            main.run_entry(entry, None, sound)

        self.assertEqual(send_notification.call_count, 3)
        self.assertTrue(all(call.args[1] == sound for call in send_notification.call_args_list))
        self.assertEqual(sleep.call_count, 2)
        sleep.assert_called_with(30)


if __name__ == "__main__":
    unittest.main()
