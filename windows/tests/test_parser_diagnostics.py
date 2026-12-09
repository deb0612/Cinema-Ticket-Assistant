import unittest
from pathlib import Path
from collections import Counter

from windows.core.seat_model import (
    SeatMapStatus,
    SeatStatus,
    SeatSource,
)

from windows.cinemas.vieshow_html_parser import (
    parse_vieshow_html,
    PARSER_VERSION as VIESHOW_VERSION,
)

from windows.cinemas.showtimes_html_parser import (
    parse_showtimes_html,
    PARSER_VERSION as SHOWTIMES_VERSION,
)


FIXTURES = Path(__file__).resolve().parent / "fixtures"


def read_fixture(name):
    path = FIXTURES / name

    try:
        return path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        if name in (
            "vieshow_live_seats.html",
            "showtimes_live_seats.html",
        ):
            raise unittest.SkipTest(
                f"Optional live fixture missing: {name}"
            )
        raise


def seat_counts(seat_map):
    return Counter(
        seat.status for seat in seat_map.seats
    )


def diagnostic_available(seat_map):
    return sum(
        1 for seat in seat_map.seats
        if seat.is_available
    )


class TestParserDiagnostics(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.vieshow_html = read_fixture(
            "vieshow_seats.html"
        )

        cls.showtimes_html = read_fixture(
            "showtimes_seats.html"
        )

    def vieshow(self, **kwargs):
        return parse_vieshow_html(
            self.vieshow_html,
            **kwargs
        )

    def showtimes(self, **kwargs):
        return parse_showtimes_html(
            self.showtimes_html,
            **kwargs
        )

    def test_01_vieshow_version(self):
        self.assertEqual(
            VIESHOW_VERSION, "1.1.0"
        )

    def test_02_showtimes_version(self):
        self.assertEqual(
            SHOWTIMES_VERSION, "1.1.0"
        )

    def test_03_vieshow_diagnostic_seats(self):
        result = self.vieshow(
            diagnostic_only=True
        )
        self.assertEqual(len(result.seats), 16)

    def test_04_showtimes_diagnostic_seats(self):
        result = self.showtimes(
            diagnostic_only=True
        )
        self.assertEqual(len(result.seats), 15)

    def test_05_vieshow_diagnostic_status(self):
        result = self.vieshow(
            diagnostic_only=True
        )
        self.assertEqual(
            result.status, SeatMapStatus.UNKNOWN
        )

    def test_06_showtimes_diagnostic_status(self):
        result = self.showtimes(
            diagnostic_only=True
        )
        self.assertEqual(
            result.status, SeatMapStatus.UNKNOWN
        )

    def test_07_vieshow_not_ready(self):
        self.assertFalse(
            self.vieshow(
                diagnostic_only=True
            ).is_ready
        )

    def test_08_showtimes_not_ready(self):
        self.assertFalse(
            self.showtimes(
                diagnostic_only=True
            ).is_ready
        )

    def test_09_vieshow_available_count_blocked(self):
        result = self.vieshow(
            diagnostic_only=True
        )
        self.assertEqual(
            result.available_count, 0
        )

    def test_10_showtimes_available_count_blocked(self):
        result = self.showtimes(
            diagnostic_only=True
        )
        self.assertEqual(
            result.available_count, 0
        )

    def test_11_vieshow_diagnostic_available(self):
        result = self.vieshow(
            diagnostic_only=True
        )
        self.assertEqual(
            diagnostic_available(result), 9
        )

    def test_12_showtimes_diagnostic_available(self):
        result = self.showtimes(
            diagnostic_only=True
        )
        self.assertEqual(
            diagnostic_available(result), 11
        )

    def test_13_vieshow_session_cleared(self):
        result = self.vieshow(
            session_id="TEST_SESSION",
            diagnostic_only=True
        )
        self.assertEqual(result.session_id, "")
        self.assertFalse(result.is_ready)

    def test_14_showtimes_session_cleared(self):
        result = self.showtimes(
            session_id="TEST_SESSION",
            diagnostic_only=True
        )
        self.assertEqual(result.session_id, "")
        self.assertFalse(result.is_ready)

    def test_15_vieshow_normal_missing_session(self):
        self.assertFalse(
            self.vieshow().is_ready
        )

    def test_16_showtimes_normal_missing_session(self):
        self.assertFalse(
            self.showtimes().is_ready
        )

    def test_17_vieshow_normal_mode_preserved(self):
        result = self.vieshow(
            session_id="TEST_SESSION"
        )
        self.assertTrue(result.is_ready)
        self.assertEqual(
            result.available_count, 9
        )

    def test_18_showtimes_normal_mode_preserved(self):
        result = self.showtimes(
            session_id="TEST_SESSION"
        )
        self.assertTrue(result.is_ready)
        self.assertEqual(
            result.available_count, 11
        )

    def test_19_vieshow_status_counts_match(self):
        normal = self.vieshow(
            session_id="TEST_SESSION"
        )
        diagnostic = self.vieshow(
            diagnostic_only=True
        )
        self.assertEqual(
            seat_counts(normal),
            seat_counts(diagnostic)
        )

    def test_20_showtimes_status_counts_match(self):
        normal = self.showtimes(
            session_id="TEST_SESSION"
        )
        diagnostic = self.showtimes(
            diagnostic_only=True
        )
        self.assertEqual(
            seat_counts(normal),
            seat_counts(diagnostic)
        )

    def test_21_vieshow_selected_preserved(self):
        result = self.vieshow(
            diagnostic_only=True
        )
        self.assertEqual(
            seat_counts(result)[SeatStatus.SELECTED],
            1
        )

    def test_22_showtimes_selected_preserved(self):
        normal = self.showtimes(
            session_id="TEST_SESSION"
        )
        diagnostic = self.showtimes(
            diagnostic_only=True
        )
        self.assertEqual(
            seat_counts(diagnostic)[SeatStatus.SELECTED],
            seat_counts(normal)[SeatStatus.SELECTED]
        )

    def test_23_vieshow_empty_html(self):
        result = parse_vieshow_html(
            "",
            diagnostic_only=True
        )
        self.assertFalse(result.is_ready)
        self.assertEqual(len(result.seats), 0)

    def test_24_showtimes_empty_html(self):
        result = parse_showtimes_html(
            "",
            diagnostic_only=True
        )
        self.assertFalse(result.is_ready)
        self.assertEqual(len(result.seats), 0)

    def test_25_vieshow_invalid_html(self):
        result = parse_vieshow_html(
            "<html><body>No seats</body></html>",
            diagnostic_only=True
        )
        self.assertFalse(result.is_ready)
        self.assertEqual(len(result.seats), 0)

    def test_26_showtimes_invalid_html(self):
        result = parse_showtimes_html(
            "<html><body>No seats</body></html>",
            diagnostic_only=True
        )
        self.assertFalse(result.is_ready)
        self.assertEqual(len(result.seats), 0)

    def test_27_vieshow_source(self):
        result = self.vieshow(
            diagnostic_only=True
        )
        self.assertEqual(
            result.source, SeatSource.VIESHOW
        )

    def test_28_showtimes_source(self):
        result = self.showtimes(
            diagnostic_only=True
        )
        self.assertEqual(
            result.source, SeatSource.SHOWTIMES
        )

    def test_29_vieshow_live_fixture(self):
        html = read_fixture(
            "vieshow_live_seats.html"
        )
        result = parse_vieshow_html(
            html,
            diagnostic_only=True
        )

        self.assertEqual(len(result.seats), 223)
        self.assertEqual(
            diagnostic_available(result), 151
        )
        self.assertFalse(result.is_ready)
        self.assertEqual(result.session_id, "")

    def test_30_showtimes_live_fixture(self):
        html = read_fixture(
            "showtimes_live_seats.html"
        )
        result = parse_showtimes_html(
            html,
            diagnostic_only=True
        )

        self.assertEqual(len(result.seats), 107)
        self.assertEqual(
            diagnostic_available(result), 99
        )
        self.assertFalse(result.is_ready)
        self.assertEqual(result.session_id, "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
