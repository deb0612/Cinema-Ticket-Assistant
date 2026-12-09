import unittest
from pathlib import Path
from datetime import timedelta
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


FIXTURES = Path(__file__).resolve().parent / "fixtures"

VIESHOW_URL = (
    "https://sales.vscinemas.com.tw/"
    "VieShowTicketT2/Home/SelectSeats"
)

SHOWTIMES_URL = (
    "https://www.showtimes.com.tw/"
    "ticketing/cart/selectSeats"
)


class TestGuiDiagnostics(unittest.TestCase):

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
        engine.capture.return_value = True

        self.window.update_capture_action = (
            lambda *args:
            MainWindow.update_capture_action(
                self.window, *args
            )
        )

        self.window.run_capture_diagnostics = (
            lambda result:
            MainWindow.run_capture_diagnostics(
                self.window, result
            )
        )

        self.window.invalidate_capture_diagnostics = (
            lambda *args:
            MainWindow.invalidate_capture_diagnostics(
                self.window, *args
            )
        )

    def make_result(
        self,
        html=None,
        source=SeatSource.VIESHOW,
        navigation_id=1,
        age=0,
        session_id="",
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

        now = utc_now()

        captured_at = now - timedelta(
            seconds=age
        )

        snapshot = PageSnapshot(
            request_id="GUI-DIAGNOSTIC-TEST",
            source=source,
            page_url=url,
            html=html,
            session_id=session_id,
            navigation_id=navigation_id,
            captured_at=captured_at,
        )

        return CaptureResult(
            request_id=snapshot.request_id,
            status=CaptureStatus.SUCCESS,
            snapshot=snapshot,
            completed_at=max(now, captured_at),
        )

    def finish(self, result):

        self.window._capture_request_id = (
            result.request_id
        )

        MainWindow.on_capture_finished(
            self.window, result
        )

    def diagnose(self, **kwargs):

        result = self.make_result(**kwargs)
        self.finish(result)

        return result

    def log_text(self):

        return "\n".join(
            str(call.args[0])
            for call in
            self.window.write_log.call_args_list
        )

    def label_text(self):

        call = (
            self.window.diagnostic_status
            .setText.call_args
        )

        if call is None:
            return ""

        return call.args[0]

    def assert_log(self, message):

        self.window.write_log.assert_any_call(
            message
        )

    # ----------------------------------------
    # Vieshow diagnostics
    # ----------------------------------------

    def test_01_vieshow_success(self):

        self.diagnose()

        self.assert_log(
            "Seat diagnostic status: SUCCESS"
        )

    def test_02_vieshow_total_seats(self):

        self.diagnose()

        self.assert_log("Total seats: 16")

    def test_03_vieshow_available_seats(self):

        self.diagnose()

        self.assert_log("Available seats: 9")

    def test_04_vieshow_selected_seats(self):

        self.diagnose()

        self.assert_log("Selected seats: 1")

    def test_05_vieshow_status_counts(self):

        self.diagnose()

        self.assert_log("Occupied seats: 1")
        self.assert_log("Reserved seats: 0")
        self.assert_log("Disabled seats: 3")
        self.assert_log("Unknown seats: 2")

    # ----------------------------------------
    # Showtimes diagnostics
    # ----------------------------------------

    def test_06_showtimes_success(self):

        self.diagnose(
            source=SeatSource.SHOWTIMES
        )

        self.assert_log(
            "Seat diagnostic status: SUCCESS"
        )

    def test_07_showtimes_total_seats(self):

        self.diagnose(
            source=SeatSource.SHOWTIMES
        )

        self.assert_log("Total seats: 15")

    def test_08_showtimes_available_seats(self):

        self.diagnose(
            source=SeatSource.SHOWTIMES
        )

        self.assert_log("Available seats: 11")

    def test_09_showtimes_source(self):

        self.diagnose(
            source=SeatSource.SHOWTIMES
        )

        self.assert_log(
            "Capture source: SHOWTIMES"
        )

    def test_10_showtimes_button_restored(self):

        self.window.capture_engine._current_url.return_value = (
            SHOWTIMES_URL
        )

        self.diagnose(
            source=SeatSource.SHOWTIMES
        )

        self.window.capture_button.setEnabled.assert_called_with(
            True
        )

    # ----------------------------------------
    # Metadata diagnostics
    # ----------------------------------------

    def test_11_metadata_probe_success(self):

        self.diagnose()

        self.assert_log(
            "Metadata probe status: SUCCESS"
        )

    def test_12_session_candidate(self):

        html = (
            self.vieshow_html
            + '<input name="sessionId" '
            + 'value="PRIVATE_SESSION_VALUE">'
        )

        self.diagnose(html=html)

        self.assertIn(
            "Metadata field: SESSION/sessionid",
            self.log_text(),
        )

    def test_13_cinema_candidate(self):

        html = (
            self.vieshow_html
            + '<div data-cinema-code="PRIVATE"></div>'
        )

        self.diagnose(html=html)

        self.assertIn(
            "Metadata field: CINEMA/cinemacode",
            self.log_text(),
        )

    def test_14_multiple_categories(self):

        html = (
            self.vieshow_html
            + '<input name="sessionId" value="A">'
            + '<input name="movieName" value="B">'
            + '<input name="showDate" value="C">'
        )

        self.diagnose(html=html)

        logs = self.log_text()

        self.assertIn("SESSION/sessionid", logs)
        self.assertIn("MOVIE/moviename", logs)
        self.assertIn("DATE/showdate", logs)

    def test_15_no_metadata_candidates(self):

        self.diagnose(
            html="<html><body>TEST</body></html>"
        )

        self.assert_log("Metadata candidates: 0")
        self.assert_log("Metadata categories: NONE")

    # ----------------------------------------
    # Navigation and freshness
    # ----------------------------------------

    def test_16_navigation_mismatch(self):

        self.diagnose(navigation_id=2)

        self.assert_log(
            "Diagnostics rejected: stale page"
        )

        self.assertNotIn(
            "Total seats:",
            self.log_text(),
        )

    def test_17_stale_snapshot(self):

        self.diagnose(age=10)

        self.assert_log(
            "Diagnostics rejected: stale page"
        )

    def test_18_future_snapshot(self):

        self.diagnose(age=-10)

        self.assert_log(
            "Diagnostics rejected: stale page"
        )

    def test_19_unloaded_page(self):

        self.window.capture_engine.is_page_loaded = (
            False
        )

        self.diagnose()

        self.assert_log(
            "Diagnostics rejected: stale page"
        )

    def test_20_navigation_changes_during_analysis(self):

        from windows.browser.session_metadata_probe import (
            SessionMetadataProbe,
        )

        original = SessionMetadataProbe.analyze

        def change_navigation(*args, **kwargs):

            report = original(*args, **kwargs)

            self.window.capture_engine.navigation_id = 2

            return report

        with patch.object(
            SessionMetadataProbe,
            "analyze",
            side_effect=change_navigation,
        ):
            self.diagnose()

        self.assert_log(
            "Diagnostics discarded: stale page"
        )

        self.assertNotIn(
            "Total seats:",
            self.log_text(),
        )

    # ----------------------------------------
    # GUI state management
    # ----------------------------------------

    def test_21_navigation_clears_result(self):

        self.diagnose()

        previous = self.label_text()

        self.window.invalidate_capture_diagnostics()

        self.assertNotEqual(
            previous,
            self.label_text(),
        )

        self.assertNotIn(
            "16",
            self.label_text(),
        )

    def test_22_navigation_clears_request_id(self):

        self.window._capture_request_id = "OLD"

        self.window.invalidate_capture_diagnostics()

        self.assertIsNone(
            self.window._capture_request_id
        )

    def test_23_late_callback_ignored(self):

        result = self.make_result()

        self.window._capture_request_id = (
            result.request_id
        )

        self.window.invalidate_capture_diagnostics()

        self.window.write_log.reset_mock()

        MainWindow.on_capture_finished(
            self.window, result
        )

        self.window.write_log.assert_not_called()

    def test_24_parser_error(self):

        self.diagnose(
            html="<html><body>NO SEATS</body></html>"
        )

        self.assert_log(
            "Seat diagnostic status: PARSER_ERROR"
        )

        self.assertNotIn(
            "Total seats:",
            self.log_text(),
        )

    def test_25_timeout_result(self):

        result = CaptureResult(
            request_id="TIMEOUT-TEST",
            status=CaptureStatus.TIMEOUT,
        )

        self.finish(result)

        self.assert_log(
            "Capture status: TIMEOUT"
        )

        self.assertNotIn(
            "Seat diagnostic status:",
            self.log_text(),
        )

        self.window.capture_button.setEnabled.assert_called_with(
            True
        )

    # ----------------------------------------
    # Privacy and booking protection
    # ----------------------------------------

    def test_26_raw_html_not_logged(self):

        html = (
            self.vieshow_html
            + "<!--PRIVATE-HTML-MARKER-->"
        )

        self.diagnose(html=html)

        self.assertNotIn(
            "PRIVATE-HTML-MARKER",
            self.log_text(),
        )

    def test_27_metadata_value_not_logged(self):

        html = (
            self.vieshow_html
            + '<input name="sessionId" '
            + 'value="PRIVATE-SESSION-VALUE">'
        )

        self.diagnose(html=html)

        self.assertNotIn(
            "PRIVATE-SESSION-VALUE",
            self.log_text(),
        )

    def test_28_snapshot_session_not_logged(self):

        self.diagnose(
            session_id="PRIVATE-SNAPSHOT-SESSION"
        )

        self.assertNotIn(
            "PRIVATE-SNAPSHOT-SESSION",
            self.log_text(),
        )

    def test_29_session_never_verified(self):

        self.diagnose(
            session_id="UNVERIFIED-SESSION"
        )

        self.assert_log("Session verified: False")

        self.assertNotIn(
            "Session verified: True",
            self.log_text(),
        )

    def test_30_booking_never_ready(self):

        self.diagnose()

        self.assert_log("Booking ready: False")

        self.assertNotIn(
            "Booking ready: True",
            self.log_text(),
        )

        self.window.capture_engine.capture.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
