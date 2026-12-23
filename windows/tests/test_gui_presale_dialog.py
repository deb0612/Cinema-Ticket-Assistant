from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main

from PySide6.QtWidgets import QApplication, QDialog
from windows.core.sale_reminder import TAIPEI_TIME
from windows.core.task_model import TaskStatus
from windows.core.presale_plan import build_presale_task
from windows.storage.database import TaskDatabase
from windows.ui.presale_dialog import PresaleDialog


class PresaleDialogTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_save_without_movie_or_sale_time(self):
        dialog = PresaleDialog()
        dialog._accept()
        task = dialog.get_task()
        self.assertEqual(task.status, TaskStatus.PRESALE.value)
        self.assertEqual(task.movie_name, "")
        self.assertEqual(task.sale_datetime, "")
        self.assertFalse(task.monitoring.enabled)

    def test_shortcut_timezone(self):
        dialog = PresaleDialog(clock=lambda: datetime(2030,1,2,12,0,30,tzinfo=TAIPEI_TIME))
        dialog.set_relative_time(2)
        self.assertTrue(dialog.sale_enabled.isChecked())
        self.assertTrue(dialog.sale_time.isEnabled())
        dialog._accept()
        self.assertEqual(dialog.get_task().sale_datetime, "2030-01-02T12:03:00+08:00")

    def test_edit_preserves_task_identity(self):
        task = build_presale_task(cinema="威秀影城", ticket_type="愛心票", ticket_count=2)
        dialog = PresaleDialog(task=task)
        self.assertEqual(dialog.ticket_type.currentText(), "愛心票")
        self.assertEqual(dialog.ticket_count.value(), 2)
        dialog.movie.setText("五月天")
        dialog._accept()
        self.assertEqual(dialog.get_task().task_id, task.task_id)
        self.assertEqual(dialog.get_task().movie_name, "五月天")
        self.assertEqual(task.movie_name, "")

    def test_cancel_does_not_return_task(self):
        dialog = PresaleDialog()
        dialog.reject()
        with self.assertRaises(ValueError):
            dialog.get_task()

    def test_real_database_roundtrip(self):
        task = build_presale_task(cinema="威秀影城", ticket_count=2)
        with TemporaryDirectory() as tmp:
            db = TaskDatabase(Path(tmp) / "presale.db")
            db.save_task(task)
            self.assertEqual(db.get_task(task.task_id).to_dict(), task.to_dict())


if __name__ == "__main__":
    main(verbosity=2)
