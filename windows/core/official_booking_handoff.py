"""Pure, explicit handoff of a saved screening to the official film page.

The preview identity is NOT a booking authorization. Do not construct a
transaction URL or set consent, and do not send network requests here.
"""
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from windows.browser.session_selection_tracker import parse_entry_identifiers
from windows.browser.vieshow_public_seat_preview import PreviewIdentity
from windows.core.public_preview_monitor import saved_film_detail_url, task_fingerprint
from windows.core.task_model import BookingTask, Cinema, TaskStatus
from windows.storage.public_preview_binding import SavedPreviewBinding

HANDOFF_VERSION = "1.0.0"

_ALLOWED_STATUS = frozenset(s.value for s in (
    TaskStatus.PENDING, TaskStatus.MONITORING, TaskStatus.PAUSED,
    TaskStatus.MATCH_FOUND, TaskStatus.STOPPED,
))


class HandoffRejected(ValueError):
    """Machine-readable reason, with no task details or URL in the error."""
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


class EntryObservation(str, Enum):
    NO_USER_NAVIGATION = "NO_USER_NAVIGATION"
    CONTEXT_CHANGED = "CONTEXT_CHANGED"
    UNRECOGNIZED_ENTRY = "UNRECOGNIZED_ENTRY"
    DIFFERENT_SCREENING = "DIFFERENT_SCREENING"
    ENTRY_IDS_MATCH = "ENTRY_IDS_MATCH"


@dataclass(frozen=True)
class BookingHandoffPlan:
    task_id: str = field(repr=False)
    fingerprint: str = field(repr=False)
    identity: PreviewIdentity = field(repr=False)
    film_url: str = field(repr=False)
    ticket_type: str = field(repr=False)
    ticket_count: int
    seat_preference: str = field(repr=False)
    require_adjacent: bool

    @property
    def booking_ready(self):
        return False

    @property
    def availability_confirmed(self):
        return False


def _display_label(value):
    # Formal tasks support editable ticket and seat labels. They are retained
    # as display-only text, never mapped to an official form or transaction.
    return (isinstance(value, str) and 0 < len(value) <= 160
            and bool(value.strip()) and value.isprintable())


def prepare_booking_handoff(task, binding, *, now):
    """Return an immutable plan for a future, exact, already-bound screening.

    A legacy binding without an official film source must go through the
    existing manual catalog selection flow. Never guess that film URL.
    """
    if not isinstance(task, BookingTask):
        raise HandoffRejected("TASK_REQUIRED")
    if task.cinema != Cinema.VIESHOW.value:
        raise HandoffRejected("UNSUPPORTED_PROVIDER")
    if not isinstance(task.status, str) or task.status not in _ALLOWED_STATUS:
        raise HandoffRejected("TASK_NOT_READY")
    if not isinstance(task.task_id, str) or not task.task_id.strip():
        raise HandoffRejected("INVALID_TASK")
    if not isinstance(now, datetime):
        raise HandoffRejected("INVALID_CLOCK")
    try:
        if now.utcoffset() is None:
            raise HandoffRejected("INVALID_CLOCK")
    except (ValueError, OverflowError):
        raise HandoffRejected("INVALID_CLOCK") from None
    if not isinstance(binding, SavedPreviewBinding):
        raise HandoffRejected("SCREENING_REQUIRED")
    try:
        policy = binding.policy_for(task, now=now)
    except (ValueError, TypeError, AttributeError, OverflowError):
        raise HandoffRejected("SCREENING_CHANGED_OR_EXPIRED") from None
    if (policy.expected_identity is None
            or policy.expected_identity != binding.identity):
        raise HandoffRejected("SCREENING_CHANGED_OR_EXPIRED")
    source = saved_film_detail_url(policy.source_url)
    if not source:
        raise HandoffRejected("FILM_SOURCE_REQUIRED")
    if (not _display_label(task.ticket_type)
            or not _display_label(task.seat_preference)
            or type(task.ticket_count) is not int
            or not 1 <= task.ticket_count <= 4
            or type(task.monitoring.require_adjacent_seats) is not bool):
        raise HandoffRejected("INVALID_PREFERENCES")
    try:
        fingerprint = task_fingerprint(task)
    except (TypeError, ValueError, OverflowError):
        raise HandoffRejected("INVALID_TASK") from None
    return BookingHandoffPlan(
        task.task_id, fingerprint, binding.identity, source,
        task.ticket_type, task.ticket_count, task.seat_preference,
        task.monitoring.require_adjacent_seats,
    )


def _revalidate(plan, task, binding, *, now):
    if not isinstance(plan, BookingHandoffPlan):
        raise HandoffRejected("PLAN_REQUIRED")
    try:
        current = prepare_booking_handoff(task, binding, now=now)
    except HandoffRejected:
        raise HandoffRejected("CONTEXT_CHANGED") from None
    if current != plan:
        raise HandoffRejected("CONTEXT_CHANGED")
    return current


def confirmed_film_url(plan, task, binding, *, now, user_confirmed=False):
    """Provide only the official film-detail URL after an explicit user action."""
    if user_confirmed is not True:
        raise HandoffRejected("USER_CONFIRMATION_REQUIRED")
    return _revalidate(plan, task, binding, now=now).film_url


def observe_booking_entry(plan, task, binding, observed_url, *, now,
                          user_navigation_confirmed=False):
    """Compare IDs from an observed official entry; never authorize booking.

    The caller must supply an actual user-initiated navigation observation,
    not a reconstructed or cached transaction URL. The result says only
    whether the two entry identifiers match; it proves neither availability,
    page content, queue completion, consent, nor purchase authorization.
    """
    if user_navigation_confirmed is not True:
        return EntryObservation.NO_USER_NAVIGATION
    try:
        current = _revalidate(plan, task, binding, now=now)
    except HandoffRejected:
        return EntryObservation.CONTEXT_CHANGED
    identifiers = parse_entry_identifiers(observed_url)
    if identifiers is None:
        return EntryObservation.UNRECOGNIZED_ENTRY
    expected = (current.identity.cinema_code, current.identity.session_id)
    if identifiers != expected:
        return EntryObservation.DIFFERENT_SCREENING
    return EntryObservation.ENTRY_IDS_MATCH
