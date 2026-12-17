"""Experimental read-only VieShow session candidate parser."""

from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser
import re

PARSER_VERSION = "1.0.1"
MAX_HTML_LENGTH = 5_000_000
MAX_NODES = 50_000
MAX_DEPTH = 64

VOID = frozenset(
    "area base br col embed hr img input link meta "
    "param source track wbr".split()
)

EXCLUDED = frozenset(
    "script style template noscript iframe svg "
    "textarea select head".split()
)

DATE = re.compile(
    r"(?<!\d)(\d{4})[/-](\d{1,2})[/-](\d{1,2})(?!\d)"
)

TIME = re.compile(
    r"(?<!\d)([01]\d|2[0-3]):([0-5]\d)(?!\d)"
)

HALL = re.compile(r"\u7b2c\s*\d{1,3}\s*\u5ef3")
CINEMA = re.compile(r"\u5a01\u79c0\u5f71\u57ce")
COUNTDOWN = re.compile(r"\u6642\u9593\u5269\u9918")


@dataclass(frozen=True)
class SessionCandidates:
    status: str
    values: tuple = field(default=(), repr=False)

    @property
    def detected_fields(self):
        return tuple(name for name, _ in self.values)

    @property
    def session_verified(self):
        return False

    @property
    def is_booking_ready(self):
        return False


@dataclass
class Frame:
    tag: str
    classes: frozenset
    excluded: bool
    text: list = field(default_factory=list)
    element_id: str = ""


class CandidateParser(HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.nodes = 0
        self.values = {}
        self.conflict = False

    def record(self, name, value):
        value = " ".join(value.split())

        if not value or len(value) > 300:
            return

        self.values.setdefault(name, []).append(value)

    def tick(self):
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise ValueError("Node limit")

    def handle_starttag(self, tag, attrs):
        self.tick()

        attributes = dict(attrs)

        if len(attributes) != len(attrs):
            raise ValueError("Duplicate attributes")

        classes = frozenset(
            (attributes.get("class") or "").split()
        )

        excluded = (
            tag in EXCLUDED
            or "hidden" in attributes
            or attributes.get("aria-hidden") == "true"
            or bool(self.stack and self.stack[-1].excluded)
        )

        frame = Frame(
            tag, classes, excluded,
            element_id=attributes.get("id") or "",
        )

        if not excluded and tag == "a":
            if any(f.tag == "form" for f in self.stack):
                session = attributes.get("data-txtsessionid")
                cinema = attributes.get("data-cinemacode")

                if session is not None or cinema is not None:
                    if (
                        re.fullmatch(r"[0-9]{1,20}", session or "")
                        and re.fullmatch(r"[0-9]{1,10}", cinema or "")
                    ):
                        self.record("SESSION_ID", session)
                        self.record("CINEMA_CODE", cinema)
                    else:
                        self.conflict = True

        if tag not in VOID:
            if len(self.stack) >= MAX_DEPTH:
                raise ValueError("Depth limit")
            self.stack.append(frame)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_data(self, data):
        self.tick()

        if not self.stack or self.stack[-1].excluded:
            return

        for frame in reversed(self.stack):
            if frame.tag == "strong":
                frame.text.append(data)
            if frame.tag in ("p", "h2"):
                frame.text.append(data)
                break

    def is_movie_title_context(self):
        # Only the observed active movie-information card is accepted.
        ancestry = (
            ("form", set()),
            ("div", {"main", "col-lg-8", "col-sm-6"}),
            ("div", {"tab-content", "clear-style"}),
            ("div", {"tab-pane", "active"}),
            ("div", {"listing-item", "mb-20"}),
            ("div", {"row", "grid-space-0"}),
            ("div", {"col-sm-9", "col-lg-7", "col-md-6", "col-xs-9"}),
            ("h3", set()),
        )
        if len(self.stack) < len(ancestry):
            return False

        frames = self.stack[-len(ancestry):]

        return (
            frames[3].element_id == "pill-1"
            and all(
                frame.tag == tag and classes <= frame.classes
                for frame, (tag, classes) in zip(frames, ancestry)
            )
            and not any(
                {"dark-translucent-bg", "call-to-action"} & frame.classes
                for frame in frames
            )
        )

    def handle_endtag(self, tag):
        if tag in VOID:
            return

        if not self.stack or self.stack[-1].tag != tag:
            raise ValueError("Unbalanced HTML")

        frame = self.stack.pop()

        if frame.excluded:
            return

        text = " ".join(" ".join(frame.text).split())

        in_form = any(f.tag == "form" for f in self.stack)

        in_main = any(
            {"col-lg-8", "col-sm-6"} <= f.classes
            for f in self.stack
        )

        in_side = any(
            "col-lg-4" in f.classes
            for f in self.stack
        )

        if not in_form or not in_main or in_side:
            return

        if frame.tag == "strong" and self.is_movie_title_context():
            movie = " ".join("".join(frame.text).split())
            if movie not in ("\u9078\u64c7\u5ea7\u4f4d", "Select Seats"):
                self.record("MOVIE_NAME", movie)

        if frame.tag != "p" or "text-primary" not in frame.classes:
            return

        in_details = any(
            {"col-lg-3", "col-md-4", "col-sm-12", "col-xs-12"}
            <= f.classes
            for f in self.stack
        )

        if not in_details or COUNTDOWN.search(text):
            return

        if CINEMA.search(text):
            self.record("CINEMA_NAME", text)

        for match in DATE.finditer(text):
            value = date(*map(int, match.groups())).isoformat()
            self.record("MOVIE_DATE", value)

        for match in TIME.finditer(text):
            self.record("SHOWTIME", ":".join(match.groups()))

        for match in HALL.finditer(text):
            self.record("HALL_NAME", match.group())


REQUIRED = frozenset({
    "SESSION_ID", "CINEMA_CODE", "CINEMA_NAME",
    "MOVIE_NAME", "MOVIE_DATE", "SHOWTIME",
})


def parse_vieshow_session_candidates(html):
    """Return experimental candidates, never verified identity."""

    if not isinstance(html, str) or not html.strip():
        return SessionCandidates("NO_EVIDENCE")

    if len(html) > MAX_HTML_LENGTH:
        return SessionCandidates("HTML_TOO_LARGE")

    try:
        parser = CandidateParser()
        parser.feed(html)
        parser.close()

        if parser.stack:
            return SessionCandidates("ERROR")

        if parser.conflict:
            return SessionCandidates("CONFLICT")

        if any(len(values) != 1 for values in parser.values.values()):
            return SessionCandidates("AMBIGUOUS")

        values = tuple(sorted(
            (name, items[0])
            for name, items in parser.values.items()
        ))

        if not values:
            return SessionCandidates("NO_EVIDENCE")

        if not REQUIRED.issubset(parser.values):
            return SessionCandidates("INCOMPLETE", values)

        return SessionCandidates("CANDIDATE_COMPLETE", values)

    except Exception:
        return SessionCandidates("ERROR")
