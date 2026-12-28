"""Explicit official-page link for a current, independently bound candidate.

This adapter never opens a page on an alert, timer or refresh. It never
selects seats, reserves tickets, or confirms their availability.
"""
from pathlib import Path

from windows.browser.vieshow_public_seat_preview import is_new_fresh_snapshot
from windows.core.official_booking_handoff import (
    prepare_booking_handoff, confirmed_film_url,
)
from windows.core.public_preview_monitor import saved_film_detail_url
from windows.core.seat_alert_tracker import SeatAlertDecision, PREFERRED, FALLBACK
from windows.storage.public_preview_binding import PreviewBindingStore

PREVIEW_HANDOFF_VERSION = "1.0.0"

WAITING = "符合條件的候選出現後，可手動前往官網。"
READY = "候選未確認可購買；請在官網選擇指定場次。"
REJECTED = "場次或任務資料已變更／未確認；未開啟官網。"


class PreviewBookingHandoff:
    """Keep an immutable plan for the last accepted matching snapshot only."""

    def __init__(self, window, owner, button, label, *, opener, now, clock,
                 store_factory=PreviewBindingStore):
        self.window = window
        self.owner = owner
        self.button = button
        self.label = label
        self.opener = opener
        self.now = now
        self.clock = clock
        self.store_factory = store_factory
        self._opening = False
        self.clear()

    def clear(self, message=WAITING):
        self._plan = self._db = self._snapshot = None
        self.button.setEnabled(False)
        self.label.setText(message)

    def _valid(self, snap):
        w = self.window
        try:
            tracker = w._alert_tracker
            return (self.owner is not None
                    and not getattr(self.owner, "_capture_closing", True)
                    and not w._closed and not w._loading
                    and w.monitor.running and not w.monitor.in_flight
                    and w.monitor.last is snap and w.snapshot is snap
                    and w.monitor.deadline is not None
                    and self.clock() < w.monitor.deadline
                    and self.now() < snap.identity.showtime
                    and is_new_fresh_snapshot(snap, now=self.now())
                    and tracker is not None and not tracker.closed
                    and tracker.policy.expected_identity == snap.identity
                    and tracker.last_server_time == snap.server_time
                    and w._seat_layout is not None and w._seat_layout.snapshot == snap
                    and w._context()
                    and w.gate.confirms(w.view.url().toString()))
        except Exception:
            return False

    def _read(self, snap):
        if not self._valid(snap):
            raise ValueError("Preview context changed")
        owner = self.owner
        db = owner.database
        task_id = owner.selected_task_id()
        if db is None or not task_id or not Path(db.db_path).is_file():
            raise ValueError("Task database unavailable")
        task = db.get_task(task_id)
        if task is None or task.task_id != task_id:
            raise ValueError("Task changed")
        binding = self.store_factory(db.db_path).load(task, now=self.now())
        plan = prepare_booking_handoff(task, binding, now=self.now())
        p = self.window._alert_tracker.policy
        if (plan.identity != snap.identity
                or plan.film_url != saved_film_detail_url(self.window.source_url)
                or plan.ticket_count != p.ticket_count
                or plan.require_adjacent != p.require_adjacent
                or owner.database is not db or owner.selected_task_id() != task_id
                or not self._valid(snap)):
            raise ValueError("Saved screening or preference changed")
        return db, task, binding, plan

    def accept(self, snap, decision):
        """Only publish the action state on an accepted candidate decision."""
        self.clear()
        try:
            if (not isinstance(decision, SeatAlertDecision)
                    or decision.match_tier not in (PREFERRED, FALLBACK)
                    or not self._valid(snap)):
                return False
            p = self.window._alert_tracker.policy
            if (type(decision.eligible_candidate_count) is not int
                    or decision.eligible_candidate_count < p.ticket_count
                    or len(set(decision.example_seat_ids)) != p.ticket_count
                    or len(decision.example_seat_ids) != p.ticket_count
                    or (p.require_adjacent and p.ticket_count > 1
                        and not decision.group_window_count)):
                return False
            db, _, _, plan = self._read(snap)
        except Exception:
            self.clear(REJECTED)
            return False
        self._db, self._snapshot, self._plan = db, snap, plan
        self.label.setText(READY)
        self.button.setEnabled(True)
        return True

    def sync(self):
        """Invalidate on pause, stop, expiry, refresh or context change."""
        if self._plan is None:
            return False
        try:
            if (not self._valid(self._snapshot)
                    or self.owner.database is not self._db
                    or self.owner.selected_task_id() != self._plan.task_id):
                self.clear()
                return False
            return True
        except Exception:
            self.clear()
            return False

    def open_from_click(self, *_):
        if self._opening or not self.sync():
            return False
        plan, snap, expected_db = self._plan, self._snapshot, self._db
        self._opening = True
        try:
            try:
                db, task, binding, current = self._read(snap)
                if db is not expected_db or current != plan:
                    raise ValueError("Plan changed")
                url = confirmed_film_url(plan, task, binding, now=self.now(),
                                         user_confirmed=True)
                if not self.sync() or self._plan is not plan:
                    raise ValueError("Context changed")
            except Exception:
                self.clear(REJECTED)
                self.window._log("Preview official handoff: REJECTED")
                return False
            try:
                opened = self.opener(url) is True
            except Exception:
                opened = False
            self.window._log("Preview official handoff: " +
                             ("BROWSER_OPEN_REQUESTED" if opened else "BROWSER_OPEN_FAILED"))
            if self._plan is plan and self.sync():
                self.label.setText("已請求開啟官網；請自行選擇場次、座位及購票。" if opened
                                   else "無法開啟系統瀏覽器；請重試。")
            return opened
        finally:
            self._opening = False


# Optional integration hooks keep older GUI test doubles and unrelated
# preview windows working without a booking-handoff adapter.
def clear_preview_handoff(window):
    handoff = getattr(window, "_preview_handoff", None)
    if handoff is not None:
        handoff.clear()


def sync_preview_handoff(window):
    handoff = getattr(window, "_preview_handoff", None)
    if handoff is not None:
        handoff.sync()


def accept_preview_handoff(window, snapshot, decision):
    handoff = getattr(window, "_preview_handoff", None)
    if handoff is not None:
        handoff.accept(snapshot, decision)
