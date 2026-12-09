import unittest
from windows.core.task_model import BookingTask, Cinema
from windows.core.seat_model import (
    Seat, SeatMap, SeatStatus, SeatType,
    SeatSource, SeatMapStatus,
)
from windows.core.seat_selection import (
    ENGINE_VERSION,
    SeatSelectionEngine,
    SelectionStatus,
)


class SeatSelectionTests(unittest.TestCase):

    def setUp(self):
        self.task = BookingTask.create(Cinema.VIESHOW.value)
        self.task.movie_name = "Test Movie"
        self.task.movie_date = "2026-12-25"
        self.task.preferred_showtime = "19:30"
        self.session_id = "TEST-SESSION-001"

    def make_seat(
        self,
        seat_id="A-1",
        row="A",
        number="1",
        row_index=0,
        column_index=0,
        section_id="R0-S0",
        status=SeatStatus.AVAILABLE,
        seat_type=SeatType.STANDARD,
        source=SeatSource.VIESHOW,
    ):
        return Seat(
            seat_id=seat_id,
            row=row,
            number=number,
            row_index=row_index,
            column_index=column_index,
            section_id=section_id,
            status=status,
            seat_type=seat_type,
            source=source,
        )

    def make_map(
        self,
        seats,
        source=SeatSource.VIESHOW,
        status=SeatMapStatus.READY,
    ):
        return SeatMap(
            source=source,
            session_id=self.session_id,
            cinema_name="Test Cinema",
            movie_name="Test Movie",
            movie_date="2026-12-25",
            showtime="19:30",
            seats=list(seats),
            status=status,
        )

    def select(self, seat_map):
        return SeatSelectionEngine.select(
            self.task, seat_map, self.session_id
        )

    def assert_no_match(self, seat):
        result = self.select(self.make_map([seat]))
        self.assertEqual(result.status, SelectionStatus.NO_MATCH)
        self.assertFalse(result.is_match)
        self.assertEqual(result.seats, ())

    def test_01_engine_version(self):
        self.assertEqual(ENGINE_VERSION, "1.0.0")

    def test_02_vieshow_single_ticket(self):
        result = self.select(self.make_map([self.make_seat()]))
        self.assertTrue(result.is_match)
        self.assertEqual(result.seat_ids, ("A-1",))

    def test_03_showtimes_single_ticket(self):
        self.task = BookingTask.create(Cinema.SHOWTIMES.value)
        seat = self.make_seat(source=SeatSource.SHOWTIMES)
        result = self.select(
            self.make_map([seat], source=SeatSource.SHOWTIMES)
        )
        self.assertTrue(result.is_match)

    def test_04_last_available_seat(self):
        seats = [
            self.make_seat(status=SeatStatus.OCCUPIED),
            self.make_seat(
                seat_id="Z-20", row="Z", number="20",
                row_index=25, column_index=19,
                section_id="R25-S0"
            ),
        ]
        result = self.select(self.make_map(seats))
        self.assertTrue(result.is_match)
        self.assertEqual(result.seat_ids, ("Z-20",))

    def test_05_sold_out(self):
        self.assert_no_match(
            self.make_seat(status=SeatStatus.OCCUPIED)
        )

    def test_06_exclude_reserved(self):
        self.assert_no_match(
            self.make_seat(status=SeatStatus.RESERVED)
        )

    def test_07_exclude_selected(self):
        self.assert_no_match(
            self.make_seat(status=SeatStatus.SELECTED)
        )

    def test_08_exclude_disabled(self):
        self.assert_no_match(
            self.make_seat(status=SeatStatus.DISABLED)
        )

    def test_09_exclude_unknown_status(self):
        self.assert_no_match(
            self.make_seat(status=SeatStatus.UNKNOWN)
        )

    def test_10_exclude_wheelchair(self):
        self.assert_no_match(
            self.make_seat(seat_type=SeatType.WHEELCHAIR)
        )

    def test_11_exclude_companion(self):
        self.assert_no_match(
            self.make_seat(seat_type=SeatType.COMPANION)
        )

    def test_12_exclude_aisle(self):
        self.assert_no_match(
            self.make_seat(seat_type=SeatType.AISLE)
        )

    def test_13_exclude_unknown_type(self):
        self.assert_no_match(
            self.make_seat(seat_type=SeatType.UNKNOWN)
        )

    def test_14_mixed_seat_status(self):
        seats = [
            self.make_seat(
                seat_id="A-1", status=SeatStatus.OCCUPIED
            ),
            self.make_seat(
                seat_id="A-2", column_index=1,
                status=SeatStatus.RESERVED
            ),
            self.make_seat(
                seat_id="A-3", column_index=2,
                seat_type=SeatType.WHEELCHAIR
            ),
            self.make_seat(seat_id="A-4", column_index=3),
        ]
        result = self.select(self.make_map(seats))
        self.assertTrue(result.is_match)
        self.assertEqual(result.available_count, 1)
        self.assertEqual(result.seat_ids, ("A-4",))

    def test_15_deterministic_selection(self):
        seats = [
            self.make_seat(seat_id="A-3", column_index=2),
            self.make_seat(seat_id="A-1", column_index=0),
            self.make_seat(seat_id="A-2", column_index=1),
        ]
        first = self.select(self.make_map(seats))
        second = self.select(self.make_map(reversed(seats)))
        self.assertEqual(first.seat_ids, second.seat_ids)
        self.assertEqual(first.seat_ids, ("A-1",))

    def test_16_legacy_any_seat(self):
        self.task.seat_preference = "不限座位"
        result = self.select(self.make_map([self.make_seat()]))
        self.assertTrue(result.is_match)

    def test_17_center_preference(self):
        self.task.seat_preference = "中間區域優先"
        seats = [
            self.make_seat(
                seat_id=f"R{r}-S{c}",
                row=str(r), number=str(c),
                row_index=r, column_index=c,
                section_id=f"R{r}-S0",
            )
            for r in range(3)
            for c in range(3)
        ]
        result = self.select(self.make_map(seats))
        self.assertEqual(result.seat_ids, ("R1-S1",))

    def test_18_unsupported_preference(self):
        self.task.seat_preference = "後排優先"
        result = self.select(self.make_map([self.make_seat()]))
        self.assertEqual(
            result.status,
            SelectionStatus.UNSUPPORTED_PREFERENCE
        )

    def test_19_source_mismatch(self):
        seat = self.make_seat(source=SeatSource.SHOWTIMES)
        result = self.select(
            self.make_map([seat], source=SeatSource.SHOWTIMES)
        )
        self.assertEqual(
            result.status, SelectionStatus.SOURCE_MISMATCH
        )

    def test_20_session_mismatch(self):
        seat_map = self.make_map([self.make_seat()])
        result = SeatSelectionEngine.select(
            self.task, seat_map, "WRONG-SESSION"
        )
        self.assertEqual(
            result.status, SelectionStatus.SESSION_MISMATCH
        )

    def test_21_blank_session(self):
        seat_map = self.make_map([self.make_seat()])
        result = SeatSelectionEngine.select(
            self.task, seat_map, " "
        )
        self.assertEqual(
            result.status, SelectionStatus.SESSION_MISMATCH
        )

    def test_22_map_not_ready(self):
        for status in SeatMapStatus:
            if status == SeatMapStatus.READY:
                continue
            with self.subTest(status=status):
                result = self.select(
                    self.make_map(
                        [self.make_seat()], status=status
                    )
                )
                self.assertEqual(
                    result.status,
                    SelectionStatus.INVALID_SEAT_MAP
                )
                self.assertFalse(result.is_match)

    def test_23_duplicate_seat_id(self):
        result = self.select(
            self.make_map([self.make_seat(), self.make_seat()])
        )
        self.assertEqual(
            result.status, SelectionStatus.INVALID_SEAT_MAP
        )

    def test_24_invalid_ticket_count(self):
        for count in (0, -1, 7, True, 1.5, "1"):
            with self.subTest(count=count):
                self.task.ticket_count = count
                result = self.select(
                    self.make_map([self.make_seat()])
                )
                self.assertEqual(
                    result.status, SelectionStatus.INVALID_TASK
                )

    def test_25_result_summary(self):
        seat_map = self.make_map([self.make_seat()])
        result = self.select(seat_map)
        summary = result.summary()
        self.assertTrue(summary["is_match"])
        self.assertEqual(summary["requested_count"], 1)
        self.assertEqual(summary["available_count"], 1)
        self.assertEqual(summary["seat_ids"], ["A-1"])
        self.assertEqual(summary["session_id"], self.session_id)
        self.assertEqual(
            summary["captured_at"], seat_map.captured_at
        )

    def test_26_movie_mismatch(self):
        seat_map = self.make_map([self.make_seat()])
        seat_map.movie_name = "Wrong Movie"
        result = self.select(seat_map)
        self.assertEqual(
            result.status, SelectionStatus.SHOWTIME_MISMATCH
        )

    def test_27_date_mismatch(self):
        seat_map = self.make_map([self.make_seat()])
        seat_map.movie_date = "2026-12-26"
        result = self.select(seat_map)
        self.assertEqual(
            result.status, SelectionStatus.SHOWTIME_MISMATCH
        )

    def test_28_showtime_mismatch(self):
        seat_map = self.make_map([self.make_seat()])
        seat_map.showtime = "21:30"
        result = self.select(seat_map)
        self.assertEqual(
            result.status, SelectionStatus.SHOWTIME_MISMATCH
        )

    def test_29_alternative_showtime(self):
        self.task.alternative_showtimes = ["21:30"]
        seat_map = self.make_map([self.make_seat()])
        seat_map.showtime = "21:30"
        result = self.select(seat_map)
        self.assertTrue(result.is_match)

    def test_30_no_input_mutation(self):
        seat_map = self.make_map([self.make_seat()])
        before_task = self.task.to_dict()
        before_seats = list(seat_map.seats)
        before_summary = seat_map.summary()

        result = self.select(seat_map)

        self.assertTrue(result.is_match)
        self.assertEqual(self.task.to_dict(), before_task)
        self.assertEqual(seat_map.seats, before_seats)
        self.assertEqual(seat_map.summary(), before_summary)


    def make_line(self, count, row="A", row_index=0,
                  section_id="R0-S0", source=SeatSource.VIESHOW):
        return [
            self.make_seat(
                seat_id=f"{row}-{i + 1}",
                row=row,
                number=str(i + 1),
                row_index=row_index,
                column_index=i,
                section_id=section_id,
                source=source,
            )
            for i in range(count)
        ]

    def select_multiple(self, seats, count, adjacent=True):
        self.task.ticket_count = count
        self.task.monitoring.require_adjacent_seats = adjacent
        return self.select(self.make_map(seats))

    def assert_multiple_no_match(self, result):
        self.assertEqual(result.status, SelectionStatus.NO_MATCH)
        self.assertFalse(result.is_match)
        self.assertEqual(result.seats, ())

    def test_31_two_nonadjacent(self):
        seats = [
            self.make_seat(seat_id="A-1"),
            self.make_seat(
                seat_id="B-5", row="B", number="5",
                row_index=1, column_index=4,
                section_id="R1-S0"
            ),
        ]
        result = self.select_multiple(seats, 2, False)
        self.assertTrue(result.is_match)
        self.assertEqual(result.seat_ids, ("A-1", "B-5"))

    def test_32_three_nonadjacent(self):
        seats = self.make_line(5)[::2]
        result = self.select_multiple(seats, 3, False)
        self.assertTrue(result.is_match)
        self.assertEqual(result.seat_ids, ("A-1", "A-3", "A-5"))

    def test_33_six_tickets(self):
        result = self.select_multiple(
            self.make_line(8), 6, False
        )
        self.assertTrue(result.is_match)
        self.assertEqual(len(result.seats), 6)

    def test_34_insufficient_seats(self):
        result = self.select_multiple(
            self.make_line(2), 3, False
        )
        self.assert_multiple_no_match(result)

    def test_35_two_adjacent(self):
        result = self.select_multiple(self.make_line(4), 2)
        self.assertTrue(result.is_match)
        self.assertEqual(result.seat_ids, ("A-1", "A-2"))

    def test_36_three_adjacent(self):
        result = self.select_multiple(self.make_line(5), 3)
        self.assertTrue(result.is_match)
        self.assertEqual(
            result.seat_ids, ("A-1", "A-2", "A-3")
        )

    def test_37_four_adjacent(self):
        result = self.select_multiple(self.make_line(6), 4)
        self.assertTrue(result.is_match)
        self.assertEqual(
            result.seat_ids, ("A-1", "A-2", "A-3", "A-4")
        )

    def test_38_no_cross_row(self):
        seats = [
            self.make_seat(),
            self.make_seat(
                seat_id="B-2", row="B", number="2",
                row_index=1, column_index=1,
                section_id="R1-S0"
            ),
        ]
        result = self.select_multiple(seats, 2)
        self.assert_multiple_no_match(result)

    def test_39_no_cross_aisle(self):
        seats = [
            self.make_seat(),
            self.make_seat(
                seat_id="A-2", number="2",
                column_index=1,
                section_id="R0-S1"
            ),
        ]
        result = self.select_multiple(seats, 2)
        self.assert_multiple_no_match(result)

    def test_40_no_cross_occupied(self):
        from dataclasses import replace
        seats = self.make_line(3)
        seats[1] = replace(
            seats[1], status=SeatStatus.OCCUPIED
        )
        result = self.select_multiple(seats, 2)
        self.assert_multiple_no_match(result)

    def test_41_no_cross_reserved(self):
        from dataclasses import replace
        seats = self.make_line(3)
        seats[1] = replace(
            seats[1], status=SeatStatus.RESERVED
        )
        result = self.select_multiple(seats, 2)
        self.assert_multiple_no_match(result)

    def test_42_no_cross_unknown(self):
        from dataclasses import replace
        seats = self.make_line(3)
        seats[1] = replace(
            seats[1], status=SeatStatus.UNKNOWN
        )
        result = self.select_multiple(seats, 2)
        self.assert_multiple_no_match(result)

    def test_43_no_cross_wheelchair(self):
        from dataclasses import replace
        seats = self.make_line(3)
        seats[1] = replace(
            seats[1], seat_type=SeatType.WHEELCHAIR
        )
        result = self.select_multiple(seats, 2)
        self.assert_multiple_no_match(result)

    def test_44_missing_position(self):
        from dataclasses import replace
        seats = self.make_line(2)
        seats[1] = replace(
            seats[1], column_index=None
        )
        result = self.select_multiple(seats, 2)
        self.assert_multiple_no_match(result)

    def test_45_duplicate_position(self):
        seats = self.make_line(2)
        seats.append(
            self.make_seat(
                seat_id="DUPLICATE",
                column_index=0
            )
        )
        result = self.select_multiple(seats, 2)
        self.assert_multiple_no_match(result)

    def test_46_deterministic_adjacent(self):
        seats = self.make_line(6)
        first = self.select_multiple(seats, 2)
        second = self.select_multiple(
            list(reversed(seats)), 2
        )
        self.assertTrue(first.is_match)
        self.assertTrue(second.is_match)
        self.assertEqual(first.seat_ids, second.seat_ids)

    def test_47_center_adjacent(self):
        self.task.seat_preference = "\u4e2d\u9593\u5340\u57df\u512a\u5148"
        seats = self.make_line(6)
        result = self.select_multiple(seats, 2)
        self.assertTrue(result.is_match)
        self.assertEqual(result.seat_ids, ("A-3", "A-4"))

    def test_48_single_ticket_adjacent_flag(self):
        result = self.select_multiple(
            [self.make_seat()], 1, True
        )
        self.assertTrue(result.is_match)
        self.assertEqual(result.seat_ids, ("A-1",))

    def test_49_no_adjacency_fallback(self):
        seats = self.make_line(5)[::2]
        result = self.select_multiple(seats, 3, True)
        self.assert_multiple_no_match(result)
        self.assertEqual(result.available_count, 3)

    def test_50_showtimes_adjacent(self):
        self.task = BookingTask.create(Cinema.SHOWTIMES.value)
        self.task.ticket_count = 2
        self.task.monitoring.require_adjacent_seats = True

        seats = self.make_line(
            4, source=SeatSource.SHOWTIMES
        )

        result = self.select(
            self.make_map(
                seats, source=SeatSource.SHOWTIMES
            )
        )

        self.assertTrue(result.is_match)
        self.assertEqual(result.seat_ids, ("A-1", "A-2"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

