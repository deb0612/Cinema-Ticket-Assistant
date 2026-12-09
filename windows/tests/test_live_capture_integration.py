import unittest

from unittest.mock import patch
from time import monotonic

from PySide6.QtCore import (
    QUrl,
    QTimer,
    QEventLoop,
)

from PySide6.QtWidgets import QApplication

from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineUrlRequestInterceptor,
)

from PySide6.QtWebEngineWidgets import QWebEngineView

from windows.core.seat_model import SeatSource

from windows.core.capture_model import (
    CaptureRequest,
    CaptureStatus,
)

from windows.browser.live_capture import LiveCaptureEngine


VIESHOW_URL = (
    "https://sales.vscinemas.com.tw"
    "/VieShowTicketT2/Home/SelectSeats"
)

SHOWTIMES_URL = (
    "https://www.showtimes.com.tw"
    "/ticketing/cart/selectSeats"
)

TEST_HTML = """
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>Offline Capture Test</title>
</head>
<body>
<div id="static">STATIC_TEST_MARKER</div>
<div id="dynamic"></div>
<script>
document.getElementById("dynamic").textContent =
    ["DYNAMIC", "TEST", "MARKER"].join("_");
</script>
</body>
</html>
"""


class BlockNetwork(QWebEngineUrlRequestInterceptor):

    def interceptRequest(self, info):

        scheme = info.requestUrl().scheme().lower()

        if scheme not in ("data", "about"):
            info.block(True)


class DelayedPage(QWebEnginePage):

    def __init__(self, profile, parent=None):

        super().__init__(profile, parent)

        self.delay_callbacks = False
        self.pending_callbacks = []

    def toHtml(self, callback):

        if self.delay_callbacks:
            self.pending_callbacks.append(callback)
        else:
            super().toHtml(callback)

    def deliver(self, html):

        callback = self.pending_callbacks.pop(0)
        callback(html)


class LiveCaptureIntegrationTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        cls.app = (
            QApplication.instance()
            or QApplication([])
        )

    def setUp(self):

        self.browser = QWebEngineView()

        self.profile = QWebEngineProfile(
            self.browser
        )

        self.interceptor = BlockNetwork(
            self.profile
        )

        self.profile.setUrlRequestInterceptor(
            self.interceptor
        )

        self.page = DelayedPage(
            self.profile,
            self.browser
        )

        self.browser.setPage(self.page)

        self.engine = LiveCaptureEngine(
            self.browser,
            self.browser
        )

        self.results = []

        self.engine.capture_finished.connect(
            self.results.append
        )

        self.load_results = []

        self.browser.loadFinished.connect(
            self.load_results.append
        )

    def tearDown(self):

        from PySide6.QtCore import QCoreApplication, QEvent
        from shiboken6 import isValid

        self.engine.cancel()
        self.page.pending_callbacks.clear()

        self.browser.stop()
        self.browser.close()

        # Delete capture engine first.
        self.engine.deleteLater()

        QCoreApplication.sendPostedEvents(
            None,
            QEvent.Type.DeferredDelete
        )

        self.app.processEvents()

        # Delete WebEnginePage before its profile.
        self.page.deleteLater()

        QCoreApplication.sendPostedEvents(
            None,
            QEvent.Type.DeferredDelete
        )

        self.app.processEvents()

        self.assertFalse(
            isValid(self.page),
            "WebEnginePage was not deleted"
        )

        # The profile can now be released safely.
        self.browser.deleteLater()

        QCoreApplication.sendPostedEvents(
            None,
            QEvent.Type.DeferredDelete
        )

        self.app.processEvents()

        self.assertFalse(
            isValid(self.profile),
            "WebEngineProfile was not deleted"
        )

        self.assertFalse(
            isValid(self.browser),
            "WebEngineView was not deleted"
        )

        loop = QEventLoop()

        QTimer.singleShot(50, loop.quit)

        loop.exec()

    def wait_until(self, condition, timeout_ms=5000):

        if condition():
            return True

        loop = QEventLoop()

        poll = QTimer()
        poll.setInterval(10)

        timeout = QTimer()
        timeout.setSingleShot(True)

        def check():
            if condition():
                loop.quit()

        poll.timeout.connect(check)
        timeout.timeout.connect(loop.quit)

        poll.start()
        timeout.start(timeout_ms)

        loop.exec()

        poll.stop()
        timeout.stop()

        return bool(condition())

    def load_page(self, url=VIESHOW_URL):

        self.load_results.clear()

        self.browser.setHtml(
            TEST_HTML,
            QUrl(url)
        )

        self.assertTrue(
            self.wait_until(
                lambda: bool(self.load_results)
            ),
            "Local HTML load timed out"
        )

        self.assertTrue(
            self.load_results[-1],
            "Local HTML load failed"
        )

        self.assertTrue(
            self.engine.is_page_loaded
        )

    def make_request(
        self,
        source=SeatSource.VIESHOW,
        timeout=10.0
    ):

        return CaptureRequest(
            task_id="INTEGRATION-TEST",
            expected_source=source,
            expected_session_id="TEST-SESSION",
            timeout_seconds=timeout
        )

    def start_capture(self, request=None):

        if request is None:
            request = self.make_request()

        count = len(self.results)

        self.assertTrue(
            self.engine.capture(request)
        )

        self.assertTrue(
            self.wait_until(
                lambda: len(self.results) > count
            ),
            "Capture result timed out"
        )

        return self.results[-1]

    def test_01_local_page_load(self):

        self.load_page()

        self.assertTrue(
            self.engine.is_page_loaded
        )

    def test_02_vieshow_real_callback(self):

        self.load_page()

        result = self.start_capture()

        self.assertEqual(
            result.status,
            CaptureStatus.SUCCESS
        )

        self.assertTrue(result.is_success)

    def test_03_showtimes_real_callback(self):

        self.load_page(SHOWTIMES_URL)

        result = self.start_capture(
            self.make_request(
                SeatSource.SHOWTIMES
            )
        )

        self.assertEqual(
            result.status,
            CaptureStatus.SUCCESS
        )

        self.assertEqual(
            result.snapshot.source,
            SeatSource.SHOWTIMES
        )

    def test_04_static_html_content(self):

        self.load_page()

        result = self.start_capture()

        self.assertTrue(result.is_success)

        self.assertIn(
            "STATIC_TEST_MARKER",
            result.snapshot.html
        )

    def test_05_dynamic_javascript_content(self):

        self.load_page()

        result = self.start_capture()

        self.assertTrue(result.is_success)

        self.assertIn(
            'id="dynamic">DYNAMIC_TEST_MARKER</div>',
            result.snapshot.html
        )

    def test_06_actual_qtimer_timeout(self):

        self.load_page()

        self.page.delay_callbacks = True

        request = self.make_request(
            timeout=0.3
        )

        started = monotonic()

        result = self.start_capture(request)

        elapsed = monotonic() - started

        self.assertEqual(
            result.status,
            CaptureStatus.TIMEOUT
        )

        self.assertGreaterEqual(
            elapsed,
            0.20
        )

        self.assertFalse(
            self.engine.is_busy
        )

        self.assertFalse(
            self.engine._timer.isActive()
        )

    def test_07_late_callback_after_real_timeout(self):

        self.load_page()

        self.page.delay_callbacks = True

        result = self.start_capture(
            self.make_request(timeout=0.3)
        )

        self.assertEqual(
            result.status,
            CaptureStatus.TIMEOUT
        )

        count = len(self.results)

        self.page.deliver(
            "<html>LATE_CALLBACK</html>"
        )

        self.assertEqual(
            len(self.results),
            count
        )

    def test_08_navigation_invalidates_capture(self):

        self.load_page()

        self.page.delay_callbacks = True

        request = self.make_request()

        self.assertTrue(
            self.engine.capture(request)
        )

        previous_navigation = (
            self.engine.navigation_id
        )

        self.load_page(SHOWTIMES_URL)

        self.assertEqual(
            self.results[-1].status,
            CaptureStatus.PAGE_CHANGED
        )

        self.assertGreater(
            self.engine.navigation_id,
            previous_navigation
        )

        self.assertFalse(
            self.engine.is_busy
        )

    def test_09_old_callback_during_new_capture(self):

        self.load_page()

        self.page.delay_callbacks = True

        first = self.start_capture(
            self.make_request(timeout=0.3)
        )

        self.assertEqual(
            first.status,
            CaptureStatus.TIMEOUT
        )

        second_request = self.make_request()

        self.assertTrue(
            self.engine.capture(second_request)
        )

        count = len(self.results)

        self.page.deliver(
            "<html>OLD_CALLBACK</html>"
        )

        self.assertEqual(
            len(self.results),
            count
        )

        self.assertTrue(
            self.engine.is_busy
        )

        self.page.deliver(
            "<html>NEW_CALLBACK</html>"
        )

        self.assertEqual(
            self.results[-1].status,
            CaptureStatus.SUCCESS
        )

        self.assertEqual(
            self.results[-1].request_id,
            second_request.request_id
        )

    def test_10_session_remains_unverified(self):

        self.load_page()

        request = self.make_request()

        result = self.start_capture(request)

        self.assertTrue(result.is_success)

        self.assertFalse(
            result.snapshot.has_session
        )

        self.assertFalse(
            result.is_usable(
                request,
                self.engine.navigation_id
            )
        )

    def test_11_unsupported_page_rejected(self):

        self.load_page(
            "https://www.vscinemas.com.tw/"
        )

        self.assertFalse(
            self.engine.capture(
                self.make_request()
            )
        )

        self.assertEqual(
            self.results[-1].status,
            CaptureStatus.WRONG_PAGE
        )

    def test_12_sensitive_html_not_logged(self):

        self.load_page()

        result = self.start_capture()

        self.assertTrue(result.is_success)

        for output in (
            repr(result),
            repr(result.snapshot),
            str(result.summary())
        ):

            self.assertNotIn(
                "STATIC_TEST_MARKER",
                output
            )

            self.assertNotIn(
                "DYNAMIC_TEST_MARKER",
                output
            )

            self.assertNotIn(
                "TEST-SESSION",
                output
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
