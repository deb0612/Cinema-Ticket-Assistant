"""Read-only candidate windows for 1-4 tickets, using public table evidence.

Consecutive numeric identifiers, identical row identity and consecutive
HTML grid columns are all necessary. A sold or excluded seat, gap,
wheelchair, unknown cell or row boundary breaks a run. Neither rendered
geometry, physical adjacency nor availability is confirmed. Windows may
overlap; their count is not a count of independently purchasable groups.
"""
from dataclasses import dataclass
import re

from windows.browser.vieshow_public_seat_layout import (
    SeatCell, SOLD, NON_SOLD_CANDIDATE,
)
from windows.browser.vieshow_public_seat_preview import PreviewSnapshot
from windows.core.seat_preference_analyzer import (
    SEAT_PREFERENCE_VERSION, SeatPlacement, SeatPreference, SeatPreferenceReport,
    ANY, PREFER, STRICT, EARLY_ROWS, MIDDLE_ROWS, LATE_ROWS,
    LEFT_COLUMNS, CENTER_COLUMNS, RIGHT_COLUMNS,
)

SEAT_GROUP_VERSION = "1.0.0"
_SEAT_CODE = re.compile(r"([A-Z]{1,3})([0-9]{1,4})\Z", re.ASCII)
_ROW_ZONES = (EARLY_ROWS, MIDDLE_ROWS, LATE_ROWS)
_COLUMN_ZONES = (LEFT_COLUMNS, CENTER_COLUMNS, RIGHT_COLUMNS)


@dataclass(frozen=True)
class SeatGroup:
    placements: tuple[SeatPlacement, ...]
    preferred_count: int

    @property
    def seat_ids(self):
        return tuple(item.cell.seat_id for item in self.placements)

    @property
    def row_label(self):
        return self.placements[0].cell.row_label

    @property
    def grid_row(self):
        return self.placements[0].cell.grid_row

    @property
    def ticket_count(self):
        return len(self.placements)

    @property
    def all_preferred(self):
        return self.preferred_count == self.ticket_count

    @property
    def adjacency_confirmed(self):
        return False

    @property
    def availability_confirmed(self):
        return False

    @property
    def booking_ready(self):
        return False


@dataclass(frozen=True)
class SeatGroupReport:
    snapshot: PreviewSnapshot
    preference: SeatPreference
    ticket_count: int
    preferred_groups: tuple[SeatGroup, ...]
    fallback_groups: tuple[SeatGroup, ...]

    @property
    def groups(self):
        return self.preferred_groups + self.fallback_groups

    @property
    def count(self):
        return len(self.preferred_groups) + len(self.fallback_groups)

    @property
    def candidate_windows_may_overlap(self):
        return True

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


