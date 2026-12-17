"""Exercise the real capture diagnostic method with a read-only fake window."""
import unittest
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from windows.core.capture_model import utc_now
from windows.core.seat_model import SeatSource
from windows.core.task_model import BookingTask, Cinema
from windows.tests.test_session_identity_bridge import (
    capture, CINEMA, MOVIE, HTML, URL,
)
from windows.ui.main_window import MainWindow


def fresh_capture(**kwargs):
    c = capture(**kwargs)
    now = utc_now()
    return replace(c, snapshot=replace(c.snapshot, captured_at=now), completed_at=now)


class Label:
    def __init__(self):
        self.value = ""

    def setText(self, value):
        self.value = value


class TestGuiSessionTask(unittest.TestCase):
    def setUp(self):
        self.task = BookingTask(
            cinema=Cinema.VIESHOW.value, movie_name=MOVIE,
            preferred_location=CINEMA, movie_date="2026-12-16",
            preferred_showtime="09:00",
        )
        self.messages = []
        self.db = Mock()
        self.db.get_task.return_value = self.task
        self.window = SimpleNamespace(
            _capture_closing=False,
            capture_engine=SimpleNamespace(is_page_loaded=True, navigation_id=7),
            diagnostic_status=Label(),
            database=self.db,
            selected_task_id=lambda: "test-task",
            write_log=self.messages.append,
        )

    def diagnose(self, result=None):
        MainWindow.run_capture_diagnostics(
            self.window, fresh_capture() if result is None else result
        )
        log = "\n".join(self.messages)
        label = self.window.diagnostic_status.value
        self.assertNotIn("Diagnostic analysis failed", log)
        return log, label

    def assert_safe(self, log, label):
        self.assertIn("Session verified: False", log)
        self.assertIn("Booking ready: False", log)
        self.assertIn("Session comparison status: NOT_REQUESTED", log)
        self.assertIn("\u5834\u6b21\u672a\u9a57\u8b49", label)
        self.assertIn("\u4e0d\u53ef\u81ea\u52d5\u8cfc\u7968", label)

    def test_metadata_and_actual_candidate_counts_are_distinct(self):
        log, label = self.diagnose()
        self.assertIn("Metadata candidates: 2", log)
        self.assertIn("Metadata \u7dda\u7d22\uff1a2", label)
        self.assertIn("\u5834\u6b21\u5019\u9078\u6b04\u4f4d\uff1a7/7", label)
        self.assert_safe(log, label)

    def test_matching_task(self):
        log, label = self.diagnose()
        self.assertIn("Task observation status: OBSERVATION_READY", log)
        self.assertIn("Task match status: CANDIDATE_MATCH", log)
        self.assertIn("Task session status: EXPECTED_SELECTION_REQUIRED", log)
        self.assertIn("CANDIDATE_MATCH", label)
        self.db.get_task.assert_called_once_with("test-task")
        self.assert_safe(log, label)

    def test_movie_mismatch(self):
        self.db.get_task.return_value = replace(self.task, movie_name="Other")
        log, label = self.diagnose()
        self.assertIn("Task match status: MOVIE_MISMATCH", log)
        self.assertIn("Task session status: TASK_NOT_MATCHED", log)
        self.assert_safe(log, label)

    def test_incomplete_task(self):
        self.db.get_task.return_value = replace(self.task, preferred_showtime="")
        log, label = self.diagnose()
        self.assertIn("Task match status: INCOMPLETE_TASK", log)
        self.assert_safe(log, label)

    def test_no_task_selected(self):
        self.window.selected_task_id = lambda: None
        with patch("windows.browser.session_identity_bridge.inspect_task_session") as bridge:
            log, label = self.diagnose()
            bridge.assert_not_called()
        self.assertIn("Task match status: NO_TASK_SELECTED", log)
        self.db.get_task.assert_not_called()
        self.assert_safe(log, label)

    def test_missing_task(self):
        self.db.get_task.return_value = None
        log, label = self.diagnose()
        self.assertIn("Task match status: NO_TASK_SELECTED", log)
        self.assert_safe(log, label)

    def test_task_lookup_error_is_read_only(self):
        self.db.get_task.side_effect = RuntimeError("PRIVATE_ERROR")
        log, label = self.diagnose()
        self.assertIn("Task match status: TASK_INSPECTION_ERROR", log)
        self.assertNotIn("PRIVATE_ERROR", log + label)
        self.assertSafe_inventory()
        self.assert_safe(log, label)

    def assertSafe_inventory(self):
        self.assertTrue(all(c[0] == "get_task" for c in self.db.method_calls))

    def test_incomplete_candidate(self):
        with patch("windows.browser.session_identity_bridge.inspect_task_session") as bridge:
            log, label = self.diagnose(fresh_capture(html=HTML.replace(MOVIE, "")))
            bridge.assert_not_called()
        self.assertIn("Session candidate status: INCOMPLETE", log)
        self.assertIn("Task match status: CANDIDATES_UNAVAILABLE", log)
        self.db.get_task.assert_not_called()
        self.assert_safe(log, label)

    def test_unvalidated_layout(self):
        log, label = self.diagnose(fresh_capture(
            page_url=URL.replace("VieShowTicketT2", "LiveTicketT2")))
        self.assertIn("Task session status: UNVALIDATED_LAYOUT", log)
        self.assertIn("Task match status: UNAVAILABLE", log)
        self.assert_safe(log, label)

    def test_showtimes_stays_disabled(self):
        with patch("windows.browser.session_identity_bridge.inspect_task_session") as bridge:
            log, label = self.diagnose(fresh_capture(
                source=SeatSource.SHOWTIMES,
                page_url="https://www.showtimes.com.tw/ticketing/cart/selectSeats"))
            bridge.assert_not_called()
        self.assertIn("Task match status: NOT_ENABLED", log)
        self.db.get_task.assert_not_called()
        self.assert_safe(log, label)

    def test_stale_capture_no_task_lookup(self):
        c = fresh_capture()
        c = replace(c, snapshot=replace(
            c.snapshot, captured_at=c.snapshot.captured_at - timedelta(seconds=10)))
        log, _ = self.diagnose(c)
        self.assertIn("Diagnostics rejected: stale page", log)
        self.assertNotIn("Task match status:", log)
        self.db.get_task.assert_not_called()

    def test_navigation_change_during_lookup_discards_match(self):
        def change_navigation(task_id):
            self.window.capture_engine.navigation_id = 8
            return self.task
        self.db.get_task.side_effect = change_navigation
        log, label = self.diagnose()
        self.assertIn("Diagnostics discarded: stale page", log)
        self.assertNotIn("Task match status: CANDIDATE_MATCH", log)
        self.assertNotIn("CANDIDATE_MATCH", label)

    def test_privacy_and_no_task_mutation(self):
        before = self.task.to_dict()
        log, label = self.diagnose()
        for value in ("551392", MOVIE, CINEMA, URL, "test-task"):
            self.assertNotIn(value, log + label)
        self.assertEqual(self.task.to_dict(), before)
        self.assertSafe_inventory()
        self.assert_safe(log, label)


if __name__ == "__main__":
    unittest.main(verbosity=2)
