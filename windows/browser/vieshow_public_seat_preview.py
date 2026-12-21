"""Read-only parsing of the public VieShow SessionSeats preview.

Never authorizes booking, sends requests, or treats an undocumented seat
style as confirmed availability.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
import re
from urllib.parse import parse_qsl, urlsplit

PREVIEW_PARSER_VERSION = "1.0.0"
MAX_HTML_LENGTH = 5_000_000
TAIPEI = timezone(timedelta(hours=8))
SEAT_ID = re.compile(r"[A-Z]{1,3}[0-9]{1,4}\Z", re.ASCII)


@dataclass(frozen=True)
class PreviewIdentity:
    cinema_code: str
    session_id: str
    movie: str
    cinema: str
    hall: str
    showtime: datetime


@dataclass(frozen=True)
class PreviewSnapshot:
    identity: PreviewIdentity
    server_time: datetime
    sold: int
    non_sold_candidates: int
    wheelchair: int
    empty_cells: int

    @property
    def total_visible_seats(self):
        return self.sold + self.non_sold_candidates + self.wheelchair

    @property
    def booking_ready(self):
        return False

    @property
    def availability_confirmed(self):
        # The live preview labels the sold state; the blue state has not
        # been independently verified as actually bookable.
        return False


@dataclass
class _Node:
    tag: str
    attrs: dict
    children: list = field(default_factory=list)
    parts: list = field(default_factory=list)

    def classes(self):
        return frozenset(self.attrs.get("class", "").split())

    def text(self):
        return " ".join("".join(
            x if isinstance(x, str) else x.text() for x in self.parts
        ).split())

    def descendants(self):
        stack = list(reversed(self.children))
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed(node.children))


class _Parser(HTMLParser):
    VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("document", {})
        self.stack = [self.root]
        self.count = 0

    def _start(self, tag, attrs, *, closed=False):
        self.count += 1
        if self.count > 150_000 or len(self.stack) > 100:
            raise ValueError("HTML structure limit")
        data = dict(attrs)
        if len(data) != len(attrs):
            raise ValueError("Duplicate attributes")
        node = _Node(tag, {key: value or "" for key, value in data.items()})
        parent = self.stack[-1]
        parent.children.append(node)
        parent.parts.append(node)
        if not closed and tag not in self.VOID:
            self.stack.append(node)

    def handle_starttag(self, tag, attrs):
        self._start(tag, attrs)

    def handle_startendtag(self, tag, attrs):
        self._start(tag, attrs, closed=True)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1].parts.append(data)


def preview_url_identity(url):
    """Return the two public screening IDs from a strict preview URL."""
    if not isinstance(url, str) or len(url) > 2_048 or any(
        ch.isspace() or ord(ch) < 32 for ch in url
    ):
        raise ValueError("Invalid preview URL")
    try:
        u = urlsplit(url)
        if (u.scheme != "https" or
                u.netloc.lower() != "sales.vscinemas.com.tw" or
                u.path.lower() != "/voucherticketing/sessionseats.aspx" or
                u.fragment):
            raise ValueError("Not the public preview URL")
        pairs = parse_qsl(u.query, strict_parsing=True, keep_blank_values=True,
                          max_num_fields=2)
    except (ValueError, UnicodeError) as exc:
        raise ValueError("Invalid preview URL") from exc
    fields = {}
    for key, value in pairs:
        key = key.lower()
        if key in fields or not re.fullmatch(r"[0-9]{1,12}", value):
            raise ValueError("Invalid public screening IDs")
        fields[key] = value
    if set(fields) != {"cinemacode", "txtsessionid"}:
        raise ValueError("Missing or unrecognized screening IDs")
    return fields["cinemacode"], fields["txtsessionid"]


def _one(nodes, identifier):
    found = [node for node in nodes if node.attrs.get("id") == identifier]
    if len(found) != 1:
        raise ValueError("Missing or ambiguous preview field")
    return found[0]


def _date(text, fmt):
    try:
        return datetime.strptime(text, fmt).replace(tzinfo=TAIPEI)
    except ValueError as exc:
        raise ValueError("Invalid preview date/time") from exc


def parse_preview(html, url):
    """Parse one public snapshot; invalid or unknown layouts raise ValueError.

    A successful parse is not proof of current availability or booking identity.
    """
    cinema_code, session_id = preview_url_identity(url)
    if not isinstance(html, str) or not 0 < len(html) <= MAX_HTML_LENGTH:
        raise ValueError("Invalid HTML size")
    parser = _Parser()
    parser.feed(html)
    parser.close()
    nodes = list(parser.root.descendants())
    movie = _one(nodes, "LabelMovie_strName").text()
    cinema = _one(nodes, "LabelCinema_strName").text()
    hall = _one(nodes, "LabelScreen_strName").text()
    if not all((movie, cinema, hall)):
        raise ValueError("Incomplete preview identity")
    showtime = _date(_one(nodes, "LabelSession_dtmDateTime").text(),
                     "%Y-%m-%d %H:%M")
    timestamp = _one(nodes, "LabelSystem_strTime").text()
    match = re.fullmatch(r"-\s*系統時間\s+(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s*-",
                         timestamp)
    if match is None:
        raise ValueError("Missing system timestamp")
    server_time = _date(match.group(1), "%Y-%m-%d %H:%M:%S")
    grid = _one(nodes, "GridViewSessionSeats")
    if grid.tag != "table":
        raise ValueError("Unknown seat grid")
    # Only recognize the observed provider-specific DOM markers.
    cells = [node for node in grid.descendants() if "DivSeat" in node.classes()]
    if not cells or len(cells) > 10_000:
        raise ValueError("Invalid seat grid")
    sold = candidate = wheelchair = empty = 0
    seen = set()
    for cell in cells:
        if cell.tag != "div" or len(cell.children) != 1 or any(
            isinstance(part, str) and part.strip() for part in cell.parts
        ):
            raise ValueError("Unknown seat cell")
        item = cell.children[0]
        if item.tag == "img":
            src = item.attrs.get("src", "").lower()
            if src == "images/null.png":
                empty += 1
            elif src == "images/wheelchair_available.png":
                wheelchair += 1
            else:
                raise ValueError("Unknown seat image")
            continue
        classes = item.classes()
        if item.tag != "div" or classes not in (
            frozenset(("label", "label-danger")),
            frozenset(("label", "label-info")),
        ):
            raise ValueError("Unknown seat status")
        seat = item.attrs.get("title", "")
        if not SEAT_ID.fullmatch(seat) or seat in seen:
            raise ValueError("Invalid or duplicate seat identifier")
        seen.add(seat)
        if "label-danger" in classes:
            sold += 1
        else:
            candidate += 1
    if sold + candidate == 0:
        raise ValueError("No recognized ordinary seats")
    # All visible status labels must belong to a recognized seat cell.
    grid_labels = [n for n in grid.descendants() if "label" in n.classes()]
    if len(grid_labels) != sold + candidate:
        raise ValueError("Unclassified status labels")
    return PreviewSnapshot(
        PreviewIdentity(cinema_code, session_id, movie, cinema, hall, showtime),
        server_time, sold, candidate, wheelchair, empty,
    )


def matches_expected(snapshot, expected):
    """Compare independent task/selection identity without authorizing booking."""
    return (isinstance(snapshot, PreviewSnapshot) and
            isinstance(expected, PreviewIdentity) and
            snapshot.identity == expected)


def is_new_fresh_snapshot(snapshot, *, now, previous_server_time=None,
                          max_age_seconds=120):
    """Reject stale, future, or repeated timestamps; does not fetch anything."""
    if (not isinstance(snapshot, PreviewSnapshot) or
            not isinstance(now, datetime) or now.utcoffset() is None or
            type(max_age_seconds) is not int or not 1 <= max_age_seconds <= 600):
        return False
    age = (now - snapshot.server_time).total_seconds()
    if not 0 <= age <= max_age_seconds:
        return False
    if previous_server_time is None:
        return True
    return (isinstance(previous_server_time, datetime) and
            previous_server_time.utcoffset() is not None and
            snapshot.server_time > previous_server_time)
