from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from uuid import uuid4
from urllib.parse import urlsplit
import math

from .seat_model import SeatSource


MODEL_VERSION = "1.0.1"

DEFAULT_CAPTURE_TIMEOUT = 10.0
DEFAULT_SNAPSHOT_MAX_AGE = 5.0


class CaptureStatus(str, Enum):
    IDLE = "IDLE"
    CAPTURING = "CAPTURING"
    SUCCESS = "SUCCESS"
    BUSY = "BUSY"
    PAGE_LOADING = "PAGE_LOADING"
    UNSUPPORTED_SOURCE = "UNSUPPORTED_SOURCE"
    WRONG_PAGE = "WRONG_PAGE"
    EMPTY_HTML = "EMPTY_HTML"
    STALE_CAPTURE = "STALE_CAPTURE"
    PAGE_CHANGED = "PAGE_CHANGED"
    SESSION_MISMATCH = "SESSION_MISMATCH"
    TIMEOUT = "TIMEOUT"
    LOGIN_REQUIRED = "LOGIN_REQUIRED"
    SESSION_EXPIRED = "SESSION_EXPIRED"
    RATE_LIMITED = "RATE_LIMITED"
    CAPTCHA = "CAPTCHA"
    BLOCKED = "BLOCKED"
    ERROR = "ERROR"


def utc_now():
    return datetime.now(timezone.utc)


def new_request_id():
    return str(uuid4())


def valid_duration(value):
    return (
        type(value) in (int, float)
        and 0 < value <= 86400
        and math.isfinite(value)
    )


def is_aware(value):
    return (
        isinstance(value, datetime)
        and value.tzinfo is not None
        and value.utcoffset() is not None
    )


def elapsed_seconds(start, end=None):
    if end is None:
        end = utc_now()

    if not is_aware(start) or not is_aware(end):
        return float("inf")

    return (end - start).total_seconds()


def safe_page_origin(url):

    if not isinstance(url, str) or not url:
        return ""

    if any(
        character.isspace()
        or ord(character) < 32
        or ord(character) == 127
        for character in url
    ):
        return ""

    if "\\" in url:
        return ""

    try:
        parts = urlsplit(url)

        if parts.scheme.lower() != "https":
            return ""

        if not parts.hostname:
            return ""

        if (
            parts.username is not None
            or parts.password is not None
        ):
            return ""

        host = parts.hostname.lower()

        if parts.port not in (None, 443):
            return ""

        if parts.netloc.lower() not in (
            host,
            host + ":443"
        ):
            return ""

        return "https://" + host

    except (ValueError, TypeError, AttributeError):
        return ""


@dataclass(frozen=True)
class CaptureRequest:

    task_id: str = ""
    expected_source: SeatSource | None = None
    expected_session_id: str = field(
        default="",
        repr=False
    )

    request_id: str = field(
        default_factory=new_request_id
    )

    requested_at: datetime = field(
        default_factory=utc_now
    )

    timeout_seconds: float = DEFAULT_CAPTURE_TIMEOUT

    @property
    def is_valid(self):
        return (
            isinstance(self.request_id, str)
            and bool(self.request_id.strip())
            and isinstance(self.task_id, str)
            and bool(self.task_id.strip())
            and isinstance(self.expected_source, SeatSource)
            and self.expected_source in (
                SeatSource.VIESHOW,
                SeatSource.SHOWTIMES,
            )
            and isinstance(self.expected_session_id, str)
            and is_aware(self.requested_at)
            and valid_duration(self.timeout_seconds)
        )

    @property
    def has_expected_session(self):
        return (
            isinstance(self.expected_session_id, str)
            and bool(self.expected_session_id.strip())
        )

    def is_expired(self, now=None):
        if not self.is_valid:
            return True

        age = elapsed_seconds(
            self.requested_at,
            now
        )

        return (
            age < 0
            or age >= self.timeout_seconds
        )


