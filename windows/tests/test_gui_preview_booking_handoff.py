"""Offline candidate-to-official-page tests; no network or desktop opens."""
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from importlib.util import find_spec
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main, skipUnless
from unittest.mock import Mock

from windows.core.public_preview_monitor import PreviewMonitor, RequestGate
from windows.core.seat_alert_tracker import SeatAlertPolicy, SeatAlertTracker
from windows.core.seat_preference_analyzer import SeatPreference
from windows.storage.database import TaskDatabase
from windows.storage.public_preview_binding import SavedPreviewBinding, PreviewBindingStore
from windows.browser.vieshow_public_seat_layout import analyze_seat_layout
from windows.tests.test_seat_alert_tracker import row
from windows.tests.test_vieshow_public_seat_layout import grid
from windows.tests.test_vieshow_public_seat_preview import URL
from windows.core.task_model import BookingTask
from windows.ui.preview_booking_handoff import (
    PREVIEW_HANDOFF_VERSION, PreviewBookingHandoff, clear_preview_handoff,
    sync_preview_handoff, accept_preview_handoff,
)

FILM = "https://www.vscinemas.com.tw/VsWeb/film/detail.aspx?id=12345"


class PreviewHandoffTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = TaskDatabase(Path(tmp.name) / "tasks.db")
        self.layout = analyze_seat_layout(grid(row("A01", "A02")), URL)
        self.snap = self.layout.snapshot
        self.now = self.snap.server_time
        self.clock = 0
        i = self.snap.identity
        self.task = BookingTask(movie_name=i.movie, preferred_location=i.cinema,
                                movie_date=i.showtime.strftime("%Y-%m-%d"),
                                preferred_showtime=i.showtime.strftime("%H:%M"),
                                ticket_type="愛心票", ticket_count=2)
        self.task.monitoring.require_adjacent_seats = True
        self.db.save_task(self.task)
        self.store = PreviewBindingStore(self.db.db_path)
        self.binding = SavedPreviewBinding.from_snapshot(
            self.task, self.snap, now=self.now, source_url=FILM)
        self.store.save(self.binding)
        policy = self.binding.policy_for(self.task, now=self.now)
        monitor = PreviewMonitor(policy)
        self.assertEqual(monitor.start(self.snap, now=self.now, clock=self.clock,
                                       context_ok=True, get_confirmed=True), "BASELINE")
        tracker = SeatAlertTracker(SeatAlertPolicy(i, 2, True, SeatPreference()))
        self.decision = tracker.evaluate(self.layout, now=self.now, context_ok=True,
                                         get_confirmed=True)
        self.assertEqual(self.decision.event, "BASELINE_MATCH")
        self.assertEqual(self.decision.example_seat_ids, ("A01", "A02"))
        gate = RequestGate("PREVIEW")
        self.assertTrue(gate.allow(URL, "GET", True))
        self.owner = SimpleNamespace(database=self.db, _capture_closing=False,
                                     selected_task_id=Mock(return_value=self.task.task_id))
        self.w = SimpleNamespace(
            _closed=False, _loading=False, monitor=monitor, snapshot=self.snap,
            _alert_tracker=tracker, _seat_layout=self.layout, _context=Mock(return_value=True),
            gate=gate, view=Mock(), source_url=FILM, _log=Mock(),
        )
        self.w.view.url.return_value.toString.return_value = URL
        self.button = Mock()
        self.label = Mock()
        self.opener = Mock(return_value=True)
        self.h = PreviewBookingHandoff(self.w, self.owner, self.button, self.label,
                                       opener=self.opener, now=lambda: self.now,
                                       clock=lambda: self.clock)
        self.w._preview_handoff = self.h

    def accept(self, decision=None):
        return self.h.accept(self.snap, self.decision if decision is None else decision)

    def ready(self):
        self.assertTrue(self.accept())
        self.button.setEnabled.assert_called_with(True)

    def disabled(self):
        self.assertFalse(self.h.open_from_click())
        self.opener.assert_not_called()
        self.button.setEnabled.assert_called_with(False)

    def test_version_and_initial_disabled(self):
        self.assertEqual(PREVIEW_HANDOFF_VERSION, "1.0.0")
        self.disabled()

    def test_matching_candidate_enabled_but_no_navigation(self):
        self.ready()
        self.assertTrue(self.h.sync())
        self.opener.assert_not_called()

    def test_explicit_click_only_canonical_film_page(self):
        self.ready()
        self.assertTrue(self.h.open_from_click())
        self.opener.assert_called_once_with(FILM)
        self.w._log.assert_called_with("Preview official handoff: BROWSER_OPEN_REQUESTED")

    def test_preferences_and_databases_unchanged(self):
        self.ready()
        paths = [Path(self.db.db_path), Path(self.store.path)]
        original = [p.read_bytes() for p in paths]
        self.assertTrue(self.h.open_from_click())
        self.assertEqual(original, [p.read_bytes() for p in paths])
        task = self.db.get_task(self.task.task_id)
        self.assertEqual((task.ticket_type, task.ticket_count), ("愛心票", 2))

    def test_unchanged_match_stays_enabled_without_repeat_alert(self):
        self.assertTrue(self.accept(replace(self.decision, event="UNCHANGED",
                                            alert_due=False, sound_requested=False,
                                            notification_requested=False)))
        self.opener.assert_not_called()

    def test_match_lost_disables(self):
        self.ready()
        self.assertFalse(self.accept(replace(self.decision, event="MATCH_LOST",
                                             match_tier="NONE", example_seat_ids=())))
        self.disabled()

    def test_unverified_decision_disables(self):
        self.ready()
        self.assertFalse(self.accept(replace(self.decision, eligible_candidate_count=None)))
        self.disabled()

    def test_not_enough_candidate_seats_disables(self):
        self.assertFalse(self.accept(replace(self.decision, eligible_candidate_count=1)))
        self.disabled()

    def test_nonconsecutive_disables(self):
        self.assertFalse(self.accept(replace(self.decision, group_window_count=0)))
        self.disabled()

    def test_duplicate_seat_examples_disables(self):
        self.assertFalse(self.accept(replace(self.decision, example_seat_ids=("A01", "A01"))))
        self.disabled()

    def test_stale_snapshot_click_rejected(self):
        self.ready()
        self.now += timedelta(seconds=121)
        self.disabled()

    def test_future_snapshot_rejected(self):
        self.now -= timedelta(seconds=1)
        self.assertFalse(self.accept())
        self.disabled()

    def test_monitor_deadline_rejected(self):
        self.ready()
        self.clock = self.w.monitor.deadline
        self.disabled()

    def test_paused_and_resume_require_new_decision(self):
        self.ready()
        self.w.monitor.pause()
        self.assertFalse(self.h.sync())
        self.w.monitor.resume(now=self.now, clock=1, context_ok=True, get_confirmed=True)
        self.disabled()

    def test_stopped_disables(self):
        self.ready()
        self.w.monitor.stop("USER_STOPPED")
        self.disabled()

    def test_loading_disables(self):
        self.ready()
        self.w._loading = True
        self.disabled()

    def test_refresh_in_flight_disables(self):
        self.ready()
        t = self.w.monitor.next_due
        self.w.monitor.tick(now=self.now+timedelta(seconds=t), clock=t, context_ok=True)
        self.disabled()

    def test_gate_block_disables(self):
        self.ready()
        self.assertFalse(self.w.gate.allow(URL, "POST", True))
        self.disabled()

    def test_context_change_disables(self):
        self.ready()
        self.w._context.return_value = False
        self.disabled()

    def test_window_closing_disables(self):
        self.ready()
        self.owner._capture_closing = True
        self.disabled()

    def test_selection_change_disables(self):
        self.ready()
        self.owner.selected_task_id.return_value = "other"
        self.disabled()

    def test_changed_source_rejected(self):
        self.ready()
        self.store.save(replace(self.binding, source_url=FILM.replace("12345", "98765")))
        self.disabled()

    def test_missing_source_rejected(self):
        self.w.source_url = ""
        self.assertFalse(self.accept())
        self.disabled()

    def test_missing_binding_rejected(self):
        self.store.path.unlink()
        self.assertFalse(self.accept())
        self.disabled()

    def test_different_hall_rejected_at_click(self):
        self.ready()
        self.store.save(replace(self.binding, identity=replace(self.snap.identity, hall="Other")))
        self.disabled()

    def test_changed_ticket_preferences_rejected_at_click(self):
        self.ready()
        self.task.ticket_type = "全票"
        self.db.save_task(self.task)
        self.disabled()

    def test_browser_failure_can_retry(self):
        self.ready()
        self.opener.side_effect = [False, True]
        self.assertFalse(self.h.open_from_click())
        self.assertTrue(self.h.open_from_click())
        self.assertEqual(self.opener.call_count, 2)

    def test_reentrant_click_only_opens_once(self):
        self.ready()
        def open_once(url):
            self.assertFalse(self.h.open_from_click())
            return True
        self.opener.side_effect = open_once
        self.assertTrue(self.h.open_from_click())
        self.opener.assert_called_once_with(FILM)

    def test_hooks_bind_and_clear_without_opening(self):
        accept_preview_handoff(self.w, self.snap, self.decision)
        self.button.setEnabled.assert_called_with(True)
        sync_preview_handoff(self.w)
        clear_preview_handoff(self.w)
        self.disabled()

    @skipUnless(find_spec("PySide6") is not None, "Qt unavailable in offline environment")
    def test_existing_qt_notification_wiring(self):
        # Exercise the real PreviewWindow callback on the existing synthetic
        # GUI fixture. No actual web view or external browser is constructed.
        from windows.tests.test_gui_public_preview_alerts import TestGuiPublicPreviewAlerts
        fixture = TestGuiPublicPreviewAlerts("test_baseline_displays_and_requests_channels")
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        f = fixture.window()
        f._preview_handoff = Mock()
        f.start()
        f._preview_handoff.clear.assert_called_once_with()
        snapshot, decision = f._preview_handoff.accept.call_args.args
        self.assertIs(snapshot, f.snapshot)
        self.assertEqual(decision.event, "BASELINE_MATCH")
        fixture.qt.beep.assert_called_once_with()
        f._preview_handoff.open_from_click.assert_not_called()
        fixture.refresh(f, "A01", "A03")
        self.assertEqual(f._preview_handoff.clear.call_count, 2)
        self.assertEqual(f._preview_handoff.accept.call_args.args[1].match_tier, "NONE")
        f._preview_handoff.open_from_click.assert_not_called()

    def test_hooks_safe_for_legacy_doubles(self):
        old = SimpleNamespace()
        clear_preview_handoff(old)
        sync_preview_handoff(old)
        accept_preview_handoff(old, self.snap, self.decision)
        self.opener.assert_not_called()


if __name__ == "__main__":
    main(verbosity=2)
