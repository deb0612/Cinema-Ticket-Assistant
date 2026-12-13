from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from windows.core.capture_model import (
    is_aware,
    elapsed_seconds,
    utc_now,
)

from windows.core.seat_model import SeatSource

from windows.core.session_model import (
    SessionIdentity,
)


MODEL_VERSION = "1.0.0"


class ExtractionStatus(str, Enum):

    SUCCESS = "SUCCESS"
    NO_EVIDENCE = "NO_EVIDENCE"
    INCOMPLETE = "INCOMPLETE"
    AMBIGUOUS = "AMBIGUOUS"
    CONFLICT = "CONFLICT"
    INVALID_CAPTURE = "INVALID_CAPTURE"
    WRONG_PAGE = "WRONG_PAGE"
    UNSUPPORTED_SOURCE = "UNSUPPORTED_SOURCE"
    STALE = "STALE"
    PAGE_CHANGED = "PAGE_CHANGED"
    HTML_TOO_LARGE = "HTML_TOO_LARGE"
    ERROR = "ERROR"


class EvidenceField(str, Enum):

    SESSION_ID = "SESSION_ID"
    CINEMA_NAME = "CINEMA_NAME"
    MOVIE_NAME = "MOVIE_NAME"
    MOVIE_DATE = "MOVIE_DATE"
    SHOWTIME = "SHOWTIME"
    HALL_NAME = "HALL_NAME"


REQUIRED_FIELDS = frozenset({
    EvidenceField.SESSION_ID,
    EvidenceField.CINEMA_NAME,
    EvidenceField.MOVIE_NAME,
    EvidenceField.MOVIE_DATE,
    EvidenceField.SHOWTIME,
})


@dataclass(frozen=True)
class SessionExtractionResult:
    """
    Read-only result of session identity extraction.

    SUCCESS means extraction data is internally
    consistent according to this model.

    It does not prove browser provenance, task
    authorization, or booking readiness.
    """

    request_id: str = ""

    source: SeatSource | None = None

    status: ExtractionStatus = (
        ExtractionStatus.NO_EVIDENCE
    )

    identity: SessionIdentity | None = field(
        default=None,
        repr=False
    )

    navigation_id: int = 0

    captured_at: datetime = field(
        default_factory=utc_now
    )

    extracted_at: datetime = field(
        default_factory=utc_now
    )

    detected_fields: tuple[EvidenceField, ...] = ()

    message: str = field(
        default="",
        repr=False
    )

    @property
    def has_valid_fields(self):

        if not isinstance(
            self.detected_fields,
            tuple
        ):
            return False

        if not all(
            isinstance(item, EvidenceField)
            for item in self.detected_fields
        ):
            return False

        return (
            len(self.detected_fields)
            == len(set(self.detected_fields))
        )

    @property
    def has_required_fields(self):

        if not self.has_valid_fields:
            return False

        return REQUIRED_FIELDS.issubset(
            self.detected_fields
        )

    @property
    def missing_fields(self):

        if not self.has_valid_fields:

            return tuple(
                sorted(
                    REQUIRED_FIELDS,
                    key=lambda item: item.value
                )
            )

        return tuple(
            sorted(
                REQUIRED_FIELDS.difference(
                    self.detected_fields
                ),
                key=lambda item: item.value
            )
        )

    @property
    def is_valid(self):

        return (
            isinstance(self.request_id, str)
            and bool(self.request_id.strip())
            and isinstance(self.source, SeatSource)
            and self.source in (
                SeatSource.VIESHOW,
                SeatSource.SHOWTIMES,
            )
            and isinstance(
                self.status,
                ExtractionStatus
            )
            and type(self.navigation_id) is int
            and self.navigation_id >= 0
            and is_aware(self.captured_at)
            and is_aware(self.extracted_at)
            and elapsed_seconds(
                self.captured_at,
                self.extracted_at
            ) >= 0
            and self.has_valid_fields
            and isinstance(self.message, str)
            and (
                self.identity is None
                or (
                    isinstance(
                        self.identity,
                        SessionIdentity
                    )
                    and self.identity.is_valid
                    and self.identity.source
                    is self.source
                )
            )
        )

    @property
    def is_success(self):

        if not self.is_valid:
            return False

        if self.status is not ExtractionStatus.SUCCESS:
            return False

        if not isinstance(
            self.identity,
            SessionIdentity
        ):
            return False

        if not self.identity.is_complete:
            return False

        if not self.identity.has_page_evidence:
            return False

        if not self.has_required_fields:
            return False

        if self.identity.observed_at != self.captured_at:
            return False

        hall_detected = (
            EvidenceField.HALL_NAME
            in self.detected_fields
        )

        hall_present = bool(
            self.identity.hall_name.strip()
        )

        if hall_detected != hall_present:
            return False

        return True

    @property
    def session_verified(self):

        # Extraction alone cannot verify a session.
        return False

    @property
    def is_booking_ready(self):

        # This model never grants booking permission.
        return False

    def summary(self):

        fields = (
            [
                item.value
                for item in self.detected_fields
            ]
            if self.has_valid_fields
            else []
        )

        return {
            "status": (
                self.status.value
                if isinstance(
                    self.status,
                    ExtractionStatus
                )
                else ExtractionStatus.ERROR.value
            ),
            "source": (
                self.source.value
                if isinstance(
                    self.source,
                    SeatSource
                )
                else ""
            ),
            "navigation_id": (
                self.navigation_id
                if type(self.navigation_id) is int
                and self.navigation_id >= 0
                else None
            ),
            "captured_at": (
                self.captured_at.isoformat()
                if is_aware(self.captured_at)
                else ""
            ),
            "extracted_at": (
                self.extracted_at.isoformat()
                if is_aware(self.extracted_at)
                else ""
            ),
            "detected_fields": fields,
            "missing_fields": [
                item.value
                for item in self.missing_fields
            ],
            "has_identity": isinstance(
                self.identity,
                SessionIdentity
            ),
            "is_valid": self.is_valid,
            "is_success": self.is_success,
            "session_verified": False,
            "booking_ready": False,
        }
