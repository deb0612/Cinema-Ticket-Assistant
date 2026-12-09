from dataclasses import dataclass
from enum import Enum
from html.parser import HTMLParser
from collections import Counter

from windows.core.capture_model import (
    CaptureResult,
    DEFAULT_SNAPSHOT_MAX_AGE,
)

from windows.browser.page_detector import PageDetector


PROBE_VERSION = "1.0.1"

MAX_HTML_LENGTH = 5_000_000


class ProbeStatus(str, Enum):
    SUCCESS = "SUCCESS"
    INVALID_CAPTURE = "INVALID_CAPTURE"
    STALE_CAPTURE = "STALE_CAPTURE"
    PAGE_CHANGED = "PAGE_CHANGED"
    WRONG_PAGE = "WRONG_PAGE"
    HTML_TOO_LARGE = "HTML_TOO_LARGE"
    ERROR = "ERROR"


FIELD_GROUPS = {
    "SESSION": (
        "sessionid",
        "txtsessionid",
        "showtimeid",
        "screeningid",
    ),
    "CINEMA": (
        "cinemacode",
        "cinemaid",
        "cinemaname",
        "theaterid",
        "theatername",
    ),
    "MOVIE": (
        "movieid",
        "moviecode",
        "moviename",
        "movietitle",
        "filmid",
    ),
    "DATE": (
        "moviedate",
        "showdate",
        "sessiondate",
        "screeningdate",
    ),
    "TIME": (
        "showtime",
        "sessiontime",
        "starttime",
        "screeningtime",
    ),
    "HALL": (
        "hallid",
        "hallname",
        "screenid",
        "screenname",
        "auditoriumid",
    ),
}


FIELD_LOOKUP = {
    name: group
    for group, names in FIELD_GROUPS.items()
    for name in names
}


def normalize_name(value):

    if not isinstance(value, str):
        return ""

    value = value.strip().lower()

    if value.startswith("data-"):
        value = value[5:]

    return (
        value.replace("-", "")
        .replace("_", "")
    )


@dataclass(frozen=True)
class MetadataCandidate:

    category: str

    field_name: str

    occurrence_count: int


@dataclass(frozen=True)
class MetadataProbeReport:

    status: ProbeStatus = ProbeStatus.ERROR

    source: str = ""

    html_length: int = 0

    candidates: tuple[MetadataCandidate, ...] = ()

    message: str = ""

    @property
    def is_success(self):
        return self.status is ProbeStatus.SUCCESS

    @property
    def candidate_count(self):
        return len(self.candidates)

    @property
    def detected_categories(self):
        return tuple(sorted({
            item.category
            for item in self.candidates
        }))

    @property
    def has_session_candidate(self):
        return "SESSION" in self.detected_categories

    @property
    def session_verified(self):
        return False

    @property
    def is_booking_ready(self):
        return False

    def summary(self):
        return {
            "status": self.status.value,
            "source": self.source,
            "html_length": self.html_length,
            "candidate_count": self.candidate_count,
            "detected_categories": self.detected_categories,
            "has_session_candidate": self.has_session_candidate,
            "session_verified": False,
            "is_booking_ready": False,
            "candidates": [
                {
                    "category": item.category,
                    "field_name": item.field_name,
                    "occurrence_count": item.occurrence_count,
                }
                for item in self.candidates
            ],
            "message": self.message,
        }


class MetadataHTMLParser(HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)

        self.counts = Counter()

    def record_name(self, name):

        normalized = normalize_name(name)

        category = FIELD_LOOKUP.get(normalized)

        if category is not None:
            self.counts[
                (category, normalized)
            ] += 1

    def handle_starttag(self, tag, attrs):

        for name, value in attrs:

            if name.startswith("data-"):
                self.record_name(name)

            elif name in ("id", "name"):
                self.record_name(value)

            elif (
                tag == "meta"
                and name == "property"
            ):
                self.record_name(value)


class SessionMetadataProbe:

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
            return MetadataProbeReport(
                status=ProbeStatus.INVALID_CAPTURE,
                message="Invalid capture result",
            )

        snapshot = capture.snapshot

        source = snapshot.source.value

        html_length = snapshot.html_length

        def fail(status, message):
            return MetadataProbeReport(
                status=status,
                source=source,
                html_length=html_length,
                message=message,
            )

        if not snapshot.is_fresh(max_age_seconds):
            return fail(
                ProbeStatus.STALE_CAPTURE,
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
                    ProbeStatus.PAGE_CHANGED,
                    "Capture navigation no longer matches",
                )

        detection = PageDetector.detect(
            snapshot.page_url,
            expected_source=snapshot.source,
        )

        if not detection.is_seat_page_candidate:
            return fail(
                ProbeStatus.WRONG_PAGE,
                "Not a supported seat page",
            )

        if html_length > MAX_HTML_LENGTH:
            return fail(
                ProbeStatus.HTML_TOO_LARGE,
                "HTML exceeds diagnostic limit",
            )

        try:
            parser = MetadataHTMLParser()

            parser.feed(snapshot.html)
            parser.close()

            candidates = tuple(
                MetadataCandidate(
                    category=category,
                    field_name=field_name,
                    occurrence_count=count,
                )
                for (
                    category,
                    field_name
                ), count in sorted(
                    parser.counts.items()
                )
            )

            if not snapshot.is_fresh(max_age_seconds):
                return fail(
                    ProbeStatus.STALE_CAPTURE,
                    "Snapshot expired during analysis",
                )

            return MetadataProbeReport(
                status=ProbeStatus.SUCCESS,
                source=source,
                html_length=html_length,
                candidates=candidates,
                message=(
                    "Metadata field names only; "
                    "session verification pending"
                ),
            )

        except Exception:
            return fail(
                ProbeStatus.ERROR,
                "Metadata analysis failed",
            )
