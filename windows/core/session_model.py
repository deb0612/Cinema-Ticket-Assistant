from dataclasses import dataclass, field
from datetime import date, time, datetime
from enum import Enum

from windows.core.seat_model import SeatSource

from windows.core.capture_model import (
    utc_now,
    is_aware,
)


MODEL_VERSION = "1.0.0"


class SessionStatus(str, Enum):

    VERIFIED = "VERIFIED"
    UNKNOWN = "UNKNOWN"
    INCOMPLETE = "INCOMPLETE"
    SOURCE_MISMATCH = "SOURCE_MISMATCH"
    SESSION_MISMATCH = "SESSION_MISMATCH"
    CINEMA_MISMATCH = "CINEMA_MISMATCH"
    MOVIE_MISMATCH = "MOVIE_MISMATCH"
    DATE_MISMATCH = "DATE_MISMATCH"
    SHOWTIME_MISMATCH = "SHOWTIME_MISMATCH"
    HALL_MISMATCH = "HALL_MISMATCH"
    STALE = "STALE"
    PAGE_CHANGED = "PAGE_CHANGED"
    INVALID = "INVALID"


class SessionEvidence(str, Enum):

    UNKNOWN = "UNKNOWN"
    TASK_SELECTION = "TASK_SELECTION"
    VISIBLE_PAGE = "VISIBLE_PAGE"
    STRUCTURED_PAGE = "STRUCTURED_PAGE"


def nonempty(value):

    return (
        isinstance(value, str)
        and bool(value.strip())
    )


def valid_date(value):

    if not isinstance(value, str):
        return False

    try:

        parsed = date.fromisoformat(value)

        return parsed.isoformat() == value

    except ValueError:

        return False


def valid_showtime(value):

    if not isinstance(value, str):
        return False

    try:

        parsed = time.fromisoformat(value)

        return (
            parsed.tzinfo is None
            and parsed.isoformat(
                timespec="minutes"
            ) == value
        )

    except ValueError:

        return False


@dataclass(frozen=True)
class SessionIdentity:

    source: SeatSource | None = None

    session_id: str = field(
        default="",
        repr=False
    )

    cinema_name: str = ""
    movie_name: str = ""
    movie_date: str = ""
    showtime: str = ""
    hall_name: str = ""

    evidence: SessionEvidence = (
        SessionEvidence.UNKNOWN
    )

    observed_at: datetime = field(
        default_factory=utc_now
    )

    @property
    def has_session_id(self):

        return nonempty(self.session_id)

    @property
    def has_metadata(self):

        return (
            nonempty(self.cinema_name)
            and nonempty(self.movie_name)
            and valid_date(self.movie_date)
            and valid_showtime(self.showtime)
        )

    @property
    def is_valid(self):

        if not isinstance(
            self.source,
            SeatSource
        ):
            return False

        if self.source not in (
            SeatSource.VIESHOW,
            SeatSource.SHOWTIMES
        ):
            return False

        if not isinstance(
            self.evidence,
            SessionEvidence
        ):
            return False

        if not is_aware(self.observed_at):
            return False

        for value in (
            self.session_id,
            self.cinema_name,
            self.movie_name,
            self.movie_date,
            self.showtime,
            self.hall_name,
        ):

            if not isinstance(value, str):
                return False

        if (
            self.movie_date
            and not valid_date(self.movie_date)
        ):
            return False

        if (
            self.showtime
            and not valid_showtime(self.showtime)
        ):
            return False

        return True

    @property
    def is_complete(self):

        return (
            self.is_valid
            and self.has_session_id
            and self.has_metadata
            and self.evidence
            != SessionEvidence.UNKNOWN
        )

    @property
    def has_page_evidence(self):

        return (
            self.is_valid
            and self.evidence in (
                SessionEvidence.VISIBLE_PAGE,
                SessionEvidence.STRUCTURED_PAGE,
            )
        )

    def summary(self):

        return {
            "source": (
                self.source.value
                if isinstance(
                    self.source,
                    SeatSource
                )
                else ""
            ),
            "has_session_id": self.has_session_id,
            "cinema_name": self.cinema_name,
            "movie_name": self.movie_name,
            "movie_date": self.movie_date,
            "showtime": self.showtime,
            "hall_name": self.hall_name,
            "evidence": (
                self.evidence.value
                if isinstance(
                    self.evidence,
                    SessionEvidence
                )
                else ""
            ),
            "observed_at": (
                self.observed_at.isoformat()
                if is_aware(self.observed_at)
                else ""
            ),
            "is_valid": self.is_valid,
            "is_complete": self.is_complete,
            "has_page_evidence": (
                self.has_page_evidence
            ),
        }


@dataclass(frozen=True)
class SessionValidationResult:

    status: SessionStatus = (
        SessionStatus.UNKNOWN
    )

    expected: SessionIdentity | None = field(
        default=None,
        repr=False
    )

    observed: SessionIdentity | None = field(
        default=None,
        repr=False
    )

    message: str = field(
        default="",
        repr=False
    )

    validated_at: datetime = field(
        default_factory=utc_now
    )

    def summary(self):

        return {
            "status": (
                self.status.value
                if isinstance(
                    self.status,
                    SessionStatus
                )
                else SessionStatus.INVALID.value
            ),
            "validated_at": (
                self.validated_at.isoformat()
                if is_aware(self.validated_at)
                else ""
            ),
            "expected": (
                self.expected.summary()
                if isinstance(
                    self.expected,
                    SessionIdentity
                )
                else None
            ),
            "observed": (
                self.observed.summary()
                if isinstance(
                    self.observed,
                    SessionIdentity
                )
                else None
            ),
        }
