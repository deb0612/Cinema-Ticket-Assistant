from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QDialog
from shiboken6 import delete, isValid
from windows.core.sale_reminder import TAIPEI_TIME
from windows.core.task_model import TaskStatus
from windows.core.presale_plan import build_presale_task
from windows.storage.database import TaskDatabase
from windows.ui.presale_dialog import PresaleDialog


class PresaleDialogTests(TestCase):
    @classmethod
    def setUpClass(cls):
        existing = QApplication.instance()
        cls.owns_app = existing is None
        cls.app = existing if existing is not None else QApplication([])

    @classmethod
    def tearDownClass(cls):
        # Destroy only a QApplication created by this test class in its own
        # standalone process; never tear down a shared test runner's app.
        app = cls.app
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
        if cls.owns_app and __name__ == "__main__":
            app.quit()
            delete(app)
        cls.app = None

    def make_dialog(self, **kwargs):
        dialog = PresaleDialog(**kwargs)
        self.addCleanup(self.dispose_dialog, dialog)
        return dialog

    def dispose_dialog(self, dialog):
        # Shortcut-button lambdas capture the dialog; close and destroy the
        # QObject tree before the QApplication/interpreter is finalized.
        if isValid(dialog):
            dialog.close()
            delete(dialog)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def test_save_without_movie_or_sale_time(self):
        dialog = self.make_dialog()
        dialog._accept()
        task = dialog.get_task()
        self.assertEqual(task.status, TaskStatus.PRESALE.value)
        self.assertEqual(task.movie_name, "")
        self.assertEqual(task.sale_datetime, "")
        self.assertFalse(task.monitoring.enabled)

    def test_shortcut_timezone(self):
        dialog = self.make_dialog(clock=lambda: datetime(2030,1,2,12,0,30,tzinfo=TAIPEI_TIME))
        dialog.set_relative_time(2)
        self.assertTrue(dialog.sale_enabled.isChecked())
        self.assertTrue(dialog.sale_time.isEnabled())
        dialog._accept()
        self.assertEqual(dialog.get_task().sale_datetime, "2030-01-02T12:03:00+08:00")

    def test_edit_preserves_task_identity(self):
        task = build_presale_task(cinema="威秀影城", ticket_type="愛心票", ticket_count=2)
        dialog = self.make_dialog(task=task)
        self.assertEqual(dialog.ticket_type.currentText(), "愛心票")
        self.assertEqual(dialog.ticket_count.value(), 2)
        dialog.movie.setText("五月天")
        dialog._accept()
        self.assertEqual(dialog.get_task().task_id, task.task_id)
        self.assertEqual(dialog.get_task().movie_name, "五月天")
        self.assertEqual(task.movie_name, "")

    def test_cancel_does_not_return_task(self):
        dialog = self.make_dialog()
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
