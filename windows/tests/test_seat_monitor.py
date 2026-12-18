"""Deterministic offline scheduler tests; no browser or network."""
import unittest
from dataclasses import replace

from windows.core.seat_monitor import (
    MONITOR_VERSION, MonitorPolicy, MonitorState, PollToken, SeatMonitor,
    SeatObservation,
)
from windows.core.task_model import BookingTask, Cinema

KEY = "synthetic-context"


def sample(at=100, available=0, **kw):
    defaults = dict(
        context_key=KEY, observed_at=at, session_verified=True,
        diagnostic_success=True, total=20, available=available,
        occupied=20 - available, reserved=0, selected=0, disabled=0,
        unknown=0,
    )
    defaults.update(kw)
    return SeatObservation(**defaults)


class TestSeatMonitor(unittest.TestCase):
    def setUp(self):
        self.monitor = SeatMonitor(MonitorPolicy(ticket_count=2))

    def start(self, observation=None, remaining=600):
        return self.monitor.start(
            sample() if observation is None else observation,
            now=100, binding_remaining_seconds=remaining,
        )

    def poll(self, now=160):
        token = self.monitor.begin_poll(now)
        self.assertIsNotNone(token)
        return token

    def finish(self, available=0, now=161, token=None, **kw):
        token = self.poll() if token is None else token
        return self.monitor.complete_poll(
            token, sample(at=now, available=available, **kw), now=now
        )

    def test_version(self):
        self.assertEqual(MONITOR_VERSION, "1.0.0")

    def test_defaults(self):
        policy = MonitorPolicy()
        self.assertEqual(policy.interval_seconds, 60)
        self.assertEqual(policy.ticket_count, 1)

    def test_interval_bounds(self):
        for invalid in (0, -1, 59, 601, True, 60.0):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                MonitorPolicy(interval_seconds=invalid)
        self.assertEqual(MonitorPolicy(interval_seconds=600).interval_seconds, 600)

    def test_invalid_ticket_count(self):
        for invalid in (0, -1, True, 1.0):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                MonitorPolicy(ticket_count=invalid)

    def test_existing_task_settings_read_only(self):
        task = BookingTask(cinema=Cinema.VIESHOW.value, ticket_count=2)
        task.monitoring.interval_seconds = 90
        task.monitoring.require_adjacent_seats = True
        before = task.to_dict()
        policy = MonitorPolicy.from_task(task)
        self.assertEqual(policy.interval_seconds, 90)
        self.assertEqual(policy.ticket_count, 2)
        self.assertTrue(policy.require_adjacent_seats)
        self.assertEqual(task.to_dict(), before)
        with self.assertRaises(ValueError):
            MonitorPolicy.from_task(replace(task, cinema=Cinema.SHOWTIMES.value))

    def test_start_baseline(self):
        update = self.start()
        self.assertEqual(update.event, "BASELINE")
        self.assertEqual(self.monitor.state, MonitorState.RUNNING)
        self.assertEqual(self.monitor.next_due, 160)
        self.assertFalse(update.notify)
        self.assertFalse(update.is_booking_ready)

    def test_unverified_baseline(self):
        self.assertEqual(self.start(sample(session_verified=False)).event, "UNVERIFIED_BASELINE")
        self.assertIsNone(self.monitor.begin_poll(160))

    def test_failed_diagnostic_baseline(self):
        self.assertEqual(self.start(sample(diagnostic_success=False)).event, "UNVERIFIED_BASELINE")

    def test_stale_or_future_baseline(self):
        for at in (95, 101):
            with self.subTest(at=at):
                self.assertEqual(self.start(sample(at=at)).event, "UNVERIFIED_BASELINE")

    def test_bad_count_baseline(self):
        for obs in (sample(available=21), sample(available=True), sample(occupied=19), sample(total=0)):
            with self.subTest(obs=obs):
                self.assertEqual(self.start(obs).event, "UNVERIFIED_BASELINE")

    def test_unknown_seat_states_rejected(self):
        self.assertEqual(self.start(sample(occupied=19, unknown=1)).event, "UNVERIFIED_BASELINE")

    def test_invalid_window(self):
        for remaining in (0, -1, 601, True, float("nan"), 10**1000):
            with self.subTest(remaining=remaining):
                self.assertEqual(self.start(remaining=remaining).event, "INVALID_WINDOW")

    def test_not_due_and_single_flight(self):
        self.start()
        self.assertIsNone(self.monitor.begin_poll(159))
        token = self.poll()
        self.assertTrue(self.monitor.in_flight)
        self.assertIsNone(self.monitor.begin_poll(161))
        self.assertTrue(self.monitor.in_flight)
        self.assertIsInstance(token, PollToken)

    def test_already_running_does_not_extend_deadline(self):
        self.start(remaining=180)
        self.assertEqual(self.start(remaining=600).event, "ALREADY_RUNNING")
        self.assertEqual(self.monitor.deadline, 280)

    def test_expiry(self):
        self.start(remaining=60)
        self.assertIsNone(self.monitor.begin_poll(160))
        self.assertEqual(self.monitor.state, MonitorState.EXPIRED)

    def test_net_increase_below_threshold(self):
        self.start()
        update = self.finish(available=1)
        self.assertEqual(update.event, "AVAILABILITY_INCREASE")
        self.assertTrue(update.notify)
        self.assertFalse(update.count_candidate)
        self.assertEqual(self.monitor.next_due, 221)

    def test_threshold_pauses_not_books(self):
        self.start()
        update = self.finish(available=2)
        self.assertEqual(update.event, "COUNT_CANDIDATE")
        self.assertEqual(update.state, MonitorState.PAUSED)
        self.assertTrue(update.notify)
        self.assertTrue(update.count_candidate)
        self.assertFalse(update.is_booking_ready)
        self.assertIsNone(self.monitor.begin_poll(300))

    def test_initial_count_candidate(self):
        update = self.start(sample(available=2))
        self.assertEqual(update.event, "COUNT_CANDIDATE")
        self.assertTrue(update.notify)
        self.assertEqual(update.state, MonitorState.PAUSED)

    def test_adjacency_not_inferred_from_count(self):
        self.monitor = SeatMonitor(MonitorPolicy(ticket_count=2, require_adjacent_seats=True))
        self.start()
        update = self.finish(available=3)
        self.assertTrue(update.count_candidate)
        self.assertTrue(update.adjacency_unconfirmed)
        self.assertEqual(update.state, MonitorState.RUNNING)
        self.assertFalse(update.is_booking_ready)

    def test_decrease_and_no_duplicates(self):
        self.start(sample(available=1))
        update = self.finish()
        self.assertEqual(update.event, "AVAILABILITY_DECREASE")
        self.assertFalse(update.notify)
        token = self.poll(now=221)
        update = self.finish(now=222, token=token)
        self.assertEqual(update.event, "UNCHANGED")
        self.assertFalse(update.notify)

    def test_task_context_mismatch(self):
        self.start()
        update = self.finish(context_key="another-context")
        self.assertEqual(update.event, "SESSION_NOT_VERIFIED")
        self.assertEqual(update.state, MonitorState.STOPPED)

    def test_session_invalidated(self):
        self.start()
        update = self.finish(session_verified=False)
        self.assertEqual(update.event, "SESSION_NOT_VERIFIED")
        self.assertFalse(update.notify)

    def test_stale_result_not_counted(self):
        self.start()
        token = self.poll()
        update = self.monitor.complete_poll(token, sample(at=155), now=161)
        self.assertEqual(update.event, "INVALID_OBSERVATION")

    def test_predates_poll(self):
        self.start()
        token = self.poll()
        update = self.monitor.complete_poll(token, sample(at=159), now=161)
        self.assertEqual(update.event, "INCONSISTENT_OBSERVATION")

    def test_changed_seat_map_size(self):
        self.start()
        update = self.finish(total=21, occupied=21)
        self.assertEqual(update.event, "INCONSISTENT_OBSERVATION")

    def test_transient_backoff(self):
        self.start()
        token = self.poll()
        update = self.monitor.fail_poll(token, now=161, reason="NETWORK_ERROR")
        self.assertEqual(update.event, "NETWORK_ERROR")
        self.assertEqual(self.monitor.next_due, 281)
        self.assertIsNone(self.monitor.begin_poll(280))

    def test_failure_limit(self):
        self.monitor = SeatMonitor()
        self.start()
        for at in (160, 280):
            token = self.poll(now=at)
            self.monitor.fail_poll(token, now=at, reason="NETWORK_ERROR")
        token = self.poll(now=520)
        update = self.monitor.fail_poll(token, now=520, reason="NETWORK_ERROR")
        self.assertEqual(update.event, "FAILURE_LIMIT")
        self.assertEqual(update.state, MonitorState.STOPPED)

    def test_timeout_and_late_callback(self):
        self.start()
        token = self.poll()
        self.assertEqual(self.monitor.tick(190).event, "POLL_TIMEOUT")
        self.assertEqual(self.monitor.next_due, 310)
        self.assertEqual(self.finish(now=191, token=token).event, "IGNORED_CALLBACK")

    def test_rate_limit_captcha_and_auth_pause(self):
        for reason in ("RATE_LIMIT", "CAPTCHA", "AUTH_REQUIRED"):
            with self.subTest(reason=reason):
                self.monitor = SeatMonitor()
                self.start()
                token = self.poll()
                update = self.monitor.fail_poll(token, now=161, reason=reason)
                self.assertEqual(update.state, MonitorState.PAUSED)
                self.assertIsNone(self.monitor.begin_poll(300))

    def test_unknown_failure_stops(self):
        self.start()
        token = self.poll()
        update = self.monitor.fail_poll(token, now=161, reason="PAGE_CHANGED")
        self.assertEqual(update.state, MonitorState.STOPPED)

    def test_stop_and_old_callbacks(self):
        self.start()
        token = self.poll()
        self.monitor.stop()
        self.assertEqual(self.finish(now=161, token=token).event, "IGNORED_CALLBACK")
        self.assertIsNone(self.monitor.begin_poll(300))

    def test_pause_restart_requires_new_baseline(self):
        self.start()
        token = self.poll()
        self.monitor.pause()
        self.assertEqual(self.finish(now=161, token=token).event, "IGNORED_CALLBACK")
        report = self.monitor.start(sample(at=200), now=200, binding_remaining_seconds=200)
        self.assertEqual(report.state, MonitorState.RUNNING)
        self.assertEqual(self.monitor.next_due, 260)

    def test_clock_regression(self):
        self.start()
        self.assertIsNone(self.monitor.begin_poll(99))
        self.assertEqual(self.monitor.reason, "INVALID_CLOCK")

    def test_privacy(self):
        self.assertNotIn(KEY, repr(sample()))
        self.assertNotIn(KEY, repr(self.start()))
        self.assertFalse(self.finish().is_booking_ready)


if __name__ == "__main__":
    unittest.main(verbosity=2)
