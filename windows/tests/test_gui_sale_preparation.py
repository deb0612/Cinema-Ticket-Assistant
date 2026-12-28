"""Real Qt widgets, mocked browser opener, no live network."""
from datetime import datetime, timedelta
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication, QEvent
from shiboken6 import isValid
from PySide6.QtWidgets import QApplication, QWidget

from windows.core.sale_preparation import make_plan, SalePreparation
from windows.core.sale_reminder import TAIPEI_TIME
from windows.core.task_model import BookingTask, TaskStatus
from windows.ui import sale_preparation_dialog as gui


class SalePreparationGuiTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.owner = QWidget()
        self.owner.write_log = Mock()
        self.owner._capture_closing = False
        self.sale = datetime(2030, 1, 2, 12, tzinfo=TAIPEI_TIME)
        self.clock = Mock(return_value=self.sale-timedelta(minutes=2))
        self.task = BookingTask(task_name="預約", status=TaskStatus.PRESALE.value,
                                sale_datetime="2030-01-02 12:00")
        self.plan = make_plan(self.task, None, now=self.clock())
        self.reader = Mock(return_value=self.plan)
        self.opener = Mock(return_value=True)
        self.session = SalePreparation(self.plan, reader=self.reader, clock=self.clock,
                                       opener=self.opener)
        self.dialog = gui.SalePreparationDialog(self.owner, self.session)
        self.dialog.timer.stop()

    def tearDown(self):
        if self.dialog is not None and isValid(self.dialog):
            self.dialog.close()
        extra = getattr(self.owner, "_sale_preparation_dialog", None)
        if extra is not None and isValid(extra):
            extra.close()
        self.owner.close()
        self.owner.deleteLater()
        self.dialog = None
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def test_initial_countdown_and_modeless(self):
        self.assertFalse(self.dialog.isModal())
        self.assertIn("00:02:00", self.dialog.countdown.text())
        self.assertTrue(self.dialog.arm_button.isEnabled())
        self.assertFalse(self.dialog.cancel_button.isEnabled())
        self.opener.assert_not_called()

    def test_explicit_arm_click_and_due(self):
        self.dialog.arm_button.click()
        self.assertTrue(self.dialog.cancel_button.isEnabled())
        self.assertFalse(self.dialog.now_button.isEnabled())
        self.opener.assert_not_called()
        self.clock.return_value = self.sale
        self.dialog._tick()
        self.dialog._tick()
        self.opener.assert_called_once_with(self.plan.target_url)
        self.assertIn("已送出", self.dialog.status.text())

    def test_manual_button_no_arm(self):
        self.dialog.now_button.click()
        self.opener.assert_called_once_with(self.plan.target_url)
        self.assertEqual(self.session.state, "READY")
        self.assertTrue(self.dialog.arm_button.isEnabled())

    def test_cancel_button(self):
        self.dialog.arm_button.click()
        self.dialog.cancel_button.click()
        self.clock.return_value = self.sale
        self.dialog._tick()
        self.opener.assert_not_called()
        self.assertIn("已取消", self.dialog.status.text())

    def test_close_cancels(self):
        self.dialog.arm_button.click()
        self.dialog.close()
        self.clock.return_value = self.sale
        self.session.tick()
        self.opener.assert_not_called()
        self.assertEqual(self.session.state, "CANCELLED")

    def test_escape_cancels(self):
        self.dialog.arm_button.click()
        self.dialog.reject()
        self.clock.return_value = self.sale
        self.session.tick()
        self.opener.assert_not_called()
        self.assertEqual(self.session.state, "CANCELLED")

    def test_expired_arm_disabled(self):
        self.clock.return_value = self.sale
        self.dialog._render()
        self.assertFalse(self.dialog.arm_button.isEnabled())
        self.assertTrue(self.dialog.now_button.isEnabled())

    def test_single_window_reuse(self):
        self.owner.database = SimpleNamespace(db_path=Path("test.db"))
        self.owner.selected_task_id = Mock(return_value=self.task.task_id)
        with patch.object(gui, "read_plan", return_value=self.plan) as reader, patch.object(gui, "_clock", self.clock):
            gui.open_sale_preparation(self.owner)
            first = self.owner._sale_preparation_dialog
            self.assertIsNotNone(first)
            first.timer.stop()
            gui.open_sale_preparation(self.owner)
            self.assertIs(first, self.owner._sale_preparation_dialog)
            reader.assert_called_once()
            first.close()


if __name__ == "__main__":
    main(verbosity=2)
