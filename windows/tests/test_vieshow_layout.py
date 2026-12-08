from pathlib import Path

from windows.cinemas.vieshow_html_parser import (
    parse_vieshow_html
)

from windows.core.seat_model import (
    SeatStatus,
    SeatType
)


def check(condition, message):

    if not condition:
        raise AssertionError(message)

    print("[PASS]", message)


def same_section(a, b):

    return (
        a.has_position
        and b.has_position
        and a.row_index == b.row_index
        and a.section_id == b.section_id
    )


def physically_adjacent(a, b):

    return (
        same_section(a, b)
        and abs(
            a.column_index - b.column_index
        ) == 1
    )


def available_pair(a, b):

    return (
        physically_adjacent(a, b)
        and a.is_available
        and b.is_available
    )


def main():

    print("=" * 55)
    print("Cinema Ticket Assistant")
    print("Vieshow Layout Validation Test")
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
        "LAYOUT_TEST_001"
    )

    check(
        seat_map.is_ready,
        "01 Seat map ready"
    )

    a1 = seat_map.get_seat("A-1")
    a2 = seat_map.get_seat("A-2")
    a3 = seat_map.get_seat("A-3")
    a4 = seat_map.get_seat("A-4")

    e10 = seat_map.get_seat("E-10")
    e11 = seat_map.get_seat("E-11")
    e12 = seat_map.get_seat("E-12")

    g15 = seat_map.get_seat("G-15")
    g16 = seat_map.get_seat("G-16")
    g17 = seat_map.get_seat("G-17")

    i14 = seat_map.get_seat("I-14")
    w2 = seat_map.get_seat("I-W2")
    w3 = seat_map.get_seat("I-W3")

    x1 = seat_map.get_seat("X-1")
    x2 = seat_map.get_seat("X-2")
    x3 = seat_map.get_seat("X-3")

    check(
        all(s.has_position for s in seat_map.seats),
        "02 All seats have layout positions"
    )

    check(
        available_pair(a1, a2),
        "03 Available pair A1 A2"
    )

    check(
        available_pair(a3, a4),
        "04 Available pair A3 A4"
    )

    check(
        not available_pair(a2, a3),
        "05 Reject pair across aisle"
    )

    check(
        not physically_adjacent(a1, a4),
        "06 Reject non-consecutive seats"
    )

    check(
        not physically_adjacent(a1, e10),
        "07 Reject different rows"
    )

    check(
        physically_adjacent(e10, e11),
        "08 Occupied seat preserves position"
    )

    check(
        not available_pair(e10, e11),
        "09 Reject occupied pair"
    )

    check(
        not available_pair(e10, e12),
        "10 Reject pair across occupied seat"
    )

    check(
        physically_adjacent(g15, g16),
        "11 Selected seat preserves position"
    )

    check(
        not available_pair(g15, g16),
        "12 Reject selected seat"
    )

    check(
        not physically_adjacent(g16, g17),
        "13 Preserve G16 G17 aisle"
    )

    check(
        physically_adjacent(i14, w2),
        "14 Wheelchair preserves position"
    )

    check(
        not available_pair(i14, w2),
        "15 Reject wheelchair pair"
    )

    check(
        w3.column_index - w2.column_index == 4,
        "16 Preserve multiple blank cells"
    )

    check(
        w2.section_id != w3.section_id,
        "17 Separate wheelchair sections"
    )

    check(
        not available_pair(x1, x2),
        "18 Reject unknown and disabled pair"
    )

    check(
        not available_pair(x2, x3),
        "19 Reject disabled and unknown pair"
    )

    check(
        not available_pair(a1, a1),
        "20 Reject same seat twice"
    )

    positions = [
        (s.row_index, s.column_index)
        for s in seat_map.seats
    ]

    check(
        len(positions) == len(set(positions)),
        "21 Unique physical positions"
    )

    available = seat_map.available_seats

    pairs = [
        (a.seat_id, b.seat_id)
        for index, a in enumerate(available)
        for b in available[index + 1:]
        if available_pair(a, b)
    ]

    check(
        set(pairs) == {
            ("A-1", "A-2"),
            ("A-3", "A-4")
        },
        "22 Correct available pair candidates"
    )

    print("=" * 55)
    print("ALL 22 TESTS PASSED")
    print("=" * 55)

    print("Available adjacent pairs:")

    for a, b in pairs:
        print(f"  {a} + {b}")


if __name__ == "__main__":
    main()

