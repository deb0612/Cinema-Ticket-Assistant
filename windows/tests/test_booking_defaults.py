import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtWidgets import QApplication

from windows.core.task_model import (
    BookingTask,
    Cinema,
    MonitoringSettings,
    MODEL_VERSION,
)
from windows.storage.database import TaskDatabase
from windows.ui.task_dialog import TaskDialog


class BookingDefaultsTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = (
            QApplication.instance()
            or QApplication([])
        )

    def assert_new_defaults(self, task):
        self.assertEqual(task.ticket_type, "全票")
        self.assertEqual(task.ticket_count, 1)
        self.assertFalse(
            task.monitoring.require_adjacent_seats
        )
        self.assertEqual(
            task.seat_preference, "有位就買"
        )

    def assert_dialog_defaults(self, dialog):
        self.assertEqual(
            dialog.ticket_type.currentText(), "全票"
        )
        self.assertEqual(dialog.ticket_count.value(), 1)
        self.assertFalse(
            dialog.require_adjacent.isChecked()
        )
        self.assertEqual(
            dialog.seat_preference.currentText(),
            "有位就買"
        )

    def make_legacy_task(self):
        task = BookingTask.create(
            Cinema.VIESHOW.value
        )
        task.task_name = "Legacy Vieshow Task"
        task.movie_name = "Legacy Movie"
        task.ticket_type = "愛心票"
        task.ticket_count = 2
        task.seat_preference = "中間區域優先"
        task.monitoring.require_adjacent_seats = True
        return task

    def test_01_model_version(self):
        self.assertEqual(MODEL_VERSION, "1.1.0")

    def test_02_direct_model_defaults(self):
        self.assert_new_defaults(BookingTask())

    def test_03_monitoring_defaults(self):
        self.assertFalse(
            MonitoringSettings().require_adjacent_seats
        )

    def test_04_vieshow_defaults(self):
        self.assert_new_defaults(
            BookingTask.create(Cinema.VIESHOW.value)
        )

    def test_05_showtimes_defaults(self):
        self.assert_new_defaults(
            BookingTask.create(Cinema.SHOWTIMES.value)
        )

    def test_06_legacy_serialization(self):
        legacy = self.make_legacy_task()
        restored = BookingTask.from_dict(
            legacy.to_dict()
        )
        self.assertEqual(
            restored.to_dict(), legacy.to_dict()
        )

    def test_07_legacy_database_roundtrip(self):
        legacy = self.make_legacy_task()

        with TemporaryDirectory() as temp:
            db = TaskDatabase(
                Path(temp) / "legacy.db"
            )
            db.save_task(legacy)
            restored = db.get_task(legacy.task_id)

            self.assertEqual(
                restored.to_dict(),
                legacy.to_dict()
            )

    def test_08_legacy_dialog_preservation(self):
        legacy = self.make_legacy_task()
        dialog = TaskDialog(legacy)

        self.assertEqual(
            dialog.ticket_type.currentText(),
            "愛心票"
        )
        self.assertEqual(
            dialog.ticket_count.value(), 2
        )
        self.assertTrue(
            dialog.require_adjacent.isChecked()
        )
        self.assertEqual(
            dialog.seat_preference.currentText(),
            "中間區域優先"
        )

        dialog.reject()

    def test_09_new_dialog_defaults(self):
        dialog = TaskDialog()
        self.assert_dialog_defaults(dialog)
        dialog.reject()

    def test_10_switch_cinema_defaults(self):
        dialog = TaskDialog()

        dialog.seat_preference.setCurrentText(
            "後排優先"
        )
        dialog.cinema.setCurrentText(
            Cinema.SHOWTIMES.value
        )
        self.assert_dialog_defaults(dialog)

        dialog.cinema.setCurrentText(
            Cinema.VIESHOW.value
        )
        self.assert_dialog_defaults(dialog)

        dialog.reject()

    def test_11_preserve_custom_settings(self):
        task = BookingTask.create(
            Cinema.SHOWTIMES.value
        )
        task.ticket_count = 3
        task.seat_preference = "後排優先"
        task.monitoring.require_adjacent_seats = True

        dialog = TaskDialog(task)

        self.assertEqual(
            dialog.ticket_count.value(), 3
        )
        self.assertTrue(
            dialog.require_adjacent.isChecked()
        )
        self.assertEqual(
            dialog.seat_preference.currentText(),
            "後排優先"
        )

        dialog.reject()

    def test_12_preserve_existing_options(self):
        dialog = TaskDialog()

        self.assertGreaterEqual(
            dialog.ticket_type.findText("愛心票"), 0
        )
        self.assertGreaterEqual(
            dialog.seat_preference.findText("不限座位"), 0
        )
        self.assertGreaterEqual(
            dialog.seat_preference.findText("有位就買"), 0
        )

        dialog.reject()


if __name__ == "__main__":
    unittest.main(verbosity=2)
