"""Synthetic offline fixtures derived from public preview DOM observations."""
from dataclasses import replace
from datetime import timedelta
import unittest
from windows.browser.vieshow_public_seat_preview import (
    PREVIEW_PARSER_VERSION, PreviewIdentity, parse_preview,
    preview_url_identity, matches_expected, is_new_fresh_snapshot,
)

URL = ("https://sales.vscinemas.com.tw/VoucherTicketing/"
       "SessionSeats.aspx?CinemaCode=19&txtSessionId=492425")


def seat(code, style="danger"):
    return (f'<td><div class="DivSeat"><div class="label label-{style}" '
            f'title="{code}">{code[0]}</div></div></td>')


def image(path):
    return f'<td><div class="DivSeat"><img src="{path}"></div></td>'


def fixture(cells=None):
    if cells is None:
        cells = (seat("A03") + seat("L04", "info") +
                 image("Images/wheelchair_available.png") + image("images/Null.png"))
    return ('<html><body><form method="post">'
            '<span id="LabelMovie_strName">測試電影</span>'
            '<span id="LabelCinema_strName">測試影城</span>'
            '<span id="LabelScreen_strName">第3廳</span>'
            '<span id="LabelSession_dtmDateTime">2026-12-29 19:45</span>'
            '<table id="GridViewSessionSeats"><tbody><tr>' + cells +
            '</tr></tbody></table>'
            '<span class="label label-danger">已售出</span>'
            '<span id="LabelSystem_strTime">-系統時間 2026-12-19 03:40:43-</span>'
            '</form></body></html>')


class TestPublicPreview(unittest.TestCase):
    def setUp(self):
        self.result = parse_preview(fixture(), URL)

    def test_version(self):
        self.assertEqual(PREVIEW_PARSER_VERSION, "1.0.0")

    def test_identity(self):
        i = self.result.identity
        self.assertEqual((i.cinema_code, i.session_id, i.hall), ("19", "492425", "第3廳"))
        self.assertEqual(i.showtime.strftime("%Y-%m-%d %H:%M"), "2026-12-29 19:45")

    def test_seat_counts(self):
        s = self.result
        self.assertEqual((s.sold, s.non_sold_candidates, s.wheelchair, s.empty_cells,
                          s.total_visible_seats), (1, 1, 1, 1, 3))

    def test_sold_only(self):
        s = parse_preview(fixture(seat("A03")), URL)
        self.assertEqual((s.sold, s.non_sold_candidates), (1, 0))

    def test_no_booking(self):
        self.assertFalse(self.result.booking_ready)
        self.assertFalse(self.result.availability_confirmed)

    def test_wrong_host(self):
        with self.assertRaises(ValueError):
            parse_preview(fixture(), URL.replace("sales.vscinemas.com.tw", "evil.example"))

    def test_wrong_path(self):
        with self.assertRaises(ValueError):
            parse_preview(fixture(), URL.replace("SessionSeats.aspx", "Default.aspx"))

    def test_wrong_scheme(self):
        with self.assertRaises(ValueError):
            preview_url_identity(URL.replace("https:", "http:"))

    def test_duplicate_query(self):
        with self.assertRaises(ValueError):
            preview_url_identity(URL + "&CinemaCode=19")

    def test_unknown_query(self):
        with self.assertRaises(ValueError):
            preview_url_identity(URL.replace("CinemaCode", "Unknown"))

    def test_duplicate_identity(self):
        with self.assertRaises(ValueError):
            parse_preview(fixture().replace("</form>",
                          '<span id="LabelCinema_strName">X</span></form>'), URL)

    def test_missing_timestamp(self):
        with self.assertRaises(ValueError):
            parse_preview(fixture().replace("LabelSystem_strTime", "NONE"), URL)

    def test_bad_timestamp(self):
        with self.assertRaises(ValueError):
            parse_preview(fixture().replace("03:40:43", "25:40:43"), URL)

    def test_unknown_style(self):
        with self.assertRaises(ValueError):
            parse_preview(fixture(seat("A03", "success")), URL)

    def test_duplicate_seat(self):
        with self.assertRaises(ValueError):
            parse_preview(fixture(seat("A03") + seat("A03")), URL)

    def test_unknown_image(self):
        with self.assertRaises(ValueError):
            parse_preview(fixture(seat("A03") + image("unknown.png")), URL)

    def test_no_ordinary_seats(self):
        with self.assertRaises(ValueError):
            parse_preview(fixture(image("images/Null.png")), URL)

    def test_empty_html(self):
        with self.assertRaises(ValueError):
            parse_preview("", URL)

    def test_matching_independent_identity(self):
        i = self.result.identity
        expected = PreviewIdentity("19", "492425", "測試電影", "測試影城", "第3廳", i.showtime)
        self.assertTrue(matches_expected(self.result, expected))

    def test_same_time_other_session(self):
        self.assertFalse(matches_expected(self.result, replace(self.result.identity, session_id="494675")))

    def test_same_session_wrong_hall(self):
        self.assertFalse(matches_expected(self.result, replace(self.result.identity, hall="第8廳")))

    def test_fresh(self):
        self.assertTrue(is_new_fresh_snapshot(self.result, now=self.result.server_time + timedelta(seconds=30)))

    def test_stale(self):
        self.assertFalse(is_new_fresh_snapshot(self.result, now=self.result.server_time + timedelta(seconds=121)))

    def test_repeat(self):
        self.assertFalse(is_new_fresh_snapshot(self.result, now=self.result.server_time,
                         previous_server_time=self.result.server_time))

    def test_future(self):
        self.assertFalse(is_new_fresh_snapshot(self.result, now=self.result.server_time - timedelta(seconds=1)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
