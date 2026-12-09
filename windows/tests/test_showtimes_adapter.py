import unittest

from windows.cinemas.showtimes_adapter import (
    ShowtimesAdapter,
    ADAPTER_VERSION
)

from windows.core.seat_model import (
    SeatStatus,
    SeatType
)


class TestShowtimesAdapter(unittest.TestCase):

    def check(self, attrs, status, seat_type):
        result = ShowtimesAdapter.classify_seat(attrs)
        self.assertEqual(result, (status, seat_type))

    def test_01_available(self):
        self.check(
            {
                "class": "bg-white cursor-pointer",
                "aria-pressed": "false"
            },
            SeatStatus.AVAILABLE,
            SeatType.STANDARD
        )

    def test_02_occupied(self):
        self.check(
            {
                "class": "bg-gray-200 cursor-not-allowed",
                "aria-pressed": "false",
                "disabled": ""
            },
            SeatStatus.OCCUPIED,
            SeatType.STANDARD
        )

    def test_03_selected(self):
        self.check(
            {
                "class": "seat-selected text-white",
                "aria-pressed": "true"
            },
            SeatStatus.SELECTED,
            SeatType.STANDARD
        )

    def test_04_disabled_white_seat(self):
        self.check(
            {
                "class": "bg-white",
                "aria-pressed": "false",
                "disabled": ""
            },
            SeatStatus.DISABLED,
            SeatType.UNKNOWN
        )

    def test_05_aria_disabled(self):
        self.check(
            {
                "class": "bg-white",
                "aria-pressed": "false",
                "aria-disabled": "true"
            },
            SeatStatus.DISABLED,
            SeatType.UNKNOWN
        )

    def test_06_conflicting_background(self):
        self.check(
            {
                "class": "bg-white bg-gray-200",
                "aria-pressed": "false"
            },
            SeatStatus.UNKNOWN,
            SeatType.UNKNOWN
        )

    def test_07_conflicting_selected(self):
        self.check(
            {
                "class": "bg-white seat-selected",
                "aria-pressed": "true"
            },
            SeatStatus.UNKNOWN,
            SeatType.UNKNOWN
        )

    def test_08_missing_pressed(self):
        self.check(
            {"class": "bg-white"},
            SeatStatus.UNKNOWN,
            SeatType.UNKNOWN
        )

    def test_09_unknown_class(self):
        self.check(
            {
                "class": "new-seat-style",
                "aria-pressed": "false"
            },
            SeatStatus.UNKNOWN,
            SeatType.UNKNOWN
        )

    def test_10_empty_attributes(self):
        self.check(
            {},
            SeatStatus.UNKNOWN,
            SeatType.UNKNOWN
        )

    def test_11_gray_without_disabled(self):
        self.check(
            {
                "class": "bg-gray-200 cursor-not-allowed",
                "aria-pressed": "false"
            },
            SeatStatus.UNKNOWN,
            SeatType.UNKNOWN
        )

    def test_12_white_but_blocked(self):
        self.check(
            {
                "class": "bg-white cursor-not-allowed",
                "aria-pressed": "false"
            },
            SeatStatus.UNKNOWN,
            SeatType.UNKNOWN
        )


if __name__ == "__main__":
    print("=" * 60)
    print("Showtimes Adapter Unit Tests")
    print("Adapter version:", ADAPTER_VERSION)
    print("=" * 60)

    unittest.main(verbosity=2)
