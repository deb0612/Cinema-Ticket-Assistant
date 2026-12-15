"""Read-only structural inspection of session evidence."""

from dataclasses import dataclass
from html.parser import HTMLParser
from collections import Counter
import re

from windows.core.capture_model import (
    CaptureResult,
    DEFAULT_SNAPSHOT_MAX_AGE,
    elapsed_seconds,
    is_aware,
    utc_now,
    valid_duration,
)
from windows.core.seat_model import SeatSource
from windows.browser.page_detector import PageDetector
from windows.browser.session_evidence_inspector import (
    InspectionStatus,
    SAFE_TAGS,
    DATE_PATTERN,
    TIME_PATTERN,
)

DOM_INSPECTOR_VERSION = "1.0.0"

MAX_HTML_LENGTH = 5_000_000
MAX_DOM_DEPTH = 64
MAX_DOM_NODES = 50_000
MAX_CANDIDATES = 100

VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed",
    "hr", "img", "input", "link", "meta",
    "param", "source", "track", "wbr",
})

EXCLUDED_TAGS = frozenset({
    "script", "style", "noscript",
    "template", "textarea", "select",
    "iframe", "svg",
})

SAFE_CLASSES = frozenset({
    "row", "container", "container-fluid",
    "movie", "movie-name", "movie-title",
    "cinema", "cinema-name",
    "session", "session-info",
    "showtime", "date", "time",
    "hall", "countdown", "timer",
    "title", "text-primary", "text-center",
    "fa", "fa-clock-o", "fa-clock",
    "fa-video-camera", "fa-location-arrow",
})

SAFE_IDS = frozenset({
    "movie", "movieName", "movieTitle",
    "cinema", "cinemaName",
    "session", "sessionInfo",
    "showtime", "showTime",
    "hall", "countdown", "timer",
})

GRID_CLASS = re.compile(
    r"col(?:-(?:xs|sm|md|lg|xl))?-(?:[1-9]|1[0-2])"
)

HALL_PATTERN = re.compile(
    r"\u7b2c\s*[0-9]{1,3}\s*\u5ef3"
)

CINEMA_PATTERN = re.compile(
    r"\u5a01\u79c0\u5f71\u57ce"
)

COUNTDOWN_PATTERN = re.compile(
    r"\u6642\u9593\u5269\u9918"
)

ATTRIBUTE_FIELDS = {
    "data-txtsessionid": "SESSION",
    "txtsessionid": "SESSION",
    "data-cinemacode": "CINEMA_CODE",
    "cinemacode": "CINEMA_CODE",
}


@dataclass(frozen=True)
class DOMCandidate:
    category: str
    field_name: str
    element_tag: str
    element_id: str
    element_classes: tuple[str, ...]
    ancestor_path: tuple[str, ...]
    attribute_name: str
    occurrence_count: int


@dataclass(frozen=True)
class DOMInspectionReport:
    status: InspectionStatus = InspectionStatus.ERROR
    candidates: tuple[DOMCandidate, ...] = ()
    message: str = ""

    @property
    def is_success(self):
        return self.status is InspectionStatus.SUCCESS

    @property
    def candidate_count(self):
        return len(self.candidates)

    @property
    def session_verified(self):
        return False

    @property
    def is_booking_ready(self):
        return False


@dataclass(frozen=True)
class _Frame:
    tag: str
    safe_tag: str
    element_id: str
    classes: tuple[str, ...]
    excluded: bool


class DOMLimitError(ValueError):
    pass


