from pathlib import PurePosixPath
from urllib.parse import urlsplit

from windows.core.seat_model import (
    Seat,
    SeatStatus,
    SeatType,
    SeatSource
)


ADAPTER_VERSION = "1.1.1"


class VieshowAdapter:

    source = SeatSource.VIESHOW

    @staticmethod
    def image_name(image_src):

        path = urlsplit(
            str(image_src or "")
        ).path

        return PurePosixPath(path).name.lower()

    @classmethod
    def classify_seat(
        cls,
        data_type,
        data_status,
        image_src,
        css_class=""
    ):

        data_type = str(data_type or "").strip()
        data_status = str(data_status or "").strip()

        image = cls.image_name(image_src)

        classes = set(
            str(css_class or "").lower().split()
        )

        if (
            data_type == "Special"
            and data_status == "4"
            and image == "wheelchair_available.png"
            and "unselectable" in classes
        ):
            return (
                SeatStatus.DISABLED,
                SeatType.WHEELCHAIR
            )

        if "unselectable" in classes:
            return (
                SeatStatus.DISABLED,
                SeatType.UNKNOWN
            )

        if (
            data_type == "Empty"
            and data_status == "0"
            and image == "standard_available.png"
        ):
            return (
                SeatStatus.AVAILABLE,
                SeatType.STANDARD
            )

        if (
            data_type == "Sold"
            and data_status == "1"
            and image == "sold.png"
        ):
            return (
                SeatStatus.OCCUPIED,
                SeatType.STANDARD
            )

        # Status 3: presumed cinema-reserved seats.
        # Internal status semantics are not officially verified.
        if (
            data_type == "Sold"
            and data_status == "3"
            and image == "sold.png"
        ):
            return (
                SeatStatus.RESERVED,
                SeatType.STANDARD
            )

        if (
            data_type == "Empty"
            and data_status == "5"
            and image == "standard_selected.png"
        ):
            return (
                SeatStatus.SELECTED,
                SeatType.STANDARD
            )

        return (
            SeatStatus.UNKNOWN,
            SeatType.UNKNOWN
        )

    @classmethod
    def parse_seat(
        cls,
        attributes,
        image_src="",
        display_number="",
        row_index=None,
        column_index=None,
        section_id=""
    ):

        seat_id = str(
            attributes.get("id") or ""
        ).strip()

        row = str(
            attributes.get("data-name") or ""
        ).strip()

        number = str(
            display_number or
            attributes.get("data-col") or ""
        ).strip()

        data_type = attributes.get(
            "data-type", ""
        )

        data_status = attributes.get(
            "data-status", ""
        )

        css_class = attributes.get(
            "class", ""
        )

        status, seat_type = cls.classify_seat(
            data_type,
            data_status,
            image_src,
            css_class
        )

        if not seat_id or not row or not number:
            status = SeatStatus.UNKNOWN
            seat_type = SeatType.UNKNOWN

        if (
            "disabled" in attributes
            or str(
                attributes.get("aria-disabled", "")
            ).lower() == "true"
        ):
            status = SeatStatus.DISABLED

        return Seat(
            seat_id=seat_id,
            row=row,
            number=number,
            row_index=row_index,
            column_index=column_index,
            section_id=section_id,
            status=status,
            seat_type=seat_type,
            raw_status=str(data_status or ""),
            source=cls.source
        )

