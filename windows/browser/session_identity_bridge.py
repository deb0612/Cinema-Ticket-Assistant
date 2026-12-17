"""Read-only capture-to-identity bridge; no booking authorization."""

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from windows.core.capture_model import (
    CaptureResult, DEFAULT_SNAPSHOT_MAX_AGE, is_aware, utc_now,
    valid_duration,
)
from windows.core.seat_model import SeatSource
from windows.core.session_extraction_model import (
    EvidenceField, ExtractionStatus, SessionExtractionResult,
)
from windows.core.session_model import (
    SessionEvidence, SessionIdentity, SessionStatus, SessionValidationResult,
)
from windows.core.session_task_matcher import TaskMatchResult, match_task
from windows.core.session_validator import SessionValidator
from windows.browser.session_identity_extractor import SessionIdentityExtractor

BRIDGE_VERSION = "1.0.0"
VALIDATED_PATH = "/VieShowTicketT2/Home/SelectSeats"
EXPECTED_FIELDS = frozenset(
    {"CINEMA_CODE"} | {item.value for item in EvidenceField}
)


@dataclass(frozen=True)
class ExpectedSessionSelection:
    """Caller-supplied, earlier selection; provenance is not proven here."""

    identity: SessionIdentity = field(repr=False)
    cinema_code: str = field(repr=False)


@dataclass(frozen=True)
class SessionObservation:
    status: str
    extraction: SessionExtractionResult | None = field(default=None, repr=False)
    cinema_code: str = field(default="", repr=False)

    @property
    def identity(self):
        return self.extraction.identity if (
            self.extraction is not None and self.extraction.is_success
        ) else None


@dataclass(frozen=True)
class TaskSessionReport:
    status: str
    observation: SessionObservation = field(repr=False)
    task_match: TaskMatchResult | None = None
    comparison: SessionValidationResult | None = field(default=None, repr=False)

    @property
    def comparison_passed(self):
        return (
            self.status == "SESSION_COMPARISON_MATCH"
            and self.comparison is not None
            and self.comparison.status is SessionStatus.VERIFIED
        )

    @property
    def session_verified(self):
        # No independently captured selection provenance is wired up yet.
        return False

    @property
    def is_booking_ready(self):
        return False


def _digits(value, maximum):
    return (
        isinstance(value, str)
        and re.fullmatch(r"[0-9]{1," + str(maximum) + r"}", value) is not None
    )


