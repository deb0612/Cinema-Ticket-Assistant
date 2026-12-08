from dataclasses import replace

from windows.core.seat_model import (
    Seat,
    SeatStatus,
    SeatType,
    SeatSource,
    SeatMap,
    SeatMapStatus
)


def check(condition, message):

    if not condition:
        raise AssertionError(message)

    print("[PASS]", message)


def main():

    print("=" * 55)
    print("Cinema Ticket Assistant")
    print("Seat Model Integration Test")
    print("=" * 55)

    a = Seat(
        seat_id="F13",
        row="F",
        number="13",
        row_index=5,
        column_index=12,
        section_id="CENTER",
        status=SeatStatus.AVAILABLE,
        seat_type=SeatType.STANDARD
    )

    b = replace(
        a,
        seat_id="F14",
        number="14",
        column_index=13
    )

    occupied = replace(
        a,
        seat_id="F15",
        number="15",
        column_index=14,
        status=SeatStatus.OCCUPIED
    )

    reserved = replace(
        a,
        seat_id="F16",
        status=SeatStatus.RESERVED
    )

    disabled = replace(
        a,
        seat_id="F17",
        status=SeatStatus.DISABLED
    )

    unknown = replace(
        a,
        seat_id="F18",
        status=SeatStatus.UNKNOWN
    )

    wheelchair = replace(
        a,
        seat_id="W01",
        seat_type=SeatType.WHEELCHAIR
    )

    companion = replace(
        a,
        seat_id="W02",
        seat_type=SeatType.COMPANION
    )

    aisle = replace(
        a,
        seat_id="AISLE01",
        seat_type=SeatType.AISLE
    )

    unknown_type = replace(
        a,
        seat_id="U01",
        seat_type=SeatType.UNKNOWN
    )

    check(
        a.is_available,
        "01 Available standard seat"
    )

    check(
        not occupied.is_available,
        "02 Reject occupied seat"
    )

    check(
        not reserved.is_available,
        "03 Reject reserved seat"
    )

    check(
        not disabled.is_available,
        "04 Reject disabled seat"
    )

    check(
        not unknown.is_available,
        "05 Reject unknown status"
    )

    check(
        not wheelchair.is_available,
        "06 Exclude wheelchair seat"
    )

    check(
        not companion.is_available,
        "07 Exclude companion seat"
    )

    check(
        not aisle.is_available,
        "08 Exclude aisle"
    )

    check(
        not unknown_type.is_available,
        "09 Reject unknown seat type"
    )

    check(
        a.has_position,
        "10 Valid seat position"
    )

    check(
        not replace(
            a,
            section_id=""
        ).has_position,
        "11 Reject missing section"
    )

    check(
        not replace(
            a,
            column_index=None
        ).has_position,
        "12 Reject missing position"
    )

    seat_map = SeatMap(
        source=SeatSource.MOCK,
        session_id="TEST_SESSION_001",
        status=SeatMapStatus.READY,
        seats=[
            a,
            b,
            occupied,
            reserved,
            disabled,
            unknown,
            wheelchair,
            companion,
            aisle,
            unknown_type
        ]
    )

    check(
        seat_map.is_ready,
        "13 Ready seat map"
    )

    check(
        seat_map.total_seats == 9,
        "14 Total seats excluding aisle"
    )

    check(
        seat_map.available_count == 2,
        "15 Available seat count"
    )

    check(
        seat_map.get_seat("F13") == a,
        "16 Find seat by ID"
    )

    check(
        seat_map.get_seat("NOT_FOUND") is None,
        "17 Missing seat handling"
    )

    check(
        seat_map.status_counts()["OCCUPIED"] == 1,
        "18 Status statistics"
    )

    check(
        seat_map.summary()["available_count"] == 2,
        "19 Seat map summary"
    )

    check(
        not replace(
            seat_map,
            seats=[]
        ).is_ready,
        "20 Reject empty seat map"
    )

    check(
        not replace(
            seat_map,
            session_id=""
        ).is_ready,
        "21 Reject missing session ID"
    )

    check(
        not replace(
            seat_map,
            seats=[a, a]
        ).is_ready,
        "22 Reject duplicate seat IDs"
    )

    check(
        not replace(
            seat_map,
            seats=[
                replace(a, seat_id="")
            ]
        ).is_ready,
        "23 Reject empty seat ID"
    )

    check(
        not replace(
            seat_map,
            seats=[
                replace(
                    a,
                    source=SeatSource.VIESHOW
                )
            ]
        ).is_ready,
        "24 Reject inconsistent source"
    )

    for index, status in enumerate(
        [
            SeatMapStatus.LOADING,
            SeatMapStatus.LOGIN_REQUIRED,
            SeatMapStatus.SESSION_EXPIRED,
            SeatMapStatus.RATE_LIMITED,
            SeatMapStatus.CAPTCHA,
            SeatMapStatus.BLOCKED,
            SeatMapStatus.ERROR,
            SeatMapStatus.UNKNOWN
        ],
        start=25
    ):

        invalid_map = replace(
            seat_map,
            status=status
        )

        check(
            not invalid_map.is_ready
            and invalid_map.available_count == 0,
            f"{index:02d} Protect {status.value}"
        )

    check(
        SeatMap(
            source=SeatSource.MOCK
        ).seats is not SeatMap(
            source=SeatSource.MOCK
        ).seats,
        "33 Independent seat lists"
    )

    print("=" * 55)

    selected = replace(
        a,
        status=SeatStatus.SELECTED
    )

    check(
        not selected.is_available,
        "34 Reject selected seat"
    )

    selected_map = replace(
        seat_map,
        seats=[selected, b]
    )

    check(
        selected_map.is_ready
        and selected_map.available_count == 1,
        "35 Exclude selected from available count"
    )

    check(
        selected_map.status_counts()["SELECTED"] == 1
        and selected_map.summary()["status_counts"]["SELECTED"] == 1,
        "36 Selected seat summary"
    )

    print("=" * 55)
    print("ALL 36 TESTS PASSED")

    print("=" * 55)


if __name__ == "__main__":
    main()

