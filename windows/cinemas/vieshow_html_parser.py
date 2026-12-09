from html.parser import HTMLParser

from windows.core.seat_model import (
    SeatMap,
    SeatMapStatus,
    SeatType,
    SeatSource
)

from windows.cinemas.vieshow_adapter import (
    VieshowAdapter
)


PARSER_VERSION = "1.1.0"


class VieshowHTMLParser(HTMLParser):

    def __init__(self):

        super().__init__(convert_charrefs=True)

        self.tables = []
        self.table_depth = 0
        self.rows = None
        self.row = None
        self.cell = None
        self.in_p = False
        self.invalid = False

    def handle_starttag(self, tag, attrs):

        attrs = dict(attrs)

        if tag == "table":

            if self.table_depth:
                self.table_depth += 1
                self.invalid = True
                return

            classes = (
                attrs.get("class") or ""
            ).split()

            if "Seating-Area" in classes:

                self.table_depth = 1
                self.rows = []

            return

        if self.table_depth != 1:
            return

        if tag == "tr":

            if self.row is not None:
                self.invalid = True

            self.row = []

        elif tag == "td" and self.row is not None:

            if self.cell is not None:
                self.invalid = True

            self.cell = {
                "attributes": attrs,
                "image_src": "",
                "display_number": "",
                "text": ""
            }

            if (
                attrs.get("colspan", "1") != "1"
                or attrs.get("rowspan", "1") != "1"
            ):
                self.invalid = True

        elif tag == "p" and self.cell is not None:

            self.in_p = True

        elif tag == "img" and self.cell is not None:

            if self.cell["image_src"]:
                self.invalid = True

            self.cell["image_src"] = (
                attrs.get("src") or ""
            )

    def handle_data(self, data):

        if self.table_depth != 1:
            return

        if self.cell is None:
            return

        self.cell["text"] += data

        if self.in_p:
            self.cell["display_number"] += data

    def handle_endtag(self, tag):

        if not self.table_depth:
            return

        if tag == "table":

            self.table_depth -= 1

            if self.table_depth == 0:

                if self.row is not None or self.cell is not None:
                    self.invalid = True

                self.tables.append(self.rows)
                self.rows = None

            return

        if self.table_depth != 1:
            return

        if tag == "p":

            self.in_p = False

        elif tag == "td":

            if self.cell is not None and self.row is not None:

                self.row.append(self.cell)

            self.cell = None
            self.in_p = False

        elif tag == "tr":

            if self.cell is not None:
                self.invalid = True

            if self.row is not None:

                self.rows.append(self.row)

            self.row = None
            self.cell = None
            self.in_p = False


def parse_vieshow_html(html, session_id="", *, diagnostic_only=False):

    parser = VieshowHTMLParser()

    result = SeatMap(
        source=SeatSource.VIESHOW,
        session_id=session_id,
        status=SeatMapStatus.UNKNOWN
    )

    try:

        parser.feed(html)
        parser.close()

    except Exception:

        result.status = SeatMapStatus.ERROR
        result.message = "HTML parsing failed"
        return result

    if (
        parser.invalid
        or parser.table_depth
        or len(parser.tables) != 1
    ):

        result.status = SeatMapStatus.ERROR
        result.message = "Unsupported or missing seat table"
        return result

    rows = parser.tables[0]

    for row_index, cells in enumerate(rows):

        section = 0
        previous_was_seat = False

        for column_index, cell in enumerate(cells):

            attrs = cell["attributes"]

            is_seat = (
                "id" in attrs
                and "data-name" in attrs
                and "data-type" in attrs
            )

            if not is_seat:

                if previous_was_seat:
                    section += 1

                previous_was_seat = False
                continue

            seat = VieshowAdapter.parse_seat(
                attributes=attrs,
                image_src=cell["image_src"],
                display_number=cell["display_number"],
                row_index=row_index,
                column_index=column_index,
                section_id=f"R{row_index}-S{section}"
            )

            result.seats.append(seat)

            previous_was_seat = True

    if diagnostic_only is True:
        ids = [seat.seat_id for seat in result.seats]

        if (
            not ids
            or any(not seat_id.strip() for seat_id in ids)
            or len(ids) != len(set(ids))
            or any(seat.source != result.source for seat in result.seats)
        ):
            result.seats.clear()
            result.status = SeatMapStatus.ERROR
            result.message = "Invalid diagnostic seat map"
            return result

        result.session_id = ""
        result.status = SeatMapStatus.UNKNOWN
        result.message = "Diagnostic only; session unverified"
        return result

    result.status = SeatMapStatus.READY

    if not result.is_ready:

        result.status = SeatMapStatus.ERROR
        result.message = "Invalid seat map"

    return result

