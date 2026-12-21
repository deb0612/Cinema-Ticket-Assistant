"""Offline zone/row preference tests; no physical geometry assumption."""
from dataclasses import replace, FrozenInstanceError
from unittest import TestCase, main
from unittest.mock import patch

from windows.browser.vieshow_public_seat_layout import analyze_seat_layout
from windows.core.seat_preference_analyzer import (
    SEAT_PREFERENCE_VERSION, SeatPreference, analyze_seat_preference,
    ANY, EARLY_ROWS, MIDDLE_ROWS, LATE_ROWS,
    LEFT_COLUMNS, CENTER_COLUMNS, RIGHT_COLUMNS, PREFER, STRICT,
)
from windows.tests.test_vieshow_public_seat_preview import URL, seat
from windows.tests.test_vieshow_public_seat_layout import grid, GAP, EMPTY_CELL, WHEELCHAIR_CELL


def ids(placements):
    return tuple(p.cell.seat_id for p in placements)


def layout(*rows):
    return analyze_seat_layout(grid(*rows), URL)


class TestSeatPreference(TestCase):
    def setUp(self):
        # Six ordinary table columns, with a corridor in column 4.
        # All ordinary rows count in bands, including sold-out rows.
        self.layout = layout(
            seat("A01") + seat("A02", "info") + seat("A03", "info") +
            EMPTY_CELL + seat("A04", "info") + seat("A05"),
            GAP,
            seat("B01", "info") + seat("B02", "info") + seat("B03", "info") +
            EMPTY_CELL + seat("B04", "info") + WHEELCHAIR_CELL,
            seat("C01") + seat("C02") + seat("C03") + EMPTY_CELL +
            seat("C04") + seat("C05"),
        )

    def report(self, **kwargs):
        return analyze_seat_preference(self.layout, SeatPreference(**kwargs))

    def test_version(self):
        self.assertEqual(SEAT_PREFERENCE_VERSION, "1.0.0")

    def test_any_preserves_all_candidates(self):
        r = self.report()
        self.assertEqual(ids(r.preferred), ("A02", "A03", "A04", "B01", "B02", "B03", "B04"))
        self.assertEqual(r.fallback, ())
        self.assertEqual(r.excluded, ())

    def test_all_ordinary_placements_include_sold(self):
        r = self.report()
        self.assertEqual(len(r.placements), self.layout.snapshot.sold + self.layout.snapshot.non_sold_candidates)

    def test_default_group_counts(self):
        r = self.report(row_zone=MIDDLE_ROWS, column_zone=CENTER_COLUMNS)
        self.assertEqual(ids(r.preferred), ("B03",))
        self.assertEqual(len(r.preferred) + len(r.fallback) + len(r.excluded), 7)

    def test_prefer_keeps_nonmatching_as_fallback(self):
        r = self.report(column_zone=CENTER_COLUMNS, zone_mode=PREFER)
        self.assertEqual(ids(r.preferred), ("A03", "B03"))
        self.assertEqual(ids(r.fallback), ("A02", "A04", "B01", "B02", "B04"))
        self.assertEqual(ids(r.candidates), ids(r.preferred) + ids(r.fallback))

    def test_strict_excludes_nonmatching(self):
        r = self.report(column_zone=CENTER_COLUMNS, zone_mode=STRICT)
        self.assertEqual(ids(r.candidates), ("A03", "B03"))
        self.assertEqual(len(r.excluded), 5)
        self.assertEqual(r.fallback, ())

    def test_explicit_rows_are_hard_even_in_prefer_mode(self):
        r = self.report(allowed_rows=("A",), column_zone=CENTER_COLUMNS)
        self.assertEqual(ids(r.preferred), ("A03",))
        self.assertEqual(ids(r.fallback), ("A02", "A04"))
        self.assertEqual(ids(r.excluded), ("B01", "B02", "B03", "B04"))

    def test_multiple_explicit_rows(self):
        r = self.report(allowed_rows=("B", "A"))
        self.assertEqual(ids(r.candidates), ids(self.report().candidates))

    def test_known_sold_out_row_no_fallback(self):
        r = self.report(allowed_rows=("C",))
        self.assertEqual(r.candidates, ())
        self.assertEqual(len(r.excluded), 7)

    def test_unknown_requested_row_rejected(self):
        for rows in (("Z",), ("A", "Z")):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.report(allowed_rows=rows)

    def test_invalid_row_labels(self):
        for value in ("A", ["A"], ("a",), ("A1",), ("",), ("A", "A"), (1,)):
            with self.subTest(value=value), self.assertRaises(ValueError):
                SeatPreference(allowed_rows=value)

    def test_unsupported_zone_values(self):
        for kwargs in ({"row_zone":"FRONT_PHYSICAL"}, {"column_zone":"CENTER_SCREEN"},
                       {"zone_mode":"AUTOMATIC"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                SeatPreference(**kwargs)

    def test_row_bands_exclude_gap_row(self):
        r = self.report()
        groups = {p.cell.row_label:p.row_zone for p in r.placements}
        self.assertEqual(groups, {"A":EARLY_ROWS, "B":MIDDLE_ROWS, "C":LATE_ROWS})

    def test_sold_out_rows_affect_bands(self):
        r = self.report(row_zone=LATE_ROWS, zone_mode=STRICT)
        self.assertEqual(r.candidates, ())
        self.assertEqual(len(r.excluded), 7)

    def test_left_and_right_column_zones(self):
        l = self.report(column_zone=LEFT_COLUMNS, zone_mode=STRICT)
        r = self.report(column_zone=RIGHT_COLUMNS, zone_mode=STRICT)
        self.assertEqual(ids(l.candidates), ("A02", "B01", "B02"))
        self.assertEqual(ids(r.candidates), ("A04", "B04"))

    def test_two_dimensions_intersection(self):
        r = self.report(row_zone=EARLY_ROWS, column_zone=RIGHT_COLUMNS, zone_mode=STRICT)
        self.assertEqual(ids(r.candidates), ("A04",))

    def test_empty_preferred_still_has_soft_fallback(self):
        r = self.report(row_zone=LATE_ROWS)
        self.assertEqual(r.preferred, ())
        self.assertEqual(len(r.fallback), 7)

    def test_single_row_single_col_is_center(self):
        r = analyze_seat_preference(layout(GAP + seat("A01", "info") + GAP), SeatPreference())
        self.assertEqual((r.preferred[0].row_zone, r.preferred[0].column_zone),
                         (MIDDLE_ROWS, CENTER_COLUMNS))

    def test_two_slots_have_outer_bands(self):
        r = analyze_seat_preference(layout(seat("A01", "info") + seat("A02", "info"),
                                           seat("B01", "info") + seat("B02", "info")),
                                    SeatPreference())
        self.assertEqual([p.row_zone for p in r.placements],
                         [EARLY_ROWS, EARLY_ROWS, LATE_ROWS, LATE_ROWS])
        self.assertEqual([p.column_zone for p in r.placements],
                         [LEFT_COLUMNS, RIGHT_COLUMNS, LEFT_COLUMNS, RIGHT_COLUMNS])

    def test_fourteen_rows_symmetric_thirds(self):
        src = layout(*(seat(chr(ord("A")+i) + "01", "info") for i in range(14)))
        r = analyze_seat_preference(src, SeatPreference())
        bands = [p.row_zone for p in r.placements]
        self.assertEqual([bands.count(z) for z in (EARLY_ROWS,MIDDLE_ROWS,LATE_ROWS)], [5,4,5])

    def test_order_follows_dom_not_alphabet(self):
        src = layout(seat("C01","info"), seat("A01","info"), seat("B01","info"))
        r = analyze_seat_preference(src, SeatPreference())
        self.assertEqual(ids(r.placements), ("C01","A01","B01"))
        self.assertEqual([p.row_zone for p in r.placements], [EARLY_ROWS,MIDDLE_ROWS,LATE_ROWS])

    def test_sale_changes_do_not_shift_bands(self):
        a = layout(seat("A01","info") + seat("A02") + seat("A03"))
        b = layout(seat("A01") + seat("A02","info") + seat("A03"))
        ar = analyze_seat_preference(a, SeatPreference())
        br = analyze_seat_preference(b, SeatPreference())
        self.assertEqual([(p.cell.seat_id,p.column_zone) for p in ar.placements],
                         [(p.cell.seat_id,p.column_zone) for p in br.placements])

    def test_gap_preserves_column_position(self):
        src = layout(seat("A01","info") + GAP + GAP + GAP + seat("A02","info"))
        r = analyze_seat_preference(src, SeatPreference())
        self.assertEqual([p.column_zone for p in r.placements], [LEFT_COLUMNS,RIGHT_COLUMNS])

    def test_wheelchair_never_ordinary_candidate(self):
        src = layout(WHEELCHAIR_CELL + seat("A01","info") + EMPTY_CELL)
        r = analyze_seat_preference(src, SeatPreference())
        self.assertEqual(ids(r.placements), ("A01",))
        self.assertEqual(ids(r.candidates), ("A01",))

    def test_no_blue_seats_valid(self):
        r = analyze_seat_preference(layout(seat("A01")), SeatPreference())
        self.assertEqual(r.candidates, ())
        self.assertEqual(r.excluded, ())
        self.assertEqual(len(r.placements),1)

    def test_no_confirmation_flags(self):
        r = self.report()
        self.assertFalse(r.availability_confirmed)
        self.assertFalse(r.booking_ready)
        self.assertFalse(r.adjacency_confirmed)
        self.assertFalse(r.physical_geometry_confirmed)

    def test_same_snapshot_and_preference(self):
        p = SeatPreference()
        r = analyze_seat_preference(self.layout,p)
        self.assertIs(r.snapshot,self.layout.snapshot)
        self.assertIs(r.preference,p)

    def test_immutable_result(self):
        with self.assertRaises(FrozenInstanceError):
            self.report().preferred = ()

    def test_invalid_input_type(self):
        with self.assertRaises(ValueError):
            analyze_seat_preference(None, SeatPreference())
        with self.assertRaises(ValueError):
            analyze_seat_preference(self.layout, {})

    def test_count_mismatch(self):
        bad = replace(self.layout,snapshot=replace(self.layout.snapshot,non_sold_candidates=20))
        with self.assertRaises(ValueError):
            analyze_seat_preference(bad,SeatPreference())

    def test_changed_layout_version(self):
        with patch("windows.core.seat_preference_analyzer.SEAT_LAYOUT_VERSION","2.0.0"):
            with self.assertRaises(ValueError):
                self.report()


if __name__ == "__main__":
    main(verbosity=2)
