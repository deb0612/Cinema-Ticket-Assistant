"""Offline GUI integration tests for DOM inspection."""

import unittest

from unittest.mock import patch

from windows.browser import session_dom_inspector as dom

from windows.core.capture_model import (
    CaptureResult,
    CaptureStatus,
)

from windows.core.seat_model import SeatSource

from windows.ui.main_window import MainWindow

from windows.tests import (
    test_gui_evidence_inspector as evidence_tests,
)


class TestGuiDOMInspector(unittest.TestCase):

    # Reuse the established offline GUI test harness.
    # Do not inherit its test methods.

    @classmethod
    def setUpClass(cls):

        evidence_tests.TestGuiEvidenceInspector.setUpClass()

        cls.vieshow_html = (
            evidence_tests.TestGuiEvidenceInspector.vieshow_html
        )

        cls.showtimes_html = (
            evidence_tests.TestGuiEvidenceInspector.showtimes_html
        )

    setUp = evidence_tests.TestGuiEvidenceInspector.setUp

    make_result = (
        evidence_tests.TestGuiEvidenceInspector.make_result
    )

    diagnose = (
        evidence_tests.TestGuiEvidenceInspector.diagnose
    )

    log_text = (
        evidence_tests.TestGuiEvidenceInspector.log_text
    )

    assert_log = (
        evidence_tests.TestGuiEvidenceInspector.assert_log
    )

    def test_01_vieshow_inspection(self):

        with patch.object(
            dom.SessionDOMInspector,
            "analyze",
            wraps=dom.SessionDOMInspector.analyze,
        ) as analyzer:

            result = self.diagnose()

        analyzer.assert_called_once_with(
            result,
            current_navigation_id=1,
        )

        self.assert_log(
            "DOM inspector status: SUCCESS"
        )

    def test_02_session_attribute(self):

        self.diagnose(
            html=(
                self.vieshow_html
                + '<a data-txtsessionid="TEST">Link</a>'
            )
        )

        self.assert_log(
            "DOM field: SESSION/data-txtsessionid"
        )

    def test_03_cinema_attribute(self):

        self.diagnose(
            html=(
                self.vieshow_html
                + '<a data-cinemacode="35">Link</a>'
            )
        )

        self.assert_log(
            "DOM field: CINEMA_CODE/data-cinemacode"
        )

    def test_04_structural_path(self):

        self.diagnose(
            html=(
                '<div class="row">'
                '<span>08:15</span></div>'
            )
        )

        self.assert_log(
            "DOM field: TIME/time_pattern"
        )

        self.assert_log(
            "DOM path: div.row"
        )

    def test_05_empty_candidates(self):

        self.diagnose(
            html="<html><body>Nothing</body></html>"
        )

        self.assert_log(
            "DOM inspector status: SUCCESS"
        )

        self.assert_log("DOM candidates: 0")
        self.assert_log("DOM categories: NONE")

    def test_06_showtimes_not_enabled(self):

        with patch.object(
            dom.SessionDOMInspector,
            "analyze",
        ) as analyzer:

            self.diagnose(
                source=SeatSource.SHOWTIMES
            )

        analyzer.assert_not_called()

        self.assert_log(
            "DOM inspector: NOT_ENABLED"
        )

    def test_07_stale_capture(self):

        with patch.object(
            dom.SessionDOMInspector,
            "analyze",
        ) as analyzer:

            self.diagnose(age=10)

        analyzer.assert_not_called()

        self.assertNotIn(
            "DOM inspector status: SUCCESS",
            self.log_text(),
        )

    def test_08_navigation_mismatch(self):

        with patch.object(
            dom.SessionDOMInspector,
            "analyze",
        ) as analyzer:

            self.diagnose(navigation_id=99)

        analyzer.assert_not_called()

        self.assertNotIn(
            "DOM inspector status: SUCCESS",
            self.log_text(),
        )

    def test_09_capture_failure(self):

        result = CaptureResult(
            request_id="GUI-DOM-FAILURE",
            status=CaptureStatus.TIMEOUT,
        )

        self.window._capture_request_id = (
            result.request_id
        )

        with patch.object(
            dom.SessionDOMInspector,
            "analyze",
        ) as analyzer:

            MainWindow.on_capture_finished(
                self.window,
                result,
            )

        analyzer.assert_not_called()

        self.assertNotIn(
            "DOM inspector status: SUCCESS",
            self.log_text(),
        )

    def test_10_sensitive_values_not_logged(self):

        self.diagnose(
            html=(
                self.vieshow_html
                + '<a data-txtsessionid="PRIVATE_SESSION" '
                + 'id="PRIVATE_ID" '
                + 'class="row PRIVATE_CLASS" '
                + 'href="/?token=PRIVATE_TOKEN">'
                + 'PRIVATE_TEXT</a>'
            )
        )

        self.assert_log(
            "DOM inspector status: SUCCESS"
        )

        for secret in (
            "PRIVATE_SESSION",
            "PRIVATE_ID",
            "PRIVATE_CLASS",
            "PRIVATE_TOKEN",
            "PRIVATE_TEXT",
        ):
            self.assertNotIn(
                secret,
                self.log_text(),
            )

    def test_11_error_report_isolation(self):

        error_report = dom.DOMInspectionReport(
            status=dom.InspectionStatus.ERROR,
            message="PRIVATE_ERROR",
        )

        with patch.object(
            dom.SessionDOMInspector,
            "analyze",
            return_value=error_report,
        ):
            self.diagnose()

        self.assert_log(
            "DOM inspector status: ERROR"
        )

        self.assert_log(
            "Seat diagnostic status: SUCCESS"
        )

        self.assert_log(
            "Metadata probe status: SUCCESS"
        )

        self.assert_log(
            "Evidence inspector status: SUCCESS"
        )

        self.assertNotIn(
            "PRIVATE_ERROR",
            self.log_text(),
        )

    def test_12_existing_diagnostics_preserved(self):

        self.diagnose()

        for expected in (
            "Seat diagnostic status: SUCCESS",
            "Metadata probe status: SUCCESS",
            "Evidence inspector status: SUCCESS",
            "DOM inspector status: SUCCESS",
        ):
            self.assert_log(expected)

    def test_13_session_never_verified(self):

        self.diagnose()

        self.assert_log(
            "Session verified: False"
        )

        self.assertNotIn(
            "Session verified: True",
            self.log_text(),
        )

    def test_14_booking_never_ready(self):

        self.diagnose()

        self.assert_log(
            "Booking ready: False"
        )

        self.assertNotIn(
            "Booking ready: True",
            self.log_text(),
        )

    def test_15_no_additional_capture(self):

        self.diagnose()

        self.window.capture_engine.capture.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
