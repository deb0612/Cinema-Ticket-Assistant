"""Offline, descriptive table coordinates for the public VieShow seat preview.

This adapter requires the already validated v1.0.0 preview parser. A position
is an HTML table coordinate, not a rendered pixel or a verified physical seat
location. Blue labels remain NON_SOLD_CANDIDATE. No booking, notification or
adjacency claim is made here. Unsupported layout structures fail closed.
"""
from dataclasses import dataclass
import re

from windows.browser.vieshow_public_seat_preview import (
    PREVIEW_PARSER_VERSION, PreviewSnapshot, _Parser, _one, parse_preview,
)

SEAT_LAYOUT_VERSION = "1.0.0"
MAX_GRID_SLOTS = 20_000
MAX_GRID_ROWS = 1_000
MAX_ROW_SLOTS = 1_000

SOLD = "SOLD"
NON_SOLD_CANDIDATE = "NON_SOLD_CANDIDATE"
WHEELCHAIR = "WHEELCHAIR"
EMPTY = "EMPTY"
STRUCTURAL_CELL = "STRUCTURAL_CELL"

_ORDINARY = frozenset((SOLD, NON_SOLD_CANDIDATE))
_SEAT_CODE = re.compile(r"([A-Z]{1,3})([0-9]{1,4})\Z", re.ASCII)


@dataclass(frozen=True)
class SeatCell:
    # 1-based table row/column positions. Neither is a physical seat number.
    grid_row: int
    grid_column: int
    state: str
    seat_id: str | None = None
    row_label: str | None = None
    seat_number: int | None = None


@dataclass(frozen=True)
class SeatRow:
    grid_row: int
    row_label: str | None
    cells: tuple[SeatCell, ...]


@dataclass(frozen=True)
class SeatLayout:
    snapshot: PreviewSnapshot
    rows: tuple[SeatRow, ...]

    @property
    def ordinary_seats(self):
        return tuple(cell for row in self.rows for cell in row.cells
                     if cell.state in _ORDINARY)

    @property
    def candidates(self):
        return tuple(cell for cell in self.ordinary_seats
                     if cell.state == NON_SOLD_CANDIDATE)

    @property
    def total_grid_slots(self):
        return sum(len(row.cells) for row in self.rows)

    @property
    def structural_cells(self):
        return sum(cell.state == STRUCTURAL_CELL
                   for row in self.rows for cell in row.cells)

    @property
    def physical_geometry_confirmed(self):
        return False

    @property
    def adjacency_confirmed(self):
        return False

    @property
    def availability_confirmed(self):
        return False

    @property
    def booking_ready(self):
        return False


def _explicitly_hidden(node):
    # Reject explicit hidden markers, not ordinary styling. CSS/layout is not
    # executed, so absence of these markers is not proof of visibility.
    return ("hidden" in node.attrs or
            bool(re.search(r"(?:^|;)\s*(?:display\s*:\s*none|"
                           r"visibility\s*:\s*(?:hidden|collapse))\s*(?:!important\s*)?(?:;|$)",
                           node.attrs.get("style", ""), re.IGNORECASE)))


def _grid_rows(grid):
    if grid.tag != "table" or _explicitly_hidden(grid):
        raise ValueError("Unsupported seat table")
    rows = []
    for node in grid.children:
        if node.tag == "tr":
            rows.append(node)
        elif node.tag in ("thead", "tbody", "tfoot"):
            if _explicitly_hidden(node) or any(child.tag != "tr" for child in node.children):
                raise ValueError("Unsupported seat table section")
            rows.extend(node.children)
        elif node.tag not in ("caption", "colgroup"):
            raise ValueError("Unsupported seat table structure")
    if not rows or len(rows) > MAX_GRID_ROWS:
        raise ValueError("Invalid seat table rows")
    # Do not flatten nested tables or layout rows into seat coordinates.
    if any(node.tag == "table" for node in grid.descendants()):
        raise ValueError("Nested seat table")
    return rows


