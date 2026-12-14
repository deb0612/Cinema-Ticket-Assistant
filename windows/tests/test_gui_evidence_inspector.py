"""GUI integration tests for session evidence inspection."""

import unittest

from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from windows.ui.main_window import MainWindow

from windows.core.capture_model import (
    CaptureResult,
    CaptureStatus,
    PageSnapshot,
    utc_now,
)

from windows.core.seat_model import SeatSource

from windows.browser.session_evidence_inspector import (
    EvidenceInspectionReport,
    InspectionStatus,
    SessionEvidenceInspector,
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


class TestGuiEvidenceInspector(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        cls.vieshow_html = (
            FIXTURES / "vieshow_seats.html"
        ).read_text(encoding="utf-8-sig")

        cls.showtimes_html = (
            FIXTURES / "showtimes_seats.html"
        ).read_text(encoding="utf-8-sig")

    def setUp(self):

        self.window = SimpleNamespace()

        self.window._capture_closing = False
        self.window._capture_request_id = None

        self.window.capture_button = Mock()
        self.window.capture_status = Mock()
        self.window.diagnostic_status = Mock()
        self.window.write_log = Mock()

        self.window.capture_engine = Mock()

        engine = self.window.capture_engine

        engine.is_busy = False
        engine.is_page_loaded = True
        engine.navigation_id = 1

        engine._current_url.return_value = VIESHOW_URL

        self.window.update_capture_action = (
            lambda *args:
            MainWindow.update_capture_action(
                self.window,
                *args,
            )
        )

        self.window.run_capture_diagnostics = (
            lambda result:
            MainWindow.run_capture_diagnostics(
                self.window,
                result,
            )
        )

    def make_result(
        self,
        html=None,
        source=SeatSource.VIESHOW,
        age=0,
        navigation_id=1,
    ):

        if html is None:

            html = (
                self.vieshow_html
                if source is SeatSource.VIESHOW
                else self.showtimes_html
            )

        url = (
            VIESHOW_URL
            if source is SeatSource.VIESHOW
            else SHOWTIMES_URL
        )

        self.window.capture_engine._current_url.return_value = url

        now = utc_now()

        captured_at = now - timedelta(seconds=age)

        snapshot = PageSnapshot(
            request_id="GUI-EVIDENCE-TEST",
            source=source,
            page_url=url,
            html=html,
            session_id="",
            navigation_id=navigation_id,
            captured_at=captured_at,
        )

        return CaptureResult(
            request_id=snapshot.request_id,
            status=CaptureStatus.SUCCESS,
            snapshot=snapshot,
            completed_at=max(now, captured_at),
        )

    def diagnose(self, **kwargs):

        result = self.make_result(**kwargs)

        self.window._capture_request_id = result.request_id

        MainWindow.on_capture_finished(
            self.window,
            result,
        )

        return result

    def log_text(self):

        return "\n".join(
            str(call.args[0])
            for call in
            self.window.write_log.call_args_list
        )

    def assert_log(self, expected):

        self.assertIn(
            expected,
            self.log_text(),
        )

    def test_01_vieshow_inspection(self):

        with patch.object(
            SessionEvidenceInspector,
            "analyze",
            wraps=SessionEvidenceInspector.analyze,
        ) as analyzer:

            result = self.diagnose()

        analyzer.assert_called_once_with(
            result,
            current_navigation_id=1,
        )

        self.assert_log(
            "Evidence inspector status: SUCCESS"
        )

        self.assert_log(
            "Seat diagnostic status: SUCCESS"
        )

        self.assert_log(
            "Metadata probe status: SUCCESS"
        )

    def test_02_candidate_field(self):

        self.diagnose(
            html=(
                self.vieshow_html
                + '<div data-session-id="TEST"></div>'
            )
        )

        self.assert_log(
            "Evidence field: SESSION/sessionid "
            "[DATA_ATTRIBUTE] element=div x1"
        )

    def test_03_hidden_input(self):

        self.diagnose(
            html=(
                self.vieshow_html
                + '<input type="hidden" '
                + 'name="txtSessionId" value="TEST">'
            )
        )

        self.assert_log(
            "Evidence field: SESSION/txtsessionid "
            "[HIDDEN_INPUT] element=input x1"
        )

    def test_04_json_key(self):

        self.diagnose(
            html=(
                self.vieshow_html
                + '<script type="application/json">'
                + '{"movieTitle":"TEST"}'
                + '</script>'
            )
        )

        self.assert_log("Evidence JSON blocks: 1")

        self.assert_log(
            "Evidence field: MOVIE/movietitle "
            "[JSON_KEY] element=script x1"
        )

    def test_05_date_time_patterns(self):

        self.diagnose(
            html=(
                "<html><body>"
                "<div>2026-12-20</div>"
                "<div>16:30</div>"
                "</body></html>"
            )
        )

        self.assert_log(
            "Evidence field: DATE/date_pattern "
            "[TEXT_PATTERN] element=other x1"
        )

        self.assert_log(
            "Evidence field: TIME/time_pattern "
            "[TEXT_PATTERN] element=other x1"
        )

    def test_06_no_candidates(self):

        self.diagnose(
            html="<html><body>TEST</body></html>"
        )

        self.assert_log(
            "Evidence inspector status: SUCCESS"
        )

        self.assert_log("Evidence candidates: 0")
        self.assert_log("Evidence categories: NONE")

    def test_07_showtimes_not_enabled(self):

        with patch.object(
            SessionEvidenceInspector,
            "analyze",
        ) as analyzer:

            self.diagnose(
                source=SeatSource.SHOWTIMES,
            )

        analyzer.assert_not_called()

        self.assert_log(
            "Evidence inspector: NOT_ENABLED"
        )

        self.assert_log(
            "Seat diagnostic status: SUCCESS"
        )

        self.assert_log(
            "Metadata probe status: SUCCESS"
        )

    def test_08_stale_snapshot(self):

        with patch.object(
            SessionEvidenceInspector,
            "analyze",
        ) as analyzer:

            self.diagnose(age=10)

        analyzer.assert_not_called()

        self.assert_log(
            "Diagnostics rejected: stale page"
        )

        self.assertNotIn(
            "Evidence candidates:",
            self.log_text(),
        )

    def test_09_navigation_changes(self):

        original = SessionEvidenceInspector.analyze

        def change_navigation(*args, **kwargs):

            report = original(*args, **kwargs)

            self.window.capture_engine.navigation_id = 2

            return report

        with patch.object(
            SessionEvidenceInspector,
            "analyze",
            side_effect=change_navigation,
        ):

            self.diagnose()

        self.assert_log(
            "Diagnostics discarded: stale page"
        )

        self.assertNotIn(
            "Evidence candidates:",
            self.log_text(),
        )

        self.assertNotIn(
            "Total seats:",
            self.log_text(),
        )

    def test_10_sensitive_values_not_logged(self):

        html = (
            self.vieshow_html
            + '<input type="hidden" name="sessionId" '
            + 'value="PRIVATE_SESSION_MARKER">'
            + '<input name="password" '
            + 'value="PRIVATE_PASSWORD_MARKER">'
            + '<script type="application/json">'
            + '{"movieTitle":"PRIVATE_MOVIE_MARKER",'
            + '"paymentToken":"PRIVATE_PAYMENT_MARKER"}'
            + '</script>'
            + '<!--PRIVATE_HTML_MARKER-->'
        )

        self.diagnose(html=html)

        logs = self.log_text()

        label = str(
            self.window.diagnostic_status.setText.call_args
        )

        for secret in (
            "PRIVATE_SESSION_MARKER",
            "PRIVATE_PASSWORD_MARKER",
            "PRIVATE_MOVIE_MARKER",
            "PRIVATE_PAYMENT_MARKER",
            "PRIVATE_HTML_MARKER",
        ):

            self.assertNotIn(secret, logs)
            self.assertNotIn(secret, label)

    def test_11_inspection_error_report(self):

        error_report = EvidenceInspectionReport(
            status=InspectionStatus.ERROR,
            message="PRIVATE_ERROR_MARKER",
        )

        with patch.object(
            SessionEvidenceInspector,
            "analyze",
            return_value=error_report,
        ):

            self.diagnose()

        self.assert_log(
            "Evidence inspector status: ERROR"
        )

        self.assert_log(
            "Seat diagnostic status: SUCCESS"
        )

        self.assert_log(
            "Metadata probe status: SUCCESS"
        )

        self.assertNotIn(
            "PRIVATE_ERROR_MARKER",
            self.log_text(),
        )

    def test_12_never_booking_ready(self):

        self.diagnose(
            html=(
                self.vieshow_html
                + '<div data-session-id="TEST" '
                + 'data-cinema-name="Cinema" '
                + 'data-movie-title="Movie" '
                + 'data-movie-date="2026-12-20" '
                + 'data-showtime="16:30" '
                + 'data-hall-name="Hall"></div>'
            )
        )

        self.assert_log("Session verified: False")
        self.assert_log("Booking ready: False")

        self.assertNotIn(
            "Session verified: True",
            self.log_text(),
        )

        self.assertNotIn(
            "Booking ready: True",
            self.log_text(),
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
