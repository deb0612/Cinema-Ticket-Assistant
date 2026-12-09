import unittest

from windows.cinemas.showtimes_geometry import (
    parse_seat_geometry,
    GEOMETRY_VERSION
)


class TestShowtimesGeometry(unittest.TestCase):

    def make_attrs(self):
        return {
            "aria-label": "\u5ea7\u4f4d 10\u639214\u865f",
            "style": (
                "left: 576px; top: 360px; "
                "width: 32px; height: 32px;"
            )
        }

    def test_01_valid_geometry(self):
        s = parse_seat_geometry(self.make_attrs())
        self.assertIsNotNone(s)
        self.assertEqual(s.seat_id, "R10-S14")
        self.assertEqual(s.row, "10")
        self.assertEqual(s.number, "14")

    def test_02_coordinates(self):
        s = parse_seat_geometry(self.make_attrs())
        self.assertEqual(s.x, 576)
        self.assertEqual(s.y, 360)

    def test_03_dimensions(self):
        s = parse_seat_geometry(self.make_attrs())
        self.assertEqual(s.width, 32)
        self.assertEqual(s.height, 32)

    def test_04_center_coordinates(self):
        s = parse_seat_geometry(self.make_attrs())
        self.assertEqual(s.center_x, 592)
        self.assertEqual(s.center_y, 376)

    def test_05_missing_label(self):
        attrs = self.make_attrs()
        del attrs["aria-label"]
        self.assertIsNone(parse_seat_geometry(attrs))

    def test_06_invalid_label(self):
        attrs = self.make_attrs()
        attrs["aria-label"] = "Invalid seat"
        self.assertIsNone(parse_seat_geometry(attrs))

    def test_07_zero_row(self):
        attrs = self.make_attrs()
        attrs["aria-label"] = "\u5ea7\u4f4d 0\u639214\u865f"
        self.assertIsNone(parse_seat_geometry(attrs))

    def test_08_zero_seat_number(self):
        attrs = self.make_attrs()
        attrs["aria-label"] = "\u5ea7\u4f4d 10\u63920\u865f"
        self.assertIsNone(parse_seat_geometry(attrs))

    def test_09_missing_style(self):
        attrs = self.make_attrs()
        del attrs["style"]
        self.assertIsNone(parse_seat_geometry(attrs))

    def test_10_missing_coordinate(self):
        attrs = self.make_attrs()
        attrs["style"] = (
            "top: 360px; width: 32px; height: 32px;"
        )
        self.assertIsNone(parse_seat_geometry(attrs))

    def test_11_negative_coordinate(self):
        attrs = self.make_attrs()
        attrs["style"] = attrs["style"].replace(
            "576px", "-576px"
        )
        self.assertIsNone(parse_seat_geometry(attrs))

    def test_12_invalid_unit(self):
        attrs = self.make_attrs()
        attrs["style"] = attrs["style"].replace(
            "576px", "50%"
        )
        self.assertIsNone(parse_seat_geometry(attrs))

    def test_13_zero_width(self):
        attrs = self.make_attrs()
        attrs["style"] = attrs["style"].replace(
            "width: 32px", "width: 0px"
        )
        self.assertIsNone(parse_seat_geometry(attrs))

    def test_14_zero_height(self):
        attrs = self.make_attrs()
        attrs["style"] = attrs["style"].replace(
            "height: 32px", "height: 0px"
        )
        self.assertIsNone(parse_seat_geometry(attrs))

    def test_15_duplicate_property(self):
        attrs = self.make_attrs()
        attrs["style"] += "left: 100px;"
        self.assertIsNone(parse_seat_geometry(attrs))

    def test_16_decimal_coordinate(self):
        attrs = self.make_attrs()
        attrs["style"] = attrs["style"].replace(
            "576px", "576.5px"
        )
        s = parse_seat_geometry(attrs)
        self.assertIsNotNone(s)
        self.assertEqual(s.x, 576.5)

    def test_17_zero_coordinate(self):
        attrs = self.make_attrs()
        attrs["style"] = (
            "left: 0px; top: 0px; "
            "width: 32px; height: 32px;"
        )
        s = parse_seat_geometry(attrs)
        self.assertIsNotNone(s)
        self.assertEqual(s.x, 0)
        self.assertEqual(s.y, 0)


if __name__ == "__main__":
    print("=" * 60)
    print("Showtimes Geometry Unit Tests")
    print("Geometry version:", GEOMETRY_VERSION)
    print("=" * 60)

    unittest.main(verbosity=2)
