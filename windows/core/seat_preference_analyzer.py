"""Offline filtering/ranking of unconfirmed public seat candidates.

Zones are relative HTML table positions, not verified hall geometry. Row
bands use the order of all occupied logical table rows (including sold-out
rows); column bands use the extent of ALL ordinary seats, including sold
ones. Empty slots and wheelchair positions are never ordinary candidates.
No network, booking, GUI, adjacency decision or task state changes.
"""
from dataclasses import dataclass
import re

from windows.browser.vieshow_public_seat_layout import (
    SEAT_LAYOUT_VERSION, SeatCell, SeatLayout, SOLD, NON_SOLD_CANDIDATE,
)
from windows.browser.vieshow_public_seat_preview import PreviewSnapshot

SEAT_PREFERENCE_VERSION = "1.0.0"

ANY = "ANY"
EARLY_ROWS = "EARLY_ROWS"
MIDDLE_ROWS = "MIDDLE_ROWS"
LATE_ROWS = "LATE_ROWS"
LEFT_COLUMNS = "LEFT_COLUMNS"
CENTER_COLUMNS = "CENTER_COLUMNS"
RIGHT_COLUMNS = "RIGHT_COLUMNS"

PREFER = "PREFER"
STRICT = "STRICT"

_ROW_ZONES = (EARLY_ROWS, MIDDLE_ROWS, LATE_ROWS)
_COLUMN_ZONES = (LEFT_COLUMNS, CENTER_COLUMNS, RIGHT_COLUMNS)
_ROW_LABEL = re.compile(r"[A-Z]{1,3}\Z", re.ASCII)


@dataclass(frozen=True)
class SeatPreference:
    # Explicit row identifiers are always a hard restriction. An empty tuple
    # means all rows. No silent fallback is permitted outside this set.
    allowed_rows: tuple[str, ...] = ()
    row_zone: str = ANY
    column_zone: str = ANY
    zone_mode: str = PREFER

    def __post_init__(self):
        if (not isinstance(self.allowed_rows, tuple)
                or len(self.allowed_rows) > 1000
                or any(not isinstance(x, str) or not _ROW_LABEL.fullmatch(x)
                       for x in self.allowed_rows)
                or len(set(self.allowed_rows)) != len(self.allowed_rows)):
            raise ValueError("Invalid allowed seat rows")
        if self.row_zone not in (ANY,) + _ROW_ZONES:
            raise ValueError("Invalid row zone")
        if self.column_zone not in (ANY,) + _COLUMN_ZONES:
            raise ValueError("Invalid column zone")
        if self.zone_mode not in (PREFER, STRICT):
            raise ValueError("Invalid zone mode")


@dataclass(frozen=True)
class SeatPlacement:
    cell: SeatCell
    row_zone: str
    column_zone: str


@dataclass(frozen=True)
class SeatPreferenceReport:
    snapshot: PreviewSnapshot
    preference: SeatPreference
    # Every ordinary seat placement, including SOLD, for diagnostic display.
    placements: tuple[SeatPlacement, ...]
    # Only unconfirmed NON_SOLD_CANDIDATE placements in these two groups.
    preferred: tuple[SeatPlacement, ...]
    fallback: tuple[SeatPlacement, ...]
    excluded: tuple[SeatPlacement, ...]

    @property
    def candidates(self):
        # Preferred candidates first, then optional fallback, each preserving
        # original DOM order. This is not a purchasing or adjacency decision.
        return self.preferred + self.fallback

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


def _third(position, count, zones):
    """Classify a zero-based position using the center of each discrete slot.

    Symmetric outer bands: 14 rows yield 5, 4, 5. For a single slot return
    the middle band; for two slots the first and last bands, not the middle.
    """
    if not 0 <= position < count:
        raise ValueError("Invalid table zone coordinate")
    return zones[((2 * position + 1) * 3) // (2 * count)]


def analyze_seat_preference(layout, preference):
    """Evaluate one validated v1.0.0 layout without doing any I/O.

    The caller remains responsible for independent screening identity and
    snapshot freshness before using results. Do not treat a candidate or
    a table zone as a verified purchasable, physical or adjacent seat.
    """
    if SEAT_LAYOUT_VERSION != "1.0.0":
        raise ValueError("Unsupported seat layout analyzer version")
    if not isinstance(layout, SeatLayout) or not isinstance(preference, SeatPreference):
        raise ValueError("A validated seat layout and preference are required")
    snapshot = layout.snapshot
    if not isinstance(snapshot, PreviewSnapshot):
        raise ValueError("Invalid source snapshot")

    ordinary = layout.ordinary_seats
    if (not ordinary or len(ordinary) != snapshot.sold + snapshot.non_sold_candidates
            or len(layout.candidates) != snapshot.non_sold_candidates):
        raise ValueError("Invalid ordinary seat counts")

    # The geometry depends on all ordinary seats, never on whether they
    # are currently sold or blue. Gap-only rows do not distort row bands.
    row_names = tuple(row.row_label for row in layout.rows if row.row_label is not None)
    if (not row_names or len(set(row_names)) != len(row_names)
            or any(not isinstance(name, str) or not _ROW_LABEL.fullmatch(name)
                   for name in row_names)):
        raise ValueError("Invalid logical seat rows")
    if set(preference.allowed_rows) - set(row_names):
        raise ValueError("Requested row does not exist in the layout")
    rows = {label: pos for pos, label in enumerate(row_names)}

    if any(cell.row_label not in rows or type(cell.grid_column) is not int
           or cell.grid_column < 1 for cell in ordinary):
        raise ValueError("Invalid ordinary seat placement")
    first_col = min(cell.grid_column for cell in ordinary)
    last_col = max(cell.grid_column for cell in ordinary)
    width = last_col - first_col + 1

    all_placements = []
    preferred = []
    fallback = []
    excluded = []
    for cell in ordinary:
        placement = SeatPlacement(
            cell,
            _third(rows[cell.row_label], len(rows), _ROW_ZONES),
            _third(cell.grid_column - first_col, width, _COLUMN_ZONES),
        )
        all_placements.append(placement)
        if cell.state == SOLD:
            continue
        if cell.state != NON_SOLD_CANDIDATE:
            raise ValueError("Unexpected ordinary seat state")
        if preference.allowed_rows and cell.row_label not in preference.allowed_rows:
            excluded.append(placement)
            continue
        zone_matches = (
            (preference.row_zone == ANY or preference.row_zone == placement.row_zone)
            and (preference.column_zone == ANY
                 or preference.column_zone == placement.column_zone)
        )
        if zone_matches:
            preferred.append(placement)
        elif preference.zone_mode == PREFER:
            fallback.append(placement)
        else:
            excluded.append(placement)

    if len(preferred) + len(fallback) + len(excluded) != snapshot.non_sold_candidates:
        raise ValueError("Candidate classification count mismatch")
    return SeatPreferenceReport(snapshot, preference, tuple(all_placements),
                                tuple(preferred), tuple(fallback), tuple(excluded))
