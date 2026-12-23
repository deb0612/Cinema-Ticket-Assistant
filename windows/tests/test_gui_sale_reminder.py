"""Controller tests using mocked Qt channels and local tasks, without network."""
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock, patch

from windows.core.sale_reminder import TAIPEI_TIME
from windows.core.task_model import BookingTask
from windows.ui import sale_reminder_controller as gui


class TestGuiSaleReminder(TestCase):
    def setUp(self):
        self.now = datetime(2030, 1, 2, 12, 0,tzinfo=TAIPEI_TIME)
        self.task = BookingTask(task_name="五月天",sale_datetime="2030-01-02 12:00")
        self.owner = Mock()
        self.owner._capture_closing = False
        self.owner.database.get_all_tasks.return_value = [self.task]
        self.patches = [
            patch.object(gui,"QLabel"),patch.object(gui,"QTimer"),patch.object(gui,"QApplication"),
        ]
        self.q_label,self.q_timer,self.q_app = [p.start() for p in self.patches]
        for p in self.patches:
            self.addCleanup(p.stop)
        self.clock = Mock(return_value=self.now)
        self.controller = gui.SaleReminderController(self.owner,clock=self.clock)

    def test_countdown_and_local_timer(self):
        self.clock.return_value = self.now-timedelta(seconds=601)
        self.controller.tick()
        self.q_timer.return_value.setInterval.assert_called_once_with(1000)
        self.assertIn("00:10:01",self.controller.label.setText.call_args.args[0])
        self.q_app.beep.assert_not_called()
        self.assertEqual(self.owner.browser.mock_calls, [])

    def test_due_alert_and_no_duplicate(self):
        self.controller.tick()
        self.controller.tick()
        self.q_app.beep.assert_called_once_with()
        self.q_app.alert.assert_called_once_with(self.owner,5000)
        self.owner.statusBar.return_value.showMessage.assert_called_once()
        self.owner.database.save_task.assert_not_called()
        self.assertEqual(self.owner.browser.mock_calls, [])

    def test_disabled_channels_still_logs(self):
        self.task.monitoring.sound_enabled = False
        self.task.monitoring.notification_enabled = False
        self.controller.tick()
        self.q_app.beep.assert_not_called()
        self.q_app.alert.assert_not_called()
        self.owner.statusBar.return_value.showMessage.assert_called_once()

    def test_multiple_due_single_beep(self):
        self.owner.database.get_all_tasks.return_value.append(
            BookingTask(task_name="另一部",sale_datetime="2030-01-02 12:00"))
        self.controller.tick()
        self.q_app.beep.assert_called_once()
        self.q_app.alert.assert_called_once()
        self.assertIn("另有 1 筆",self.owner.statusBar.return_value.showMessage.call_args.args[0])

    def test_closing_no_read_or_alert(self):
        self.owner._capture_closing = True
        self.controller.tick()
        self.owner.database.get_all_tasks.assert_not_called()
        self.q_app.beep.assert_not_called()

    def test_local_read_failure_no_retry_burst_log(self):
        self.owner.database.get_all_tasks.side_effect = OSError
        self.controller.tick()
        self.controller.tick()
        self.owner.write_log.assert_called_once_with("Sale reminder: LOCAL_READ_FAILED")
        self.q_app.beep.assert_not_called()

    def test_read_recovers_without_losing_deduplication(self):
        self.controller.tick()
        self.owner.database.get_all_tasks.side_effect = OSError
        self.controller.tick()
        self.owner.database.get_all_tasks.side_effect = None
        self.controller.tick()
        self.q_app.beep.assert_called_once()

    def test_sound_failure_does_not_prevent_window_alert(self):
        self.q_app.beep.side_effect = RuntimeError
        self.controller.tick()
        self.q_app.alert.assert_called_once()

    def test_local_test_reminder_lifecycle(self):
        self.owner.database.get_all_tasks.return_value = []
        self.assertTrue(self.controller.start_test())
        self.assertFalse(self.controller.start_test())
        self.assertEqual(self.q_app.beep.call_count, 1)
        self.clock.return_value = self.now + timedelta(seconds=60)
        self.controller.tick()
        self.assertEqual(self.q_app.beep.call_count, 2)
        self.clock.return_value = self.now + timedelta(seconds=120)
        self.controller.tick()
        self.controller.tick()
        self.assertEqual(self.q_app.beep.call_count, 3)
        self.assertIsNone(self.controller._test_task)
        self.owner.database.save_task.assert_not_called()
        self.assertEqual(self.owner.database.get_all_tasks.return_value, [])
        self.assertEqual(self.owner.browser.mock_calls, [])

    def test_local_test_without_database(self):
        self.owner.database = None
        self.assertTrue(self.controller.start_test())
        self.q_app.beep.assert_called_once()

    def test_local_test_closing(self):
        self.owner._capture_closing = True
        self.assertFalse(self.controller.start_test())
        self.q_app.beep.assert_not_called()

    def test_test_start_never_reads_database(self):
        self.owner.database.get_all_tasks.side_effect = OSError
        self.assertTrue(self.controller.start_test())
        self.owner.database.get_all_tasks.assert_not_called()
        self.q_app.beep.assert_called_once()

    def test_test_continues_when_database_read_fails(self):
        self.owner.database.get_all_tasks.side_effect = OSError
        self.assertTrue(self.controller.start_test())
        self.clock.return_value = self.now + timedelta(seconds=60)
        self.controller.tick()
        self.assertEqual(self.q_app.beep.call_count, 2)
        self.clock.return_value = self.now + timedelta(seconds=120)
        self.controller.tick()
        self.assertEqual(self.q_app.beep.call_count, 3)
        self.assertIsNone(self.controller._test_task)

    def test_open_test_window_visible_and_not_restarted(self):
        with patch.object(gui, "SaleReminderTestDialog") as dialog:
            self.controller.open_test_window()
            view = dialog.return_value
            view.show.assert_called_once()
            view.show_progress.assert_called_once()
            self.assertEqual(view.show_progress.call_args.args[0], 120)
            task = self.controller._test_task
            self.controller.open_test_window()
            dialog.assert_called_once_with(self.owner)
            view.showNormal.assert_called_once()
            self.assertIs(self.controller._test_task, task)
            self.owner.database.get_all_tasks.assert_not_called()

    def test_close_test_window_cancels_only_test(self):
        with patch.object(gui, "SaleReminderTestDialog") as dialog:
            self.controller.open_test_window()
            view = dialog.return_value
            self.controller._test_window_closed(view)
            self.assertIsNone(self.controller._test_task)
            self.assertIsNone(self.controller._test_window)
            self.assertEqual(self.owner.database.get_all_tasks.return_value, [self.task])
            view.deleteLater.assert_called_once()
            self.clock.return_value = self.now + timedelta(seconds=120)
            self.controller.tick()
            self.assertEqual(self.q_app.beep.call_count, 2)  # one test, one real sale

    def test_visible_window_completion(self):
        with patch.object(gui, "SaleReminderTestDialog") as dialog:
            self.owner.database.get_all_tasks.return_value = []
            self.controller.open_test_window()
            self.clock.return_value = self.now + timedelta(seconds=120)
            self.controller.tick()
            dialog.return_value.show_completed.assert_called_once_with(True)
            self.assertEqual(dialog.return_value.show_progress.call_args.args[0], 0)
            self.assertIsNone(self.controller._test_task)

    def test_test_failure_does_not_stop_real_reminders(self):
        with patch.object(gui, "SaleReminderTestDialog") as dialog:
            self.controller.open_test_window()
            dialog.return_value.show_progress.side_effect = RuntimeError
            self.controller.tick()
            self.assertIsNone(self.controller._test_task)
            self.assertEqual(self.q_app.beep.call_count, 2)
            dialog.return_value.show_failed.assert_called_once()

    def test_database_unavailable(self):
        self.owner.database = None
        self.controller.tick()
        self.q_app.beep.assert_not_called()
        self.assertIn("未連接",self.controller.label.setText.call_args.args[0])


