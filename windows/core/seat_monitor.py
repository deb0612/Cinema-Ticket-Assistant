"""Offline scheduler for verified, read-only seat count observations.

No browser, HTTP, purchase, reservation, notification or database side effects.
The caller must obtain independently verified session evidence before each sample.
"""
from dataclasses import dataclass, field
from enum import Enum
from math import isfinite

MONITOR_VERSION = "1.0.0"
MIN_INTERVAL_SECONDS = 60
MAX_SESSION_SECONDS = 600
MAX_SAMPLE_AGE_SECONDS = 5
POLL_TIMEOUT_SECONDS = 30
MAX_CONSECUTIVE_FAILURES = 3


class MonitorState(str, Enum):
    IDLE = "IDLE"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    STOPPED = "STOPPED"
    EXPIRED = "EXPIRED"


def _number(value):
    try:
        return type(value) in (int, float) and isfinite(value) and value >= 0
    except (OverflowError, ValueError, TypeError):
        return False


def _count(value):
    return type(value) is int and value >= 0


@dataclass(frozen=True)
class MonitorPolicy:
    interval_seconds: int = MIN_INTERVAL_SECONDS
    ticket_count: int = 1
    require_adjacent_seats: bool = False
    stop_on_count_candidate: bool = True

    def __post_init__(self):
        if type(self.interval_seconds) is not int or not (
            MIN_INTERVAL_SECONDS <= self.interval_seconds <= MAX_SESSION_SECONDS
        ):
            raise ValueError("Monitoring interval must be 60-600 seconds")
        if not _count(self.ticket_count) or self.ticket_count == 0:
            raise ValueError("Ticket count must be a positive integer")
        if type(self.require_adjacent_seats) is not bool:
            raise ValueError("Invalid adjacency setting")
        if type(self.stop_on_count_candidate) is not bool:
            raise ValueError("Invalid stop setting")

    @classmethod
    def from_task(cls, task):
        """Read existing monitoring preferences; do not mutate the task."""
        from windows.core.task_model import BookingTask, Cinema, MonitoringSettings

        if not isinstance(task, BookingTask) or task.cinema != Cinema.VIESHOW.value:
            raise ValueError("Only the validated VieShow flow is supported")
        if not isinstance(task.monitoring, MonitoringSettings):
            raise ValueError("Invalid monitoring settings")
        return cls(
            interval_seconds=task.monitoring.interval_seconds,
            ticket_count=task.ticket_count,
            require_adjacent_seats=task.monitoring.require_adjacent_seats,
            stop_on_count_candidate=task.monitoring.stop_on_match,
        )


@dataclass(frozen=True)
class SeatObservation:
    context_key: str = field(repr=False)
    observed_at: float = field(repr=False)  # monotonic time, not UTC
    session_verified: bool
    diagnostic_success: bool
    total: int
    available: int
    occupied: int
    reserved: int
    selected: int
    disabled: int
    unknown: int

    def valid_for(self, context_key, now):
        counts = (
            self.available, self.occupied, self.reserved,
            self.selected, self.disabled, self.unknown,
        )
        return (
            isinstance(self.context_key, str)
            and bool(self.context_key)
            and self.context_key == context_key
            and self.session_verified is True
            and self.diagnostic_success is True
            and _number(self.observed_at)
            and _number(now)
            and 0 <= now - self.observed_at < MAX_SAMPLE_AGE_SECONDS
            and _count(self.total)
            and self.total > 0
            and all(_count(n) for n in counts)
            and sum(counts) == self.total
            and self.unknown == 0
        )


@dataclass(frozen=True)
class PollToken:
    generation: int
    sequence: int
    issued_at: float = field(repr=False)


@dataclass(frozen=True)
class MonitorUpdate:
    event: str
    state: MonitorState
    available: int | None = None
    previous_available: int | None = None
    count_candidate: bool = False
    adjacency_unconfirmed: bool = False
    notify: bool = False

    @property
    def is_booking_ready(self):
        return False


