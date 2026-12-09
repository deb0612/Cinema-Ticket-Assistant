from dataclasses import dataclass
from enum import Enum
from collections import Counter
import re

from windows.core.capture_model import (
    CaptureResult,
    DEFAULT_SNAPSHOT_MAX_AGE,
)

from windows.core.seat_model import (
    SeatSource,
    SeatStatus,
    SeatMapStatus,
    SeatType,
)

from windows.browser.page_detector import PageDetector

from windows.cinemas.vieshow_html_parser import (
    parse_vieshow_html,
)

from windows.cinemas.showtimes_html_parser import (
    parse_showtimes_html,
)


ANALYZER_VERSION = "1.0.1"
MAX_HTML_LENGTH = 5_000_000


class DiagnosticStatus(str, Enum):
    SUCCESS = "SUCCESS"
    INVALID_CAPTURE = "INVALID_CAPTURE"
    STALE_CAPTURE = "STALE_CAPTURE"
    PAGE_CHANGED = "PAGE_CHANGED"
    HTML_TOO_LARGE = "HTML_TOO_LARGE"
    WRONG_PAGE = "WRONG_PAGE"
    UNSUPPORTED_SOURCE = "UNSUPPORTED_SOURCE"
    PARSER_ERROR = "PARSER_ERROR"
    INVALID_SEAT_MAP = "INVALID_SEAT_MAP"
    ERROR = "ERROR"


@dataclass(frozen=True)
class DiagnosticReport:

    status: DiagnosticStatus = DiagnosticStatus.ERROR

    source: str = ""

    html_length: int = 0

    parser_status: str = ""

    total_seats: int = 0

    available_seats: int = 0

    occupied_seats: int = 0

    reserved_seats: int = 0

    selected_seats: int = 0

    disabled_seats: int = 0

    unknown_seats: int = 0

    selected_seat_ids: tuple[str, ...] = ()

    session_verified: bool = False

    message: str = ""

    @property
    def is_success(self):
        return self.status is DiagnosticStatus.SUCCESS

    @property
    def is_booking_ready(self):
        return False

    def summary(self):
        return {
            "status": self.status.value,
            "source": self.source,
            "html_length": self.html_length,
            "parser_status": self.parser_status,
            "total_seats": self.total_seats,
            "available_seats": self.available_seats,
            "occupied_seats": self.occupied_seats,
            "reserved_seats": self.reserved_seats,
            "selected_seats": self.selected_seats,
            "disabled_seats": self.disabled_seats,
            "unknown_seats": self.unknown_seats,
            "selected_seat_ids": self.selected_seat_ids,
            "session_verified": False,
            "is_booking_ready": False,
            "message": self.message,
        }