def observe_session(capture, *, current_navigation_id=None,
                    max_age_seconds=DEFAULT_SNAPSHOT_MAX_AGE, now=None):
    """Promote complete candidates on the reviewed layout to observation data."""
    try:
        report = SessionIdentityExtractor.inspect_candidates(
            capture, current_navigation_id=current_navigation_id,
            max_age_seconds=max_age_seconds, now=now,
        )
        if report.status != "CANDIDATE_COMPLETE":
            return SessionObservation(report.status)

        if not isinstance(capture, CaptureResult) or not capture.is_success:
            return SessionObservation("INVALID_CAPTURE")
        snap = capture.snapshot
        if snap.source is not SeatSource.VIESHOW:
            return SessionObservation("NOT_ENABLED")
        if type(current_navigation_id) is not int or (
            snap.navigation_id != current_navigation_id
        ):
            return SessionObservation("PAGE_CHANGED")
        if snap.origin != "https://sales.vscinemas.com.tw":
            return SessionObservation("WRONG_PAGE")
        if urlsplit(snap.page_url).path != VALIDATED_PATH:
            return SessionObservation("UNVALIDATED_LAYOUT")

        if not isinstance(report.values, tuple):
            return SessionObservation("ERROR")
        values = dict(report.values)
        if len(values) != len(report.values):
            return SessionObservation("AMBIGUOUS")
        if set(values) != EXPECTED_FIELDS:
            return SessionObservation("INCOMPLETE")
        if not all(
            isinstance(value, str) and 0 < len(value) <= 300
            and value == value.strip() for value in values.values()
        ):
            return SessionObservation("ERROR")
        if not _digits(values["CINEMA_CODE"], 10) or not _digits(
            values["SESSION_ID"], 20
        ):
            return SessionObservation("CONFLICT")
        if snap.has_session and snap.session_id != values["SESSION_ID"]:
            return SessionObservation("CONFLICT")
        if values["MOVIE_NAME"] in ("\u9078\u64c7\u5ea7\u4f4d", "Select Seats"):
            return SessionObservation("CONFLICT")

        finished = utc_now() if now is None else now
        if not is_aware(finished) or not valid_duration(max_age_seconds):
            return SessionObservation("INVALID_CAPTURE")
        if not snap.is_fresh(max_age_seconds, finished):
            return SessionObservation("STALE")

        identity = SessionIdentity(
            source=snap.source,
            session_id=values["SESSION_ID"],
            cinema_name=values["CINEMA_NAME"],
            movie_name=values["MOVIE_NAME"],
            movie_date=values["MOVIE_DATE"],
            showtime=values["SHOWTIME"],
            hall_name=values["HALL_NAME"],
            evidence=SessionEvidence.STRUCTURED_PAGE,
            observed_at=snap.captured_at,
        )
        extraction = SessionExtractionResult(
            request_id=snap.request_id,
            source=snap.source,
            status=ExtractionStatus.SUCCESS,
            identity=identity,
            navigation_id=snap.navigation_id,
            captured_at=snap.captured_at,
            extracted_at=finished,
            detected_fields=tuple(EvidenceField),
        )
        if not extraction.is_success:
            return SessionObservation("ERROR")

        return SessionObservation(
            "OBSERVATION_READY", extraction, values["CINEMA_CODE"]
        )
    except Exception:
        return SessionObservation("ERROR")


def inspect_task_session(capture, task, *, current_navigation_id=None,
                         expected=None,
                         max_age_seconds=DEFAULT_SNAPSHOT_MAX_AGE, now=None):
    """Compare a task, then optionally compare independently supplied identity."""
    observation = observe_session(
        capture, current_navigation_id=current_navigation_id,
        max_age_seconds=max_age_seconds, now=now,
    )
    if observation.identity is None:
        return TaskSessionReport(observation.status, observation)

    try:
        observed = observation.identity
        match = match_task(
            task, observed, max_age_seconds=max_age_seconds, now=now,
        )
        if not match.matches_task:
            return TaskSessionReport("TASK_NOT_MATCHED", observation, match)

        if expected is None:
            return TaskSessionReport(
                "EXPECTED_SELECTION_REQUIRED", observation, match
            )
        if not isinstance(expected, ExpectedSessionSelection):
            return TaskSessionReport(
                "INVALID_EXPECTED_SELECTION", observation, match
            )

        identity = expected.identity
        if (
            not isinstance(identity, SessionIdentity)
            or not identity.is_complete
            or identity.evidence is not SessionEvidence.TASK_SELECTION
            or not _digits(identity.session_id, 20)
            or not _digits(expected.cinema_code, 10)
            or identity.observed_at >= observed.observed_at
        ):
            return TaskSessionReport(
                "INVALID_EXPECTED_SELECTION", observation, match
            )
        if expected.cinema_code != observation.cinema_code:
            return TaskSessionReport(
                "CINEMA_CODE_MISMATCH", observation, match
            )

        comparison = SessionValidator.validate(
            identity, observed, max_age_seconds=max_age_seconds, now=now,
        )
        status = (
            "SESSION_COMPARISON_MATCH"
            if comparison.status is SessionStatus.VERIFIED
            else "SESSION_COMPARISON_FAILED"
        )
        return TaskSessionReport(status, observation, match, comparison)
    except Exception:
        return TaskSessionReport("ERROR", observation)
