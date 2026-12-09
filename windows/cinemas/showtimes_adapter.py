from windows.core.seat_model import (
    SeatStatus,
    SeatType,
    SeatSource
)


ADAPTER_VERSION = "1.0.0"


class ShowtimesAdapter:

    source = SeatSource.SHOWTIMES

    @classmethod
    def classify_seat(cls, attributes):

        classes = set(
            (attributes.get("class") or "").split()
        )

        pressed = attributes.get(
            "aria-pressed", ""
        ).strip().lower()

        disabled = (
            "disabled" in attributes
            or str(
                attributes.get("aria-disabled", "")
            ).lower() == "true"
        )

        white = "bg-white" in classes
        gray = "bg-gray-200" in classes
        selected = "seat-selected" in classes
        blocked = "cursor-not-allowed" in classes

        if (
            not disabled
            and pressed == "false"
            and white
            and not gray
            and not selected
            and not blocked
        ):
            return (
                SeatStatus.AVAILABLE,
                SeatType.STANDARD
            )

        if (
            disabled
            and pressed == "false"
            and gray
            and blocked
            and not white
            and not selected
        ):
            return (
                SeatStatus.OCCUPIED,
                SeatType.STANDARD
            )

        if (
            not disabled
            and pressed == "true"
            and selected
            and not white
            and not gray
            and not blocked
        ):
            return (
                SeatStatus.SELECTED,
                SeatType.STANDARD
            )

        if disabled:
            return (
                SeatStatus.DISABLED,
                SeatType.UNKNOWN
            )

        return (
            SeatStatus.UNKNOWN,
            SeatType.UNKNOWN
        )
