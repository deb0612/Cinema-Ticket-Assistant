from pathlib import Path

from windows.core.seat_model import (
    SeatStatus,
    SeatType,
    SeatSource,
    SeatMapStatus
)

from windows.cinemas.vieshow_html_parser import (
    parse_vieshow_html
)


def check(condition, message):

    if not condition:
        raise AssertionError(message)

    print("[PASS]", message)


def main():

    print("=" * 55)
    print("Cinema Ticket Assistant")
    print("Vieshow HTML Parser Integration Test")
    print("=" * 55)

    fixture = (
        Path(__file__).resolve().parent
        / "fixtures"
        / "vieshow_seats.html"
    )

    html = fixture.read_text(
        encoding="utf-8-sig"
    )

    seat_map = parse_vieshow_html(
        html,
        session_id="TEST_VIESHOW_001"
    )

    check(
        fixture.exists(),
        "01 HTML fixture exists"
    )

    check(
        seat_map.is_ready,
        "02 Seat map ready"
    )

    check(
        seat_map.source == SeatSource.VIESHOW,
        "03 Correct seat source"
    )

    check(
        seat_map.session_id == "TEST_VIESHOW_001",
        "04 Session identity"
    )

    check(
        seat_map.total_seats == 16,
        "05 Total seat count"
    )

    check(
        seat_map.available_count == 9,
        "06 Available seat count"
    )

    counts = seat_map.status_counts()

    check(
        counts["OCCUPIED"] == 1,
        "07 Occupied seat count"
    )

    check(
        counts["SELECTED"] == 1,
        "08 Selected seat count"
    )

    check(
        counts["DISABLED"] == 3,
        "09 Disabled seat count"
    )

    check(
        counts["UNKNOWN"] == 2,
        "10 Unknown seat count"
    )

    a1 = seat_map.get_seat("A-1")
    a2 = seat_map.get_seat("A-2")
    a3 = seat_map.get_seat("A-3")

    check(
        a1.status == SeatStatus.AVAILABLE,
        "11 Available seat classification"
    )

    check(
        seat_map.get_seat("E-11").status
        == SeatStatus.OCCUPIED,
        "12 Occupied seat classification"
    )

    check(
        seat_map.get_seat("G-16").status
        == SeatStatus.SELECTED,
        "13 Selected seat classification"
    )

    w2 = seat_map.get_seat("I-W2")

    check(
        w2.seat_type == SeatType.WHEELCHAIR,
        "14 Wheelchair classification"
    )

    check(
        w2.status == SeatStatus.DISABLED,
        "15 Wheelchair excluded"
    )

    check(
        w2.number == "W2",
        "16 Non-numeric seat number"
    )

    check(
        a1.number == "1",
        "17 Display number preserved"
    )

    check(
        a1.has_position,
        "18 Seat position available"
    )

    check(
        a1.row_index == a2.row_index,
        "19 Same row identification"
    )

    check(
        a2.column_index - a1.column_index == 1,
        "20 Consecutive column positions"
    )

    check(
        a1.section_id == a2.section_id,
        "21 Same section identification"
    )

    check(
        a3.column_index - a2.column_index == 2,
        "22 Preserve blank cell position"
    )

    check(
        a2.section_id != a3.section_id,
        "23 Section separation"
    )

    g16 = seat_map.get_seat("G-16")
    g17 = seat_map.get_seat("G-17")

    check(
        g16.section_id != g17.section_id,
        "24 G16 G17 aisle separation"
    )

    check(
        seat_map.get_seat("X-1").status
        == SeatStatus.UNKNOWN,
        "25 Reject contradictory attributes"
    )

    check(
        not seat_map.get_seat("X-2").is_available,
        "26 Reject unselectable seat"
    )

    check(
        not seat_map.get_seat("X-3").is_available,
        "27 Reject unknown seat"
    )

    check(
        not parse_vieshow_html(
            "",
            "TEST"
        ).is_ready,
        "28 Reject empty HTML"
    )

    check(
        not parse_vieshow_html(
            "<html>Login required</html>",
            "TEST"
        ).is_ready,
        "29 Reject missing seat table"
    )

    check(
        not parse_vieshow_html(
            html,
            ""
        ).is_ready,
        "30 Reject missing session ID"
    )

    duplicate = html.replace(
        'id="A-2"',
        'id="A-1"'
    )

    check(
        not parse_vieshow_html(
            duplicate,
            "TEST"
        ).is_ready,
        "31 Reject duplicate seat IDs"
    )

    check(
        not parse_vieshow_html(
            html + html,
            "TEST"
        ).is_ready,
        "32 Reject multiple seat tables"
    )

    truncated = html.split("</table>")[0]

    check(
        not parse_vieshow_html(
            truncated,
            "TEST"
        ).is_ready,
        "33 Reject incomplete seat table"
    )

    unsupported = html.replace(
        'id="A-1"',
        'id="A-1" colspan="2"'
    )

    check(
        not parse_vieshow_html(
            unsupported,
            "TEST"
        ).is_ready,
        "34 Reject unsupported column span"
    )

    print("=" * 55)
    print("ALL 34 TESTS PASSED")
    print("=" * 55)

    print("Seat map summary:")

    for key, value in seat_map.summary().items():

        print(f"{key}: {value}")


if __name__ == "__main__":
    main()

