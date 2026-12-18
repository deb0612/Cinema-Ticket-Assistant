"""Offline tests of monitor lifecycle, binding lifetime and GUI capture wiring."""
import unittest
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace, MethodType
from unittest.mock import Mock

from windows.browser.session_selection_tracker import (
    SessionSelectionTracker, SelectionMonitorContext,
)
from windows.core.capture_model import CaptureStatus
from windows.core.seat_monitor import MonitorState, SeatObservation
from windows.core.task_model import BookingTask, Cinema
from windows.tests.test_session_selection_tracker import ENTRY, START, NOW, URL, CINEMA, MOVIE
from windows.ui.main_window import MainWindow
from windows.ui.seat_monitor_controller import SeatMonitorController, seat_observation

CTX = SelectionMonitorContext("opaque-test-key", 500)


def task():
    return BookingTask(
        cinema=Cinema.VIESHOW.value, movie_name=MOVIE,
        preferred_location=CINEMA, movie_date="2026-12-16",
        preferred_showtime="09:00", ticket_count=2,
    )


def sample(at, available=0, **kw):
    values = dict(
        context_key=CTX.key, observed_at=at, session_verified=True,
        diagnostic_success=True, total=10, available=available,
        occupied=10 - available, reserved=0, selected=0, disabled=0, unknown=0,
    )
    values.update(kw)
    return SeatObservation(**values)


class TestMonitorContext(unittest.TestCase):
    def setUp(self):
        self.tracker = SessionSelectionTracker()
        self.task = task()
        self.assertEqual(self.tracker.record_entry(self.task, ENTRY, 3, now=START), "ENTRY_BOUND")

    def seat(self):
        self.assertEqual(self.tracker.note_page(URL, 7, now=NOW), "SEAT_PAGE_BOUND")

    def test_requires_seat_navigation(self):
        self.assertIsNone(self.tracker.monitor_context(self.task, 3, now=NOW))

    def test_remaining_lifetime_and_opaque_key(self):
        self.seat()
        context = self.tracker.monitor_context(self.task, 7, now=NOW)
        self.assertEqual(context.remaining_seconds, 598)
        later = self.tracker.monitor_context(self.task, 7, now=NOW + timedelta(seconds=60))
        self.assertEqual(later.remaining_seconds, 538)
        self.assertEqual(later.key, context.key)
        self.assertNotIn(context.key, repr(context))
        self.assertNotIn("551392", repr(context))

    def test_rejects_wrong_task_navigation_and_expired(self):
        self.seat()
        self.assertIsNone(self.tracker.monitor_context(replace(self.task, ticket_count=3), 7, now=NOW))
        self.assertIsNone(self.tracker.monitor_context(self.task, 8, now=NOW))
        self.assertIsNone(self.tracker.monitor_context(self.task, 7, now=START + timedelta(seconds=600)))

    def test_binding_clear_and_rebind(self):
        self.seat()
        original = self.tracker.monitor_context(self.task, 7, now=NOW)
        self.tracker.clear()
        self.assertIsNone(self.tracker.monitor_context(self.task, 7, now=NOW))
        self.tracker.record_entry(self.task, ENTRY, 9, now=NOW)
        self.tracker.note_page(URL, 10, now=NOW + timedelta(seconds=1))
        new = self.tracker.monitor_context(self.task, 10, now=NOW + timedelta(seconds=1))
        self.assertNotEqual(original.key, new.key)


