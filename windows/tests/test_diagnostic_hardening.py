import unittest
from pathlib import Path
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
    SeatStatus,
)

from windows.browser.capture_diagnostics import (
    ANALYZER_VERSION,
    DiagnosticStatus,
    CaptureDiagnosticAnalyzer,
)

from windows.browser.session_metadata_probe import (
    PROBE_VERSION,
    ProbeStatus,
    SessionMetadataProbe,
)

from windows.cinemas.vieshow_html_parser import (
    parse_vieshow_html,
)


FIXTURES = Path(__file__).resolve().parent / "fixtures"

VIESHOW_URL = (
    "https://sales.vscinemas.com.tw"
    "/VieShowTicketT2/Home/SelectSeats"
)

ANALYZER_MODULE = (
    "windows.browser.capture_diagnostics"
)

PROBE_MODULE = (
    "windows.browser.session_metadata_probe"
)


def make_capture(html, navigation_id=5):
    now = utc_now()

    snapshot = PageSnapshot(
        request_id="HARDENING_TEST",
        source=SeatSource.VIESHOW,
        page_url=VIESHOW_URL,
        html=html,
        session_id="",
        navigation_id=navigation_id,
        captured_at=now,
    )

    return CaptureResult(
        request_id="HARDENING_TEST",
        status=CaptureStatus.SUCCESS,
        snapshot=snapshot,
        completed_at=now,
    )


