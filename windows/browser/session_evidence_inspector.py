"""Read-only inventory of candidate session evidence."""

from collections import Counter
from dataclasses import dataclass
from enum import Enum
from html.parser import HTMLParser
import json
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

from windows.browser.session_metadata_probe import (
    FIELD_LOOKUP,
    normalize_name,
)


INSPECTOR_VERSION = "1.0.0"

MAX_HTML_LENGTH = 5_000_000
MAX_JSON_LENGTH = 500_000
MAX_JSON_NODES = 20_000
MAX_JSON_DEPTH = 32


class InspectionStatus(str, Enum):

    SUCCESS = "SUCCESS"
    INVALID_CAPTURE = "INVALID_CAPTURE"
    UNSUPPORTED_SOURCE = "UNSUPPORTED_SOURCE"
    WRONG_PAGE = "WRONG_PAGE"
    PAGE_CHANGED = "PAGE_CHANGED"
    STALE_CAPTURE = "STALE_CAPTURE"
    HTML_TOO_LARGE = "HTML_TOO_LARGE"
    ERROR = "ERROR"


class EvidenceLocation(str, Enum):

    DATA_ATTRIBUTE = "DATA_ATTRIBUTE"
    ELEMENT_ID = "ELEMENT_ID"
    ELEMENT_NAME = "ELEMENT_NAME"
    HIDDEN_INPUT = "HIDDEN_INPUT"
    META_PROPERTY = "META_PROPERTY"
    JSON_KEY = "JSON_KEY"
    TEXT_PATTERN = "TEXT_PATTERN"


@dataclass(frozen=True)
class EvidenceCandidate:

    category: str
    field_name: str
    location: EvidenceLocation
    element_type: str
    occurrence_count: int


@dataclass(frozen=True)
class EvidenceInspectionReport:

    status: InspectionStatus = InspectionStatus.ERROR
    source: str = ""
    html_length: int = 0

    candidates: tuple[EvidenceCandidate, ...] = ()

    json_blocks: int = 0
    skipped_json_blocks: int = 0

    message: str = ""

    @property
    def is_success(self):
        return self.status is InspectionStatus.SUCCESS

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
            "json_blocks": self.json_blocks,
            "skipped_json_blocks": self.skipped_json_blocks,
            "session_verified": False,
            "booking_ready": False,
            "candidates": [
                {
                    "category": item.category,
                    "field_name": item.field_name,
                    "location": item.location.value,
                    "element_type": item.element_type,
                    "occurrence_count": item.occurrence_count,
                }
                for item in self.candidates
            ],
            "message": self.message,
        }


SAFE_TAGS = frozenset({
    "html", "head", "body", "title", "meta",
    "div", "span", "p", "label", "input",
    "select", "option", "button", "a",
    "table", "tbody", "thead", "tr", "td",
    "th", "section", "article", "header",
    "footer", "main", "script", "form",
    "h1", "h2", "h3", "h4", "li", "ul",
    "strong", "small", "time",
})


DATE_PATTERN = re.compile(
    r"(?<![0-9])"
    r"20[0-9]{2}[-/]"
    r"(?:0?[1-9]|1[0-2])[-/]"
    r"(?:0?[1-9]|[12][0-9]|3[01])"
    r"(?![0-9])"
)

TIME_PATTERN = re.compile(
    r"(?<![0-9])"
    r"(?:[01]?[0-9]|2[0-3]):[0-5][0-9]"
    r"(?![0-9])"
)


