"""Offline group-window tests. None establish physical seat adjacency."""
from dataclasses import replace, FrozenInstanceError
from unittest import TestCase, main
from unittest.mock import patch

from windows.core.seat_group_analyzer import SEAT_GROUP_VERSION, analyze_seat_groups
from windows.core.seat_preference_analyzer import (
    SeatPreference, analyze_seat_preference,
    CENTER_COLUMNS, EARLY_ROWS, LATE_ROWS, STRICT,
)
from windows.tests.test_seat_preference_analyzer import layout
from windows.tests.test_vieshow_public_seat_preview import seat
from windows.tests.test_vieshow_public_seat_layout import GAP, EMPTY_CELL, WHEELCHAIR_CELL


def report(*rows, preference=None):
    return analyze_seat_preference(layout(*rows), preference or SeatPreference())


def candidate(code):
    return seat(code, "info")


def run(*codes):
    return "".join(candidate(code) for code in codes)


def group_ids(groups):
    return tuple(g.seat_ids for g in groups)


class TestSeatGroups(TestCase):
    def setUp(self):
        self.source = report(run("A01","A02","A03","A04"))

    def test_version(self):
        self.assertEqual(SEAT_GROUP_VERSION, "1.0.0")

    def test_two_ticket_windows_may_overlap(self):
        r = analyze_seat_groups(self.source, 2)
        self.assertEqual(group_ids(r.groups), (("A01","A02"),("A02","A03"),("A03","A04")))
        self.assertTrue(r.candidate_windows_may_overlap)
        self.assertEqual(r.count, 3)

    def test_three_tickets(self):
        r = analyze_seat_groups(self.source, 3)
        self.assertEqual(group_ids(r.groups), (("A01","A02","A03"),("A02","A03","A04")))

    def test_four_tickets(self):
        r = analyze_seat_groups(self.source, 4)
        self.assertEqual(group_ids(r.groups), (("A01","A02","A03","A04"),))

    def test_one_ticket(self):
        r = analyze_seat_groups(self.source, 1)
        self.assertEqual(group_ids(r.groups), (("A01",),("A02",),("A03",),("A04",)))
        self.assertFalse(r.adjacency_confirmed)

    def test_short_run(self):
        self.assertEqual(analyze_seat_groups(report(run("A01","A02")), 3).groups, ())

    def test_sold_breaks_run(self):
        r = analyze_seat_groups(report(candidate("A01") + seat("A02") + candidate("A03")), 2)
        self.assertEqual(r.groups, ())

    def test_empty_gap_breaks_even_consecutive_numbers(self):
        r = analyze_seat_groups(report(candidate("A01") + EMPTY_CELL + candidate("A02")), 2)
        self.assertEqual(r.groups, ())

    def test_structural_gap_breaks(self):
        r = analyze_seat_groups(report(candidate("A01") + GAP + candidate("A02")), 2)
        self.assertEqual(r.groups, ())

    def test_wheelchair_breaks(self):
        r = analyze_seat_groups(report(candidate("A01") + WHEELCHAIR_CELL + candidate("A02")), 2)
        self.assertEqual(r.groups, ())

    def test_number_gap_breaks_even_consecutive_columns(self):
        r = analyze_seat_groups(report(run("A01","A03","A04")), 2)
        self.assertEqual(group_ids(r.groups), (("A03","A04"),))

    def test_row_boundary_breaks(self):
        r = analyze_seat_groups(report(run("A02","A03"), run("B04","B05")), 3)
        self.assertEqual(r.groups, ())

    def test_descending_seat_numbers(self):
        r = analyze_seat_groups(report(run("A10","A09","A08")), 3)
        self.assertEqual(group_ids(r.groups), (("A10","A09","A08"),))

    def test_row_multiletter_and_numeric_padding(self):
        r = analyze_seat_groups(report(run("AA099","AA100","AA101")), 3)
        self.assertEqual(group_ids(r.groups), (("AA099","AA100","AA101"),))
        self.assertEqual(r.groups[0].row_label, "AA")

    def test_two_runs_separated_by_gap(self):
        r = analyze_seat_groups(report(run("A01","A02") + EMPTY_CELL + run("A03","A04","A05")), 2)
        self.assertEqual(group_ids(r.groups), (("A01","A02"),("A03","A04"),("A04","A05")))

    def test_reversed_disjoint_runs(self):
        r = analyze_seat_groups(report(run("A02","A01") + GAP + run("A03","A04")), 2)
        self.assertEqual(group_ids(r.groups), (("A02","A01"),("A03","A04")))

    def test_strict_zone_breaks_or_excludes(self):
        p = SeatPreference(column_zone=CENTER_COLUMNS,zone_mode=STRICT)
        r = analyze_seat_groups(report(run("A01","A02","A03","A04","A05","A06"), preference=p), 2)
        self.assertEqual(group_ids(r.groups), (("A03","A04"),))
        self.assertEqual(r.fallback_groups, ())

    def test_soft_preference_group_priorities(self):
        p = SeatPreference(column_zone=CENTER_COLUMNS)
        r = analyze_seat_groups(report(run("A01","A02","A03","A04","A05","A06"), preference=p), 2)
        self.assertEqual(group_ids(r.preferred_groups), (("A03","A04"),))
        self.assertEqual(group_ids(r.fallback_groups), (("A02","A03"),("A04","A05"),("A01","A02"),("A05","A06")))
        self.assertEqual([g.preferred_count for g in r.fallback_groups], [1,1,0,0])

    def test_preference_never_expands_explicit_row(self):
        p = SeatPreference(allowed_rows=("A",),row_zone=LATE_ROWS)
        r = analyze_seat_groups(report(run("A01","A02"), run("B03","B04"), preference=p), 2)
        self.assertEqual(r.preferred_groups, ())
        self.assertEqual(group_ids(r.fallback_groups), (("A01","A02"),))

    def test_strict_row_zone(self):
        p = SeatPreference(row_zone=EARLY_ROWS,zone_mode=STRICT)
        r = analyze_seat_groups(report(run("A01","A02"), run("B03","B04"), preference=p), 2)
        self.assertEqual(group_ids(r.groups), (("A01","A02"),))

    def test_all_sold_empty_report(self):
        r = analyze_seat_groups(report(seat("A01") + seat("A02")), 2)
        self.assertEqual(r.count, 0)

    def test_single_column_rows_not_adjacent(self):
        r = analyze_seat_groups(report(candidate("A01"), candidate("B02")), 2)
        self.assertEqual(r.groups, ())

    def test_no_confirmation_at_group_and_report_levels(self):
        r = analyze_seat_groups(self.source, 2)
        self.assertFalse(r.physical_geometry_confirmed)
        for obj in (r, r.groups[0]):
            self.assertFalse(obj.adjacency_confirmed)
            self.assertFalse(obj.availability_confirmed)
            self.assertFalse(obj.booking_ready)

    def test_original_snapshot_and_preference_preserved(self):
        r = analyze_seat_groups(self.source, 2)
        self.assertIs(r.snapshot, self.source.snapshot)
        self.assertIs(r.preference, self.source.preference)

    def test_group_metadata(self):
        g = analyze_seat_groups(self.source, 3).groups[0]
        self.assertEqual((g.ticket_count,g.grid_row,g.row_label,g.preferred_count), (3,1,"A",3))
        self.assertTrue(g.all_preferred)

    def test_immutable(self):
        with self.assertRaises(FrozenInstanceError):
            analyze_seat_groups(self.source, 2).groups[0].preferred_count = 0

    def test_invalid_ticket_count(self):
        for count in (0,5,-1,True,2.0,"2",None):
            with self.subTest(count=count), self.assertRaises(ValueError):
                analyze_seat_groups(self.source,count)

    def test_wrong_report_type(self):
        with self.assertRaises(ValueError):
            analyze_seat_groups(None,2)

    def test_changed_preference_version(self):
        with patch("windows.core.seat_group_analyzer.SEAT_PREFERENCE_VERSION","2.0.0"):
            with self.assertRaises(ValueError):
                analyze_seat_groups(self.source,2)

    def test_duplicate_preference_item(self):
        malformed = replace(self.source,preferred=self.source.preferred + self.source.preferred[:1])
        with self.assertRaises(ValueError):
            analyze_seat_groups(malformed,2)

    def test_overlapping_partition(self):
        malformed = replace(self.source,excluded=self.source.preferred[:1])
        with self.assertRaises(ValueError):
            analyze_seat_groups(malformed,2)

    def test_missing_partition(self):
        malformed = replace(self.source,preferred=self.source.preferred[:-1])
        with self.assertRaises(ValueError):
            analyze_seat_groups(malformed,2)

    def test_conflicting_seat_code(self):
        a = self.source.placements[0]
        invalid = replace(a,cell=replace(a.cell,seat_number=100))
        malformed = replace(self.source,placements=(invalid,)+self.source.placements[1:])
        with self.assertRaises(ValueError):
            analyze_seat_groups(malformed,2)

    def test_reordered_grid_rejected(self):
        malformed = replace(self.source,placements=self.source.placements[::-1])
        with self.assertRaises(ValueError):
            analyze_seat_groups(malformed,2)

    def test_malformed_snapshot_counts(self):
        malformed = replace(self.source,snapshot=replace(self.source.snapshot,non_sold_candidates=40))
        with self.assertRaises(ValueError):
            analyze_seat_groups(malformed,2)

    def test_inconsistent_preference_partition(self):
        p = SeatPreference(allowed_rows=("A",),column_zone=CENTER_COLUMNS,zone_mode=STRICT)
        src = report(run("A01","A02","A03","A04","A05","A06"), preference=p)
        malformed = replace(src,preferred=src.preferred+src.excluded,excluded=())
        with self.assertRaises(ValueError):
            analyze_seat_groups(malformed,2)

    def test_group_count_not_disjoint_capacity(self):
        r = analyze_seat_groups(self.source, 2)
        self.assertEqual(r.count, 3)
        self.assertTrue(set(r.groups[0].seat_ids) & set(r.groups[1].seat_ids))

    def test_sold_in_candidate_partition_rejected(self):
        src = report(seat("A01") + run("A02","A03"))
        malformed = replace(src,preferred=src.preferred+src.placements[:1])
        with self.assertRaises(ValueError):
            analyze_seat_groups(malformed,2)


if __name__ == "__main__":
    main(verbosity=2)
