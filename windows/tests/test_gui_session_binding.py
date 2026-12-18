"""Offline exercises of the actual GUI event handlers; no external browsing."""
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock, patch
from datetime import timedelta
from windows.core.capture_model import utc_now
from windows.browser.session_selection_tracker import SessionSelectionTracker
from windows.tests.test_gui_session_task import fresh_capture, Label
from windows.tests.test_session_identity_bridge import CINEMA, MOVIE, HTML, URL
from windows.tests.test_session_selection_tracker import ENTRY
from windows.core.task_model import BookingTask, Cinema
from windows.ui.main_window import MainWindow


class TestGuiSessionBinding(unittest.TestCase):
    def setUp(self):
        self.task = BookingTask(
            cinema=Cinema.VIESHOW.value, movie_name=MOVIE,
            preferred_location=CINEMA, movie_date="2026-12-16",
            preferred_showtime="09:00",
        )
        self.messages = []
        self.engine = SimpleNamespace(is_page_loaded=True, navigation_id=3)
        self.tracker = SessionSelectionTracker()
        self.database = Mock()
        self.database.get_task.return_value = self.task
        self.browser = Mock()
        self.w = SimpleNamespace(
            _capture_closing=False, _session_selection_tracker=self.tracker,
            _session_loaded_navigation_id=None, capture_engine=self.engine,
            diagnostic_status=Label(), capture_status=Label(),
            database=self.database, selected_task_id=lambda: self.task.task_id,
            write_log=self.messages.append, browser=self.browser,
            invalidate_capture_diagnostics=Mock(),
        )

    def url(self, value, nav):
        self.engine.navigation_id = nav
        self.engine.is_page_loaded = False
        MainWindow._on_session_load_started(self.w)
        qurl = SimpleNamespace(toString=lambda: value)
        self.browser.url.return_value = qurl
        MainWindow._on_session_url_changed(self.w, qurl)

    def load(self, success=True):
        self.engine.is_page_loaded = success
        MainWindow._on_session_load_finished(self.w, success)

    def enter(self):
        entry_time = utc_now() - timedelta(seconds=1)
        with patch(
            "windows.browser.session_selection_tracker.utc_now",
            return_value=entry_time,
        ):
            self.url(ENTRY, 3)
        self.assertEqual(self.tracker.status, "ENTRY_BOUND")
        self.load()

    def seat(self, success=True):
        self.url(URL, 7)
        self.load(success)

    def ready(self):
        self.enter()
        self.seat()

    def diagnose(self, c=None):
        MainWindow.run_capture_diagnostics(self.w, fresh_capture() if c is None else c)
        log = "\n".join(self.messages)
        label = self.w.diagnostic_status.value
        self.assertIn("Booking ready: False", log)
        self.assertIn("\u4e0d\u53ef\u81ea\u52d5\u8cfc\u7968", label)
        self.assertNotIn("Diagnostic analysis failed", log)
        return log, label

    def assert_unverified(self, **kwargs):
        log, label = self.diagnose(**kwargs)
        self.assertIn("Session verified: False", log)
        self.assertNotIn("Session verified: True", log)
        return log

    def test_bound_positive(self):
        self.ready()
        log, label = self.diagnose()
        self.assertIn("Session binding status: BOUND_COMPARISON_MATCH", log)
        self.assertIn("Session verified: True", log)
        self.assertIn("\u5834\u6b21\u5df2\u9a57\u8b49", label)

    def test_wrong_session_id(self):
        self.ready()
        log = self.assert_unverified(c=fresh_capture(html=HTML.replace("551392", "551393")))
        self.assertIn("SESSION_COMPARISON_FAILED", log)

    def test_direct_seat_no_binding(self):
        self.seat()
        self.assert_unverified()

    def test_unconfirmed_load(self):
        self.enter()
        self.url(URL, 7)
        self.engine.is_page_loaded = True  # stale/incorrect engine flag alone is insufficient
        log = self.assert_unverified()
        self.assertIn("SEAT_LOAD_NOT_CONFIRMED", log)

    def test_load_failure_clears(self):
        self.enter()
        self.seat(False)
        self.assertFalse(self.tracker.has_binding)
        self.assertEqual(self.tracker.status, "LOAD_FAILED")

    def test_task_switch_clears(self):
        self.ready()
        MainWindow._on_session_task_changed(self.w)
        self.assertFalse(self.tracker.has_binding)
        self.w.invalidate_capture_diagnostics.assert_called_once()
        self.assert_unverified()

    def test_task_edit_rejected(self):
        self.ready()
        self.database.get_task.return_value = replace(self.task, task_name="edited")
        log = self.assert_unverified()
        self.assertIn("TASK_CHANGED", log)

    def test_unrelated_navigation_clears(self):
        self.enter()
        self.url("https://example.invalid/", 5)
        self.load()
        self.seat()
        self.assert_unverified()

    def test_changed_entry_not_rebound(self):
        self.enter()
        self.url(ENTRY.replace("551392", "551393"), 5)
        self.load()
        self.seat()
        self.assert_unverified()

    def test_missing_task_at_entry(self):
        self.database.get_task.return_value = None
        self.url(ENTRY, 3)
        self.load()
        self.database.get_task.return_value = self.task
        self.seat()
        self.assert_unverified()

    def test_live_ticket_layout_remains_unverified(self):
        self.url(ENTRY.replace("VieShowTicketT2", "LiveTicketT2"), 3)
        self.load()
        self.url(URL.replace("VieShowTicketT2", "LiveTicketT2"), 7)
        self.load()
        self.assert_unverified(c=fresh_capture(page_url=URL.replace("VieShowTicketT2", "LiveTicketT2")))

    def test_destroyed_browser_clears_binding(self):
        self.ready()
        MainWindow._on_session_browser_destroyed(self.w)
        self.assertFalse(self.tracker.has_binding)
        self.assertIsNone(self.w._session_loaded_navigation_id)

    def test_privacy_and_read_only(self):
        before = self.task.to_dict()
        self.ready()
        log, label = self.diagnose()
        for value in (ENTRY, "551392", MOVIE, CINEMA, self.task.task_id):
            self.assertNotIn(value, log + label)
        self.assertEqual(self.task.to_dict(), before)
        self.assertTrue(all(call[0] == "get_task" for call in self.database.method_calls))


if __name__ == "__main__":
    unittest.main(verbosity=2)
