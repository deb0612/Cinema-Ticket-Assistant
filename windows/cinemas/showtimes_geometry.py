import re
import math
from dataclasses import dataclass


GEOMETRY_VERSION = "1.0.0"


@dataclass(frozen=True)
class ShowtimesGeometry:

    seat_id: str
    row: str
    number: str

    x: float
    y: float
    width: float
    height: float

    @property
    def center_x(self):
        return self.x + self.width / 2

    @property
    def center_y(self):
        return self.y + self.height / 2


def parse_seat_geometry(attributes):

    label = attributes.get("aria-label") or ""

    match = re.fullmatch(
        r"\u5ea7\u4f4d\s*([0-9]+)\s*\u6392\s*([0-9]+)\s*\u865f",
        label.strip()
    )

    if not match:
        return None

    row, number = match.groups()

    if int(row) <= 0 or int(number) <= 0:
        return None

    style = attributes.get("style") or ""

    properties = {}

    for item in style.split(";"):

        if ":" not in item:
            continue

        key, value = item.split(":", 1)

        key = key.strip().lower()

        if key in properties:
            return None

        properties[key] = value.strip()

    coordinates = {}

    for key in ("left", "top", "width", "height"):

        value = properties.get(key, "")

        match = re.fullmatch(
            r"([0-9]+(?:\.[0-9]+)?)px",
            value
        )

        if not match:
            return None

        numeric = float(match.group(1))

        if not math.isfinite(numeric):
            return None

        coordinates[key] = numeric

    if coordinates["width"] <= 0:
        return None

    if coordinates["height"] <= 0:
        return None

    return ShowtimesGeometry(
        seat_id=f"R{row}-S{number}",
        row=row,
        number=number,
        x=coordinates["left"],
        y=coordinates["top"],
        width=coordinates["width"],
        height=coordinates["height"]
    )
