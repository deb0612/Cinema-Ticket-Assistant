from dataclasses import dataclass
from enum import Enum
from urllib.parse import urlsplit

from windows.core.seat_model import SeatSource
from windows.core.capture_model import safe_page_origin


DETECTOR_VERSION = "1.0.2"


class PageType(str, Enum):
    UNKNOWN = "UNKNOWN"
    INVALID_URL = "INVALID_URL"
    UNSUPPORTED_SOURCE = "UNSUPPORTED_SOURCE"
    SOURCE_MISMATCH = "SOURCE_MISMATCH"
    CINEMA_HOME = "CINEMA_HOME"
    CINEMA_OTHER = "CINEMA_OTHER"
    UNSUPPORTED_BOOKING_PAGE = "UNSUPPORTED_BOOKING_PAGE"
    SEAT_PAGE_CANDIDATE = "SEAT_PAGE_CANDIDATE"


@dataclass(frozen=True)
class PageDetectionResult:

    page_type: PageType = PageType.UNKNOWN
    source: SeatSource | None = None
    origin: str = ""

    @property
    def is_seat_page_candidate(self):
        return (
            self.page_type is PageType.SEAT_PAGE_CANDIDATE
            and isinstance(self.source, SeatSource)
            and self.source in (
                SeatSource.VIESHOW,
                SeatSource.SHOWTIMES,
            )
        )

    def summary(self):
        return {
            "page_type": self.page_type.value,
            "source": (
                self.source.value
                if self.source is not None
                else ""
            ),
            "origin": self.origin,
            "is_seat_page_candidate": (
                self.is_seat_page_candidate
            ),
        }


class PageDetector:

    ALLOWED_HOSTS = {
        "www.vscinemas.com.tw": SeatSource.VIESHOW,
        "sales.vscinemas.com.tw": SeatSource.VIESHOW,
        "www.showtimes.com.tw": SeatSource.SHOWTIMES,
    }

    SEAT_PAGE_PATHS = {
        (
            "sales.vscinemas.com.tw",
            "/VieShowTicketT2/Home/SelectSeats"
        ),
        (
            "sales.vscinemas.com.tw",
            "/LiveTicketT2/Home/SelectSeats"
        ),
        (
            "www.showtimes.com.tw",
            "/ticketing/cart/selectSeats"
        ),
    }

    UNSUPPORTED_BOOKING_PATHS = {
        (
            "sales.vscinemas.com.tw",
            "/VoucherTicketing/SelectSeats.aspx"
        ),
    }

    @classmethod
    def detect(cls, url, expected_source=None):

        if not isinstance(url, str):
            return PageDetectionResult(
                page_type=PageType.INVALID_URL
            )

        if not url or url != url.strip():
            return PageDetectionResult(
                page_type=PageType.INVALID_URL
            )

        if any(
            character.isspace()
            or ord(character) < 32
            or ord(character) == 127
            for character in url
        ):
            return PageDetectionResult(
                page_type=PageType.INVALID_URL
            )

        if "\\" in url:
            return PageDetectionResult(
                page_type=PageType.INVALID_URL
            )

        origin = safe_page_origin(url)

        if not origin:
            return PageDetectionResult(
                page_type=PageType.INVALID_URL
            )

        try:
            parts = urlsplit(url)
            host = parts.hostname.lower()
            path = parts.path or "/"

        except (ValueError, TypeError, AttributeError):
            return PageDetectionResult(
                page_type=PageType.INVALID_URL
            )

        source = cls.ALLOWED_HOSTS.get(host)

        if source is None:
            return PageDetectionResult(
                page_type=PageType.UNSUPPORTED_SOURCE
            )

        if expected_source is not None:

            if (
                not isinstance(expected_source, SeatSource)
                or expected_source != source
            ):
                return PageDetectionResult(
                    page_type=PageType.SOURCE_MISMATCH,
                    source=source,
                    origin=origin
                )

        page_key = (host, path)

        if page_key in cls.SEAT_PAGE_PATHS:
            page_type = PageType.SEAT_PAGE_CANDIDATE

        elif page_key in cls.UNSUPPORTED_BOOKING_PATHS:
            page_type = PageType.UNSUPPORTED_BOOKING_PAGE

        elif path == "/" and host in (
            "www.vscinemas.com.tw",
            "www.showtimes.com.tw",
        ):
            page_type = PageType.CINEMA_HOME

        else:
            page_type = PageType.CINEMA_OTHER

        return PageDetectionResult(
            page_type=page_type,
            source=source,
            origin=origin
        )
