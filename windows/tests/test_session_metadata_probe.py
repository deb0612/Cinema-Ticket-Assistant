import unittest
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch

from windows.core.capture_model import (
    CaptureResult,
    CaptureStatus,
    PageSnapshot,
    utc_now,
)

from windows.core.seat_model import SeatSource

from windows.browser.session_metadata_probe import (
    PROBE_VERSION,
    FIELD_GROUPS,
    FIELD_LOOKUP,
    ProbeStatus,
    MetadataProbeReport,
    SessionMetadataProbe,
    normalize_name,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"

VIESHOW_URL = (
    "https://sales.vscinemas.com.tw"
    "/VieShowTicketT2/Home/SelectSeats"
)

SHOWTIMES_URL = (
    "https://www.showtimes.com.tw"
    "/ticketing/cart/selectSeats"
)


def make_capture(
    html,
    source=SeatSource.VIESHOW,
    url=None,
    age=0,
    session_id="",
):
    now = utc_now()
    captured_at = now - timedelta(seconds=age)

    if url is None:
        url = (
            VIESHOW_URL
            if source is SeatSource.VIESHOW
            else SHOWTIMES_URL
        )

    snapshot = PageSnapshot(
        request_id="METADATA_TEST",
        source=source,
        page_url=url,
        html=html,
        session_id=session_id,
        navigation_id=1,
        captured_at=captured_at,
    )

    return CaptureResult(
        request_id="METADATA_TEST",
        status=CaptureStatus.SUCCESS,
        snapshot=snapshot,
        completed_at=max(now, captured_at),
    )


class TestSessionMetadataProbe(unittest.TestCase):

    def analyze(self, html, **kwargs):
        return SessionMetadataProbe.analyze(
            make_capture(html, **kwargs)
        )

    def check_category(self, html, category):
        report = self.analyze(html)
        self.assertTrue(report.is_success)
        self.assertIn(category, report.detected_categories)

    def check_field(self, html, field):
        report = self.analyze(html)
        self.assertTrue(report.is_success)
        self.assertEqual(report.candidate_count, 1)
        self.assertEqual(report.candidates[0].field_name, field)

    def check_fixture(self, filename, source, live=False):
        path = FIXTURES / filename

        if live and not path.exists():
            self.skipTest("Local live fixture unavailable")

        html = path.read_text(encoding="utf-8-sig")
        report = self.analyze(html, source=source)

        self.assertTrue(report.is_success)
        self.assertEqual(report.source, source.value)
        self.assertFalse(report.session_verified)
        self.assertFalse(report.is_booking_ready)

        if live:
            print(
                "\n[" + source.value + " SAVED FIXTURE]",
                report.summary(),
            )

    def test_01_version(self):
        self.assertEqual(PROBE_VERSION, "1.0.1")

    def test_02_status_count(self):
        self.assertEqual(len(ProbeStatus), 7)

    def test_03_category_count(self):
        self.assertEqual(len(FIELD_GROUPS), 6)

    def test_04_field_count(self):
        self.assertEqual(len(FIELD_LOOKUP), 27)

    def test_05_default_report(self):
        report = MetadataProbeReport()
        self.assertFalse(report.is_success)
        self.assertFalse(report.session_verified)
        self.assertFalse(report.is_booking_ready)
        self.assertEqual(report.candidate_count, 0)

    def test_06_camel_case(self):
        self.assertEqual(
            normalize_name("SessionId"), "sessionid"
        )

    def test_07_data_prefix(self):
        self.assertEqual(
            normalize_name("data-session-id"), "sessionid"
        )

    def test_08_underscore(self):
        self.assertEqual(
            normalize_name("movie_name"), "moviename"
        )

    def test_09_whitespace(self):
        self.assertEqual(
            normalize_name("  cinemaCode  "), "cinemacode"
        )

    def test_10_invalid_name(self):
        for value in (None, 123, [], {}):
            self.assertEqual(normalize_name(value), "")

    def test_11_session_category(self):
        self.check_category(
            '<input name="txtSessionId" value="123">',
            "SESSION",
        )

    def test_12_cinema_category(self):
        self.check_category(
            '<div data-cinema-code="32"></div>',
            "CINEMA",
        )

    def test_13_movie_category(self):
        self.check_category(
            '<input name="movieName" value="Test">',
            "MOVIE",
        )

    def test_14_date_category(self):
        self.check_category(
            '<div data-show-date="2026-12-20"></div>',
            "DATE",
        )

    def test_15_time_category(self):
        self.check_category(
            '<div id="sessionTime">16:30</div>',
            "TIME",
        )

    def test_16_hall_category(self):
        self.check_category(
            '<div data-hall-name="IMAX"></div>',
            "HALL",
        )

    def test_17_id_attribute(self):
        self.check_field(
            '<div id="sessionId"></div>',
            "sessionid",
        )

    def test_18_name_attribute(self):
        self.check_field(
            '<input name="movieCode" value="ABC">',
            "moviecode",
        )

    def test_19_data_attribute(self):
        self.check_field(
            '<div data-cinema-id="32"></div>',
            "cinemaid",
        )

    def test_20_meta_property(self):
        self.check_field(
            '<meta property="movieTitle" content="Test">',
            "movietitle",
        )

    def test_21_duplicate_occurrences(self):
        report = self.analyze(
            '<div id="sessionId"></div>'
            '<input name="sessionId" value="123">'
            '<div data-session-id="456"></div>'
        )
        self.assertTrue(report.is_success)
        self.assertEqual(report.candidate_count, 1)
        self.assertEqual(
            report.candidates[0].occurrence_count, 3
        )

    def test_22_all_categories(self):
        report = self.analyze(
            '<div data-session-id="123"></div>'
            '<div data-cinema-code="32"></div>'
            '<div data-movie-name="Test"></div>'
            '<div data-show-date="2026-12-20"></div>'
            '<div data-show-time="16:30"></div>'
            '<div data-hall-name="IMAX"></div>'
        )
        self.assertTrue(report.is_success)
        self.assertEqual(report.candidate_count, 6)
        self.assertEqual(len(report.detected_categories), 6)

    def test_23_invalid_capture(self):
        self.assertEqual(
            SessionMetadataProbe.analyze(None).status,
            ProbeStatus.INVALID_CAPTURE,
        )

    def test_24_failed_capture(self):
        capture = CaptureResult(status=CaptureStatus.TIMEOUT)
        self.assertEqual(
            SessionMetadataProbe.analyze(capture).status,
            ProbeStatus.INVALID_CAPTURE,
        )

    def test_25_empty_html(self):
        self.assertEqual(
            self.analyze("").status,
            ProbeStatus.INVALID_CAPTURE,
        )

    def test_26_wrong_page(self):
        report = self.analyze(
            '<div id="sessionId"></div>',
            url="https://www.vscinemas.com.tw/",
        )
        self.assertEqual(report.status, ProbeStatus.WRONG_PAGE)

    def test_27_wrong_origin(self):
        report = self.analyze(
            '<div id="sessionId"></div>',
            url="https://example.com/",
        )
        self.assertEqual(
            report.status, ProbeStatus.INVALID_CAPTURE
        )

    def test_28_stale_capture(self):
        report = self.analyze(
            '<div id="sessionId"></div>', age=10
        )
        self.assertEqual(report.status, ProbeStatus.STALE_CAPTURE)

    def test_29_future_capture(self):
        report = self.analyze(
            '<div id="sessionId"></div>', age=-10
        )
        self.assertEqual(report.status, ProbeStatus.STALE_CAPTURE)

    def test_30_html_size_limit(self):
        with patch(
            "windows.browser.session_metadata_probe.MAX_HTML_LENGTH",
            100,
        ):
            report = self.analyze("<html>" + "X" * 200 + "</html>")

        self.assertEqual(
            report.status, ProbeStatus.HTML_TOO_LARGE
        )

    def test_31_sensitive_values_not_exposed(self):
        report = self.analyze(
            '<input name="sessionId" value="PRIVATE_SESSION_VALUE">'
            '<div data-movie-name="PRIVATE_MOVIE_VALUE"></div>'
        )
        self.assertTrue(report.is_success)

        for secret in ("PRIVATE_SESSION_VALUE", "PRIVATE_MOVIE_VALUE"):
            self.assertNotIn(secret, str(report.summary()))
            self.assertNotIn(secret, repr(report))

    def test_32_unknown_fields_ignored(self):
        report = self.analyze(
            '<input name="password" value="PRIVATE">'
            '<input name="csrfToken" value="PRIVATE">'
            '<div data-cookie="PRIVATE"></div>'
            '<div data-access-token="PRIVATE"></div>'
        )
        self.assertTrue(report.is_success)
        self.assertEqual(report.candidate_count, 0)

    def test_33_script_content_ignored(self):
        report = self.analyze(
            '<script>var sessionId = "PRIVATE";</script>'
        )
        self.assertTrue(report.is_success)
        self.assertEqual(report.candidate_count, 0)

    def test_34_comments_ignored(self):
        report = self.analyze(
            '<!-- <input name="sessionId" value="PRIVATE"> -->'
        )
        self.assertTrue(report.is_success)
        self.assertEqual(report.candidate_count, 0)

    def test_35_session_never_verified(self):
        report = self.analyze(
            '<input name="sessionId" value="123">',
            session_id="PRIVATE_CAPTURE_SESSION",
        )
        self.assertTrue(report.has_session_candidate)
        self.assertFalse(report.session_verified)
        self.assertFalse(report.is_booking_ready)
        self.assertNotIn(
            "PRIVATE_CAPTURE_SESSION", str(report.summary())
        )

    def test_36_summary_protection(self):
        summary = self.analyze(
            '<div data-session-id="123"></div>'
        ).summary()

        self.assertFalse(summary["session_verified"])
        self.assertFalse(summary["is_booking_ready"])

        for key in ("html", "session_id", "page_url", "cookie", "token"):
            self.assertNotIn(key, summary)

    def test_37_vieshow_synthetic_fixture(self):
        self.check_fixture(
            "vieshow_seats.html", SeatSource.VIESHOW
        )

    def test_38_showtimes_synthetic_fixture(self):
        self.check_fixture(
            "showtimes_seats.html", SeatSource.SHOWTIMES
        )

    def test_39_vieshow_live_fixture(self):
        self.check_fixture(
            "vieshow_live_seats.html",
            SeatSource.VIESHOW,
            live=True,
        )

    def test_40_showtimes_live_fixture(self):
        self.check_fixture(
            "showtimes_live_seats.html",
            SeatSource.SHOWTIMES,
            live=True,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