def _cell_at(table_cell, r, c):
    if _explicitly_hidden(table_cell):
        raise ValueError("Explicitly hidden table cell")
    for attr in ("rowspan", "colspan"):
        if table_cell.attrs.get(attr, "1") != "1":
            raise ValueError("Unsupported table cell span")
    nodes = [n for n in table_cell.descendants() if "DivSeat" in n.classes()]
    if not nodes:
        # Keep unknown/structural cells as separators. Never infer a seat
        # from an unrecognized table cell or omit it from coordinates.
        return SeatCell(r, c, STRUCTURAL_CELL)
    if len(nodes) != 1 or table_cell.tag != "td":
        raise ValueError("Ambiguous seat table cell")
    container = nodes[0]
    if (container.tag != "div" or len(container.children) != 1
            or any(isinstance(part, str) and part.strip() for part in container.parts)):
        raise ValueError("Unknown seat cell")
    if any(_explicitly_hidden(n) for n in table_cell.descendants()):
        raise ValueError("Explicitly hidden seat content")
    item = container.children[0]
    if item.tag == "img":
        src = item.attrs.get("src", "").lower()
        if src == "images/null.png":
            return SeatCell(r, c, EMPTY)
        if src == "images/wheelchair_available.png":
            return SeatCell(r, c, WHEELCHAIR)
        raise ValueError("Unknown seat image")
    classes = item.classes()
    if item.tag != "div" or classes not in (
        frozenset(("label", "label-danger")), frozenset(("label", "label-info"))
    ):
        raise ValueError("Unknown seat status")
    code = item.attrs.get("title", "")
    match = _SEAT_CODE.fullmatch(code)
    if match is None:
        raise ValueError("Invalid seat identifier")
    label, number = match.group(1), int(match.group(2))
    if number <= 0:
        raise ValueError("Non-positive seat number")
    state = SOLD if "label-danger" in classes else NON_SOLD_CANDIDATE
    return SeatCell(r, c, state, code, label, number)


def analyze_seat_layout(html, url):
    """Validate and describe one preview snapshot without any network I/O.

    The existing parser is authoritative for URL, metadata and seat counts;
    this independent adapter adds a conservative table-structure check.
    For later use, compare the embedded snapshot with an independently
    selected session and verify its freshness as before. The layout alone
    neither authorizes monitoring nor confirms availability/adjacency.
    """
    if PREVIEW_PARSER_VERSION != "1.0.0":
        raise ValueError("Unsupported public preview parser version")

    snapshot = parse_preview(html, url)
    parser = _Parser()
    parser.feed(html)
    parser.close()
    grid = _one(list(parser.root.descendants()), "GridViewSessionSeats")

    rows = []
    logical_rows = set()
    numeric_ids = set()
    counts = dict.fromkeys((SOLD, NON_SOLD_CANDIDATE, WHEELCHAIR, EMPTY), 0)
    total = 0
    for r, node in enumerate(_grid_rows(grid), 1):
        if (_explicitly_hidden(node) or not node.children
                or len(node.children) > MAX_ROW_SLOTS
                or any(child.tag not in ("td", "th") for child in node.children)):
            raise ValueError("Unsupported seat table row")
        total += len(node.children)
        if total > MAX_GRID_SLOTS:
            raise ValueError("Seat grid size limit")
        cells = tuple(_cell_at(td, r, c) for c, td in enumerate(node.children, 1))
        labels = {cell.row_label for cell in cells if cell.state in _ORDINARY}
        if len(labels) > 1:
            raise ValueError("Mixed seat row identifiers")
        row_label = next(iter(labels), None)
        if row_label is not None:
            if row_label in logical_rows:
                raise ValueError("Repeated logical seat row")
            logical_rows.add(row_label)
        for cell in cells:
            if cell.state in counts:
                counts[cell.state] += 1
            if cell.state in _ORDINARY:
                key = (cell.row_label, cell.seat_number)
                if key in numeric_ids:
                    raise ValueError("Duplicate normalized seat number")
                numeric_ids.add(key)
        rows.append(SeatRow(r, row_label, cells))

    # Every provider seat container must map once to a direct HTML table cell.
    # Counts match the original validated parser, including documented images.
    if tuple(counts[k] for k in (SOLD, NON_SOLD_CANDIDATE, WHEELCHAIR, EMPTY)) != (
            snapshot.sold, snapshot.non_sold_candidates, snapshot.wheelchair,
            snapshot.empty_cells):
        raise ValueError("Seat layout count mismatch")
    return SeatLayout(snapshot, tuple(rows))
