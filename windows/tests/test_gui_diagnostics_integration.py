import unittest
from pathlib import Path

from PySide6.QtCore import QUrl

from windows.tests import (
    test_gui_capture_integration as base,
)

from windows.core.capture_model import CaptureStatus


FIXTURES = Path(__file__).resolve().parent / "fixtures"

VIESHOW_URL = base.VIESHOW_URL
SHOWTIMES_URL = base.SHOWTIMES_URL

HOME_URL = "https://www.vscinemas.com.tw/"


class TestGuiDiagnosticsIntegration(unittest.TestCase):

    # Reuse the verified Qt lifecycle without
    # inheriting the previous 12 test cases.

    setUpClass = classmethod(
        base.TestGuiCaptureIntegration.setUpClass.__func__
    )

    setUp = base.TestGuiCaptureIntegration.setUp
    tearDown = base.TestGuiCaptureIntegration.tearDown

    wait_until = (
        base.TestGuiCaptureIntegration.wait_until
    )

    click_and_wait = (
        base.TestGuiCaptureIntegration.click_and_wait
    )

    def load_html(self, html, url):

        loaded = []

        def finished(success):
            loaded.append(success)

        self.browser.loadFinished.connect(finished)

        try:
            self.browser.setHtml(
                html,
                QUrl(url),
            )

            self.assertTrue(
                self.wait_until(
                    lambda: bool(loaded)
                ),
                "Local HTML load timed out",
            )

            self.assertTrue(loaded[-1])
            self.assertTrue(
                self.engine.is_page_loaded
            )

        finally:
            self.browser.loadFinished.disconnect(
                finished
            )

    def fixture_html(self, filename, extra=""):

        fragment = (
            FIXTURES / filename
        ).read_text(encoding="utf-8-sig")

        return (
            "<!DOCTYPE html>"
            "<html><head>"
            '<meta charset="utf-8">'
            "</head><body>"
            + fragment
            + extra
            + "</body></html>"
        )

    def load_vieshow(self, extra=""):

        self.load_html(
            self.fixture_html(
                "vieshow_seats.html",
                extra,
            ),
            VIESHOW_URL,
        )

    def load_showtimes(self, extra=""):

        self.load_html(
            self.fixture_html(
                "showtimes_seats.html",
                extra,
            ),
            SHOWTIMES_URL,
        )

    def log_text(self):

        return self.window.log.toPlainText()

    def label_text(self):

        return self.window.diagnostic_status.text()

    def capture_success(self):

        result = self.click_and_wait()

        self.assertTrue(result.is_success)

        return result

    def assert_log(self, message):

        self.assertIn(
            message,
            self.log_text(),
        )

    # ----------------------------------------
    # Vieshow end-to-end diagnostics
    # ----------------------------------------

    def test_01_vieshow_full_html_capture(self):

        self.load_vieshow()

        result = self.capture_success()

        self.assertIn(
            "<html",
            result.snapshot.html.lower(),
        )

        self.assert_log(
            "Seat diagnostic status: SUCCESS"
        )

    def test_02_vieshow_seat_counts(self):

        self.load_vieshow()
        self.capture_success()

        self.assert_log("Total seats: 16")
        self.assert_log("Available seats: 9")
        self.assert_log("Occupied seats: 1")
        self.assert_log("Reserved seats: 0")
        self.assert_log("Selected seats: 1")
        self.assert_log("Disabled seats: 3")
        self.assert_log("Unknown seats: 2")

    def test_03_vieshow_summary_label(self):

        self.load_vieshow()
        self.capture_success()

        label = self.label_text()

        self.assertIn("16", label)
        self.assertIn("9", label)

        self.assertTrue(
            self.window.diagnostic_status.wordWrap()
        )

        self.assertIn("\n", label)

    def test_04_vieshow_button_restored(self):

        self.load_vieshow()
        self.capture_success()

        self.assertFalse(self.engine.is_busy)

        self.assertTrue(
            self.window.capture_button.isEnabled()
        )

    # ----------------------------------------
    # Showtimes end-to-end diagnostics
    # ----------------------------------------

    def test_05_showtimes_full_html_capture(self):

        self.load_showtimes()
        self.capture_success()

        self.assert_log(
            "Seat diagnostic status: SUCCESS"
        )

    def test_06_showtimes_seat_counts(self):

        self.load_showtimes()
        self.capture_success()

        self.assert_log("Total seats: 15")
        self.assert_log("Available seats: 11")

    def test_07_showtimes_dynamic_metadata(self):

        extra = """
<script>
const element = document.createElement("input");
element.name = "sessionId";
element.value = "PRIVATE-DYNAMIC-SESSION";
document.body.appendChild(element);
</script>
"""

        self.load_showtimes(extra)
        self.capture_success()

        self.assert_log(
            "Metadata field: SESSION/sessionid"
        )

        self.assertNotIn(
            "PRIVATE-DYNAMIC-SESSION",
            self.log_text(),
        )

    def test_08_showtimes_summary_label(self):

        self.load_showtimes()
        self.capture_success()

        label = self.label_text()

        self.assertIn("15", label)
        self.assertIn("11", label)

        self.assertTrue(
            self.window.capture_button.isEnabled()
        )

    # ----------------------------------------
    # Metadata and privacy
    # ----------------------------------------

    def test_09_metadata_session_candidate(self):

        self.load_vieshow(
            '<input name="sessionId" '
            'value="PRIVATE-SESSION-123">'
        )

        self.capture_success()

        self.assert_log(
            "Metadata field: SESSION/sessionid"
        )

        self.assert_log(
            "Metadata probe status: SUCCESS"
        )

    def test_10_metadata_multiple_categories(self):

        self.load_vieshow(
            '<input name="sessionId" value="A">'
            '<input name="movieName" value="B">'
            '<div data-cinema-code="C"></div>'
        )

        self.capture_success()

        self.assert_log("SESSION/sessionid")
        self.assert_log("MOVIE/moviename")
        self.assert_log("CINEMA/cinemacode")

    def test_11_metadata_values_not_displayed(self):

        marker = "PRIVATE-METADATA-VALUE-XYZ"

        self.load_vieshow(
            '<input name="sessionId" '
            f'value="{marker}">'
        )

        self.capture_success()

        self.assertNotIn(
            marker,
            self.log_text(),
        )

        self.assertNotIn(
            marker,
            self.label_text(),
        )

    def test_12_raw_html_not_displayed(self):

        marker = "PRIVATE-RAW-HTML-XYZ"

        self.load_vieshow(
            f"<!--{marker}-->"
        )

        result = self.capture_success()

        self.assertIn(
            marker,
            result.snapshot.html,
        )

        self.assertNotIn(
            marker,
            self.log_text(),
        )

        self.assertNotIn(
            marker,
            self.label_text(),
        )

    # ----------------------------------------
    # Navigation and display invalidation
    # ----------------------------------------

    def test_13_homepage_clears_diagnostics(self):

        self.load_vieshow()
        self.capture_success()

        previous = self.label_text()

        self.load_html(
            "<html><body>HOME</body></html>",
            HOME_URL,
        )

        self.assertNotEqual(
            previous,
            self.label_text(),
        )

        self.assertNotIn(
            "16",
            self.label_text(),
        )

        self.assertFalse(
            self.window.capture_button.isEnabled()
        )

    def test_14_same_url_reload_clears_diagnostics(self):

        self.load_vieshow()
        self.capture_success()

        previous = self.label_text()
        previous_navigation = self.engine.navigation_id

        # Reload local HTML at the same URL.
        # Do not call the real cinema website.

        self.load_vieshow()

        self.assertGreater(
            self.engine.navigation_id,
            previous_navigation,
        )

        self.assertNotEqual(
            previous,
            self.label_text(),
        )

        self.assertNotIn(
            "16",
            self.label_text(),
        )

    def test_15_switch_cinema_clears_old_counts(self):

        self.load_vieshow()
        self.capture_success()

        self.load_showtimes()

        self.assertNotIn(
            "16",
            self.label_text(),
        )

        self.capture_success()

        self.assertIn(
            "15",
            self.label_text(),
        )

        self.assertIn(
            "11",
            self.label_text(),
        )

    def test_16_late_callback_after_navigation(self):

        self.load_vieshow()

        self.page.delay_callbacks = True

        self.window.capture_button.click()

        self.assertTrue(self.engine.is_busy)

        self.assertEqual(
            len(self.page.pending_callbacks),
            1,
        )

        callback = self.page.pending_callbacks.pop()

        self.load_html(
            "<html><body>HOME</body></html>",
            HOME_URL,
        )

        self.assertIsNone(
            self.window._capture_request_id
        )

        previous_label = self.label_text()
        previous_count = len(self.results)

        callback(
            self.fixture_html(
                "vieshow_seats.html"
            )
        )

        self.app.processEvents()

        self.assertEqual(
            previous_label,
            self.label_text(),
        )

        self.assertEqual(
            previous_count,
            len(self.results),
        )

        self.assertFalse(
            self.window.capture_button.isEnabled()
        )

    # ----------------------------------------
    # Error handling and booking protection
    # ----------------------------------------

    def test_17_invalid_seat_html(self):

        self.load_html(
            "<html><body>NO SEATS</body></html>",
            VIESHOW_URL,
        )

        self.capture_success()

        self.assert_log(
            "Seat diagnostic status: PARSER_ERROR"
        )

        self.assertIn(
            "PARSER_ERROR",
            self.label_text(),
        )

        self.assertNotIn(
            "Total seats:",
            self.log_text(),
        )

    def test_18_metadata_without_seat_map(self):

        self.load_html(
            '<html><body>'
            '<input name="sessionId" value="PRIVATE">'
            '</body></html>',
            VIESHOW_URL,
        )

        self.capture_success()

        self.assert_log(
            "Seat diagnostic status: PARSER_ERROR"
        )

        self.assert_log(
            "Metadata probe status: SUCCESS"
        )

        self.assert_log(
            "Metadata field: SESSION/sessionid"
        )

        self.assert_log(
            "Booking ready: False"
        )

    def test_19_session_never_assumed(self):

        self.load_vieshow(
            '<input name="sessionId" value="123456">'
        )

        result = self.capture_success()

        self.assertFalse(
            result.snapshot.has_session
        )

        self.assert_log(
            "Session verified: False"
        )

        self.assertNotIn(
            "Session verified: True",
            self.log_text(),
        )

    def test_20_booking_never_ready(self):

        self.load_showtimes(
            '<input name="sessionId" value="654321">'
        )

        self.capture_success()

        self.assert_log(
            "Booking ready: False"
        )

        self.assertNotIn(
            "Booking ready: True",
            self.log_text(),
        )

        self.assertFalse(self.engine.is_busy)

        self.assertEqual(
            self.browser.url().toString(),
            SHOWTIMES_URL,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