class EvidenceHTMLParser(HTMLParser):

    def __init__(self):

        super().__init__(convert_charrefs=True)

        self.counts = Counter()

        self.json_blocks = 0
        self.skipped_json_blocks = 0

        self._inside_script = False
        self._inside_style = False

        self._json_active = False
        self._json_overflow = False
        self._json_parts = []
        self._json_length = 0

    def record_name(self, name, location, tag):

        normalized = normalize_name(name)

        category = FIELD_LOOKUP.get(normalized)

        if category is None:
            return

        safe_tag = tag if tag in SAFE_TAGS else "other"

        self.counts[
            (category, normalized, location, safe_tag)
        ] += 1

    def handle_starttag(self, tag, attrs):

        attributes = dict(attrs)

        if tag == "script":

            self._inside_script = True

            script_type = (
                attributes.get("type") or ""
            ).strip().lower()

            self._json_active = (
                script_type in (
                    "application/json",
                    "application/ld+json",
                )
                and "src" not in attributes
            )

            self._json_parts = []
            self._json_length = 0
            self._json_overflow = False

        elif tag == "style":

            self._inside_style = True

        is_hidden = (
            tag == "input"
            and (
                attributes.get("type") or ""
            ).strip().lower() == "hidden"
        )

        for name, value in attrs:

            if name.startswith("data-"):

                self.record_name(
                    name,
                    EvidenceLocation.DATA_ATTRIBUTE,
                    tag,
                )

            elif name in ("id", "name"):

                if is_hidden:
                    location = EvidenceLocation.HIDDEN_INPUT
                elif name == "id":
                    location = EvidenceLocation.ELEMENT_ID
                else:
                    location = EvidenceLocation.ELEMENT_NAME

                self.record_name(value, location, tag)

            elif tag == "meta" and name == "property":

                self.record_name(
                    value,
                    EvidenceLocation.META_PROPERTY,
                    tag,
                )

    def handle_startendtag(self, tag, attrs):

        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):

        if tag == "script":

            if self._json_active:

                self.json_blocks += 1

                if self._json_overflow:
                    self.skipped_json_blocks += 1
                else:
                    self.inspect_json()

            self._inside_script = False
            self._json_active = False
            self._json_parts = []
            self._json_length = 0

        elif tag == "style":

            self._inside_style = False

    def handle_data(self, data):

        if self._inside_script:

            if self._json_active and not self._json_overflow:

                self._json_length += len(data)

                if self._json_length > MAX_JSON_LENGTH:

                    self._json_overflow = True
                    self._json_parts = []

                else:

                    self._json_parts.append(data)

            return

        if self._inside_style:
            return

        date_count = sum(
            1 for _ in DATE_PATTERN.finditer(data)
        )

        time_count = sum(
            1 for _ in TIME_PATTERN.finditer(data)
        )

        if date_count:

            self.counts[
                (
                    "DATE",
                    "date_pattern",
                    EvidenceLocation.TEXT_PATTERN,
                    "other",
                )
            ] += date_count

        if time_count:

            self.counts[
                (
                    "TIME",
                    "time_pattern",
                    EvidenceLocation.TEXT_PATTERN,
                    "other",
                )
            ] += time_count

    def inspect_json(self):

        try:

            payload = json.loads(
                "".join(self._json_parts)
            )

            pending = [(payload, 0)]
            visited = 0

            local_counts = Counter()

            while pending:

                value, depth = pending.pop()

                visited += 1

                if (
                    visited > MAX_JSON_NODES
                    or depth > MAX_JSON_DEPTH
                ):
                    raise ValueError("JSON inspection limit")

                if isinstance(value, dict):

                    for key, child in value.items():

                        normalized = normalize_name(key)
                        category = FIELD_LOOKUP.get(normalized)

                        if category is not None:

                            local_counts[
                                (
                                    category,
                                    normalized,
                                    EvidenceLocation.JSON_KEY,
                                    "script",
                                )
                            ] += 1

                        pending.append((child, depth + 1))

                elif isinstance(value, list):

                    pending.extend(
                        (child, depth + 1)
                        for child in value
                    )

                if len(pending) + visited > MAX_JSON_NODES:
                    raise ValueError("JSON inspection limit")

            self.counts.update(local_counts)

        except (
            ValueError,
            TypeError,
            RecursionError,
        ):

            self.skipped_json_blocks += 1

    def finish(self):

        self.close()

        if self._json_active:

            self.json_blocks += 1
            self.skipped_json_blocks += 1

            self._json_active = False
            self._json_parts = []

    def candidates(self):

        ordered = sorted(
            self.counts.items(),
            key=lambda item: (
                item[0][0],
                item[0][1],
                item[0][2].value,
                item[0][3],
            ),
        )

        return tuple(
            EvidenceCandidate(
                category=category,
                field_name=name,
                location=location,
                element_type=tag,
                occurrence_count=count,
            )
            for (
                category,
                name,
                location,
                tag,
            ), count in ordered
        )


class SessionEvidenceInspector:

    @staticmethod
    def analyze(
        capture,
        *,
        current_navigation_id=None,
        max_age_seconds=DEFAULT_SNAPSHOT_MAX_AGE,
        now=None,
    ):

        source = ""
        html_length = 0

        def fail(status, message):

            return EvidenceInspectionReport(
                status=status,
                source=source,
                html_length=html_length,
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
                    "Invalid capture result",
                )

            snapshot = capture.snapshot

            source = snapshot.source.value
            html_length = snapshot.html_length

            if snapshot.source is not SeatSource.VIESHOW:

                return fail(
                    InspectionStatus.UNSUPPORTED_SOURCE,
                    "Provider not enabled for inspection",
                )

            if (
                type(current_navigation_id) is not int
                or current_navigation_id < 0
                or current_navigation_id != snapshot.navigation_id
            ):

                return fail(
                    InspectionStatus.PAGE_CHANGED,
                    "Navigation identity mismatch",
                )

            if (
                not snapshot.is_fresh(
                    max_age_seconds,
                    validation_time,
                )
                or elapsed_seconds(
                    capture.completed_at,
                    validation_time,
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
                    "Not a supported seat page",
                )

            if html_length > MAX_HTML_LENGTH:

                return fail(
                    InspectionStatus.HTML_TOO_LARGE,
                    "HTML exceeds inspection limit",
                )

            parser = EvidenceHTMLParser()

            parser.feed(snapshot.html)
            parser.finish()

            candidates = parser.candidates()

            final_time = utc_now() if now is None else now

            if not snapshot.is_fresh(
                max_age_seconds,
                final_time,
            ):

                return fail(
                    InspectionStatus.STALE_CAPTURE,
                    "Snapshot expired during inspection",
                )

            return EvidenceInspectionReport(
                status=InspectionStatus.SUCCESS,
                source=source,
                html_length=html_length,
                candidates=candidates,
                json_blocks=parser.json_blocks,
                skipped_json_blocks=parser.skipped_json_blocks,
                message=(
                    "Candidate evidence only; "
                    "session verification pending"
                ),
            )

        except Exception:

            return fail(
                InspectionStatus.ERROR,
                "Evidence inspection failed",
            )
