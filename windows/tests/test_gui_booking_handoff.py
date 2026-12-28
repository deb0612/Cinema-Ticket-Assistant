"""Offline controller and button wiring tests, with temporary SQLite files."""
from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock, patch

from windows.browser.vieshow_public_seat_preview import TAIPEI, PreviewIdentity, PreviewSnapshot
from windows.core.task_model import BookingTask, Cinema, TaskStatus
from windows.storage.database import TaskDatabase
from windows.storage.public_preview_binding import PreviewBindingStore, SavedPreviewBinding
from windows.ui.booking_handoff_controller import (
    HANDOFF_GUI_VERSION, BookingHandoffController, install_booking_handoff, refresh_booking_handoff,
)

NOW = datetime(2030, 1, 1, 12, 0, tzinfo=TAIPEI)
FILM = "https://www.vscinemas.com.tw/VsWeb/film/detail.aspx?id=12345"
FILM2 = FILM.replace("12345", "98765")


class HandoffGuiTests(TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.db = TaskDatabase(Path(self.directory.name) / "tasks.db")
        self.store = PreviewBindingStore(self.db.db_path)
        self.task = BookingTask(movie_name="Fixture movie", preferred_location="Fixture cinema",
                                movie_date="2030-01-02", preferred_showtime="19:45",
                                ticket_type="愛心票", ticket_count=2,
                                seat_preference="中間區域優先")
        self.task.monitoring.require_adjacent_seats = True
        self.db.save_task(self.task)
        self.identity = PreviewIdentity("99", "123456789", self.task.movie_name,
                                        self.task.preferred_location, "Fixture hall",
                                        datetime(2030, 1, 2, 19, 45, tzinfo=TAIPEI))
        self.snapshot = PreviewSnapshot(self.identity, NOW, 20, 2, 2, 0)
        self.binding = SavedPreviewBinding.from_snapshot(self.task, self.snapshot,
                                                        now=NOW, source_url=FILM)
        self.store.save(self.binding)
        self.selected = self.task.task_id
        self.database = self.db
        self.now = NOW
        self.closing = False
        self.publish = Mock()
        self.open_url = Mock(return_value=True)
        self.log = Mock()
        self.controller = BookingHandoffController(
            database=lambda: self.database, selected_id=lambda: self.selected,
            closing=lambda: self.closing, publish=self.publish, open_url=self.open_url,
            log=self.log, clock=lambda: self.now,
        )

    @property
    def state(self):
        return self.publish.call_args.args[0]

    def ready(self):
        self.assertTrue(self.controller.refresh())
        self.assertTrue(self.state.enabled)

    def blocked(self, text=""):
        self.assertFalse(self.state.enabled)
        self.assertIn(text, self.state.text)
        self.assertFalse(self.controller.open_from_click())
        self.open_url.assert_not_called()

    def test_version(self):
        self.assertEqual(HANDOFF_GUI_VERSION, "1.0.0")

    def test_initial_refresh_never_opens(self):
        self.ready()
        self.open_url.assert_not_called()
        self.log.assert_not_called()
        for value in ("Fixture hall", "2030-01-02 19:45", "愛心票 × 2", "需連號"):
            self.assertIn(value, self.state.text)

    def test_explicit_click_opens_only_film(self):
        self.ready()
        self.assertTrue(self.controller.open_from_click(False))
        self.open_url.assert_called_once_with(FILM)
        self.assertIn("已請求", self.state.text)
        self.log.assert_called_once_with("Official handoff: BROWSER_OPEN_REQUESTED")

    def test_rich_tooltip_escapes_task_text(self):
        self.task.movie_name = "<img src='test'>"
        self.db.save_task(self.task)
        i = replace(self.identity, movie=self.task.movie_name)
        self.store.save(SavedPreviewBinding.from_snapshot(
            self.task, replace(self.snapshot, identity=i), now=NOW, source_url=FILM))
        self.ready()
        self.assertNotIn("<img", self.state.tooltip)
        self.assertIn("&lt;img", self.state.tooltip)

    def test_no_click_without_prepared_plan(self):
        self.assertFalse(self.controller.open_from_click())
        self.open_url.assert_not_called()

    def test_missing_selection(self):
        self.selected = None
        self.assertFalse(self.controller.refresh())
        self.blocked("請選擇")

    def test_missing_database(self):
        self.database = None
        self.assertFalse(self.controller.refresh())
        self.blocked()

    def test_missing_database_file_never_recreated(self):
        self.db.db_path.unlink()
        self.assertFalse(self.controller.refresh())
        self.blocked("無法讀取")
        self.assertFalse(self.db.db_path.exists())

    def test_missing_task(self):
        self.selected = "deleted"
        self.assertFalse(self.controller.refresh())
        self.blocked()

    def test_unsupported_provider(self):
        self.task.cinema = Cinema.SHOWTIMES.value
        self.db.save_task(self.task)
        self.assertFalse(self.controller.refresh())
        self.blocked("僅支援威秀")

    def test_presale_has_explicit_instruction(self):
        self.task.status = TaskStatus.PRESALE.value
        self.db.save_task(self.task)
        self.assertFalse(self.controller.refresh())
        self.blocked("連結預約場次")

    def test_no_binding_no_write(self):
        self.store.path.unlink()
        self.assertFalse(self.controller.refresh())
        self.blocked("尚無有效場次")
        self.assertFalse(self.store.path.exists())

    def test_legacy_binding_no_guess(self):
        self.store.save(replace(self.binding, source_url=""))
        self.assertFalse(self.controller.refresh())
        self.blocked("舊任務")

    def test_expired_before_refresh(self):
        self.now = self.identity.showtime
        self.assertFalse(self.controller.refresh())
        self.blocked()

    def test_expired_since_refresh(self):
        self.ready()
        self.now = self.identity.showtime
        self.assertFalse(self.controller.open_from_click())
        self.blocked()

    def test_changed_task_preference_requires_new_click(self):
        self.ready()
        self.task.ticket_count = 1
        self.db.save_task(self.task)
        self.assertFalse(self.controller.open_from_click())
        self.open_url.assert_not_called()
        self.assertTrue(self.state.enabled)
        self.assertIn("再按一次", self.state.text)
        self.assertTrue(self.controller.open_from_click())
        self.open_url.assert_called_once_with(FILM)

    def test_changed_binding_same_showtime_requires_new_click(self):
        self.ready()
        self.store.save(replace(self.binding, identity=replace(self.identity, session_id="123456780"),
                                source_url=FILM2))
        self.assertFalse(self.controller.open_from_click())
        self.open_url.assert_not_called()
        self.assertIn("再按一次", self.state.text)
        self.assertTrue(self.controller.open_from_click())
        self.open_url.assert_called_once_with(FILM2)

    def test_switch_selected_task_never_opens_new_task_on_old_click(self):
        self.ready()
        other = replace(self.task, task_id="other")
        self.db.save_task(other)
        self.store.save(replace(self.binding, task_id="other", source_url=FILM2))
        self.selected = other.task_id
        self.assertFalse(self.controller.open_from_click())
        self.open_url.assert_not_called()
        self.assertTrue(self.controller.open_from_click())
        self.open_url.assert_called_once_with(FILM2)

    def test_replaced_database_requires_new_click(self):
        self.ready()
        self.database = TaskDatabase(self.db.db_path)
        self.assertFalse(self.controller.open_from_click())
        self.open_url.assert_not_called()

    def test_closing_after_refresh(self):
        self.ready()
        self.closing = True
        self.assertFalse(self.controller.open_from_click())
        self.blocked("關閉")

    def test_read_failure(self):
        with patch.object(self.db, "get_task", side_effect=RuntimeError("private details")):
            self.assertFalse(self.controller.refresh())
        self.blocked("無法讀取")
        self.assertNotIn("private details", self.state.text)

    def test_click_read_failure(self):
        self.ready()
        with patch.object(self.db, "get_task", side_effect=RuntimeError("private details")):
            self.assertFalse(self.controller.open_from_click())
        self.blocked("無法讀取")
        self.log.assert_called_once_with("Official handoff: READ_FAILED")

    def test_open_returns_false(self):
        self.ready()
        self.open_url.return_value = False
        self.assertFalse(self.controller.open_from_click())
        self.assertTrue(self.state.enabled)
        self.assertIn("無法開啟", self.state.text)
        self.log.assert_called_once_with("Official handoff: BROWSER_OPEN_FAILED")

    def test_open_exception_is_not_success(self):
        self.ready()
        self.open_url.side_effect = RuntimeError("private details")
        self.assertFalse(self.controller.open_from_click())
        self.assertNotIn("private details", self.state.text)
        self.log.assert_called_once_with("Official handoff: BROWSER_OPEN_FAILED")

    def test_untrusted_task_booking_url_ignored(self):
        self.task.booking_url = "https://example.org/untrusted"
        self.db.save_task(self.task)
        self.ready()
        self.assertTrue(self.controller.open_from_click())
        self.open_url.assert_called_once_with(FILM)

    def test_reentrant_open_refused(self):
        self.ready()
        def opener(_):
            self.assertFalse(self.controller.open_from_click())
            return True
        self.open_url.side_effect = opener
        self.assertTrue(self.controller.open_from_click())
        self.open_url.assert_called_once_with(FILM)

    def test_open_result_does_not_replace_newer_selection_status(self):
        self.ready()
        def opener(_):
            self.selected = None
            self.controller.refresh()
            return True
        self.open_url.side_effect = opener
        self.assertTrue(self.controller.open_from_click())
        self.assertFalse(self.state.enabled)
        self.assertIn("請選擇", self.state.text)

    def test_databases_unchanged_by_refresh_and_click(self):
        paths = (self.db.db_path, self.store.path)
        hashes = [sha256(p.read_bytes()).digest() for p in paths]
        self.ready()
        self.assertTrue(self.controller.open_from_click())
        self.assertEqual(hashes, [sha256(p.read_bytes()).digest() for p in paths])

    def test_mock_button_signal_wiring_and_no_monitor_interference(self):
        button, label = Mock(), Mock()
        window = SimpleNamespace(database=self.db, selected_task_id=lambda: self.selected,
                                 _capture_closing=False, write_log=self.log,
                                 capture_engine=Mock(), _seat_monitor_controller=Mock())
        c = install_booking_handoff(window, button, label, opener=self.open_url,
                                    clock=lambda: self.now)
        self.assertIs(window._booking_handoff_controller, c)
        button.clicked.connect.assert_called_once_with(c.open_from_click)
        button.setEnabled.assert_called_with(True)
        self.assertIn("Fixture hall", label.setText.call_args.args[0])
        self.open_url.assert_not_called()
        refresh_booking_handoff(window)
        self.open_url.assert_not_called()
        button.clicked.connect.call_args.args[0](False)
        self.open_url.assert_called_once_with(FILM)
        self.assertEqual(window.capture_engine.mock_calls, [])
        self.assertEqual(window._seat_monitor_controller.mock_calls, [])

    def test_old_mocks_without_controller_unchanged(self):
        refresh_booking_handoff(SimpleNamespace())

    def test_failed_optional_refresh_does_not_break_existing_callback(self):
        self.ready()
        owner = SimpleNamespace(_booking_handoff_controller=self.controller)
        with patch.object(self.controller, "refresh", side_effect=RuntimeError("UI closed")):
            refresh_booking_handoff(owner)
        self.assertFalse(self.controller.open_from_click())
        self.open_url.assert_not_called()


if __name__ == "__main__":
    main(verbosity=2)
