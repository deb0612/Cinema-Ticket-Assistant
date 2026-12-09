import unittest
from unittest.mock import Mock
from types import SimpleNamespace

from windows.ui.main_window import MainWindow
from windows.core.capture_model import (
    CaptureResult,
    CaptureStatus,
    PageSnapshot,
)
from windows.core.seat_model import SeatSource


VIESHOW_URL = (
    "https://sales.vscinemas.com.tw/"
    "VieShowTicketT2/Home/SelectSeats"
)

SHOWTIMES_URL = (
    "https://www.showtimes.com.tw/"
    "ticketing/cart/selectSeats"
)


class TestGuiCapture(unittest.TestCase):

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

    def update(self):
        MainWindow.update_capture_action(self.window)

    def capture(self):
        return MainWindow.capture_current_page(
            self.window
        )

    def finish(self, result):
        MainWindow.on_capture_finished(
            self.window, result
        )

    def success_result(self):
        return CaptureResult(
            request_id="REQUEST-001",
            status=CaptureStatus.SUCCESS,
            snapshot=PageSnapshot(
                request_id="REQUEST-001",
                source=SeatSource.VIESHOW,
                page_url=VIESHOW_URL,
                html="<html>PRIVATE-HTML-MARKER</html>",
                session_id="",
                navigation_id=1,
            ),
        )

    def test_01_initial_request_identity(self):
        self.assertIsNone(
            self.window._capture_request_id
        )

    def test_02_not_closing(self):
        self.assertFalse(
            self.window._capture_closing
        )

    def test_03_unloaded_page_disabled(self):
        self.window.capture_engine.is_page_loaded = False
        self.update()
        self.window.capture_button.setEnabled.assert_called_with(
            False
        )

    def test_04_busy_engine_disabled(self):
        self.window.capture_engine.is_busy = True
        self.update()
        self.window.capture_button.setEnabled.assert_called_with(
            False
        )

    def test_05_vieshow_page_enabled(self):
        self.update()
        self.window.capture_button.setEnabled.assert_called_with(
            True
        )

    def test_06_showtimes_page_enabled(self):
        self.window.capture_engine._current_url.return_value = (
            SHOWTIMES_URL
        )
        self.update()
        self.window.capture_button.setEnabled.assert_called_with(
            True
        )

    def test_07_homepage_disabled(self):
        self.window.capture_engine._current_url.return_value = (
            "https://www.vscinemas.com.tw/"
        )
        self.update()
        self.window.capture_button.setEnabled.assert_called_with(
            False
        )

    def test_08_unknown_domain_disabled(self):
        self.window.capture_engine._current_url.return_value = (
            "https://example.com/"
        )
        self.update()
        self.window.capture_button.setEnabled.assert_called_with(
            False
        )

    def test_09_url_error_disabled(self):
        self.window.capture_engine._current_url.side_effect = (
            RuntimeError("URL error")
        )
        self.update()
        self.window.capture_button.setEnabled.assert_called_with(
            False
        )

    def test_10_capture_started(self):
        self.assertTrue(self.capture())
        self.window.capture_engine.capture.assert_called_once()

    def test_11_diagnostic_request(self):
        self.capture()

        request = (
            self.window.capture_engine.capture
            .call_args.args[0]
        )

        self.assertEqual(
            request.task_id,
            "MANUAL-DIAGNOSTIC"
        )

        self.assertEqual(
            request.expected_source,
            SeatSource.VIESHOW
        )

        self.assertFalse(
            request.has_expected_session
        )

        self.assertEqual(
            self.window._capture_request_id,
            request.request_id
        )

    def test_12_capture_button_disabled(self):
        self.capture()
        self.window.capture_button.setEnabled.assert_called_with(
            False
        )

    def test_13_duplicate_capture_rejected(self):
        self.window.capture_engine.is_busy = True
        self.assertFalse(self.capture())
        self.window.capture_engine.capture.assert_not_called()

    def test_14_success_result(self):
        self.window._capture_request_id = "REQUEST-001"

        result = self.success_result()
        self.assertTrue(result.is_success)

        self.finish(result)

        self.assertIsNone(
            self.window._capture_request_id
        )

        self.window.write_log.assert_any_call(
            "Capture status: SUCCESS"
        )

        self.window.write_log.assert_any_call(
            "Session verification pending"
        )

    def test_15_timeout_result(self):
        self.window._capture_request_id = "REQUEST-001"

        self.finish(
            CaptureResult(
                request_id="REQUEST-001",
                status=CaptureStatus.TIMEOUT
            )
        )

        self.assertIsNone(
            self.window._capture_request_id
        )

        self.window.write_log.assert_any_call(
            "Capture status: TIMEOUT"
        )

    def test_16_unrelated_result_ignored(self):
        self.window._capture_request_id = "REQUEST-002"

        self.finish(self.success_result())

        self.assertEqual(
            self.window._capture_request_id,
            "REQUEST-002"
        )

        self.window.write_log.assert_not_called()

    def test_17_raw_html_not_logged(self):
        self.window._capture_request_id = "REQUEST-001"

        self.finish(self.success_result())

        log_calls = str(
            self.window.write_log.call_args_list
        )

        self.assertNotIn(
            "PRIVATE-HTML-MARKER",
            log_calls
        )

    def test_18_button_restored_after_result(self):
        self.window._capture_request_id = "REQUEST-001"

        self.finish(self.success_result())

        self.window.capture_button.setEnabled.assert_called_with(
            True
        )

    def test_19_closing_blocks_capture(self):
        self.window._capture_closing = True

        self.assertFalse(self.capture())
        self.window.capture_engine.capture.assert_not_called()

        self.update()
        self.window.capture_button.setEnabled.assert_called_with(
            False
        )

    def test_20_closing_ignores_callback(self):
        self.window._capture_closing = True
        self.window._capture_request_id = "REQUEST-001"

        self.finish(self.success_result())

        self.window.write_log.assert_not_called()
        self.window.capture_status.setText.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
