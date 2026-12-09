from html.parser import HTMLParser
from collections import defaultdict, Counter
from math import isclose

from windows.core.seat_model import (
    Seat,
    SeatMap,
    SeatMapStatus,
    SeatSource
)

from windows.cinemas.showtimes_adapter import (
    ShowtimesAdapter
)

from windows.cinemas.showtimes_geometry import (
    parse_seat_geometry
)


PARSER_VERSION = "1.1.0"


class ShowtimesHTMLParser(HTMLParser):

    VOID_TAGS = {
        "area", "base", "br", "col", "embed",
        "hr", "img", "input", "link", "meta",
        "param", "source", "track", "wbr"
    }

    def __init__(self):

        super().__init__(convert_charrefs=True)

        self.containers = []
        self.buttons = None
        self.stack = []
        self.invalid = False

    def handle_starttag(self, tag, attrs):

        attributes = dict(attrs)

        classes = set(
            (attributes.get("class") or "").split()
        )

        is_container = (
            tag == "div"
            and {"relative", "mx-auto"}.issubset(classes)
        )

        if self.buttons is None:

            if is_container:

                if len(attrs) != len(attributes):
                    self.invalid = True

                self.buttons = []
                self.stack = ["div"]

            return

        if len(attrs) != len(attributes):
            self.invalid = True

        if is_container:
            self.invalid = True

        if tag == "button":

            if self.stack != ["div"]:
                self.invalid = True

            self.buttons.append(attributes)

        if tag not in self.VOID_TAGS:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):

        self.handle_starttag(tag, attrs)

        if tag not in self.VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):

        if self.buttons is None:
            return

        if not self.stack or self.stack[-1] != tag:
            self.invalid = True
            return

        self.stack.pop()

        if not self.stack:

            self.containers.append(self.buttons)
            self.buttons = None


def infer_horizontal_pitch(rows):

    candidates = Counter()

    for items in rows.values():

        ordered = sorted(
            items,
            key=lambda item: item[0].x
        )

        for previous, current in zip(
            ordered, ordered[1:]
        ):

            a = previous[0]
            b = current[0]

            if not isclose(
                a.width, b.width, abs_tol=0.01
            ):
                continue

            distance = b.x - a.x

            if (
                abs(int(a.number) - int(b.number)) == 1
                and a.width <= distance <= a.width * 1.25
            ):
                candidates[round(distance, 3)] += 1

    if len(candidates) != 1:
        return None

    pitch, count = candidates.most_common(1)[0]

    if count < 2:
        return None

    return pitch


def parse_showtimes_html(html, session_id="", *, diagnostic_only=False):

    result = SeatMap(
        source=SeatSource.SHOWTIMES,
        session_id=session_id,
        status=SeatMapStatus.UNKNOWN
    )

    def fail(message):

        result.seats.clear()
        result.status = SeatMapStatus.ERROR
        result.message = message

        return result

    parser = ShowtimesHTMLParser()

    try:

        parser.feed(html)
        parser.close()

        if (
            parser.invalid
            or parser.buttons is not None
            or len(parser.containers) != 1
        ):
            return fail(
                "Unsupported or missing seat container"
            )

        buttons = parser.containers[0]

        if not buttons:
            return fail("Empty seat container")

        rows = defaultdict(list)

        seat_ids = set()
        positions = set()
        row_positions = {}

        for attrs in buttons:

            geometry = parse_seat_geometry(attrs)

            if geometry is None:
                return fail("Invalid seat geometry")

            normalized_id = (
                int(geometry.row),
                int(geometry.number)
            )

            position = (
                geometry.x,
                geometry.y
            )

            if normalized_id in seat_ids:
                return fail("Duplicate seat ID")

            if position in positions:
                return fail("Duplicate seat position")

            seat_ids.add(normalized_id)
            positions.add(position)

            row_key = int(geometry.row)

            if row_key in row_positions:

                if not isclose(
                    row_positions[row_key],
                    geometry.y,
                    abs_tol=0.01
                ):
                    return fail(
                        "Inconsistent row geometry"
                    )

            else:
                row_positions[row_key] = geometry.y

            status, seat_type = (
                ShowtimesAdapter.classify_seat(attrs)
            )

            rows[row_key].append(
                (geometry, attrs, status, seat_type)
            )

        ordered_rows = sorted(
            rows,
            key=lambda row: row_positions[row]
        )

        previous_bottom = None

        for row in ordered_rows:

            top = min(
                item[0].y for item in rows[row]
            )

            bottom = max(
                item[0].y + item[0].height
                for item in rows[row]
            )

            if (
                previous_bottom is not None
                and top < previous_bottom - 0.01
            ):
                return fail(
                    "Overlapping row geometry"
                )

            previous_bottom = bottom

        pitch = infer_horizontal_pitch(rows)

        for row_index, row in enumerate(ordered_rows):

            items = sorted(
                rows[row],
                key=lambda item: item[0].x
            )

            section = 0
            previous = None

            for column_index, item in enumerate(items):

                geometry, attrs, status, seat_type = item

                if previous is not None:

                    distance = geometry.x - previous.x

                    if distance < previous.width - 0.01:
                        return fail(
                            "Overlapping seat geometry"
                        )

                    same_section = (
                        pitch is not None
                        and isclose(
                            distance,
                            pitch,
                            abs_tol=0.01
                        )
                        and isclose(
                            geometry.width,
                            previous.width,
                            abs_tol=0.01
                        )
                        and isclose(
                            geometry.height,
                            previous.height,
                            abs_tol=0.01
                        )
                        and abs(
                            int(geometry.number)
                            - int(previous.number)
                        ) == 1
                    )

                    if not same_section:
                        section += 1

                raw_status = (
                    "pressed="
                    + str(attrs.get("aria-pressed", ""))
                    + ";disabled="
                    + str("disabled" in attrs)
                    + ";aria-disabled="
                    + str(attrs.get("aria-disabled", ""))
                    + ";class="
                    + str(attrs.get("class", ""))
                )

                seat = Seat(
                    seat_id=geometry.seat_id,
                    row=geometry.row,
                    number=geometry.number,
                    row_index=row_index,
                    column_index=column_index,
                    section_id=f"R{row_index}-S{section}",
                    status=status,
                    seat_type=seat_type,
                    raw_status=raw_status,
                    source=SeatSource.SHOWTIMES
                )

                result.seats.append(seat)

                previous = geometry

        if diagnostic_only is True:
            ids = [seat.seat_id for seat in result.seats]

            if (
                not ids
                or any(not seat_id.strip() for seat_id in ids)
                or len(ids) != len(set(ids))
                or any(seat.source != result.source for seat in result.seats)
            ):
                return fail("Invalid diagnostic seat map")

            result.session_id = ""
            result.status = SeatMapStatus.UNKNOWN
            result.message = "Diagnostic only; session unverified"
            return result

        result.status = SeatMapStatus.READY

        if not result.is_ready:
            return fail("Invalid seat map")

        if pitch is None:
            result.message = (
                "Seat map parsed; adjacency unverified"
            )
        else:
            result.message = (
                f"Seat map parsed; horizontal pitch={pitch}px"
            )

        return result

    except Exception as exc:

        return fail(
            "HTML parsing failed: "
            + type(exc).__name__
        )
