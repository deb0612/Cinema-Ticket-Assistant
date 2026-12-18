"""Independent entry selection tracking. No navigation or booking actions."""

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import parse_qsl, urlsplit

from windows.browser.session_identity_bridge import (
    ExpectedSessionSelection, TaskSessionReport, inspect_task_session,
)
from windows.core.capture_model import (
    CaptureResult, DEFAULT_SNAPSHOT_MAX_AGE, elapsed_seconds, is_aware,
    safe_page_origin, utc_now, valid_duration,
)
from windows.core.seat_model import SeatSource
from windows.core.session_model import (
    SessionEvidence, SessionIdentity, valid_date, valid_showtime,
)
from windows.core.task_model import BookingTask, Cinema

TRACKER_VERSION = "1.1.0"
DEFAULT_BINDING_MAX_AGE = 600.0
ORIGIN = "https://sales.vscinemas.com.tw"
ENTRY_PATH = "/VieShowTicketT2/"
SEAT_PATH = "/VieShowTicketT2/Home/SelectSeats"


def _parts(url):
    if not isinstance(url, str) or len(url) > 4096:
        return None
    if safe_page_origin(url) != ORIGIN:
        return None
    parts = urlsplit(url)
    if parts.fragment:
        return None
    return parts


def parse_entry_identifiers(url):
    """Accept only the observed official entry route and exact query keys."""
    try:
        parts = _parts(url)
        if parts is None or parts.path != ENTRY_PATH:
            return None
        if not re.fullmatch(r"[A-Za-z0-9_=&]+", parts.query):
            return None
        pairs = parse_qsl(
            parts.query, keep_blank_values=True,
            strict_parsing=True, max_num_fields=3,
        )
        values = dict(pairs)
        if len(values) != len(pairs):
            return None
        if set(values) - {"cinemacode", "txtSessionId", "agree"}:
            return None
        if "agree" in values and values["agree"] != "on":
            return None
        code = values.get("cinemacode", "")
        session_id = values.get("txtSessionId", "")
        if not re.fullmatch(r"[0-9]{1,10}", code):
            return None
        if not re.fullmatch(r"[0-9]{1,20}", session_id):
            return None
        return code, session_id
    except (TypeError, ValueError):
        return None


def _fingerprint(task):
    data = json.dumps(
        task.to_dict(), sort_keys=True, ensure_ascii=False,
        allow_nan=False, separators=(",", ":"),
    )
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _choose(primary, alternatives, selected):
    if not isinstance(primary, str) or not isinstance(alternatives, list):
        return None
    if any(not isinstance(v, str) or not v.strip() for v in alternatives):
        return None
    choice = primary if selected is None else selected
    if not isinstance(choice, str) or not choice.strip():
        return None
    if choice.strip() not in {
        v.strip() for v in [primary, *alternatives] if v.strip()
    }:
        return None
    return choice.strip()


@dataclass(frozen=True)
class EntryBinding:
    expected: ExpectedSessionSelection = field(repr=False)
    task_fingerprint: str = field(repr=False)
    entry_navigation_id: int
    bound_at: datetime = field(repr=False)


@dataclass(frozen=True)
class BindingReport:
    status: str
    task_report: TaskSessionReport | None = field(default=None, repr=False)

    @property
    def comparison_passed(self):
        return (
            self.status == "BOUND_COMPARISON_MATCH"
            and self.task_report is not None
            and self.task_report.comparison_passed
        )

    @property
    def session_verified(self):
        # Browser-event provenance is not connected in this standalone core.
        return False

    @property
    def is_booking_ready(self):
        return False


@dataclass(frozen=True)
class SelectionMonitorContext:
    key: str = field(repr=False)
    remaining_seconds: float


