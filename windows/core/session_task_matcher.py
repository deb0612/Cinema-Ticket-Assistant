"""Read-only comparison of task filters and observed session data."""

from dataclasses import dataclass
from enum import Enum

from .capture_model import (
    DEFAULT_SNAPSHOT_MAX_AGE, elapsed_seconds, is_aware,
    utc_now, valid_duration,
)
from .seat_model import SeatSource
from .session_model import SessionIdentity, valid_date, valid_showtime
from .task_model import BookingTask, Cinema

MATCHER_VERSION = "1.0.0"


class TaskMatchStatus(str, Enum):
    CANDIDATE_MATCH = "CANDIDATE_MATCH"
    INVALID_CONTEXT = "INVALID_CONTEXT"
    INVALID_TASK = "INVALID_TASK"
    INCOMPLETE_TASK = "INCOMPLETE_TASK"
    INVALID_OBSERVED = "INVALID_OBSERVED"
    INCOMPLETE_OBSERVED = "INCOMPLETE_OBSERVED"
    NO_PAGE_EVIDENCE = "NO_PAGE_EVIDENCE"
    STALE_OBSERVED = "STALE_OBSERVED"
    SOURCE_MISMATCH = "SOURCE_MISMATCH"
    CINEMA_MISMATCH = "CINEMA_MISMATCH"
    MOVIE_MISMATCH = "MOVIE_MISMATCH"
    DATE_MISMATCH = "DATE_MISMATCH"
    SHOWTIME_MISMATCH = "SHOWTIME_MISMATCH"


@dataclass(frozen=True)
class TaskMatchResult:
    status: TaskMatchStatus

    @property
    def matches_task(self):
        return self.status is TaskMatchStatus.CANDIDATE_MATCH

    @property
    def session_verified(self):
        return False

    @property
    def is_booking_ready(self):
        return False


def _options(primary, alternatives):
    if not isinstance(primary, str) or not isinstance(alternatives, list):
        return None

    if any(not isinstance(item, str) or not item.strip()
           for item in alternatives):
        return None

    return frozenset(
        item.strip() for item in [primary, *alternatives] if item.strip()
    )


def match_task(task, observed, *,
               max_age_seconds=DEFAULT_SNAPSHOT_MAX_AGE, now=None):
    """Compare concrete filters; never authorize a booking."""
    status = TaskMatchStatus
    result = TaskMatchResult
    now = utc_now() if now is None else now

    try:
        if not is_aware(now) or not valid_duration(max_age_seconds):
            return result(status.INVALID_CONTEXT)

        if not isinstance(task, BookingTask):
            return result(status.INVALID_TASK)

        sources = {
            Cinema.VIESHOW.value: SeatSource.VIESHOW,
            Cinema.SHOWTIMES.value: SeatSource.SHOWTIMES,
        }

        if not isinstance(task.cinema, str) or task.cinema not in sources:
            return result(status.INVALID_TASK)

        if not isinstance(task.movie_name, str):
            return result(status.INVALID_TASK)

        if not isinstance(task.movie_date, str):
            return result(status.INVALID_TASK)

        locations = _options(
            task.preferred_location, task.alternative_locations
        )

        times = _options(
            task.preferred_showtime, task.alternative_showtimes
        )

        if locations is None or times is None:
            return result(status.INVALID_TASK)

        movie = task.movie_name.strip()
        day = task.movie_date.strip()

        if (day and not valid_date(day)) or any(
            not valid_showtime(value) for value in times
        ):
            return result(status.INVALID_TASK)

        if not movie or not day or not locations or not times:
            return result(status.INCOMPLETE_TASK)

        if not isinstance(observed, SessionIdentity) or not observed.is_valid:
            return result(status.INVALID_OBSERVED)

        if not observed.has_page_evidence:
            return result(status.NO_PAGE_EVIDENCE)

        if not observed.is_complete:
            return result(status.INCOMPLETE_OBSERVED)

        age = elapsed_seconds(observed.observed_at, now)

        if age < 0 or age >= max_age_seconds:
            return result(status.STALE_OBSERVED)

        if observed.source is not sources[task.cinema]:
            return result(status.SOURCE_MISMATCH)

        if observed.cinema_name.strip() not in locations:
            return result(status.CINEMA_MISMATCH)

        if observed.movie_name.strip() != movie:
            return result(status.MOVIE_MISMATCH)

        if observed.movie_date != day:
            return result(status.DATE_MISMATCH)

        if observed.showtime not in times:
            return result(status.SHOWTIME_MISMATCH)

        return result(status.CANDIDATE_MATCH)

    except Exception:
        return result(status.INVALID_CONTEXT)