class TestRealReminderWindow(TestCase):
    """Exercise a real QAction, toolbar handler and visible widget without network."""

    def test_real_action_opens_and_updates_countdown(self):
        from PySide6.QtWidgets import QApplication, QMainWindow
        from PySide6.QtGui import QAction
        from PySide6.QtCore import QCoreApplication, QEvent
        from windows.ui import main_window as main_gui

        app = QApplication.instance() or QApplication([])
        owner = QMainWindow()
        owner._capture_closing = False
        owner.database = None
        owner.write_log = Mock()
        initial = datetime(2030, 1, 2, 12, 0, tzinfo=TAIPEI_TIME)
        clock = Mock(return_value=initial)
        controller = gui.SaleReminderController(owner, clock=clock)
        owner._sale_reminder_controller = controller
        action = QAction("Test sale reminder", owner)
        action.triggered.connect(lambda checked=False: main_gui.MainWindow.test_sale_reminder(owner))
        with patch.object(gui, "QApplication") as channels, patch.object(main_gui, "QMessageBox"):
            try:
                owner.show()
                action.trigger()
                app.processEvents()
                view = controller._test_window
                self.assertIsNotNone(view)
                self.assertTrue(view.isVisible())
                owner.write_log.assert_any_call("Sale reminder test: BUTTON_CLICKED")
                self.assertEqual(view.countdown.text(), "02:00")
                clock.return_value = initial + timedelta(seconds=60)
                controller.tick()
                self.assertEqual(view.countdown.text(), "01:00")
                clock.return_value = initial + timedelta(seconds=120)
                controller.tick()
                self.assertEqual(view.countdown.text(), "00:00")
                self.assertEqual(channels.beep.call_count, 3)
                view.close()
                self.assertIsNone(controller._test_window)
                self.assertIsNone(controller._test_task)
            finally:
                controller.timer.stop()
                if controller._test_window is not None:
                    controller._test_window.close()
                owner.close()
                owner.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                app.processEvents()


if __name__=="__main__":
    main(verbosity=2)