def _validate_report(report):
    """Reject malformed/modified reports and invalid preference partitions."""
    if (not isinstance(report, SeatPreferenceReport)
            or not isinstance(report.snapshot, PreviewSnapshot)
            or not isinstance(report.preference, SeatPreference)
            or not isinstance(report.placements, tuple)
            or not report.placements
            or not all(isinstance(items, tuple) for items in
                       (report.preferred, report.fallback, report.excluded))):
        raise ValueError("A validated seat preference report is required")
    prev = (0, 0)
    identifiers = set()
    logical_rows = {}
    physical_rows = {}
    source = set()
    sold = 0
    for item in report.placements:
        if not isinstance(item, SeatPlacement) or not isinstance(item.cell, SeatCell):
            raise ValueError("Invalid seat placement")
        cell = item.cell
        if (cell.state not in (SOLD, NON_SOLD_CANDIDATE)
                or item.row_zone not in _ROW_ZONES or item.column_zone not in _COLUMN_ZONES
                or type(cell.grid_row) is not int or cell.grid_row < 1
                or type(cell.grid_column) is not int or cell.grid_column < 1
                or type(cell.seat_number) is not int or cell.seat_number < 1
                or not isinstance(cell.seat_id, str)):
            raise ValueError("Invalid ordinary seat data")
        match = _SEAT_CODE.fullmatch(cell.seat_id)
        if (match is None or match.group(1) != cell.row_label
                or int(match.group(2)) != cell.seat_number):
            raise ValueError("Conflicting seat identifier")
        coord = (cell.grid_row, cell.grid_column)
        identity = (cell.row_label, cell.seat_number)
        if coord <= prev or identity in identifiers:
            raise ValueError("Duplicate or reordered seat positions")
        if (logical_rows.setdefault(cell.row_label, cell.grid_row) != cell.grid_row
                or physical_rows.setdefault(cell.grid_row, cell.row_label) != cell.row_label):
            raise ValueError("Ambiguous row binding")
        identifiers.add(identity)
        prev = coord
        if cell.state == SOLD:
            sold += 1
        else:
            source.add(item)
    if sold != report.snapshot.sold or len(source) != report.snapshot.non_sold_candidates:
        raise ValueError("Preference snapshot count mismatch")
    if set(report.preference.allowed_rows) - set(logical_rows):
        raise ValueError("Unknown allowed row")

    sets = []
    for items in (report.preferred, report.fallback, report.excluded):
        if any(not isinstance(item, SeatPlacement) or not isinstance(item.cell, SeatCell)
               for item in items):
            raise ValueError("Invalid preference partition")
        try:
            keys = set(items)
        except TypeError as exc:
            raise ValueError("Invalid preference partition") from exc
        if len(keys) != len(items) or not keys <= source:
            raise ValueError("Duplicate or noncandidate preference partition")
        sets.append(keys)
    preferred, fallback, excluded = sets
    if (preferred & fallback or preferred & excluded or fallback & excluded
            or preferred | fallback | excluded != source):
        raise ValueError("Incomplete or overlapping preference partition")

    p = report.preference
    for item in source:
        allowed = not p.allowed_rows or item.cell.row_label in p.allowed_rows
        matches = ((p.row_zone == ANY or p.row_zone == item.row_zone)
                   and (p.column_zone == ANY or p.column_zone == item.column_zone))
        expected = (preferred if allowed and matches else
                    fallback if allowed and p.zone_mode == PREFER else excluded)
        if item not in expected:
            raise ValueError("Preference partition contradicts requested restrictions")
    return preferred, fallback


def analyze_seat_groups(report, ticket_count):
    """Enumerate overlapping table/number-consecutive candidate windows.

    A 1-ticket request returns individual unconfirmed candidate windows.
    For 2-4 tickets, only a same-row run with consecutive table slots AND
    consistent numeric order (+1 or -1) can produce a candidate window.
    Strict exclusions remain excluded; any soft fallback in a window
    makes that window a fallback. Within fallback windows, more preferred
    seats rank first, with stable original table order for ties.

    The source identity and freshness must still be checked independently
    by the caller before presenting live information. Never books seats.
    """
    if SEAT_PREFERENCE_VERSION != "1.0.0":
        raise ValueError("Unsupported seat preference analyzer version")
    if type(ticket_count) is not int or not 1 <= ticket_count <= 4:
        raise ValueError("Ticket count must be an integer from 1 to 4")
    preferred, fallback = _validate_report(report)
    eligible = preferred | fallback
    preferred_groups = []
    fallback_groups = []
    run = []
    direction = None

    for item in report.placements:
        cell = item.cell
        if item not in eligible:
            run.clear()
            direction = None
            continue
        if run:
            last = run[-1].cell
            delta = cell.seat_number - last.seat_number
            joins = (cell.grid_row == last.grid_row and cell.row_label == last.row_label
                     and cell.grid_column == last.grid_column + 1 and abs(delta) == 1
                     and (direction is None or direction == delta))
            if not joins:
                run.clear()
                direction = None
            else:
                direction = delta

        run.append(item)
        if len(run) > ticket_count:
            del run[0]
        if len(run) == ticket_count:
            # A size-1 window has no direction constraint across windows.
            group = SeatGroup(tuple(run), sum(x in preferred for x in run))
            (preferred_groups if group.all_preferred else fallback_groups).append(group)
        if ticket_count == 1:
            run.clear()
            direction = None

    fallback_groups.sort(key=lambda group: -group.preferred_count)
    return SeatGroupReport(report.snapshot, report.preference, ticket_count,
                           tuple(preferred_groups), tuple(fallback_groups))