class SessionDOMParser(HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.counts = Counter()
        self.nodes = 0

    def _tick(self):
        self.nodes += 1
        if self.nodes > MAX_DOM_NODES:
            raise DOMLimitError("DOM node limit")

    @staticmethod
    def _safe_classes(value):
        return tuple(sorted({
            token
            for token in (value or "").split()
            if token in SAFE_CLASSES
            or GRID_CLASS.fullmatch(token)
        }))[:12]

    @staticmethod
    def _describe(frame):
        result = frame.safe_tag

        if frame.element_id:
            result += "#" + frame.element_id

        if frame.classes:
            result += "." + ".".join(frame.classes)

        return result

    def _record(
        self, frame, category, field_name,
        attribute_name="", count=1,
        ancestors=None,
    ):
        if ancestors is None:
            ancestors = self.stack[:-1]

        path = tuple(
            self._describe(item)
            for item in ancestors[-8:]
        )

        key = (
            category,
            field_name,
            frame.safe_tag,
            frame.element_id,
            frame.classes,
            path,
            attribute_name,
        )

        if key not in self.counts:
            if len(self.counts) >= MAX_CANDIDATES:
                raise DOMLimitError("Candidate limit")

        self.counts[key] += count

    def _start(self, tag, attrs, self_closing=False):
        self._tick()

        attributes = dict(attrs)

        excluded = (
            tag in EXCLUDED_TAGS
            or "hidden" in attributes
            or (attributes.get("aria-hidden") or "").lower()
            == "true"
            or any(item.excluded for item in self.stack)
        )

        element_id = attributes.get("id") or ""

        frame = _Frame(
            tag=tag,
            safe_tag=tag if tag in SAFE_TAGS else "other",
            element_id=(
                element_id if element_id in SAFE_IDS else ""
            ),
            classes=self._safe_classes(
                attributes.get("class")
            ),
            excluded=excluded,
        )

        if not excluded:
            for name in ATTRIBUTE_FIELDS:
                if name in attributes:
                    self._record(
                        frame,
                        ATTRIBUTE_FIELDS[name],
                        name,
                        attribute_name=name,
                        ancestors=self.stack,
                    )

        if tag not in VOID_TAGS and not self_closing:
            if len(self.stack) >= MAX_DOM_DEPTH:
                raise DOMLimitError("DOM depth limit")

            self.stack.append(frame)

    def handle_starttag(self, tag, attrs):
        self._start(tag, attrs)

    def handle_startendtag(self, tag, attrs):
        self._start(tag, attrs, self_closing=True)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        if not data.strip():
            return

        self._tick()

        if not self.stack:
            return

        frame = self.stack[-1]

        if frame.excluded:
            return

        dates = DATE_PATTERN.findall(data)
        times = TIME_PATTERN.findall(data)

        if dates:
            self._record(
                frame, "DATE", "date_pattern",
                count=len(dates),
            )

        if times:
            # Time candidates remain unverified.
            self._record(
                frame, "TIME", "time_pattern",
                count=len(times),
            )

        if COUNTDOWN_PATTERN.search(data):
            self._record(
                frame, "COUNTDOWN", "countdown_label"
            )

        if HALL_PATTERN.search(data):
            self._record(
                frame, "HALL", "hall_pattern"
            )

        if CINEMA_PATTERN.search(data):
            self._record(
                frame, "CINEMA_NAME", "cinema_pattern"
            )

        if frame.tag in ("h1", "h2", "h3", "h4"):
            self._record(
                frame, "MOVIE_CANDIDATE", "heading"
            )

    def candidates(self):
        return tuple(
            DOMCandidate(
                *key,
                occurrence_count=count,
            )
            for key, count in sorted(self.counts.items())
        )


class SessionDOMInspector:

    @staticmethod
    def analyze(
        capture,
        *,
        current_navigation_id=None,
        max_age_seconds=DEFAULT_SNAPSHOT_MAX_AGE,
        now=None,
    ):
        def fail(status, message):
            return DOMInspectionReport(
                status=status,
                message=message,
            )

        try:
            validation_time = utc_now() if now is None else now

            if (
                not is_aware(validation_time)
                or not valid_duration(max_age_seconds)
                or not isinstance(capture, CaptureResult)
                or not capture.is_success
            ):
                return fail(
                    InspectionStatus.INVALID_CAPTURE,
                    "Invalid capture",
                )

            snapshot = capture.snapshot

            if snapshot.source is not SeatSource.VIESHOW:
                return fail(
                    InspectionStatus.UNSUPPORTED_SOURCE,
                    "Unsupported provider",
                )

            if (
                type(current_navigation_id) is not int
                or current_navigation_id < 0
                or current_navigation_id
                != snapshot.navigation_id
            ):
                return fail(
                    InspectionStatus.PAGE_CHANGED,
                    "Navigation identity mismatch",
                )

            if (
                not snapshot.is_fresh(
                    max_age_seconds, validation_time
                )
                or elapsed_seconds(
                    capture.completed_at, validation_time
                ) < 0
            ):
                return fail(
                    InspectionStatus.STALE_CAPTURE,
                    "Snapshot is not fresh",
                )

            detection = PageDetector.detect(
                snapshot.page_url,
                expected_source=snapshot.source,
            )

            if not detection.is_seat_page_candidate:
                return fail(
                    InspectionStatus.WRONG_PAGE,
                    "Unsupported seat page",
                )

            if snapshot.html_length > MAX_HTML_LENGTH:
                return fail(
                    InspectionStatus.HTML_TOO_LARGE,
                    "HTML exceeds inspection limit",
                )

            parser = SessionDOMParser()
            parser.feed(snapshot.html)
            parser.close()

            candidates = parser.candidates()

            final_time = utc_now() if now is None else now

            if not snapshot.is_fresh(
                max_age_seconds, final_time
            ):
                return fail(
                    InspectionStatus.STALE_CAPTURE,
                    "Snapshot expired during inspection",
                )

            return DOMInspectionReport(
                status=InspectionStatus.SUCCESS,
                candidates=candidates,
                message="Structural evidence only",
            )

        except DOMLimitError:
            return fail(
                InspectionStatus.ERROR,
                "DOM inspection limit exceeded",
            )

        except Exception:
            return fail(
                InspectionStatus.ERROR,
                "DOM inspection failed",
            )
