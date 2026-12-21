"""Synthetic offline table fixtures; physical layout is not independently verified."""
from dataclasses import FrozenInstanceError
import unittest
from unittest.mock import patch

from windows.browser.vieshow_public_seat_layout import (
    SEAT_LAYOUT_VERSION, analyze_seat_layout,
    SOLD, NON_SOLD_CANDIDATE, WHEELCHAIR, EMPTY, STRUCTURAL_CELL,
)
from windows.browser.vieshow_public_seat_preview import parse_preview
from windows.tests.test_vieshow_public_seat_preview import URL, fixture, image, seat

GAP = '<td>&nbsp;</td>'
EMPTY_CELL = image("images/null.png")
WHEELCHAIR_CELL = image("images/wheelchair_available.png")


def grid(*rows):
    return fixture('</tr><tr>'.join(rows))


class TestSeatLayout(unittest.TestCase):
    def setUp(self):
        self.html = grid(
            seat("A03") + seat("A04", "info") + EMPTY_CELL +
            seat("A05", "info") + WHEELCHAIR_CELL,
            GAP + GAP,
            seat("B01", "info") + GAP + seat("B02"),
        )
        self.layout = analyze_seat_layout(self.html, URL)

    def test_version(self):
        self.assertEqual(SEAT_LAYOUT_VERSION, "1.0.0")

    def test_snapshot_unchanged(self):
        self.assertEqual(self.layout.snapshot, parse_preview(self.html, URL))

    def test_counts_and_slots(self):
        s = self.layout.snapshot
        self.assertEqual((s.sold, s.non_sold_candidates, s.wheelchair, s.empty_cells),
                         (2, 3, 1, 1))
        self.assertEqual(len(self.layout.ordinary_seats), 5)
        self.assertEqual(self.layout.total_grid_slots, 10)
        self.assertEqual(self.layout.structural_cells, 3)

    def test_exact_candidate_ids_and_order(self):
        self.assertEqual([s.seat_id for s in self.layout.candidates],
                         ["A04", "A05", "B01"])

    def test_row_label_and_seat_number(self):
        s = self.layout.candidates[0]
        self.assertEqual((s.row_label, s.seat_number, s.state),
                         ("A", 4, NON_SOLD_CANDIDATE))

    def test_table_coordinates_preserve_aisle(self):
        a, b, c = self.layout.candidates
        self.assertEqual([(s.grid_row, s.grid_column) for s in (a, b, c)],
                         [(1, 2), (1, 4), (3, 1)])

    def test_blank_row_preserved(self):
        self.assertEqual([r.grid_row for r in self.layout.rows], [1, 2, 3])
        self.assertEqual([r.row_label for r in self.layout.rows], ["A", None, "B"])
        self.assertEqual([c.state for c in self.layout.rows[1].cells],
                         [STRUCTURAL_CELL, STRUCTURAL_CELL])

    def test_empty_is_not_ordinary_seat(self):
        slot = self.layout.rows[0].cells[2]
        self.assertEqual(slot.state, EMPTY)
        self.assertIsNone(slot.seat_id)
        self.assertIsNone(slot.seat_number)

    def test_wheelchair_is_not_ordinary_candidate(self):
        slot = self.layout.rows[0].cells[4]
        self.assertEqual(slot.state, WHEELCHAIR)
        self.assertIsNone(slot.seat_id)
        self.assertIsNone(slot.row_label)
        self.assertNotIn(slot, self.layout.candidates)

    def test_sold(self):
        self.assertEqual(self.layout.rows[0].cells[0].state, SOLD)

    def test_no_candidates_is_valid(self):
        result = analyze_seat_layout(grid(seat("A01") + seat("A02")), URL)
        self.assertEqual(result.candidates, ())
        self.assertEqual(result.snapshot.sold, 2)

    def test_no_booking_or_geometry_claim(self):
        self.assertFalse(self.layout.availability_confirmed)
        self.assertFalse(self.layout.booking_ready)
        self.assertFalse(self.layout.adjacency_confirmed)
        self.assertFalse(self.layout.physical_geometry_confirmed)

    def test_layout_is_immutable(self):
        with self.assertRaises(FrozenInstanceError):
            self.layout.candidates[0].seat_number = 9

    def test_numeric_order_is_not_imposed(self):
        result = analyze_seat_layout(grid(seat("A05", "info") + seat("A04", "info")), URL)
        self.assertEqual([s.seat_id for s in result.candidates], ["A05", "A04"])
        self.assertEqual([s.grid_column for s in result.candidates], [1, 2])

    def test_multiletter_row_identifier(self):
        result = analyze_seat_layout(grid(seat("AA105", "info")), URL)
        self.assertEqual(result.rows[0].row_label, "AA")
        self.assertEqual(result.candidates[0].seat_number, 105)

    def test_td_wrapper_supported(self):
        html = grid(seat("A01", "info").replace('<td>', '<td><section>').replace(
            '</td>', '</section></td>'))
        self.assertEqual(analyze_seat_layout(html, URL).candidates[0].grid_column, 1)

    def test_th_is_structural(self):
        result = analyze_seat_layout(grid('<th>A</th>' + seat("A01", "info")), URL)
        self.assertEqual(result.rows[0].cells[0].state, STRUCTURAL_CELL)
        self.assertEqual(result.candidates[0].grid_column, 2)

    def test_mixed_row_identifiers_rejected(self):
        with self.assertRaises(ValueError):
            analyze_seat_layout(grid(seat("A01") + seat("B01")), URL)

    def test_repeated_row_identifier_rejected(self):
        with self.assertRaises(ValueError):
            analyze_seat_layout(grid(seat("A01"), seat("A02")), URL)

    def test_normalized_duplicate_rejected(self):
        with self.assertRaises(ValueError):
            analyze_seat_layout(grid(seat("A01") + seat("A1")), URL)

    def test_exact_duplicate_rejected(self):
        with self.assertRaises(ValueError):
            analyze_seat_layout(grid(seat("A01") + seat("A01")), URL)

    def test_zero_seat_number_rejected(self):
        with self.assertRaises(ValueError):
            analyze_seat_layout(grid(seat("A00")), URL)

    def test_colspan_rejected(self):
        with self.assertRaises(ValueError):
            analyze_seat_layout(grid(seat("A01") + '<td colspan="2"></td>'), URL)

    def test_rowspan_rejected(self):
        with self.assertRaises(ValueError):
            analyze_seat_layout(grid(seat("A01").replace('<td>', '<td rowspan="2">')), URL)

    def test_seat_outside_td_rejected(self):
        with self.assertRaises(ValueError):
            analyze_seat_layout(grid(seat("A01").replace("<td>", "").replace("</td>", "")), URL)

    def test_two_seats_in_one_cell_rejected(self):
        html = grid((seat("A01") + seat("A02")).replace("</td><td>", ""))
        with self.assertRaises(ValueError):
            analyze_seat_layout(html, URL)

    def test_nested_table_rejected(self):
        with self.assertRaises(ValueError):
            analyze_seat_layout(grid(seat("A01") + '<td><table><tr><td></td></tr></table></td>'), URL)

    def test_unknown_style_rejected(self):
        with self.assertRaises(ValueError):
            analyze_seat_layout(grid(seat("A01", "success")), URL)

    def test_unknown_image_rejected(self):
        with self.assertRaises(ValueError):
            analyze_seat_layout(grid(seat("A01") + image("images/unknown.png")), URL)

    def test_unclassified_orphan_outside_rows_rejected(self):
        orphan = seat("B01").replace("<td>", "").replace("</td>", "")
        html = grid(seat("A01")).replace("</table>", orphan + "</table>")
        with self.assertRaises(ValueError):
            analyze_seat_layout(html, URL)

    def test_explicitly_hidden_cell_rejected(self):
        for marker in ("hidden", 'style="width:20px; display: none !important;"'):
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                analyze_seat_layout(grid(seat("A01").replace("<td>", "<td " + marker + ">")), URL)

    def test_hidden_row_rejected(self):
        with self.assertRaises(ValueError):
            analyze_seat_layout(grid(seat("A01")).replace("<tr>", "<tr hidden>"), URL)

    def test_hidden_seat_content_rejected(self):
        with self.assertRaises(ValueError):
            analyze_seat_layout(grid(seat("A01").replace('class="label', 'hidden class="label')), URL)

    def test_wrong_preview_url_rejected(self):
        with self.assertRaises(ValueError):
            analyze_seat_layout(self.html, URL.replace("SessionSeats.aspx", "SelectSeats"))

    def test_changed_parser_version_rejected(self):
        with patch("windows.browser.vieshow_public_seat_layout.PREVIEW_PARSER_VERSION", "2.0.0"):
            with self.assertRaises(ValueError):
                analyze_seat_layout(self.html, URL)

    def test_grid_size_limit(self):
        with patch("windows.browser.vieshow_public_seat_layout.MAX_GRID_SLOTS", 2):
            with self.assertRaises(ValueError):
                analyze_seat_layout(self.html, URL)

    def test_count_mismatch_fails_closed(self):
        html = grid(seat("A01")).replace("</table>",
            '<caption>' + EMPTY_CELL.replace("<td>", "").replace("</td>", "") +
            '</caption></table>')
        with self.assertRaises(ValueError):
            analyze_seat_layout(html, URL)


if __name__ == "__main__":
    unittest.main(verbosity=2)
