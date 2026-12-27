"""Offline GUI callback tests using a real local database and a fake launcher.

No QWebEngine view, official-site request, or booking is created.
"""
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock, patch

from windows.browser.vieshow_public_seat_preview import TAIPEI, parse_preview
from windows.core.presale_plan import build_presale_task
from windows.core.task_model import TaskStatus
from windows.storage.database import TaskDatabase
from windows.storage.public_preview_binding import PreviewBindingStore
from windows.tests.test_vieshow_public_seat_preview import fixture, URL
from windows.ui import main_window as gui

FILM = "https://www.vscinemas.com.tw/VsWeb/film/detail.aspx?id=123"


class TestGuiPresaleScreeningLink(TestCase):
    def setUp(self):
        now = datetime.now(TAIPEI).replace(microsecond=0)
        s = parse_preview(fixture(), URL)
        self.snap = replace(s, server_time=now, identity=replace(
            s.identity, showtime=(now+timedelta(days=1)).replace(second=0)))
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = TaskDatabase(Path(self.tmp.name)/"tasks.db")
        self.plan = build_presale_task(cinema="威秀影城", ticket_type="愛心票",
                                      ticket_count=2, adjacent=True)
        self.db.save_task(self.plan)
        self.parent = SimpleNamespace(source_url=FILM)
        self.main = SimpleNamespace(
            _capture_closing=False, _public_monitor_open=Mock(return_value=False),
            _seat_monitor_controller=SimpleNamespace(active=False, paused=False),
            capture_engine=SimpleNamespace(is_busy=False), database=self.db,
            selected_task_id=Mock(return_value=self.plan.task_id), write_log=Mock(),
            _public_preview_closed=Mock(), _monitor_update_actions=Mock(),
            refresh_task_list=Mock(return_value=True), select_task_by_id=Mock(),
            _confirm_presale_screening=Mock(return_value=True),
        )
        launcher_patch = patch("windows.ui.public_preview_monitor.PublicPreviewLauncher")
        messages_patch = patch.object(gui, "QMessageBox")
        self.launch = launcher_patch.start()
        self.addCleanup(launcher_patch.stop)
        self.messages = messages_patch.start()
        self.addCleanup(messages_patch.stop)

    def open(self):
        gui.MainWindow.open_presale_screening(self.main)
        self.launch.assert_called_once()
        args, kw = self.launch.call_args
        self.assertIsNone(args[0])  # no monitoring policy until confirmation
        self.assertEqual(kw["import_label"], "連結至此預約任務")
        self.assertIn(self.plan.task_name, kw["selection_hint"])
        self.context_ok = args[1]
        self.link = kw["import_task"]

    def callback(self, snapshot=None, valid=None):
        return self.link(self.snap if snapshot is None else snapshot, self.parent,
                         valid if valid is not None else self.context_ok)

    def test_explicit_link_updates_same_task(self):
        self.open()
        self.assertTrue(self.context_ok())
        policy = self.callback()
        self.assertIsNotNone(policy)
        self.assertEqual(policy.expected_identity, self.snap.identity)
        self.assertEqual(policy.source_url, FILM)
        self.assertEqual(self.db.count_tasks(), 1)
        actual = self.db.get_task(self.plan.task_id)
        self.assertEqual(actual.status, TaskStatus.PENDING.value)
        self.assertEqual(actual.ticket_count, 2)
        self.assertEqual(actual.ticket_type, "愛心票")
        self.assertFalse(actual.monitoring.enabled)
        self.assertTrue(self.context_ok())  # new fingerprint replaces old after commit
        self.main.select_task_by_id.assert_called_once_with(self.plan.task_id)

    def test_cancel_does_not_write(self):
        self.open()
        self.main._confirm_presale_screening.return_value = False
        self.assertIsNone(self.callback())
        self.assertEqual(self.db.get_task(self.plan.task_id).to_dict(), self.plan.to_dict())
        self.assertFalse(PreviewBindingStore(self.db.db_path).path.exists())

    def test_initial_stale_snapshot_no_confirmation(self):
        self.open()
        self.assertIsNone(self.callback(replace(self.snap, server_time=self.snap.server_time-timedelta(minutes=3))))
        self.main._confirm_presale_screening.assert_not_called()
        self.assertEqual(self.db.get_task(self.plan.task_id).status, TaskStatus.PRESALE.value)

    def test_context_changes_while_confirming(self):
        self.open()
        def change(*_):
            self.main.selected_task_id.return_value = "another-task"
            return True
        self.main._confirm_presale_screening.side_effect = change
        self.assertIsNone(self.callback())
        self.assertEqual(self.db.get_task(self.plan.task_id).status, TaskStatus.PRESALE.value)

    def test_database_changes_while_confirming(self):
        self.open()
        def edit(*_):
            task = self.db.get_task(self.plan.task_id)
            task.ticket_count = 3
            self.db.save_task(task)
            return True
        self.main._confirm_presale_screening.side_effect = edit
        self.assertIsNone(self.callback())
        task = self.db.get_task(self.plan.task_id)
        self.assertEqual(task.status, TaskStatus.PRESALE.value)
        self.assertEqual(task.ticket_count, 3)

    def test_verified_preview_changes_during_confirmation(self):
        self.open()
        valid = Mock(side_effect=[True, False])
        self.assertIsNone(self.callback(valid=valid))
        self.assertEqual(self.db.get_task(self.plan.task_id).status, TaskStatus.PRESALE.value)

    def test_save_failure_preserves_plan(self):
        with patch("windows.storage.presale_screening_link.save_presale_screening", side_effect=OSError):
            self.open()
            self.assertIsNone(self.callback())
        self.assertEqual(self.db.get_task(self.plan.task_id).status, TaskStatus.PRESALE.value)

    def test_refresh_failure_does_not_undo_committed_binding(self):
        self.open()
        self.main.refresh_task_list.return_value = False
        self.assertIsNone(self.callback())
        linked = self.db.get_task(self.plan.task_id)
        self.assertEqual(linked.status, TaskStatus.PENDING.value)
        self.assertIsNotNone(PreviewBindingStore(self.db.db_path).load(linked, now=datetime.now(TAIPEI)))
        self.assertFalse(self.context_ok())

    def test_showtimes_rejected_before_launcher(self):
        t = build_presale_task(cinema="秀泰影城")
        self.db.save_task(t)
        self.main.selected_task_id.return_value = t.task_id
        gui.MainWindow.open_presale_screening(self.main)
        self.launch.assert_not_called()
        self.messages.information.assert_called_once()

    def test_monitoring_blocks_link(self):
        self.main._seat_monitor_controller.active = True
        gui.MainWindow.open_presale_screening(self.main)
        self.launch.assert_not_called()
        self.messages.information.assert_called_once()

    def test_existing_window_not_replaced(self):
        self.main._public_monitor_open.return_value = True
        self.main._public_preview_window = Mock()
        gui.MainWindow.open_presale_screening(self.main)
        self.launch.assert_not_called()
        self.main._public_preview_window.activateWindow.assert_called_once()

    def test_public_monitor_shortcut_for_presale(self):
        self.main.open_presale_screening = Mock()
        gui.MainWindow.open_public_preview_monitor(self.main)
        self.main.open_presale_screening.assert_called_once_with()
        self.launch.assert_not_called()


if __name__ == "__main__":
    main(verbosity=2)
