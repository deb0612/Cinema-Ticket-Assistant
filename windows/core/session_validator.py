"""Session identity comparison and freshness validation."""

from .capture_model import (
    DEFAULT_SNAPSHOT_MAX_AGE,
    elapsed_seconds,
    is_aware,
    utc_now,
    valid_duration,
)

from .session_model import (
    SessionEvidence,
    SessionIdentity,
    SessionStatus,
    SessionValidationResult,
)


VALIDATOR_VERSION = "1.0.1"
DEFAULT_SESSION_MAX_AGE = DEFAULT_SNAPSHOT_MAX_AGE


class SessionValidator:
    """Compare expected and independently observed identities.

    VERIFIED means that the supplied identities passed comparison.
    It does not authorize booking or prove evidence provenance.
    """

    @classmethod
    def validate(
        cls,
        expected,
        observed,
        *,
        max_age_seconds=DEFAULT_SESSION_MAX_AGE,
        now=None,
    ):
        validation_time = utc_now() if now is None else now

        def result(status, message):
            return SessionValidationResult(
                status=status,
                expected=(
                    expected
                    if isinstance(expected, SessionIdentity)
                    else None
                ),
                observed=(
                    observed
                    if isinstance(observed, SessionIdentity)
                    else None
                ),
                message=message,
                validated_at=(
                    validation_time
                    if is_aware(validation_time)
                    else utc_now()
                ),
            )

        # R01: Input validation
        if not is_aware(validation_time):
            return result(
                SessionStatus.INVALID,
                "Invalid validation timestamp",
            )

        if not valid_duration(max_age_seconds):
            return result(
                SessionStatus.INVALID,
                "Invalid maximum session age",
            )

        if not isinstance(expected, SessionIdentity):
            return result(
                SessionStatus.INVALID,
                "Invalid expected identity",
            )

        if not isinstance(observed, SessionIdentity):
            return result(
                SessionStatus.INVALID,
                "Invalid observed identity",
            )

        if not expected.is_valid or not observed.is_valid:
            return result(
                SessionStatus.INVALID,
                "Invalid session identity",
            )

        # R02: Required identity fields
        if (
            not expected.has_session_id
            or not expected.has_metadata
            or not observed.has_session_id
            or not observed.has_metadata
        ):
            return result(
                SessionStatus.INCOMPLETE,
                "Required session fields are missing",
            )

        # R03: Expected evidence
        if expected.evidence is not SessionEvidence.TASK_SELECTION:
            return result(
                SessionStatus.INVALID,
                "Expected identity is not a task selection",
            )

        # R04: Observed evidence
        if not observed.has_page_evidence:
            return result(
                SessionStatus.UNKNOWN,
                "Independent page evidence is missing",
            )

        # R05: Cinema provider
        if expected.source is not observed.source:
            return result(
                SessionStatus.SOURCE_MISMATCH,
                "Cinema provider mismatch",
            )

        # R06: Exact session identifier
        if expected.session_id != observed.session_id:
            return result(
                SessionStatus.SESSION_MISMATCH,
                "Session identifier mismatch",
            )

        # R07: Cinema name
        if expected.cinema_name.strip() != observed.cinema_name.strip():
            return result(
                SessionStatus.CINEMA_MISMATCH,
                "Cinema name mismatch",
            )

        # R08: Movie name
        if expected.movie_name.strip() != observed.movie_name.strip():
            return result(
                SessionStatus.MOVIE_MISMATCH,
                "Movie name mismatch",
            )

        # R09: Screening date
        if expected.movie_date != observed.movie_date:
            return result(
                SessionStatus.DATE_MISMATCH,
                "Movie date mismatch",
            )

        # R10: Screening time
        if expected.showtime != observed.showtime:
            return result(
                SessionStatus.SHOWTIME_MISMATCH,
                "Showtime mismatch",
            )

        # R11: Optional hall requirement
        if expected.hall_name.strip():
            if not observed.hall_name.strip():
                return result(
                    SessionStatus.INCOMPLETE,
                    "Required hall name is missing",
                )

            if expected.hall_name.strip() != observed.hall_name.strip():
                return result(
                    SessionStatus.HALL_MISMATCH,
                    "Hall name mismatch",
                )

        # R12: Freshness and temporal ordering
        expected_age = elapsed_seconds(
            expected.observed_at,
            validation_time,
        )

        observed_age = elapsed_seconds(
            observed.observed_at,
            validation_time,
        )

        if expected_age < 0:
            return result(
                SessionStatus.INVALID,
                "Expected identity is from the future",
            )

        if observed_age < 0 or observed_age >= max_age_seconds:
            return result(
                SessionStatus.STALE,
                "Observed identity is not fresh",
            )

        if observed.observed_at < expected.observed_at:
            return result(
                SessionStatus.STALE,
                "Observed identity predates task selection",
            )

        # R13: All comparison requirements passed
        return result(
            SessionStatus.VERIFIED,
            "Session identity comparison passed",
        )
