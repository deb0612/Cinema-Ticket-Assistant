import unittest
from pathlib import Path

from windows.core.task_model import BookingTask, Cinema
from windows.core.seat_model import (
    SeatStatus,
    SeatType,
    SeatSource,
    SeatMapStatus,
)
from windows.core.seat_selection import (
    SeatSelectionEngine,
    SelectionStatus,
)
from windows.cinemas.vieshow_html_parser import (
    parse_vieshow_html,
)
from windows.cinemas.showtimes_html_parser import (
    parse_showtimes_html,
)


FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures"


class IntegrationChecks:

    @classmethod
    def setUpClass(cls):
        path = FIXTURE_DIR / cls.fixture_name

        if not path.is_file():
            if cls.optional_fixture:
                raise unittest.SkipTest(
                    f"Optional fixture missing: {path.name}"
                )
            raise FileNotFoundError(path)

        html = path.read_text(encoding="utf-8-sig")

        cls.session_id = "OFFLINE-" + path.stem

        cls.seat_map = cls.parser(
            html,
            session_id=cls.session_id
        )

        print(
            f"\n[FIXTURE] {path.name}"
            f"\n  Bytes: {path.stat().st_size}"
            f"\n  Status: {cls.seat_map.status.value}"
            f"\n  Total: {cls.seat_map.total_seats}"
            f"\n  Available: {cls.seat_map.available_count}",
            flush=True
        )

    def make_task(self, count=1, adjacent=False):
        task = BookingTask.create(self.cinema)
        task.ticket_count = count
        task.monitoring.require_adjacent_seats = adjacent
        return task

    def select(self, count=1, adjacent=False):
        return SeatSelectionEngine.select(
            self.make_task(count, adjacent),
            self.seat_map,
            self.session_id
        )

    def test_01_parser_ready(self):
        self.assertEqual(
            self.seat_map.status,
            SeatMapStatus.READY
        )
        self.assertTrue(self.seat_map.is_ready)
        self.assertEqual(
            self.seat_map.source,
            self.expected_source
        )
        self.assertEqual(
            self.seat_map.session_id,
            self.session_id
        )

    def test_02_total_seats(self):
        self.assertEqual(
            self.seat_map.total_seats,
            self.expected_total
        )

    def test_03_available_seats(self):
        self.assertEqual(
            self.seat_map.available_count,
            self.expected_available
        )

    def test_04_default_single_ticket(self):
        task = BookingTask.create(self.cinema)

        self.assertEqual(task.ticket_count, 1)
        self.assertEqual(
            task.ticket_type,
            "\u5168\u7968"
        )
        self.assertEqual(
            task.seat_preference,
            "\u6709\u4f4d\u5c31\u8cb7"
        )
        self.assertFalse(
            task.monitoring.require_adjacent_seats
        )

        result = SeatSelectionEngine.select(
            task,
            self.seat_map,
            self.session_id
        )

        self.assertEqual(
            result.status,
            SelectionStatus.MATCH_FOUND
        )
        self.assertTrue(result.is_match)
        self.assertEqual(len(result.seats), 1)

        print(
            f"\n  Single candidate: {result.seat_ids}",
            flush=True
        )

    def test_05_candidate_exists(self):
        result = self.select()
        self.assertTrue(result.is_match)

        for seat in result.seats:
            original = self.seat_map.get_seat(
                seat.seat_id
            )
            self.assertIsNotNone(original)
            self.assertEqual(seat, original)

    def test_06_candidate_available_standard(self):
        result = self.select()
        self.assertTrue(result.is_match)

        for seat in result.seats:
            self.assertEqual(
                seat.status,
                SeatStatus.AVAILABLE
            )
            self.assertEqual(
                seat.seat_type,
                SeatType.STANDARD
            )
            self.assertEqual(
                seat.source,
                self.expected_source
            )
            self.assertTrue(seat.is_available)

    def test_07_exclude_preselected(self):
        selected_ids = {
            seat.seat_id
            for seat in self.seat_map.seats
            if seat.status == SeatStatus.SELECTED
        }

        self.assertEqual(
            len(selected_ids),
            self.expected_selected
        )

        result = self.select()
        self.assertTrue(result.is_match)

        self.assertTrue(
            selected_ids.isdisjoint(result.seat_ids)
        )

    def test_08_adjacent_pair(self):
        result = self.select(
            count=2,
            adjacent=True
        )

        self.assertTrue(result.is_match)
        self.assertEqual(len(result.seats), 2)
        self.assertEqual(len(set(result.seat_ids)), 2)

        for seat in result.seats:
            self.assertTrue(seat.is_available)

        print(
            f"\n  Adjacent candidates: {result.seat_ids}",
            flush=True
        )

    def test_09_adjacent_geometry(self):
        result = self.select(
            count=2,
            adjacent=True
        )

        self.assertTrue(result.is_match)

        left, right = sorted(
            result.seats,
            key=lambda seat: seat.column_index
        )

        self.assertTrue(left.has_position)
        self.assertTrue(right.has_position)

        self.assertEqual(left.row, right.row)
        self.assertEqual(
            left.row_index,
            right.row_index
        )
        self.assertEqual(
            left.section_id,
            right.section_id
        )
        self.assertEqual(
            right.column_index - left.column_index,
            1
        )

    def test_10_repeatable_selection(self):
        before = self.seat_map.summary()
        before_seats = list(self.seat_map.seats)

        first = self.select()
        first_pair = self.select(2, True)

        self.assertTrue(first.is_match)
        self.assertTrue(first_pair.is_match)

        for _ in range(10):
            current = self.select()
            current_pair = self.select(2, True)

            self.assertTrue(current.is_match)
            self.assertTrue(current_pair.is_match)

            self.assertEqual(
                current.seat_ids,
                first.seat_ids
            )
            self.assertEqual(
                current_pair.seat_ids,
                first_pair.seat_ids
            )

        self.assertEqual(
            self.seat_map.summary(),
            before
        )
        self.assertEqual(
            self.seat_map.seats,
            before_seats
        )


class VieshowSyntheticTests(
    IntegrationChecks, unittest.TestCase
):
    fixture_name = "vieshow_seats.html"
    optional_fixture = False
    parser = staticmethod(parse_vieshow_html)
    cinema = Cinema.VIESHOW.value
    expected_source = SeatSource.VIESHOW
    expected_total = 16
    expected_available = 9
    expected_selected = 1


class VieshowLiveSnapshotTests(
    IntegrationChecks, unittest.TestCase
):
    fixture_name = "vieshow_live_seats.html"
    optional_fixture = True
    parser = staticmethod(parse_vieshow_html)
    cinema = Cinema.VIESHOW.value
    expected_source = SeatSource.VIESHOW
    expected_total = 223
    expected_available = 151
    expected_selected = 1


class ShowtimesSyntheticTests(
    IntegrationChecks, unittest.TestCase
):
    fixture_name = "showtimes_seats.html"
    optional_fixture = False
    parser = staticmethod(parse_showtimes_html)
    cinema = Cinema.SHOWTIMES.value
    expected_source = SeatSource.SHOWTIMES
    expected_total = 15
    expected_available = 11
    expected_selected = 1


class ShowtimesLiveSnapshotTests(
    IntegrationChecks, unittest.TestCase
):
    fixture_name = "showtimes_live_seats.html"
    optional_fixture = True
    parser = staticmethod(parse_showtimes_html)
    cinema = Cinema.SHOWTIMES.value
    expected_source = SeatSource.SHOWTIMES
    expected_total = 107
    expected_available = 99
    expected_selected = 1


if __name__ == "__main__":
    unittest.main(verbosity=2)