class TestMonitorController(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.c = SeatMonitorController(clock=lambda: self.now)
        self.task = task()

    def prepare(self):
        self.assertEqual(self.c.prepare(self.task, CTX).event, "BASELINE_REQUESTED")
        self.assertTrue(self.c.attach("baseline"))

    def running(self):
        self.prepare()
        self.now = 101
        result = self.c.finish("baseline", sample(self.now), CTX)
        self.assertEqual(result.state, MonitorState.RUNNING)

    def poll(self):
        self.now = 161
        self.assertEqual(self.c.tick(CTX).event, "POLL_DUE")
        self.assertTrue(self.c.attach("poll"))

    def test_start_requires_context(self):
        self.assertEqual(self.c.prepare(self.task, None).event, "SELECTION_REQUIRED")
        self.assertFalse(self.c.active)

    def test_start_requires_verified_fresh_baseline(self):
        self.prepare()
        self.now = 101
        update = self.c.finish("baseline", sample(101, session_verified=False), CTX)
        self.assertEqual(update.event, "UNVERIFIED_BASELINE")
        self.assertFalse(self.c.active)

    def test_initial_count_candidate_pauses(self):
        self.prepare()
        self.now = 101
        update = self.c.finish("baseline", sample(101, 2), CTX)
        self.assertEqual(update.event, "COUNT_CANDIDATE")
        self.assertTrue(self.c.paused)
        self.assertFalse(update.is_booking_ready)

    def test_wrong_context_stops(self):
        self.running()
        self.assertEqual(self.c.tick(SelectionMonitorContext("different", 500)).event, "SESSION_WINDOW_EXPIRED_OR_CHANGED")
        self.assertFalse(self.c.active)

    def test_interval_busy_and_single_flight(self):
        self.running()
        self.now = 160
        self.assertIsNone(self.c.tick(CTX))
        self.now = 161
        self.assertIsNone(self.c.tick(CTX, busy=True))
        self.poll()
        self.now = 162
        self.assertIsNone(self.c.tick(CTX))
        self.assertFalse(self.c.attach("duplicate"))

    def test_poll_count_increase(self):
        self.running()
        self.poll()
        self.now = 162
        update = self.c.finish("poll", sample(162, 1), CTX)
        self.assertEqual(update.event, "AVAILABILITY_INCREASE")
        self.assertTrue(update.notify)
        self.assertFalse(update.is_booking_ready)

    def test_poll_unverified_stops(self):
        self.running()
        self.poll()
        self.now = 162
        update = self.c.finish("poll", None, CTX)
        self.assertEqual(update.event, "SESSION_NOT_VERIFIED")

    def test_parser_failure_backoff(self):
        self.running()
        self.poll()
        self.now = 162
        update = self.c.finish("poll", sample(162, diagnostic_success=False), CTX)
        self.assertEqual(update.event, "PARSER_ERROR")
        self.assertEqual(self.c.monitor.next_due, 282)

    def test_baseline_timeout(self):
        self.prepare()
        self.now = 130
        self.assertEqual(self.c.tick(CTX).event, "BASELINE_TIMEOUT")
        self.assertFalse(self.c.active)

    def test_poll_timeout_clears_request(self):
        self.running()
        self.poll()
        self.now = 191
        self.assertEqual(self.c.tick(CTX).event, "POLL_TIMEOUT")
        self.assertIsNone(self.c.request_id)
        self.assertFalse(self.c.owns("poll"))

    def test_binding_window_never_extended(self):
        self.running()
        self.now = 600
        self.assertEqual(self.c.tick(CTX).event, "SESSION_WINDOW_EXPIRED_OR_CHANGED")

    def test_wrong_callback_ignored(self):
        self.prepare()
        self.assertIsNone(self.c.finish("unrelated", sample(101), CTX))
        self.assertTrue(self.c.owns("baseline"))

    def test_cancel_and_late_callback(self):
        self.running()
        self.poll()
        self.c.stop()
        self.assertIsNone(self.c.finish("poll", sample(162), CTX))
        self.assertFalse(self.c.active)

    def test_pause_and_explicit_restart(self):
        self.running()
        self.poll()
        self.c.pause()
        self.assertTrue(self.c.paused)
        self.assertIsNone(self.c.finish("poll", sample(162), CTX))
        self.assertEqual(self.c.prepare(self.task, CTX).event, "BASELINE_REQUESTED")

    def test_observation_adapter(self):
        report = SimpleNamespace(
            is_success=True, total_seats=10, available_seats=3,
            occupied_seats=7, reserved_seats=0, selected_seats=0,
            disabled_seats=0, unknown_seats=0,
        )
        self.assertIsNone(seat_observation(CTX, report, session_verified=False, now=100))
        observation = seat_observation(CTX, report, session_verified=True, now=100)
        self.assertTrue(observation.valid_for(CTX.key, 100))
        self.assertEqual(observation.available, 3)


class TestGuiMonitorHooks(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.c = SeatMonitorController(clock=lambda: self.now)
        self.task = task()
        self.engine = SimpleNamespace(
            is_busy=False, is_page_loaded=True, navigation_id=7,
            _current_url=lambda: URL, capture=Mock(), cancel=Mock(),
        )
        self.w = SimpleNamespace(
            _capture_closing=False, _capture_request_id=None,
            _session_loaded_navigation_id=7, capture_engine=self.engine,
            _seat_monitor_controller=self.c, _seat_monitor_timer=Mock(),
            _session_selection_tracker=Mock(has_binding=True),
            monitor_count=Mock(), capture_button=Mock(), capture_status=Mock(),
            diagnostic_status=Mock(), database=Mock(),
            selected_task_id=lambda: self.task.task_id,
            write_log=Mock(), invalidate_capture_diagnostics=Mock(),
            toolbar_actions={key: Mock() for key in (
                "\u958b\u59cb\u76e3\u6e2c", "\u66ab\u505c\u76e3\u6e2c", "\u505c\u6b62\u76e3\u6e2c"
            )},
        )
        self.w._seat_monitor_timer.isActive.return_value = False
        for name in (
            "_monitor_update_actions", "_monitor_publish", "_monitor_cancel_owned",
            "_monitor_abort", "_monitor_dispatch", "start_seat_monitor",
            "pause_seat_monitor", "stop_seat_monitor", "_seat_monitor_tick",
            "capture_current_page", "on_capture_finished", "update_capture_action",
            "_on_session_task_changed", "_on_session_load_started",
        ):
            setattr(self.w, name, MethodType(getattr(MainWindow, name), self.w))
        self.w._monitor_current_context = lambda: (self.task, CTX)
        self.w.run_capture_diagnostics = Mock(side_effect=lambda result: sample(self.now))
        def capture(request):
            self.engine.is_busy = True
            self.request = request
            return True
        self.engine.capture.side_effect = capture

    def start(self):
        self.w.start_seat_monitor()
        self.assertTrue(self.c.active)
        self.assertTrue(self.c.owns(self.request.request_id))

    def complete(self):
        self.engine.is_busy = False
        self.now += 1
        result = SimpleNamespace(
            request_id=self.request.request_id, status=CaptureStatus.SUCCESS,
            is_success=True, snapshot=SimpleNamespace(
                source=SimpleNamespace(value="VIESHOW"), html_length=10
            )
        )
        self.w.on_capture_finished(result)

    def test_start_and_timer_poll(self):
        self.start()
        self.w._seat_monitor_timer.start.assert_called()
        self.complete()
        self.assertEqual(self.c.monitor.state, MonitorState.RUNNING)
        self.now = 161
        self.w._seat_monitor_tick()
        self.assertEqual(self.engine.capture.call_count, 2)
        self.now = 162
        self.w._seat_monitor_tick()
        self.assertEqual(self.engine.capture.call_count, 2)

    def test_manual_capture_blocked_while_monitoring(self):
        self.start()
        self.assertFalse(self.w.capture_current_page())

    def test_stop_cancels_owned_request(self):
        self.start()
        self.w.stop_seat_monitor()
        self.engine.cancel.assert_called_once()
        self.assertIsNone(self.w._capture_request_id)
        self.assertFalse(self.c.active)
        self.w._seat_monitor_timer.stop.assert_called()

    def test_task_change_stops(self):
        self.start()
        self.w._on_session_task_changed()
        self.assertFalse(self.c.active)
        self.assertEqual(self.c.monitor.reason, "TASK_CHANGED")

    def test_navigation_stops(self):
        self.start()
        self.w._on_session_load_started()
        self.assertFalse(self.c.active)
        self.assertEqual(self.c.monitor.reason, "NAVIGATION_CHANGED")

    def test_pause_and_restart_controls(self):
        self.start()
        self.complete()
        self.w.pause_seat_monitor()
        self.assertTrue(self.c.paused)
        self.w._seat_monitor_timer.stop.assert_called()
        self.w.start_seat_monitor()
        self.assertTrue(self.c.active)


if __name__ == "__main__":
    unittest.main(verbosity=2)
