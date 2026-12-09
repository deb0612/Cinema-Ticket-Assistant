import unittest

from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

from PySide6.QtCore import (
    QObject,
    Signal,
    QUrl,
    QCoreApplication,
)

from windows.core.seat_model import SeatSource

from windows.core.capture_model import (
    CaptureRequest,
    CaptureStatus,
    utc_now,
)

from windows.browser.live_capture import (
    ENGINE_VERSION,
    LiveCaptureEngine,
)


VIESHOW_URL = (
    "https://sales.vscinemas.com.tw"
    "/VieShowTicketT2/Home/SelectSeats"
)

SHOWTIMES_URL = (
    "https://www.showtimes.com.tw"
    "/ticketing/cart/selectSeats"
)

TEST_HTML = "<html><body>TEST_SEATS</body></html>"


class MockPage:

    def __init__(self):
        self.callbacks = []
        self.raise_error = False

    def toHtml(self, callback):

        if self.raise_error:
            raise RuntimeError("Mock capture error")

        self.callbacks.append(callback)

    def deliver(self, html=TEST_HTML, index=0):
        callback = self.callbacks.pop(index)
        callback(html)


class MockBrowser(QObject):

    loadStarted = Signal()
    loadFinished = Signal(bool)
    urlChanged = Signal(QUrl)

    def __init__(self):

        super().__init__()

        self._url = QUrl()
        self._page = MockPage()

        self.raise_url_error = False

    def url(self):

        if self.raise_url_error:
            raise RuntimeError("Mock URL error")

        return self._url

    def page(self):
        return self._page

    def navigate(self, url, success=True):

        self.loadStarted.emit()

        self._url = QUrl(url)

        self.urlChanged.emit(self._url)

        self.loadFinished.emit(success)

    def change_url(self, url):

        self._url = QUrl(url)

        self.urlChanged.emit(self._url)


class LiveCaptureTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        cls.app = (
            QCoreApplication.instance()
            or QCoreApplication([])
        )

    def setUp(self):

        self.browser = MockBrowser()

        self.engine = LiveCaptureEngine(
            self.browser
        )

        self.results = []

        self.engine.capture_finished.connect(
            self.results.append
        )

        self.request = CaptureRequest(
            task_id="TEST-TASK",
            expected_source=SeatSource.VIESHOW,
            expected_session_id="EXPECTED-SESSION"
        )

    def tearDown(self):

        self.engine.cancel()
        self.engine._timer.stop()

        self.browser.page().callbacks.clear()

        self.engine.deleteLater()
        self.browser.deleteLater()

        self.app.processEvents()

    def ready(self, url=VIESHOW_URL):

        self.browser.navigate(url)

    def start(self, request=None):

        if request is None:
            request = self.request

        self.ready()

        self.assertTrue(
            self.engine.capture(request)
        )

    def assert_status(self, status):

        self.assertTrue(self.results)

        self.assertEqual(
            self.results[-1].status,
            status
        )

    # ========================================
    # Initialization and browser state
    # ========================================

    def test_01_engine_version(self):
        self.assertEqual(ENGINE_VERSION, "1.0.1")

    def test_02_initial_state(self):

        self.assertFalse(self.engine.is_busy)
        self.assertFalse(self.engine.is_loading)
        self.assertFalse(self.engine.is_page_loaded)

        self.assertEqual(
            self.engine.navigation_id,
            0
        )

    def test_03_loading_started(self):

        self.browser.loadStarted.emit()

        self.assertTrue(self.engine.is_loading)
        self.assertFalse(self.engine.is_page_loaded)

    def test_04_successful_load(self):

        self.ready()

        self.assertTrue(self.engine.is_page_loaded)
        self.assertFalse(self.engine.is_loading)

    def test_05_failed_load(self):

        self.browser.navigate(
            VIESHOW_URL,
            success=False
        )

        self.assertFalse(self.engine.is_page_loaded)

    def test_06_navigation_id_increment(self):

        initial = self.engine.navigation_id

        self.ready()

        self.assertGreater(
            self.engine.navigation_id,
            initial
        )

    # ========================================
    # Capture request and page validation
    # ========================================

    def test_07_invalid_request_type(self):

        self.assertFalse(
            self.engine.capture(None)
        )

        self.assert_status(CaptureStatus.ERROR)

    def test_08_invalid_request_fields(self):

        request = replace(
            self.request,
            task_id=""
        )

        self.assertFalse(
            self.engine.capture(request)
        )

        self.assert_status(CaptureStatus.ERROR)

    def test_09_expired_request(self):

        self.ready()

        request = replace(
            self.request,
            requested_at=(
                utc_now() - timedelta(seconds=20)
            )
        )

        self.assertFalse(
            self.engine.capture(request)
        )

        self.assert_status(CaptureStatus.TIMEOUT)

    def test_10_capture_while_loading(self):

        self.browser.loadStarted.emit()

        self.assertFalse(
            self.engine.capture(self.request)
        )

        self.assert_status(
            CaptureStatus.PAGE_LOADING
        )

    def test_11_capture_without_loaded_page(self):

        self.assertFalse(
            self.engine.capture(self.request)
        )

        self.assert_status(CaptureStatus.ERROR)

    def test_12_unsupported_domain(self):

        self.ready("https://example.com/")

        self.assertFalse(
            self.engine.capture(self.request)
        )

        self.assert_status(
            CaptureStatus.UNSUPPORTED_SOURCE
        )

    def test_13_wrong_page(self):

        self.ready(
            "https://www.vscinemas.com.tw/"
        )

        self.assertFalse(
            self.engine.capture(self.request)
        )

        self.assert_status(
            CaptureStatus.WRONG_PAGE
        )

    def test_14_source_mismatch(self):

        self.ready(SHOWTIMES_URL)

        self.assertFalse(
            self.engine.capture(self.request)
        )

        self.assert_status(
            CaptureStatus.UNSUPPORTED_SOURCE
        )

    def test_15_showtimes_capture(self):

        self.ready(SHOWTIMES_URL)

        request = replace(
            self.request,
            expected_source=SeatSource.SHOWTIMES
        )

        self.assertTrue(
            self.engine.capture(request)
        )

        self.browser.page().deliver()

        self.assert_status(CaptureStatus.SUCCESS)

        self.assertEqual(
            self.results[-1].snapshot.source,
            SeatSource.SHOWTIMES
        )

    def test_16_busy_request(self):

        self.start()

        second = replace(
            self.request,
            request_id="SECOND-REQUEST"
        )

        self.assertFalse(
            self.engine.capture(second)
        )

        self.assert_status(CaptureStatus.BUSY)

        self.assertTrue(self.engine.is_busy)

        self.browser.page().deliver()

        self.assert_status(CaptureStatus.SUCCESS)

    # ========================================
    # HTML callback and snapshot
    # ========================================

    def test_17_capture_starts(self):

        self.start()

        self.assertTrue(self.engine.is_busy)

        self.assertTrue(
            self.engine._timer.isActive()
        )

        self.assertEqual(
            len(self.browser.page().callbacks),
            1
        )

    def test_18_successful_callback(self):

        self.start()

        self.browser.page().deliver()

        self.assert_status(CaptureStatus.SUCCESS)

        self.assertTrue(
            self.results[-1].is_success
        )

    def test_19_snapshot_html(self):

        self.start()

        self.browser.page().deliver(TEST_HTML)

        self.assertEqual(
            self.results[-1].snapshot.html,
            TEST_HTML
        )

    def test_20_snapshot_identity(self):

        self.start()

        self.browser.page().deliver()

        snapshot = self.results[-1].snapshot

        self.assertEqual(
            snapshot.request_id,
            self.request.request_id
        )

        self.assertEqual(
            snapshot.navigation_id,
            self.engine.navigation_id
        )

    def test_21_empty_html(self):

        self.start()

        self.browser.page().deliver("")

        self.assert_status(
            CaptureStatus.EMPTY_HTML
        )

    def test_22_invalid_html_type(self):

        self.start()

        self.browser.page().deliver(None)

        self.assert_status(
            CaptureStatus.EMPTY_HTML
        )

    def test_23_capture_start_exception(self):

        self.ready()

        self.browser.page().raise_error = True

        self.assertFalse(
            self.engine.capture(self.request)
        )

        self.assert_status(CaptureStatus.ERROR)

        self.assertFalse(self.engine.is_busy)

    def test_24_url_inspection_exception(self):

        self.ready()

        self.browser.raise_url_error = True

        self.assertFalse(
            self.engine.capture(self.request)
        )

        self.assert_status(CaptureStatus.ERROR)

    # ========================================
    # Timeout and cancellation
    # ========================================

    def test_25_timeout_handler(self):

        self.start()

        deadline = self.engine._active["deadline"]

        with patch(
            "windows.browser.live_capture.monotonic",
            return_value=deadline + 1
        ):
            self.engine._on_timeout()

        self.assert_status(CaptureStatus.TIMEOUT)

        self.assertFalse(self.engine.is_busy)

    def test_26_monotonic_deadline(self):

        self.start()

        deadline = self.engine._active["deadline"]

        with patch(
            "windows.browser.live_capture.monotonic",
            return_value=deadline + 1
        ):

            self.browser.page().deliver()

        self.assert_status(CaptureStatus.TIMEOUT)

    def test_27_cancel_active_capture(self):

        self.start()

        self.assertTrue(self.engine.cancel())

        self.assert_status(CaptureStatus.ERROR)

        self.assertFalse(self.engine.is_busy)

    def test_28_cancel_idle_capture(self):

        self.assertFalse(self.engine.cancel())

        self.assertEqual(len(self.results), 0)

    def test_29_timer_stops_after_success(self):

        self.start()

        self.browser.page().deliver()

        self.assertFalse(
            self.engine._timer.isActive()
        )

    def test_30_timer_stops_after_timeout(self):

        self.start()

        deadline = self.engine._active["deadline"]

        with patch(
            "windows.browser.live_capture.monotonic",
            return_value=deadline + 1
        ):
            self.engine._on_timeout()

        self.assertFalse(
            self.engine._timer.isActive()
        )

    # ========================================
    # Navigation and delayed callbacks
    # ========================================

    def test_31_url_change_invalidates_capture(self):

        self.start()

        self.browser.change_url(
            "https://www.vscinemas.com.tw/"
        )

        self.assert_status(
            CaptureStatus.PAGE_CHANGED
        )

    def test_32_reload_invalidates_capture(self):

        self.start()

        self.browser.loadStarted.emit()

        self.assert_status(
            CaptureStatus.PAGE_CHANGED
        )

    def test_33_failed_load_invalidates_capture(self):

        self.start()

        self.browser.loadFinished.emit(False)

        self.assert_status(CaptureStatus.ERROR)

    def test_34_silent_url_change(self):

        self.start()

        self.browser._url = QUrl(
            "https://www.vscinemas.com.tw/"
        )

        self.browser.page().deliver()

        self.assert_status(
            CaptureStatus.PAGE_CHANGED
        )

    def test_35_late_callback_after_timeout(self):

        self.start()

        deadline = self.engine._active["deadline"]

        with patch(
            "windows.browser.live_capture.monotonic",
            return_value=deadline + 1
        ):
            self.engine._on_timeout()

        count = len(self.results)

        self.browser.page().deliver()

        self.assertEqual(
            len(self.results),
            count
        )

    def test_36_late_callback_after_cancel(self):

        self.start()

        self.engine.cancel()

        count = len(self.results)

        self.browser.page().deliver()

        self.assertEqual(
            len(self.results),
            count
        )

    def test_37_old_callback_cannot_finish_new_capture(self):

        self.start()

        deadline = self.engine._active["deadline"]

        with patch(
            "windows.browser.live_capture.monotonic",
            return_value=deadline + 1
        ):
            self.engine._on_timeout()

        second = replace(
            self.request,
            request_id="SECOND-REQUEST",
            requested_at=utc_now()
        )

        self.assertTrue(
            self.engine.capture(second)
        )

        count = len(self.results)

        self.browser.page().deliver(
            "<html>OLD</html>"
        )

        self.assertEqual(
            len(self.results),
            count
        )

        self.assertTrue(self.engine.is_busy)

        self.browser.page().deliver(
            "<html>NEW</html>"
        )

        self.assert_status(CaptureStatus.SUCCESS)

        self.assertEqual(
            self.results[-1].request_id,
            second.request_id
        )

        self.assertEqual(
            self.results[-1].snapshot.html,
            "<html>NEW</html>"
        )

    def test_38_browser_destroyed_handler(self):

        self.start()

        self.engine._on_browser_destroyed()

        self.assert_status(CaptureStatus.ERROR)

        self.assertIsNone(self.engine.browser)

        self.assertFalse(self.engine.is_busy)

    # ========================================
    # Session verification and privacy
    # ========================================

    def test_39_session_not_assumed(self):

        self.start()

        self.browser.page().deliver()

        result = self.results[-1]

        self.assertTrue(result.is_success)

        self.assertFalse(
            result.snapshot.has_session
        )

        self.assertFalse(
            result.is_usable(
                self.request,
                self.engine.navigation_id
            )
        )

    def test_40_sensitive_data_not_in_summary(self):

        self.ready(
            VIESHOW_URL + "?token=SECRET_TOKEN"
        )

        self.assertTrue(
            self.engine.capture(self.request)
        )

        self.browser.page().deliver(
            "<html>SECRET_HTML</html>"
        )

        result = self.results[-1]

        for output in (
            repr(result),
            repr(result.snapshot),
            str(result.summary())
        ):

            self.assertNotIn(
                "SECRET_TOKEN",
                output
            )

            self.assertNotIn(
                "SECRET_HTML",
                output
            )

            self.assertNotIn(
                "EXPECTED-SESSION",
                output
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
