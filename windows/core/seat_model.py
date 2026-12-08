from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


MODEL_VERSION = "1.1.0"


class SeatStatus(str, Enum):

    AVAILABLE = "AVAILABLE"
    OCCUPIED = "OCCUPIED"
    RESERVED = "RESERVED"
    SELECTED = "SELECTED"
    DISABLED = "DISABLED"
    UNKNOWN = "UNKNOWN"


class SeatType(str, Enum):

    STANDARD = "STANDARD"
    WHEELCHAIR = "WHEELCHAIR"
    COMPANION = "COMPANION"
    AISLE = "AISLE"
    OTHER = "OTHER"
    UNKNOWN = "UNKNOWN"


class SeatSource(str, Enum):

    VIESHOW = "VIESHOW"
    SHOWTIMES = "SHOWTIMES"
    MOCK = "MOCK"


class SeatMapStatus(str, Enum):

    READY = "READY"
    LOADING = "LOADING"
    LOGIN_REQUIRED = "LOGIN_REQUIRED"
    SESSION_EXPIRED = "SESSION_EXPIRED"
    RATE_LIMITED = "RATE_LIMITED"
    CAPTCHA = "CAPTCHA"
    BLOCKED = "BLOCKED"
    ERROR = "ERROR"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class Seat:

    seat_id: str
    row: str
    number: str

    row_index: int | None = None
    column_index: int | None = None
    section_id: str = ""

    status: SeatStatus = SeatStatus.UNKNOWN
    seat_type: SeatType = SeatType.UNKNOWN

    raw_status: str = ""
    source: SeatSource = SeatSource.MOCK

    @property
    def is_available(self):

        return (
            self.status == SeatStatus.AVAILABLE
            and self.seat_type == SeatType.STANDARD
        )

    @property
    def has_position(self):

        return (
            self.row_index is not None
            and self.column_index is not None
            and self.row_index >= 0
            and self.column_index >= 0
            and bool(self.section_id.strip())
        )


@dataclass
class SeatMap:

    source: SeatSource
    session_id: str = ""

    cinema_name: str = ""
    movie_name: str = ""
    movie_date: str = ""
    showtime: str = ""

    seats: list[Seat] = field(default_factory=list)

    status: SeatMapStatus = SeatMapStatus.UNKNOWN
    message: str = ""

    captured_at: str = field(
        default_factory=lambda:
        datetime.now().astimezone().isoformat(
            timespec="seconds"
        )
    )

    @property
    def is_ready(self):

        if self.status != SeatMapStatus.READY:
            return False

        if not self.session_id.strip():
            return False

        if not self.seats:
            return False

        ids = [seat.seat_id for seat in self.seats]

        if any(not seat_id.strip() for seat_id in ids):
            return False

        if len(ids) != len(set(ids)):
            return False

        if any(
            seat.source != self.source
            for seat in self.seats
        ):
            return False

        return True

    @property
    def available_seats(self):

        if not self.is_ready:
            return []

        return [
            seat
            for seat in self.seats
            if seat.is_available
        ]

    @property
    def available_count(self):

        return len(self.available_seats)

    @property
    def total_seats(self):

        return sum(
            seat.seat_type != SeatType.AISLE
            for seat in self.seats
        )

    def get_seat(self, seat_id):

        for seat in self.seats:

            if seat.seat_id == seat_id:
                return seat

        return None

    def status_counts(self):

        counts = {
            status.value: 0
            for status in SeatStatus
        }

        for seat in self.seats:

            if seat.seat_type == SeatType.AISLE:
                continue

            counts[seat.status.value] += 1

        return counts

    def summary(self):

        return {
            "source": self.source.value,
            "session_id": self.session_id,
            "status": self.status.value,
            "is_ready": self.is_ready,
            "total_seats": self.total_seats,
            "available_count": self.available_count,
            "status_counts": self.status_counts(),
            "captured_at": self.captured_at
        }

