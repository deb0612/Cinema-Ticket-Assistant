import unittest
from pathlib import Path

from windows.cinemas.showtimes_html_parser import (
    parse_showtimes_html
)

from windows.core.seat_model import (
    SeatStatus,
    SeatMapStatus,
    SeatSource
)


class TestShowtimesHTMLParser(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        cls.html = Path(
            "windows/tests/fixtures/showtimes_seats.html"
        ).read_text(encoding="utf-8-sig")

    def parse(self, html=None, session_id="TEST_ONLY"):

        return parse_showtimes_html(
            self.html if html is None else html,
            session_id=session_id
        )

    def assert_invalid(self, html):

        result = self.parse(html)

        self.assertFalse(result.is_ready)
        self.assertEqual(result.status, SeatMapStatus.ERROR)
        self.assertEqual(result.available_count, 0)
        self.assertEqual(result.seats, [])

    def test_01_valid_html(self):

        self.assertTrue(self.parse().is_ready)

    def test_02_correct_source(self):

        self.assertEqual(
            self.parse().source,
            SeatSource.SHOWTIMES
        )

    def test_03_total_seats(self):

        self.assertEqual(self.parse().total_seats, 15)

    def test_04_available_seats(self):

        self.assertEqual(self.parse().available_count, 11)

    def test_05_empty_html(self):

        self.assert_invalid("")

    def test_06_missing_container(self):

        self.assert_invalid("<html><body></body></html>")

    def test_07_empty_container(self):

        self.assert_invalid(
            '<div class="relative mx-auto"></div>'
        )

    def test_08_multiple_containers(self):

        self.assert_invalid(self.html + self.html)

    def test_09_incomplete_html(self):

        self.assert_invalid(
            self.html.split("</button>", 1)[0]
        )

    def test_10_missing_session_id(self):

        result = self.parse(session_id="")

        self.assertFalse(result.is_ready)
        self.assertEqual(result.status, SeatMapStatus.ERROR)
        self.assertEqual(result.available_count, 0)

    def test_11_blank_session_id(self):

        result = self.parse(session_id="   ")

        self.assertFalse(result.is_ready)

    def test_12_duplicate_seat_id(self):

        html = self.html.replace(
            "\u5ea7\u4f4d 3\u63925\u865f",
            "\u5ea7\u4f4d 3\u63924\u865f",
            1
        )

        self.assertNotEqual(html, self.html)
        self.assert_invalid(html)

    def test_13_duplicate_position(self):

        html = self.html.replace(
            "left: 216px",
            "left: 180px",
            1
        )

        self.assertNotEqual(html, self.html)
        self.assert_invalid(html)

    def test_14_invalid_geometry(self):

        html = self.html.replace(
            "width: 32px",
            "width: 0px",
            1
        )

        self.assertNotEqual(html, self.html)
        self.assert_invalid(html)

    def test_15_overlapping_seats(self):

        html = self.html.replace(
            "left: 216px",
            "left: 190px",
            1
        )

        self.assertNotEqual(html, self.html)
        self.assert_invalid(html)

    def test_16_unknown_seat_excluded(self):

        result = self.parse()
        seat = result.get_seat("R3-S2")

        self.assertEqual(seat.status, SeatStatus.UNKNOWN)
        self.assertFalse(seat.is_available)
        self.assertNotIn(seat, result.available_seats)

    def test_17_selected_seat_excluded(self):

        result = self.parse()
        seat = result.get_seat("R2-S2")

        self.assertEqual(seat.status, SeatStatus.SELECTED)
        self.assertNotIn(seat, result.available_seats)

    def test_18_disabled_seat_excluded(self):

        result = self.parse()
        seat = result.get_seat("R2-S5")

        self.assertEqual(seat.status, SeatStatus.DISABLED)
        self.assertNotIn(seat, result.available_seats)

    def test_19_occupied_seat_excluded(self):

        result = self.parse()
        seat = result.get_seat("R1-S3")

        self.assertEqual(seat.status, SeatStatus.OCCUPIED)
        self.assertNotIn(seat, result.available_seats)

    def test_20_all_seats_have_positions(self):

        result = self.parse()

        self.assertTrue(result.seats)
        self.assertTrue(
            all(s.has_position for s in result.seats)
        )

    def test_21_correct_sorting(self):

        result = self.parse()

        actual = [s.seat_id for s in result.seats]

        expected = [
            f"R{row}-S{number}"
            for row in range(1, 4)
            for number in range(1, 6)
        ]

        self.assertEqual(actual, expected)

    def test_22_same_section(self):

        result = self.parse()

        self.assertEqual(
            result.get_seat("R1-S1").section_id,
            result.get_seat("R1-S2").section_id
        )

    def test_23_aisle_separation(self):

        result = self.parse()

        self.assertNotEqual(
            result.get_seat("R1-S3").section_id,
            result.get_seat("R1-S4").section_id
        )

    def test_24_single_ticket_candidates(self):

        result = self.parse()

        self.assertEqual(len(result.available_seats), 11)

        self.assertTrue(
            all(
                seat.status == SeatStatus.AVAILABLE
                and seat.is_available
                for seat in result.available_seats
            )
        )

    def test_25_login_page_without_seats(self):

        self.assert_invalid(
            "<html><body><form>Login</form></body></html>"
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