class SessionSelectionTracker:
    """Ephemeral entry binding with explicit navigation lifecycle boundaries.

    The GUI must call record_entry only with a genuine browser URL event
    and a task that was already selected. Never pass seat-page values here.
    """

    def __init__(self, max_binding_age=DEFAULT_BINDING_MAX_AGE):
        if not valid_duration(max_binding_age):
            raise ValueError("Invalid binding age")
        self._max_binding_age = max_binding_age
        self.clear()

    @property
    def has_binding(self):
        return self._binding is not None

    @property
    def status(self):
        return self._status

    def clear(self, reason="NO_BINDING"):
        self._binding = None
        self._last_nav = None
        self._seat_nav = None
        self._status = reason
        return reason

    def _fresh(self, now):
        if self._binding is None or not is_aware(now):
            return False
        age = elapsed_seconds(self._binding.bound_at, now)
        return 0 <= age < self._max_binding_age

    def record_entry(self, task, entry_url, navigation_id, *,
                     selected_location=None, selected_showtime=None, now=None):
        """Create an expected identity from entry identifiers and task inputs."""
        self.clear()
        now = utc_now() if now is None else now
        try:
            if (not is_aware(now) or type(navigation_id) is not int
                    or navigation_id < 0):
                return self.clear("INVALID_CONTEXT")
            identifiers = parse_entry_identifiers(entry_url)
            if identifiers is None:
                return self.clear("INVALID_ENTRY")
            if (not isinstance(task, BookingTask)
                    or task.cinema != Cinema.VIESHOW.value
                    or not isinstance(task.task_id, str)
                    or not task.task_id.strip()):
                return self.clear("INVALID_TASK")

            location = _choose(
                task.preferred_location, task.alternative_locations,
                selected_location,
            )
            showtime = _choose(
                task.preferred_showtime, task.alternative_showtimes,
                selected_showtime,
            )
            if (not location or not showtime
                    or not valid_showtime(showtime)
                    or not isinstance(task.movie_name, str)
                    or not task.movie_name.strip()
                    or not valid_date(task.movie_date)):
                return self.clear("INVALID_OR_INCOMPLETE_TASK")

            cinema_code, session_id = identifiers
            identity = SessionIdentity(
                source=SeatSource.VIESHOW,
                session_id=session_id,
                cinema_name=location,
                movie_name=task.movie_name.strip(),
                movie_date=task.movie_date,
                showtime=showtime,
                evidence=SessionEvidence.TASK_SELECTION,
                observed_at=now,
            )
            if not identity.is_complete:
                return self.clear("INVALID_OR_INCOMPLETE_TASK")
            self._binding = EntryBinding(
                ExpectedSessionSelection(identity, cinema_code),
                _fingerprint(task), navigation_id, now,
            )
            self._last_nav = navigation_id
            self._status = "ENTRY_BOUND"
            return self._status
        except Exception:
            return self.clear("INVALID_CONTEXT")

    def note_page(self, url, navigation_id, *, success=True, now=None):
        """Track actual URL transitions; unrelated or failed loads invalidate."""
        if self._binding is None:
            return self._status
        now = utc_now() if now is None else now
        try:
            if not self._fresh(now):
                return self.clear("BINDING_EXPIRED")
            if success is not True:
                return self.clear("LOAD_FAILED")
            if (type(navigation_id) is not int
                    or navigation_id < self._last_nav):
                return self.clear("PAGE_CHANGED")
            parts = _parts(url)
            if parts is None:
                return self.clear("FLOW_LEFT")

            if parts.path == ENTRY_PATH and self._seat_nav is None:
                # The entry may redirect to the same path without its query.
                # A different explicit pair is never silently accepted.
                if parts.query:
                    identifiers = parse_entry_identifiers(url)
                    expected = self._binding.expected
                    if identifiers != (
                        expected.cinema_code, expected.identity.session_id
                    ):
                        return self.clear("ENTRY_CHANGED")
                self._last_nav = navigation_id
                return self._status

            if (parts.path == SEAT_PATH and not parts.query
                    and navigation_id > self._binding.entry_navigation_id):
                self._seat_nav = navigation_id
                self._last_nav = navigation_id
                self._status = "SEAT_PAGE_BOUND"
                return self._status

            return self.clear("FLOW_LEFT")
        except Exception:
            return self.clear("INVALID_CONTEXT")

    def monitor_context(self, task, current_navigation_id, *, now=None):
        """Return an opaque binding key and remaining lifetime, not verification."""
        now = utc_now() if now is None else now
        try:
            if (
                not self._fresh(now)
                or not isinstance(task, BookingTask)
                or _fingerprint(task) != self._binding.task_fingerprint
                or type(current_navigation_id) is not int
                or self._seat_nav is None
                or self._seat_nav != current_navigation_id
            ):
                return None
            binding = self._binding
            key = hashlib.sha256(
                (binding.task_fingerprint + ":" + str(binding.entry_navigation_id)
                 + ":" + binding.bound_at.isoformat()).encode("utf-8")
            ).hexdigest()
            remaining = self._max_binding_age - elapsed_seconds(binding.bound_at, now)
            return SelectionMonitorContext(key, remaining)
        except Exception:
            return None

    def compare(self, capture, task, *, current_navigation_id=None,
                max_age_seconds=DEFAULT_SNAPSHOT_MAX_AGE, now=None):
        """Compare fresh seat-page evidence to the earlier binding."""
        if self._binding is None:
            return BindingReport("EXPECTED_SELECTION_REQUIRED")
        now = utc_now() if now is None else now
        try:
            if not self._fresh(now):
                return BindingReport(self.clear("BINDING_EXPIRED"))
            if (not isinstance(task, BookingTask)
                    or _fingerprint(task) != self._binding.task_fingerprint):
                return BindingReport(self.clear("TASK_CHANGED"))
            if self._seat_nav is None:
                return BindingReport("SEAT_PAGE_NOT_BOUND")
            if (type(current_navigation_id) is not int
                    or current_navigation_id != self._seat_nav):
                return BindingReport(self.clear("PAGE_CHANGED"))
            if not isinstance(capture, CaptureResult) or not capture.is_success:
                return BindingReport("INVALID_CAPTURE")

            snap = capture.snapshot
            parts = _parts(snap.page_url)
            if (parts is None or parts.path != SEAT_PATH or parts.query
                    or snap.navigation_id != self._seat_nav):
                return BindingReport(self.clear("PAGE_CHANGED"))
            if snap.captured_at <= self._binding.bound_at:
                return BindingReport("OBSERVATION_PREDATES_BINDING")

            report = inspect_task_session(
                capture, task,
                current_navigation_id=current_navigation_id,
                expected=self._binding.expected,
                max_age_seconds=max_age_seconds, now=now,
            )
            if report.comparison_passed:
                return BindingReport("BOUND_COMPARISON_MATCH", report)

            # Stale or incomplete captures can be retried; mismatches cannot
            # promote a stale binding into a fresh selection.
            if report.status in (
                "TASK_NOT_MATCHED", "CINEMA_CODE_MISMATCH",
                "SESSION_COMPARISON_FAILED", "CONFLICT",
            ):
                self.clear("BINDING_MISMATCH")
            return BindingReport(report.status, report)
        except Exception:
            return BindingReport(self.clear("INVALID_CONTEXT"))
