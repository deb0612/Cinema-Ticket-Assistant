from dataclasses import dataclass
from enum import Enum
from collections import Counter, defaultdict

from .task_model import BookingTask, Cinema
from .seat_model import Seat, SeatMap, SeatSource


ENGINE_VERSION = "1.0.0"


class SelectionStatus(str, Enum):

    MATCH_FOUND = "MATCH_FOUND"
    NO_MATCH = "NO_MATCH"
    INVALID_TASK = "INVALID_TASK"
    INVALID_SEAT_MAP = "INVALID_SEAT_MAP"
    SOURCE_MISMATCH = "SOURCE_MISMATCH"
    SESSION_MISMATCH = "SESSION_MISMATCH"
    SHOWTIME_MISMATCH = "SHOWTIME_MISMATCH"
    UNSUPPORTED_PREFERENCE = "UNSUPPORTED_PREFERENCE"


@dataclass(frozen=True)
class SelectionResult:

    status: SelectionStatus

    seats: tuple[Seat, ...] = ()

    requested_count: int = 0
    available_count: int = 0

    session_id: str = ""
    captured_at: str = ""

    message: str = ""

    @property
    def is_match(self):

        return (
            self.status == SelectionStatus.MATCH_FOUND
            and self.requested_count > 0
            and len(self.seats) == self.requested_count
            and len({
                seat.seat_id for seat in self.seats
            }) == self.requested_count
            and all(
                seat.is_available
                for seat in self.seats
            )
        )

    @property
    def seat_ids(self):

        return tuple(
            seat.seat_id for seat in self.seats
        )

    def summary(self):

        return {
            "status": self.status.value,
            "is_match": self.is_match,
            "requested_count": self.requested_count,
            "available_count": self.available_count,
            "seat_ids": list(self.seat_ids),
            "session_id": self.session_id,
            "captured_at": self.captured_at,
            "message": self.message,
        }