class SeatMonitor:
    """Single-task, single-flight scheduler; all times come from caller."""

    def __init__(self, policy=None):
        self.policy = MonitorPolicy() if policy is None else policy
        if not isinstance(self.policy, MonitorPolicy):
            raise TypeError("Invalid monitoring policy")
        self.state = MonitorState.IDLE
        self.reason = "NOT_STARTED"
        self.next_due = None
        self.deadline = None
        self._generation = 0
        self._sequence = 0
        self._pending = None
        self._context_key = None
        self._last_sample = None
        self._last_now = None
        self._failures = 0

    @property
    def in_flight(self):
        return self._pending is not None

    def _update(self, event, **kwargs):
        self.reason = event
        return MonitorUpdate(event, self.state, **kwargs)

    def _finish(self, state, reason):
        self.state = state
        self.next_due = None
        self.deadline = None
        self._pending = None
        self._context_key = None
        self._last_sample = None
        self._generation += 1
        return self._update(reason)

    def _check_time(self, now):
        if not _number(now) or (
            self._last_now is not None and now < self._last_now
        ):
            self._finish(MonitorState.STOPPED, "INVALID_CLOCK")
            return False
        self._last_now = now
        if self.state is MonitorState.RUNNING and now >= self.deadline:
            self._finish(MonitorState.EXPIRED, "SESSION_WINDOW_EXPIRED")
            return False
        return self.state is MonitorState.RUNNING

    def start(self, observation, *, now, binding_remaining_seconds):
        """Explicit manual start, from a fresh independently verified baseline.

        The caller must supply the actual remaining binding lifetime. Never
        extend a provider session or derive this lifetime from the seat count.
        """
        if self.state is MonitorState.RUNNING:
            return MonitorUpdate("ALREADY_RUNNING", self.state)
        if not _number(now) or not _number(binding_remaining_seconds) or not (
            0 < binding_remaining_seconds <= MAX_SESSION_SECONDS
        ):
            return self._finish(MonitorState.STOPPED, "INVALID_WINDOW")
        if not isinstance(observation, SeatObservation) or not observation.valid_for(
            observation.context_key, now
        ):
            return self._finish(MonitorState.STOPPED, "UNVERIFIED_BASELINE")
        self._generation += 1
        self._sequence = 0
        self._pending = None
        self._failures = 0
        self._context_key = observation.context_key
        self._last_now = now
        self._last_sample = observation
        self.deadline = now + binding_remaining_seconds
        self.next_due = now + self.policy.interval_seconds
        self.state = MonitorState.RUNNING
        return self._observe(observation, None)

    def stop(self, reason="USER_STOPPED"):
        return self._finish(MonitorState.STOPPED, reason)

    def pause(self):
        # Resume requires an explicit fresh verified start, never a stale token.
        return self._finish(MonitorState.PAUSED, "USER_PAUSED")

    def tick(self, now):
        """Expire or time out; never starts a network request on its own."""
        if not self._check_time(now):
            return MonitorUpdate(self.reason, self.state)
        if self._pending is not None and now - self._pending.issued_at >= POLL_TIMEOUT_SECONDS:
            return self._transient(now, "POLL_TIMEOUT")
        return MonitorUpdate("WAITING", self.state)

    def begin_poll(self, now):
        self.tick(now)
        if (
            self.state is not MonitorState.RUNNING
            or self._pending is not None
            or now < self.next_due
        ):
            return None
        self._sequence += 1
        self._pending = PollToken(self._generation, self._sequence, now)
        return self._pending

    def _current(self, token):
        return isinstance(token, PollToken) and token is self._pending

    def _transient(self, now, reason):
        self._pending = None
        self._failures += 1
        if self._failures >= MAX_CONSECUTIVE_FAILURES:
            return self._finish(MonitorState.STOPPED, "FAILURE_LIMIT")
        delay = self.policy.interval_seconds * (2 ** self._failures)
        self.next_due = now + min(delay, MAX_SESSION_SECONDS)
        return self._update(reason)

    def fail_poll(self, token, *, now, reason):
        if not self._current(token):
            return MonitorUpdate("IGNORED_CALLBACK", self.state)
        if not self._check_time(now):
            return MonitorUpdate(self.reason, self.state)
        if reason in ("RATE_LIMIT", "CAPTCHA", "AUTH_REQUIRED"):
            return self._finish(MonitorState.PAUSED, reason)
        if reason in ("NETWORK_ERROR", "PARSER_ERROR", "POLL_TIMEOUT"):
            return self._transient(now, reason)
        return self._finish(MonitorState.STOPPED, "UNSAFE_OR_CHANGED_PAGE")

    def complete_poll(self, token, observation, *, now):
        if not self._current(token):
            return MonitorUpdate("IGNORED_CALLBACK", self.state)
        if not self._check_time(now):
            return MonitorUpdate(self.reason, self.state)
        if now - token.issued_at >= POLL_TIMEOUT_SECONDS:
            return self._transient(now, "POLL_TIMEOUT")
        if not isinstance(observation, SeatObservation):
            return self._finish(MonitorState.STOPPED, "INVALID_OBSERVATION")
        if (
            observation.context_key != self._context_key
            or observation.session_verified is not True
        ):
            return self._finish(MonitorState.STOPPED, "SESSION_NOT_VERIFIED")
        if observation.diagnostic_success is not True:
            return self._transient(now, "PARSER_ERROR")
        if not observation.valid_for(self._context_key, now):
            return self._finish(MonitorState.STOPPED, "INVALID_OBSERVATION")
        if (
            observation.observed_at < token.issued_at
            or observation.observed_at <= self._last_sample.observed_at
            or observation.total != self._last_sample.total
        ):
            return self._finish(MonitorState.STOPPED, "INCONSISTENT_OBSERVATION")
        previous = self._last_sample.available
        self._last_sample = observation
        self._pending = None
        self._failures = 0
        self.next_due = now + self.policy.interval_seconds
        return self._observe(observation, previous)

    def _observe(self, observation, previous):
        available = observation.available
        increase = previous is not None and available > previous
        candidate = available >= self.policy.ticket_count
        adjacency_unknown = candidate and self.policy.require_adjacent_seats
        # Net increases are not proof of a specific seat release.
        event = (
            "BASELINE" if previous is None
            else "AVAILABILITY_INCREASE" if increase
            else "AVAILABILITY_DECREASE" if available < previous
            else "UNCHANGED"
        )
        notify = increase or (
            candidate and (previous is None or previous < self.policy.ticket_count)
        )
        if candidate and self.policy.stop_on_count_candidate and not adjacency_unknown:
            self._finish(MonitorState.PAUSED, "COUNT_CANDIDATE")
            event = "COUNT_CANDIDATE"
            notify = True
        return self._update(
            event, available=available, previous_available=previous,
            count_candidate=candidate, adjacency_unconfirmed=adjacency_unknown,
            notify=notify,
        )