class CaptureDiagnosticAnalyzer:

    @staticmethod
    def analyze(
        capture,
        *,
        max_age_seconds=DEFAULT_SNAPSHOT_MAX_AGE,
        current_navigation_id=None,
    ):

        if (
            not isinstance(capture, CaptureResult)
            or not capture.is_success
        ):
            return DiagnosticReport(
                status=DiagnosticStatus.INVALID_CAPTURE,
                message="Invalid capture result",
            )

        snapshot = capture.snapshot

        source = snapshot.source.value

        html_length = snapshot.html_length

        def fail(status, message, parser_status=""):
            return DiagnosticReport(
                status=status,
                source=source,
                html_length=html_length,
                parser_status=parser_status,
                message=message,
            )

        if not snapshot.is_fresh(max_age_seconds):
            return fail(
                DiagnosticStatus.STALE_CAPTURE,
                "Capture snapshot is stale",
            )

        if current_navigation_id is not None:
            if (
                type(current_navigation_id) is not int
                or current_navigation_id < 0
                or snapshot.navigation_id
                != current_navigation_id
            ):
                return fail(
                    DiagnosticStatus.PAGE_CHANGED,
                    "Capture navigation no longer matches",
                )

        if html_length > MAX_HTML_LENGTH:
            return fail(
                DiagnosticStatus.HTML_TOO_LARGE,
                "HTML exceeds diagnostic limit",
            )

        detection = PageDetector.detect(
            snapshot.page_url,
            expected_source=snapshot.source,
        )

        if not detection.is_seat_page_candidate:
            return fail(
                DiagnosticStatus.WRONG_PAGE,
                "Not a supported seat page",
            )

        parsers = {
            SeatSource.VIESHOW: parse_vieshow_html,
            SeatSource.SHOWTIMES: parse_showtimes_html,
        }

        parser = parsers.get(snapshot.source)

        if parser is None:
            return fail(
                DiagnosticStatus.UNSUPPORTED_SOURCE,
                "Unsupported cinema source",
            )

        try:
            seat_map = parser(
                snapshot.html,
                diagnostic_only=True,
            )

            parser_status = seat_map.status.value

            if seat_map.status is SeatMapStatus.ERROR:
                return fail(
                    DiagnosticStatus.PARSER_ERROR,
                    "Seat parser rejected HTML",
                    parser_status,
                )

            if (
                seat_map.status is not SeatMapStatus.UNKNOWN
                or seat_map.is_ready
                or seat_map.session_id
                or seat_map.source != snapshot.source
                or not seat_map.seats
            ):
                return fail(
                    DiagnosticStatus.INVALID_SEAT_MAP,
                    "Invalid diagnostic seat map",
                    parser_status,
                )

            seats = tuple(
                seat for seat in seat_map.seats
                if seat.seat_type is not SeatType.AISLE
            )

            if not seats:
                return fail(
                    DiagnosticStatus.INVALID_SEAT_MAP,
                    "No diagnostic seats",
                    parser_status,
                )

            seat_ids = [
                seat.seat_id for seat in seats
            ]

            if (
                any(
                    not isinstance(seat_id, str)
                    or not seat_id.strip()
                    for seat_id in seat_ids
                )
                or len(seat_ids) != len(set(seat_ids))
                or any(
                    seat.source != snapshot.source
                    or not isinstance(
                        seat.status, SeatStatus
                    )
                    or not isinstance(
                        seat.seat_type, SeatType
                    )
                    for seat in seats
                )
            ):
                return fail(
                    DiagnosticStatus.INVALID_SEAT_MAP,
                    "Invalid seat records",
                    parser_status,
                )

            counts = Counter(
                seat.status for seat in seats
            )

            selected_ids = tuple(
                seat.seat_id
                for seat in seats
                if (
                    seat.status is SeatStatus.SELECTED
                    and re.fullmatch(
                        r"[A-Za-z0-9_-]{1,32}",
                        seat.seat_id,
                    )
                )
            )

            if not snapshot.is_fresh(max_age_seconds):
                return fail(
                    DiagnosticStatus.STALE_CAPTURE,
                    "Snapshot expired during analysis",
                    parser_status,
                )

            return DiagnosticReport(
                status=DiagnosticStatus.SUCCESS,
                source=source,
                html_length=html_length,
                parser_status=parser_status,
                total_seats=len(seats),
                available_seats=sum(
                    1 for seat in seats
                    if seat.is_available
                ),
                occupied_seats=counts[
                    SeatStatus.OCCUPIED
                ],
                reserved_seats=counts[
                    SeatStatus.RESERVED
                ],
                selected_seats=counts[
                    SeatStatus.SELECTED
                ],
                disabled_seats=counts[
                    SeatStatus.DISABLED
                ],
                unknown_seats=counts[
                    SeatStatus.UNKNOWN
                ],
                selected_seat_ids=selected_ids,
                session_verified=False,
                message=(
                    "Diagnostic only; "
                    "session verification pending"
                ),
            )

        except Exception:
            return fail(
                DiagnosticStatus.ERROR,
                "Diagnostic analysis failed",
            )
