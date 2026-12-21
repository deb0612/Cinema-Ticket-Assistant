"""Offline wiring tests using synthetic public GET snapshots, no web engine."""
from dataclasses import replace
from datetime import timedelta
from types import MethodType, SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock, patch

from windows.core.public_preview_monitor import PreviewMonitor, PreviewPolicy, RequestGate
from windows.core.task_model import BookingTask
from windows.core.seat_preference_analyzer import (
    SeatPreference, ANY, MIDDLE_ROWS, CENTER_COLUMNS, LATE_ROWS, STRICT,
)
from windows.browser.vieshow_public_seat_layout import analyze_seat_layout
from windows.tests.test_seat_alert_tracker import row
from windows.tests.test_vieshow_public_seat_layout import grid
from windows.tests.test_vieshow_public_seat_preview import URL
from windows.ui import public_preview_monitor as gui


class TestGuiPublicPreviewAlerts(TestCase):
    def setUp(self):
        self.html = grid(row("A01", "A02"))
        self.layout = analyze_seat_layout(self.html, URL)
        self.snap = self.layout.snapshot
        self.now = self.snap.server_time
        i = self.snap.identity
        self.task = BookingTask(movie_name=i.movie, preferred_location=i.cinema,
                                movie_date=i.showtime.strftime("%Y-%m-%d"),
                                preferred_showtime=i.showtime.strftime("%H:%M"))
        p = PreviewPolicy.from_task(self.task)
        self.policy = replace(p, expected_identity=i, ticket_count=2, adjacent=True,
                              interval=60, sound=True, notification=True)
        self.qt = Mock()
        self.clock = Mock(return_value=0)
        self.dt = Mock()
        self.dt.now.return_value = self.now
        for name, value in (("QApplication", self.qt), ("monotonic", self.clock),
                            ("datetime", self.dt)):
            patcher = patch.object(gui, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def window(self, policy=None, remembered=None):
        f = SimpleNamespace(
            monitor=PreviewMonitor(policy or self.policy), snapshot=self.snap,
            _seat_layout=self.layout, _alert_tracker=None, _generation=1,
            _closed=False, _loading=False, _importing=False,
            _context=Mock(return_value=True), _log=Mock(), _event=Mock(),
            _publish=Mock(), _candidate_status=Mock(), _fail=Mock(),
            _remember_task=Mock(return_value=remembered),
            source_url="", start_button=Mock(), view=Mock(),
            gate=RequestGate("PREVIEW"),
            _preference_mode=Mock(), _exact_rows=Mock(), _row_zone=Mock(),
            _column_zone=Mock(), _zone_mode=Mock(),
        )
        f.view.url.return_value.toString.return_value = URL
        self.assertTrue(f.gate.allow(URL, "GET", True))
        f._preference_mode.currentData.return_value = "TASK"
        f.start_button.isEnabled.return_value = True
        for name in ("_capture_layout", "_selected_preference", "_start_candidate_alerts",
                     "_notify", "start", "_html"):
            setattr(f, name, MethodType(getattr(gui.PreviewWindow, name), f))
        return f

    def refresh(self, f, *blue, t=60):
        self.clock.return_value = t
        self.dt.now.return_value = self.now+timedelta(seconds=t)
        self.assertEqual(f.monitor.tick(now=self.dt.now.return_value, clock=t,
                                       context_ok=True), "REFRESH_DUE")
        self.assertTrue(f.gate.begin_refresh())
        self.assertTrue(f.gate.allow(URL, "GET", True))
        html = grid(row(*blue)).replace(
            self.now.strftime("%Y-%m-%d %H:%M:%S"),
            self.dt.now.return_value.strftime("%Y-%m-%d %H:%M:%S"))
        f._html(f._generation, URL, html)

    def test_saved_task_preference_in_policy(self):
        self.task.seat_preference = "後排優先"
        self.assertEqual(PreviewPolicy.from_task(self.task).seat_preference, "後排優先")
        self.assertEqual(gui.task_seat_preference("後排優先").row_zone, LATE_ROWS)
        pref = gui.task_seat_preference("中間區域優先")
        self.assertEqual((pref.row_zone, pref.column_zone), (MIDDLE_ROWS, CENTER_COLUMNS))

    def test_known_unrestricted(self):
        for label in ("有位就買", "不限座位"):
            self.assertEqual(gui.task_seat_preference(label), SeatPreference())

    def test_unknown_task_preference_fails_closed(self):
        f = self.window(replace(self.policy, seat_preference="unknown"))
        f.start()
        self.assertIsNone(f._alert_tracker)
        self.qt.beep.assert_not_called()

    def test_custom_strict_rows(self):
        f = self.window()
        f._preference_mode.currentData.return_value = "CUSTOM"
        f._exact_rows.text.return_value = " a，b "
        f._row_zone.currentData.return_value = MIDDLE_ROWS
        f._column_zone.currentData.return_value = CENTER_COLUMNS
        f._zone_mode.currentData.return_value = STRICT
        self.assertEqual(f._selected_preference(self.policy),
                         SeatPreference(("A", "B"), MIDDLE_ROWS, CENTER_COLUMNS, STRICT))

    def test_window_interval_selection_is_local_and_no_request(self):
        f = self.window()
        f._interval_choice = Mock()
        f._interval_choice.currentData.return_value = 5
        gui.PreviewWindow._configure_refresh_interval(f)
        self.assertEqual(f.monitor.interval, 5)
        self.assertEqual(f.monitor.policy.interval, 60)
        f._event.assert_called_with("INTERVAL_CONFIGURED")
        f.view.reload.assert_not_called()
        f.start()
        self.assertEqual(f.monitor.next_due, 5)
        self.assertIsNotNone(f._alert_tracker)
        f._interval_choice.currentData.return_value = 10
        gui.PreviewWindow._configure_refresh_interval(f)
        self.assertEqual(f.monitor.interval, 5)
        f.view.reload.assert_not_called()

    def test_baseline_displays_and_requests_channels(self):
        f = self.window()
        f.start()
        self.assertTrue(f.monitor.running)
        self.qt.beep.assert_called_once_with()
        self.qt.alert.assert_called_once_with(f, 5000)
        self.assertIn("A01, A02", f._candidate_status.setText.call_args.args[0])

    def test_same_count_new_ids_alerts(self):
        f = self.window()
        f.start()
        self.refresh(f, "A03", "A04")
        f._event.assert_called_with("UNCHANGED")
        self.assertEqual(self.qt.beep.call_count, 2)
        self.assertIn("A03, A04", f._candidate_status.setText.call_args.args[0])

    def test_same_ids_no_repeat_alert(self):
        f = self.window()
        f.start()
        self.refresh(f, "A01", "A02")
        self.qt.beep.assert_called_once()

    def test_count_without_consecutive_group_no_alert(self):
        f = self.window()
        f.start()
        self.refresh(f, "A01", "A03")
        self.qt.beep.assert_called_once()
        self.assertIn("表格連續候選組：0", f._candidate_status.setText.call_args.args[0])

    def test_sound_and_window_disabled(self):
        f = self.window(replace(self.policy, sound=False, notification=False))
        f.start()
        self.qt.beep.assert_not_called()
        self.qt.alert.assert_not_called()
        self.assertIn("A01, A02", f._candidate_status.setText.call_args.args[0])

    def test_legacy_without_saved_policy_no_notification(self):
        f = self.window(replace(self.policy, expected_identity=None))
        f.start()
        self.assertIsNone(f._alert_tracker)
        self.qt.beep.assert_not_called()

    def test_legacy_with_independent_save_can_notify(self):
        f = self.window(replace(self.policy, expected_identity=None), self.policy)
        f.start()
        self.assertIsNotNone(f._alert_tracker)
        self.qt.beep.assert_called_once()

    def test_legacy_callback_cannot_change_preferences(self):
        f = self.window(replace(self.policy, expected_identity=None),
                        replace(self.policy, ticket_count=1))
        f.start()
        self.assertIsNone(f._alert_tracker)
        self.qt.beep.assert_not_called()

    def test_invalid_layout_does_not_fall_back_to_count(self):
        f = self.window()
        f._capture_layout("<html></html>", URL, self.snap)
        self.assertIsNone(f._seat_layout)
        f.start()
        self.qt.beep.assert_not_called()
        self.assertIn("未確認", f._candidate_status.setText.call_args.args[0])

    def test_layout_identity_mismatch_not_retained(self):
        f = self.window()
        wrong = replace(self.snap, identity=replace(self.snap.identity, hall="Other"))
        f._capture_layout(self.html, URL, wrong)
        self.assertIsNone(f._seat_layout)

    def test_gate_block_prevents_notification(self):
        f = self.window()
        f.start()
        self.assertFalse(f.gate.allow(URL, "POST", True))
        f._notify(self.snap)
        f._fail.assert_called_once_with("CONTEXT_CHANGED")
        self.qt.beep.assert_called_once()

    def test_paused_never_notifies(self):
        f = self.window()
        f.start()
        self.assertEqual(f.monitor.pause(), "PAUSED")
        f._notify(self.snap)
        self.qt.beep.assert_called_once()

    def test_idle_capture_never_notifies(self):
        f = self.window()
        f._html(1, URL, self.html)
        f._event.assert_called_with("PREVIEW_LOADED")
        self.qt.beep.assert_not_called()

    def test_expired_monitor_never_notifies(self):
        f = self.window()
        f.start()
        self.clock.return_value = f.monitor.deadline
        f._notify(self.snap)
        self.qt.beep.assert_called_once()


if __name__ == "__main__":
    main(verbosity=2)