@dataclass(frozen=True)
class PageSnapshot:

    request_id: str = ""
    source: SeatSource | None = None

    page_url: str = field(
        default="",
        repr=False
    )

    html: str = field(
        default="",
        repr=False
    )

    session_id: str = field(
        default="",
        repr=False
    )

    navigation_id: int = 0

    captured_at: datetime = field(
        default_factory=utc_now
    )

    @property
    def origin(self):
        return safe_page_origin(self.page_url)

    @property
    def html_length(self):
        if not isinstance(self.html, str):
            return 0

        return len(self.html)

    @property
    def has_html(self):
        return (
            isinstance(self.html, str)
            and bool(self.html.strip())
        )

    @property
    def has_session(self):
        return (
            isinstance(self.session_id, str)
            and bool(self.session_id.strip())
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
            and self.origin in {
                SeatSource.VIESHOW: (
                    "https://www.vscinemas.com.tw",
                    "https://sales.vscinemas.com.tw",
                ),
                SeatSource.SHOWTIMES: (
                    "https://www.showtimes.com.tw",
                ),
            }.get(self.source, ())
            and self.has_html
            and isinstance(self.session_id, str)
            and type(self.navigation_id) is int
            and self.navigation_id >= 0
            and is_aware(self.captured_at)
        )

    def age_seconds(self, now=None):
        return elapsed_seconds(
            self.captured_at,
            now
        )

    def is_fresh(
        self,
        max_age_seconds=DEFAULT_SNAPSHOT_MAX_AGE,
        now=None
    ):
        if not self.is_valid:
            return False

        if not valid_duration(max_age_seconds):
            return False

        age = self.age_seconds(now)

        return 0 <= age < max_age_seconds

    def matches_request(self, request):
        if not isinstance(request, CaptureRequest):
            return False

        if not self.is_valid or not request.is_valid:
            return False

        if self.request_id != request.request_id:
            return False

        if self.source != request.expected_source:
            return False

        if not request.has_expected_session:
            return False

        if not self.has_session:
            return False

        if self.session_id != request.expected_session_id:
            return False

        age = elapsed_seconds(
            request.requested_at,
            self.captured_at
        )

        return 0 <= age < request.timeout_seconds

    def summary(self):
        return {
            "request_id": self.request_id,
            "source": (
                self.source.value
                if isinstance(self.source, SeatSource)
                else ""
            ),
            "origin": self.origin,
            "html_length": self.html_length,
            "has_html": self.has_html,
            "has_session": self.has_session,
            "navigation_id": self.navigation_id,
            "captured_at": (
                self.captured_at.isoformat()
                if is_aware(self.captured_at)
                else ""
            ),
            "is_valid": self.is_valid,
        }


@dataclass(frozen=True)
class CaptureResult:

    request_id: str = ""

    status: CaptureStatus = CaptureStatus.IDLE

    snapshot: PageSnapshot | None = field(
        default=None,
        repr=False
    )

    message: str = field(
        default="",
        repr=False
    )

    completed_at: datetime = field(
        default_factory=utc_now
    )

    @property
    def is_success(self):
        return (
            self.status is CaptureStatus.SUCCESS
            and isinstance(self.snapshot, PageSnapshot)
            and self.snapshot.is_valid
            and self.request_id == self.snapshot.request_id
            and is_aware(self.completed_at)
            and elapsed_seconds(
                self.snapshot.captured_at,
                self.completed_at
            ) >= 0
        )

    def is_usable(
        self,
        request,
        current_navigation_id,
        max_age_seconds=DEFAULT_SNAPSHOT_MAX_AGE,
        now=None
    ):
        if not self.is_success:
            return False

        if not self.snapshot.matches_request(request):
            return False

        if type(current_navigation_id) is not int:
            return False

        if self.snapshot.navigation_id != current_navigation_id:
            return False

        if not self.snapshot.is_fresh(
            max_age_seconds,
            now
        ):
            return False

        return elapsed_seconds(
            self.completed_at,
            now
        ) >= 0

    def summary(self):
        return {
            "request_id": self.request_id,
            "status": (
                self.status.value
                if isinstance(self.status, CaptureStatus)
                else CaptureStatus.ERROR.value
            ),
            "is_success": self.is_success,
            "completed_at": (
                self.completed_at.isoformat()
                if is_aware(self.completed_at)
                else ""
            ),
            "snapshot": (
                self.snapshot.summary()
                if isinstance(self.snapshot, PageSnapshot)
                else None
            ),
        }
