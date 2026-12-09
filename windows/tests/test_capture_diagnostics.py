import unittest
from pathlib import Path
from datetime import timedelta
from dataclasses import replace
from unittest.mock import patch

from windows.core.capture_model import (
    CaptureResult,
    CaptureStatus,
    PageSnapshot,
    utc_now,
)

from windows.core.seat_model import (
    SeatSource,
    SeatMap,
    SeatMapStatus,
)

from windows.browser.capture_diagnostics import (
    ANALYZER_VERSION,
    DiagnosticStatus,
    DiagnosticReport,
    CaptureDiagnosticAnalyzer,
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


def read_fixture(name):
    path = FIXTURES / name

    try:
        return path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        if name in (
            "vieshow_live_seats.html",
            "showtimes_live_seats.html",
        ):
            raise unittest.SkipTest(
                f"Optional live fixture missing: {name}"
            )
        raise


def make_capture(
    html,
    source=SeatSource.VIESHOW,
    url=None,
    age=0,
    session_id="",
):
    now = utc_now()

    if url is None:
        url = (
            VIESHOW_URL
            if source is SeatSource.VIESHOW
            else SHOWTIMES_URL
        )

    snapshot = PageSnapshot(
        request_id="TEST_CAPTURE",
        source=source,
        page_url=url,
        html=html,
        session_id=session_id,
        navigation_id=1,
        captured_at=now - timedelta(seconds=age),
    )

    return CaptureResult(
        request_id="TEST_CAPTURE",
        status=CaptureStatus.SUCCESS,
        snapshot=snapshot,
        completed_at=now,
    )


class TestCaptureDiagnostics(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.v_html = read_fixture(
            "vieshow_seats.html"
        )

        cls.s_html = read_fixture(
            "showtimes_seats.html"
        )

    def analyze(self, capture, **kwargs):
        return CaptureDiagnosticAnalyzer.analyze(
            capture, **kwargs
        )

    def vieshow(self):
        return self.analyze(
            make_capture(self.v_html)
        )

    def showtimes(self):
        return self.analyze(
            make_capture(
                self.s_html,
                SeatSource.SHOWTIMES,
            )
        )

    # Version and defaults

    def test_01_version(self):
        self.assertEqual(
            ANALYZER_VERSION, "1.0.1"
        )

    def test_02_default_not_success(self):
        self.assertFalse(
            DiagnosticReport().is_success
        )

    def test_03_default_not_booking_ready(self):
        self.assertFalse(
            DiagnosticReport().is_booking_ready
        )

    # Vieshow diagnostics

    def test_04_vieshow_success(self):
        self.assertTrue(
            self.vieshow().is_success
        )

    def test_05_vieshow_source(self):
        self.assertEqual(
            self.vieshow().source, "VIESHOW"
        )

    def test_06_vieshow_total(self):
        self.assertEqual(
            self.vieshow().total_seats, 16
        )

    def test_07_vieshow_available(self):
        self.assertEqual(
            self.vieshow().available_seats, 9
        )

    def test_08_vieshow_status_counts(self):
        report = self.vieshow()

        self.assertEqual(
            (
                report.occupied_seats,
                report.reserved_seats,
                report.selected_seats,
                report.disabled_seats,
                report.unknown_seats,
            ),
            (1, 0, 1, 3, 2),
        )

    def test_09_vieshow_selected_ids(self):
        report = self.vieshow()

        self.assertEqual(
            len(report.selected_seat_ids), 1
        )

        self.assertTrue(
            report.selected_seat_ids[0]
        )

    # Showtimes diagnostics

    def test_10_showtimes_success(self):
        self.assertTrue(
            self.showtimes().is_success
        )

    def test_11_showtimes_source(self):
        self.assertEqual(
            self.showtimes().source, "SHOWTIMES"
        )

    def test_12_showtimes_total(self):
        self.assertEqual(
            self.showtimes().total_seats, 15
        )

    def test_13_showtimes_available(self):
        self.assertEqual(
            self.showtimes().available_seats, 11
        )

    def test_14_showtimes_status_total(self):
        report = self.showtimes()

        total = sum((
            report.available_seats,
            report.occupied_seats,
            report.reserved_seats,
            report.selected_seats,
            report.disabled_seats,
            report.unknown_seats,
        ))

        self.assertEqual(
            total, report.total_seats
        )

    def test_15_showtimes_selected_ids(self):
        report = self.showtimes()

        self.assertEqual(
            len(report.selected_seat_ids),
            report.selected_seats,
        )

    # Real saved fixtures

    def test_16_vieshow_live_total(self):
        report = self.analyze(
            make_capture(
                read_fixture(
                    "vieshow_live_seats.html"
                )
            )
        )

        self.assertTrue(report.is_success)
        self.assertEqual(
            report.total_seats, 223
        )

    def test_17_vieshow_live_counts(self):
        report = self.analyze(
            make_capture(
                read_fixture(
                    "vieshow_live_seats.html"
                )
            )
        )

        self.assertTrue(report.is_success)

        self.assertEqual(
            (
                report.available_seats,
                report.occupied_seats,
                report.reserved_seats,
                report.selected_seats,
                report.disabled_seats,
                report.unknown_seats,
            ),
            (151, 64, 4, 1, 3, 0),
        )

    def test_18_showtimes_live_total(self):
        report = self.analyze(
            make_capture(
                read_fixture(
                    "showtimes_live_seats.html"
                ),
                SeatSource.SHOWTIMES,
            )
        )

        self.assertTrue(report.is_success)
        self.assertEqual(
            report.total_seats, 107
        )

    def test_19_showtimes_live_counts(self):
        report = self.analyze(
            make_capture(
                read_fixture(
                    "showtimes_live_seats.html"
                ),
                SeatSource.SHOWTIMES,
            )
        )

        self.assertTrue(report.is_success)

        self.assertEqual(
            (
                report.available_seats,
                report.occupied_seats,
                report.selected_seats,
            ),
            (99, 7, 1),
        )

    # Invalid capture and page handling

    def test_20_invalid_object(self):
        self.assertEqual(
            self.analyze(None).status,
            DiagnosticStatus.INVALID_CAPTURE,
        )

    def test_21_failed_capture(self):
        capture = CaptureResult(
            status=CaptureStatus.TIMEOUT
        )

        self.assertEqual(
            self.analyze(capture).status,
            DiagnosticStatus.INVALID_CAPTURE,
        )

    def test_22_empty_html(self):
        self.assertEqual(
            self.analyze(
                make_capture("")
            ).status,
            DiagnosticStatus.INVALID_CAPTURE,
        )

    def test_23_wrong_page(self):
        capture = make_capture(
            self.v_html,
            url="https://www.vscinemas.com.tw/",
        )

        self.assertEqual(
            self.analyze(capture).status,
            DiagnosticStatus.WRONG_PAGE,
        )

    def test_24_wrong_origin(self):
        capture = make_capture(
            self.v_html,
            url="https://example.com/",
        )

        self.assertEqual(
            self.analyze(capture).status,
            DiagnosticStatus.INVALID_CAPTURE,
        )

    # Snapshot freshness

    def test_25_fresh_snapshot(self):
        self.assertTrue(
            self.analyze(
                make_capture(self.v_html)
            ).is_success
        )

    def test_26_expired_snapshot(self):
        capture = make_capture(
            self.v_html, age=10
        )

        self.assertEqual(
            self.analyze(capture).status,
            DiagnosticStatus.STALE_CAPTURE,
        )

    def test_27_future_snapshot(self):
        capture = make_capture(
            self.v_html, age=-10
        )

        capture = replace(
            capture,
            completed_at=(
                capture.snapshot.captured_at
            ),
        )

        self.assertEqual(
            self.analyze(capture).status,
            DiagnosticStatus.STALE_CAPTURE,
        )

    def test_28_invalid_max_age(self):
        self.assertEqual(
            self.analyze(
                make_capture(self.v_html),
                max_age_seconds=0,
            ).status,
            DiagnosticStatus.STALE_CAPTURE,
        )

    # Parser failure handling

    def test_29_vieshow_invalid_structure(self):
        report = self.analyze(
            make_capture(
                "<html>No seat table</html>"
            )
        )

        self.assertEqual(
            report.status,
            DiagnosticStatus.PARSER_ERROR,
        )

    def test_30_showtimes_invalid_structure(self):
        report = self.analyze(
            make_capture(
                "<html>No seat container</html>",
                SeatSource.SHOWTIMES,
            )
        )

        self.assertEqual(
            report.status,
            DiagnosticStatus.PARSER_ERROR,
        )

    def test_31_parser_exception(self):
        with patch(
            "windows.browser.capture_diagnostics."
            "parse_vieshow_html",
            side_effect=RuntimeError(
                "PRIVATE_EXCEPTION_CONTENT"
            ),
        ):
            report = self.vieshow()

        self.assertEqual(
            report.status,
            DiagnosticStatus.ERROR,
        )

        self.assertNotIn(
            "PRIVATE_EXCEPTION_CONTENT",
            str(report.summary()),
        )

    def test_32_invalid_diagnostic_map(self):
        invalid_map = SeatMap(
            source=SeatSource.VIESHOW,
            status=SeatMapStatus.UNKNOWN,
        )

        with patch(
            "windows.browser.capture_diagnostics."
            "parse_vieshow_html",
            return_value=invalid_map,
        ):
            report = self.vieshow()

        self.assertEqual(
            report.status,
            DiagnosticStatus.INVALID_SEAT_MAP,
        )

    # Privacy and booking protection

    def test_33_vieshow_not_booking_ready(self):
        self.assertFalse(
            self.vieshow().is_booking_ready
        )

    def test_34_showtimes_not_booking_ready(self):
        self.assertFalse(
            self.showtimes().is_booking_ready
        )

    def test_35_session_not_verified(self):
        self.assertFalse(
            self.vieshow().session_verified
        )

        self.assertFalse(
            self.showtimes().session_verified
        )

    def test_36_supplied_session_not_trusted(self):
        report = self.analyze(
            make_capture(
                self.v_html,
                session_id="PRIVATE_SESSION_ID",
            )
        )

        self.assertTrue(report.is_success)
        self.assertFalse(report.session_verified)
        self.assertFalse(report.is_booking_ready)

        self.assertNotIn(
            "PRIVATE_SESSION_ID",
            str(report.summary()),
        )

    def test_37_html_not_exposed(self):
        html = (
            "<!-- PRIVATE_HTML_MARKER -->"
            + self.v_html
        )

        report = self.analyze(
            make_capture(html)
        )

        self.assertTrue(report.is_success)

        self.assertNotIn(
            "PRIVATE_HTML_MARKER",
            str(report.summary()),
        )

        self.assertNotIn(
            "PRIVATE_HTML_MARKER",
            repr(report),
        )

    def test_38_html_length_preserved(self):
        self.assertEqual(
            self.vieshow().html_length,
            len(self.v_html),
        )

    def test_39_parser_status_unverified(self):
        self.assertEqual(
            self.vieshow().parser_status,
            "UNKNOWN",
        )

        self.assertEqual(
            self.showtimes().parser_status,
            "UNKNOWN",
        )

    def test_40_summary_booking_protection(self):
        for report in (
            self.vieshow(),
            self.showtimes(),
        ):
            summary = report.summary()

            self.assertFalse(
                summary["is_booking_ready"]
            )

            self.assertFalse(
                summary["session_verified"]
            )

            self.assertNotIn("html", summary)
            self.assertNotIn("session_id", summary)
            self.assertNotIn("page_url", summary)


if __name__ == "__main__":
    unittest.main(verbosity=2)