class SeatSelectionEngine:

    SUPPORTED_PREFERENCES = {
        "有位就買",
        "不限座位",
        "中間區域優先",
    }

    CINEMA_SOURCES = {
        Cinema.VIESHOW.value: SeatSource.VIESHOW,
        Cinema.SHOWTIMES.value: SeatSource.SHOWTIMES,
    }

    @staticmethod
    def position_key(seat):

        return (
            seat.row_index
            if seat.row_index is not None
            else float("inf"),

            seat.column_index
            if seat.column_index is not None
            else float("inf"),

            seat.seat_id,
        )

    @classmethod
    def sort_seats(cls, seats, seat_map, preference):

        if preference != "中間區域優先":

            return sorted(
                seats,
                key=cls.position_key
            )

        positioned = [
            seat for seat in seat_map.seats
            if seat.has_position
        ]

        if not positioned:

            return sorted(
                seats,
                key=cls.position_key
            )

        rows = [
            seat.row_index
            for seat in positioned
        ]

        columns = [
            seat.column_index
            for seat in positioned
        ]

        center_row = (
            min(rows) + max(rows)
        ) / 2

        center_column = (
            min(columns) + max(columns)
        ) / 2

        def center_key(seat):

            if not seat.has_position:

                return (
                    float("inf"),
                    cls.position_key(seat)
                )

            distance = (
                (seat.row_index - center_row) ** 2
                + (
                    seat.column_index
                    - center_column
                ) ** 2
            )

            return (
                distance,
                cls.position_key(seat)
            )

        return sorted(
            seats,
            key=center_key
        )

    @classmethod
    def adjacent_groups(
        cls,
        available,
        seat_map,
        count
    ):

        positions = Counter(
            (
                seat.row_index,
                seat.column_index
            )
            for seat in seat_map.seats
            if seat.has_position
        )

        groups = defaultdict(list)

        for seat in available:

            if not seat.has_position:
                continue

            position = (
                seat.row_index,
                seat.column_index
            )

            if positions[position] != 1:
                continue

            key = (
                seat.row,
                seat.row_index,
                seat.section_id
            )

            groups[key].append(seat)

        candidates = []

        for group in groups.values():

            ordered = sorted(
                group,
                key=cls.position_key
            )

            for index in range(
                len(ordered) - count + 1
            ):

                block = ordered[
                    index:index + count
                ]

                consecutive = all(
                    right.column_index
                    == left.column_index + 1

                    for left, right in zip(
                        block,
                        block[1:]
                    )
                )

                if consecutive:

                    candidates.append(
                        tuple(block)
                    )

        return candidates

    @classmethod
    def select(
        cls,
        task: BookingTask,
        seat_map: SeatMap,
        expected_session_id: str
    ):

        count = task.ticket_count

        def result(
            status,
            message,
            seats=(),
            available_count=0
        ):

            return SelectionResult(
                status=status,
                seats=tuple(seats),
                requested_count=count,
                available_count=available_count,
                session_id=seat_map.session_id,
                captured_at=seat_map.captured_at,
                message=message,
            )

        if (
            type(count) is not int
            or not 1 <= count <= 6
        ):

            return result(
                SelectionStatus.INVALID_TASK,
                "Invalid ticket count"
            )

        expected_source = cls.CINEMA_SOURCES.get(
            task.cinema
        )

        if expected_source is None:

            return result(
                SelectionStatus.INVALID_TASK,
                "Unsupported cinema"
            )

        if seat_map.source != expected_source:

            return result(
                SelectionStatus.SOURCE_MISMATCH,
                "Cinema source mismatch"
            )

        if not seat_map.is_ready:

            return result(
                SelectionStatus.INVALID_SEAT_MAP,
                "Seat map is not ready"
            )

        if (
            not expected_session_id
            or not expected_session_id.strip()
            or seat_map.session_id
            != expected_session_id
        ):

            return result(
                SelectionStatus.SESSION_MISMATCH,
                "Session identity mismatch"
            )

        # Reject conflicting metadata when present.
        # Missing metadata is not proof of identity.

        comparisons = (
            (
                task.movie_name,
                seat_map.movie_name
            ),
            (
                task.movie_date,
                seat_map.movie_date
            ),
        )

        for expected, actual in comparisons:

            if (
                expected.strip()
                and actual.strip()
                and expected.strip()
                != actual.strip()
            ):

                return result(
                    SelectionStatus.SHOWTIME_MISMATCH,
                    "Movie or date mismatch"
                )

        if seat_map.showtime.strip():

            allowed_times = {
                value.strip()
                for value in [
                    task.preferred_showtime,
                    *task.alternative_showtimes
                ]
                if value.strip()
            }

            if (
                allowed_times
                and seat_map.showtime.strip()
                not in allowed_times
            ):

                return result(
                    SelectionStatus.SHOWTIME_MISMATCH,
                    "Showtime mismatch"
                )

        preference = task.seat_preference.strip()

        if preference not in cls.SUPPORTED_PREFERENCES:

            return result(
                SelectionStatus.UNSUPPORTED_PREFERENCE,
                "Seat preference not implemented"
            )

        available = seat_map.available_seats

        available_count = len(available)

        if available_count < count:

            return result(
                SelectionStatus.NO_MATCH,
                "Not enough available standard seats",
                available_count=available_count
            )

        ranked = cls.sort_seats(
            available,
            seat_map,
            preference
        )

        if (
            count == 1
            or not task.monitoring.require_adjacent_seats
        ):

            return result(
                SelectionStatus.MATCH_FOUND,
                "Matching seats found",
                seats=ranked[:count],
                available_count=available_count
            )

        candidates = cls.adjacent_groups(
            available,
            seat_map,
            count
        )

        if not candidates:

            return result(
                SelectionStatus.NO_MATCH,
                "No adjacent seat group found",
                available_count=available_count
            )

        ranks = {
            seat.seat_id: index
            for index, seat in enumerate(ranked)
        }

        best = min(
            candidates,
            key=lambda group: (
                sum(
                    ranks[seat.seat_id]
                    for seat in group
                ),
                tuple(
                    cls.position_key(seat)
                    for seat in group
                )
            )
        )

        return result(
            SelectionStatus.MATCH_FOUND,
            "Matching adjacent seats found",
            seats=best,
            available_count=available_count
        )
