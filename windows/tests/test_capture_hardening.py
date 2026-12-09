import unittest

from dataclasses import replace
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, Qt

from windows.core.capture_model import (
    valid_duration,
    safe_page_origin,
    CaptureRequest,
    CaptureResult,
    CaptureStatus,
    PageSnapshot,
    utc_now,
)

from windows.core.seat_model import SeatSource

from windows.browser.page_detector import (
    PageDetector,
    PageType,
    PageDetectionResult,
)

from windows.browser.live_capture import (
    LiveCaptureEngine,
)

from windows.tests.test_live_capture import (
    MockBrowser,
    VIESHOW_URL,
)


class CaptureHardeningTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = (
            QCoreApplication.instance()
            or QCoreApplication([])
        )

    def setUp(self):

        self.browser = MockBrowser()
        self.engine = LiveCaptureEngine(self.browser)
        self.results = []

        self.engine.capture_finished.connect(
            self.results.append
        )

        self.request = CaptureRequest(
            task_id="HARDENING-TEST",
            expected_source=SeatSource.VIESHOW,
            expected_session_id="TEST-SESSION"
        )

        self.snapshot = PageSnapshot(
            request_id=self.request.request_id,
            source=SeatSource.VIESHOW,
            page_url=VIESHOW_URL,
            html="<html>TEST</html>",
            session_id="TEST-SESSION",
            navigation_id=1,
            captured_at=utc_now()
        )

    def tearDown(self):
        self.engine.cancel()
        self.engine._timer.stop()
        self.browser.page().callbacks.clear()
        self.engine.deleteLater()
        self.browser.deleteLater()
        self.app.processEvents()

    def start(self):
        self.browser.navigate(VIESHOW_URL)
        self.assertTrue(
            self.engine.capture(self.request)
        )

    def test_01_huge_integer_duration(self):
        self.assertFalse(
            valid_duration(10 ** 1000)
        )

    def test_02_huge_float_duration(self):
        self.assertFalse(
            valid_duration(1e308)
        )

    def test_03_duration_upper_boundary(self):
        self.assertTrue(valid_duration(86400))
        self.assertFalse(valid_duration(86401))

    def test_04_empty_userinfo(self):
        self.assertEqual(
            safe_page_origin(
                "https://@sales.vscinemas.com.tw/"
            ),
            ""
        )

    def test_05_empty_credentials(self):
        self.assertEqual(
            safe_page_origin(
                "https://:@sales.vscinemas.com.tw/"
            ),
            ""
        )

    def test_06_control_characters(self):
        for character in ("\n", "\r", "\t", "\x00", "\x7f"):
            with self.subTest(character=repr(character)):
                self.assertEqual(
                    safe_page_origin(
                        VIESHOW_URL + character
                    ),
                    ""
                )

    def test_07_whitespace(self):
        for url in (
            " " + VIESHOW_URL,
            VIESHOW_URL + " ",
            VIESHOW_URL + "\u3000",
        ):
            self.assertEqual(
                safe_page_origin(url),
                ""
            )

    def test_08_backslash(self):
        self.assertEqual(
            safe_page_origin(
                VIESHOW_URL + "\\"
            ),
            ""
        )

    def test_09_explicit_https_port(self):
        self.assertEqual(
            safe_page_origin(
                "https://sales.vscinemas.com.tw:443/"
            ),
            "https://sales.vscinemas.com.tw"
        )

    def test_10_empty_port(self):
        self.assertEqual(
            safe_page_origin(
                "https://sales.vscinemas.com.tw:/"
            ),
            ""
        )

    def test_11_snapshot_source_host_mismatch(self):
        snapshot = replace(
            self.snapshot,
            source=SeatSource.SHOWTIMES
        )
        self.assertFalse(snapshot.is_valid)

    def test_12_snapshot_unknown_host(self):
        snapshot = replace(
            self.snapshot,
            page_url="https://example.com/"
        )
        self.assertFalse(snapshot.is_valid)

    def test_13_invalid_request_object(self):
        for request in (None, {}, "TEST", 1):
            self.assertFalse(
                self.snapshot.matches_request(request)
            )

    def test_14_raw_success_status(self):
        result = CaptureResult(
            request_id=self.request.request_id,
            status="SUCCESS",
            snapshot=self.snapshot,
            completed_at=utc_now()
        )
        self.assertFalse(result.is_success)

    def test_15_raw_page_type(self):
        result = PageDetectionResult(
            page_type="SEAT_PAGE_CANDIDATE",
            source=SeatSource.VIESHOW
        )
        self.assertFalse(
            result.is_seat_page_candidate
        )

    def test_16_raw_page_source(self):
        result = PageDetectionResult(
            page_type=PageType.SEAT_PAGE_CANDIDATE,
            source=SeatSource.VIESHOW.value
        )
        self.assertFalse(
            result.is_seat_page_candidate
        )

    def test_17_detector_empty_userinfo(self):
        result = PageDetector.detect(
            "https://@sales.vscinemas.com.tw"
            "/VieShowTicketT2/Home/SelectSeats"
        )
        self.assertEqual(
            result.page_type,
            PageType.INVALID_URL
        )

    def test_18_precise_timer(self):
        self.assertEqual(
            self.engine._timer.timerType(),
            Qt.TimerType.PreciseTimer
        )

    def test_19_early_timeout_rearms_timer(self):

        self.start()

        deadline = self.engine._active["deadline"]

        with patch(
            "windows.browser.live_capture.monotonic",
            return_value=deadline - 0.5
        ):
            self.engine._on_timeout()

        self.assertTrue(self.engine.is_busy)
        self.assertTrue(self.engine._timer.isActive())
        self.assertEqual(len(self.results), 0)

    def test_20_exact_deadline_times_out(self):

        self.start()

        deadline = self.engine._active["deadline"]

        with patch(
            "windows.browser.live_capture.monotonic",
            return_value=deadline
        ):
            self.engine._on_timeout()

        self.assertFalse(self.engine.is_busy)
        self.assertFalse(self.engine._timer.isActive())
        self.assertEqual(
            self.results[-1].status,
            CaptureStatus.TIMEOUT
        )

    def test_21_idle_timeout_ignored(self):
        self.engine._on_timeout()
        self.assertEqual(len(self.results), 0)

    def test_22_early_timeout_then_success(self):

        self.start()

        deadline = self.engine._active["deadline"]

        with patch(
            "windows.browser.live_capture.monotonic",
            return_value=deadline - 0.5
        ):
            self.engine._on_timeout()
            self.browser.page().deliver()

        self.assertEqual(
            self.results[-1].status,
            CaptureStatus.SUCCESS
        )

        self.assertEqual(len(self.results), 1)
        self.assertFalse(self.engine.is_busy)


if __name__ == "__main__":
    unittest.main(verbosity=2)