class TestDiagnosticHardening(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.html = (
            FIXTURES / "vieshow_seats.html"
        ).read_text(encoding="utf-8-sig")

        cls.metadata_html = (
            '<input name="sessionId" '
            'value="PRIVATE_SESSION_VALUE">'
        )

    def analyzer(self, **kwargs):
        return CaptureDiagnosticAnalyzer.analyze(
            make_capture(self.html),
            **kwargs,
        )

    def probe(self, **kwargs):
        return SessionMetadataProbe.analyze(
            make_capture(self.metadata_html),
            **kwargs,
        )

    def analyze_selected_id(self, seat_id):
        seat_map = parse_vieshow_html(
            self.html,
            diagnostic_only=True,
        )

        self.assertEqual(
            sum(
                seat.status is SeatStatus.SELECTED
                for seat in seat_map.seats
            ),
            1,
        )

        seat_map.seats = [
            replace(seat, seat_id=seat_id)
            if seat.status is SeatStatus.SELECTED
            else seat
            for seat in seat_map.seats
        ]

        with patch(
            ANALYZER_MODULE + ".parse_vieshow_html",
            return_value=seat_map,
        ):
            return self.analyzer(
                current_navigation_id=5
            )

    # Version checks

    def test_01_analyzer_version(self):
        self.assertEqual(
            ANALYZER_VERSION, "1.0.1"
        )

    def test_02_probe_version(self):
        self.assertEqual(
            PROBE_VERSION, "1.0.1"
        )

    # Analyzer navigation checks

    def test_03_analyzer_matching_navigation(self):
        self.assertTrue(
            self.analyzer(
                current_navigation_id=5
            ).is_success
        )

    def test_04_analyzer_changed_navigation(self):
        self.assertEqual(
            self.analyzer(
                current_navigation_id=6
            ).status,
            DiagnosticStatus.PAGE_CHANGED,
        )

    def test_05_analyzer_negative_navigation(self):
        self.assertEqual(
            self.analyzer(
                current_navigation_id=-1
            ).status,
            DiagnosticStatus.PAGE_CHANGED,
        )

    def test_06_analyzer_boolean_navigation(self):
        self.assertEqual(
            self.analyzer(
                current_navigation_id=True
            ).status,
            DiagnosticStatus.PAGE_CHANGED,
        )

    def test_07_analyzer_string_navigation(self):
        self.assertEqual(
            self.analyzer(
                current_navigation_id="5"
            ).status,
            DiagnosticStatus.PAGE_CHANGED,
        )

    def test_08_analyzer_optional_navigation(self):
        self.assertTrue(
            self.analyzer().is_success
        )

    # Metadata probe navigation checks

    def test_09_probe_matching_navigation(self):
        self.assertTrue(
            self.probe(
                current_navigation_id=5
            ).is_success
        )

    def test_10_probe_changed_navigation(self):
        self.assertEqual(
            self.probe(
                current_navigation_id=6
            ).status,
            ProbeStatus.PAGE_CHANGED,
        )

    def test_11_probe_negative_navigation(self):
        self.assertEqual(
            self.probe(
                current_navigation_id=-1
            ).status,
            ProbeStatus.PAGE_CHANGED,
        )

    def test_12_probe_boolean_navigation(self):
        self.assertEqual(
            self.probe(
                current_navigation_id=True
            ).status,
            ProbeStatus.PAGE_CHANGED,
        )

    def test_13_probe_string_navigation(self):
        self.assertEqual(
            self.probe(
                current_navigation_id="5"
            ).status,
            ProbeStatus.PAGE_CHANGED,
        )

    def test_14_probe_optional_navigation(self):
        self.assertTrue(
            self.probe().is_success
        )

    # HTML size limits

    def test_15_analyzer_size_limit(self):
        with patch(
            ANALYZER_MODULE + ".MAX_HTML_LENGTH",
            100,
        ):
            report = self.analyzer()

        self.assertEqual(
            report.status,
            DiagnosticStatus.HTML_TOO_LARGE,
        )

    def test_16_analyzer_size_boundary(self):
        with patch(
            ANALYZER_MODULE + ".MAX_HTML_LENGTH",
            len(self.html),
        ):
            report = self.analyzer()

        self.assertTrue(report.is_success)

    def test_17_probe_size_limit(self):
        with patch(
            PROBE_MODULE + ".MAX_HTML_LENGTH",
            10,
        ):
            report = self.probe()

        self.assertEqual(
            report.status,
            ProbeStatus.HTML_TOO_LARGE,
        )

    def test_18_probe_size_boundary(self):
        with patch(
            PROBE_MODULE + ".MAX_HTML_LENGTH",
            len(self.metadata_html),
        ):
            report = self.probe()

        self.assertTrue(report.is_success)

    # Selected seat ID output protection

    def test_19_valid_seat_id(self):
        report = self.analyze_selected_id("TEST-A12")

        self.assertTrue(report.is_success)
        self.assertEqual(
            report.selected_seat_ids,
            ("TEST-A12",),
        )

    def test_20_long_seat_id(self):
        report = self.analyze_selected_id("X" * 33)

        self.assertTrue(report.is_success)
        self.assertEqual(report.selected_seat_ids, ())
        self.assertEqual(report.selected_seats, 1)

    def test_21_markup_seat_id(self):
        report = self.analyze_selected_id(
            "<script>TEST</script>"
        )

        self.assertTrue(report.is_success)
        self.assertEqual(report.selected_seat_ids, ())
        self.assertEqual(report.selected_seats, 1)

    def test_22_newline_seat_id(self):
        report = self.analyze_selected_id(
            "A12\nPRIVATE"
        )

        self.assertTrue(report.is_success)
        self.assertEqual(report.selected_seat_ids, ())
        self.assertEqual(report.selected_seats, 1)

    def test_23_seat_id_length_boundary(self):
        seat_id = "X" * 32
        report = self.analyze_selected_id(seat_id)

        self.assertTrue(report.is_success)
        self.assertEqual(
            report.selected_seat_ids,
            (seat_id,),
        )

    def test_24_selected_count_preserved(self):
        report = self.analyze_selected_id(
            "INVALID SEAT ID"
        )

        self.assertTrue(report.is_success)
        self.assertEqual(report.selected_seats, 1)
        self.assertEqual(report.selected_seat_ids, ())
        self.assertEqual(report.total_seats, 16)

    # Expiration during analysis

    def test_25_analyzer_expires_during_analysis(self):
        with patch.object(
            PageSnapshot,
            "is_fresh",
            side_effect=[True, False],
        ):
            report = self.analyzer()

        self.assertEqual(
            report.status,
            DiagnosticStatus.STALE_CAPTURE,
        )

    def test_26_probe_expires_during_analysis(self):
        with patch.object(
            PageSnapshot,
            "is_fresh",
            side_effect=[True, False],
        ):
            report = self.probe()

        self.assertEqual(
            report.status,
            ProbeStatus.STALE_CAPTURE,
        )

    # Privacy and booking protection

    def test_27_analyzer_navigation_failure_no_seats(self):
        report = self.analyzer(
            current_navigation_id=6
        )

        self.assertEqual(report.total_seats, 0)
        self.assertEqual(report.selected_seat_ids, ())
        self.assertFalse(report.is_booking_ready)

    def test_28_probe_navigation_failure_no_candidates(self):
        report = self.probe(
            current_navigation_id=6
        )

        self.assertEqual(report.candidate_count, 0)
        self.assertFalse(report.session_verified)
        self.assertFalse(report.is_booking_ready)

    def test_29_metadata_values_not_exposed(self):
        report = self.probe(
            current_navigation_id=5
        )

        self.assertTrue(report.is_success)
        self.assertTrue(report.has_session_candidate)

        self.assertNotIn(
            "PRIVATE_SESSION_VALUE",
            str(report.summary()),
        )

        self.assertNotIn(
            "PRIVATE_SESSION_VALUE",
            repr(report),
        )

    def test_30_success_never_booking_ready(self):
        reports = (
            self.analyzer(current_navigation_id=5),
            self.probe(current_navigation_id=5),
        )

        for report in reports:
            self.assertTrue(report.is_success)
            self.assertFalse(report.session_verified)
            self.assertFalse(report.is_booking_ready)


if __name__ == "__main__":
    unittest.main(verbosity=2)
