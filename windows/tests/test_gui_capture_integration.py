import unittest
from unittest.mock import patch
from time import monotonic

from PySide6.QtCore import (
    QUrl, QEvent, QEventLoop, QTimer, QCoreApplication
)
from PySide6.QtWidgets import QApplication
from PySide6.QtWebEngineCore import (
    QWebEngineProfile,
    QWebEnginePage,
    QWebEngineUrlRequestInterceptor,
)
from shiboken6 import isValid

from windows.ui.main_window import MainWindow
from windows.core.capture_model import CaptureStatus


VIESHOW_URL = (
    "https://sales.vscinemas.com.tw/"
    "VieShowTicketT2/Home/SelectSeats"
)

SHOWTIMES_URL = (
    "https://www.showtimes.com.tw/"
    "ticketing/cart/selectSeats"
)

TEST_HTML = """
<html>
<head><title>Local GUI Test</title></head>
<body>
<div id="static">PRIVATE-STATIC-MARKER</div>
<script>
const node = document.createElement("div");
node.textContent = "PRIVATE-DYNAMIC-MARKER";
document.body.appendChild(node);
</script>
</body>
</html>
"""


class BlockNetwork(QWebEngineUrlRequestInterceptor):

    def interceptRequest(self, info):
        if info.requestUrl().scheme() not in (
            "data", "about"
        ):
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


class TestGuiCaptureIntegration(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = (
            QApplication.instance()
            or QApplication([])
        )

    def setUp(self):
        # Do not open or modify the production database.
        with patch.object(
            MainWindow,
            "initialize_database",
            return_value=False
        ):
            self.window = MainWindow()

        self.browser = self.window.browser
        self.engine = self.window.capture_engine

        self.profile = QWebEngineProfile(self.browser)

        self.interceptor = BlockNetwork(self.profile)

        self.profile.setUrlRequestInterceptor(
            self.interceptor
        )

        self.page = DelayedPage(
            self.profile,
            self.browser
        )

        self.browser.setPage(self.page)

        self.results = []

        self.engine.capture_finished.connect(
            self.results.append
        )

        self.window.show()
        self.app.processEvents()

    def wait_until(self, condition, timeout=5.0):
        deadline = monotonic() + timeout

        while monotonic() < deadline:
            if condition():
                return True

            loop = QEventLoop()
            QTimer.singleShot(10, loop.quit)
            loop.exec()

        return bool(condition())

    def load_page(self, url):
        loaded = []

        def finished(success):
            loaded.append(success)

        self.browser.loadFinished.connect(finished)

        try:
            self.browser.setHtml(
                TEST_HTML,
                QUrl(url)
            )

            self.assertTrue(
                self.wait_until(lambda: bool(loaded)),
                "Local page load timed out"
            )

            self.assertTrue(loaded[-1])

            self.assertTrue(
                self.engine.is_page_loaded
            )
        finally:
            self.browser.loadFinished.disconnect(
                finished
            )

    def click_and_wait(self):
        self.assertTrue(
            self.window.capture_button.isEnabled()
        )

        previous_count = len(self.results)

        self.window.capture_button.click()

        self.assertTrue(
            self.wait_until(
                lambda:
                len(self.results) > previous_count
            ),
            "Capture callback timed out"
        )

        return self.results[-1]

    def tearDown(self):
        self.window.close()
        self.page.pending_callbacks.clear()
        self.results.clear()

        self.browser.stop()

        self.engine.deleteLater()

        QCoreApplication.sendPostedEvents(
            None,
            QEvent.Type.DeferredDelete
        )
        self.app.processEvents()

        self.page.deleteLater()

        QCoreApplication.sendPostedEvents(
            None,
            QEvent.Type.DeferredDelete
        )
        self.app.processEvents()

        self.assertFalse(isValid(self.page))

        self.window.deleteLater()

        QCoreApplication.sendPostedEvents(
            None,
            QEvent.Type.DeferredDelete
        )
        self.app.processEvents()

        self.assertFalse(isValid(self.window))
        self.assertFalse(isValid(self.profile))

        loop = QEventLoop()
        QTimer.singleShot(50, loop.quit)
        loop.exec()

    def test_01_initial_button_disabled(self):
        self.assertFalse(
            self.window.capture_button.isEnabled()
        )

    def test_02_vieshow_button_enabled(self):
        self.load_page(VIESHOW_URL)

        self.assertTrue(
            self.window.capture_button.isEnabled()
        )

    def test_03_showtimes_button_enabled(self):
        self.load_page(SHOWTIMES_URL)

        self.assertTrue(
            self.window.capture_button.isEnabled()
        )

    def test_04_homepage_button_disabled(self):
        self.load_page(
            "https://www.vscinemas.com.tw/"
        )

        self.assertFalse(
            self.window.capture_button.isEnabled()
        )

    def test_05_unknown_domain_disabled(self):
        self.load_page("https://example.com/")

        self.assertFalse(
            self.window.capture_button.isEnabled()
        )

    def test_06_real_vieshow_capture(self):
        self.load_page(VIESHOW_URL)

        result = self.click_and_wait()

        self.assertTrue(result.is_success)

        self.assertIn(
            "PRIVATE-STATIC-MARKER",
            result.snapshot.html
        )

    def test_07_real_showtimes_capture(self):
        self.load_page(SHOWTIMES_URL)

        result = self.click_and_wait()

        self.assertTrue(result.is_success)

        self.assertIn(
            "PRIVATE-DYNAMIC-MARKER",
            result.snapshot.html
        )

    def test_08_button_restored_after_capture(self):
        self.load_page(VIESHOW_URL)

        self.click_and_wait()

        self.assertFalse(self.engine.is_busy)

        self.assertTrue(
            self.window.capture_button.isEnabled()
        )

    def test_09_sensitive_html_not_logged(self):
        self.load_page(VIESHOW_URL)

        result = self.click_and_wait()

        log = self.window.log.toPlainText()

        self.assertIn(
            "Capture status: SUCCESS",
            log
        )

        self.assertIn(
            f"Capture HTML length: "
            f"{result.snapshot.html_length}",
            log
        )

        self.assertNotIn(
            "PRIVATE-STATIC-MARKER",
            log
        )

        self.assertNotIn(
            "PRIVATE-DYNAMIC-MARKER",
            log
        )

    def test_10_session_not_assumed(self):
        self.load_page(VIESHOW_URL)

        result = self.click_and_wait()

        self.assertTrue(result.is_success)

        self.assertFalse(
            result.snapshot.has_session
        )

        self.assertIn(
            "Session verification pending",
            self.window.log.toPlainText()
        )

    def test_11_busy_button_disabled(self):
        self.load_page(VIESHOW_URL)

        self.page.delay_callbacks = True

        self.window.capture_button.click()

        self.assertTrue(self.engine.is_busy)

        self.assertFalse(
            self.window.capture_button.isEnabled()
        )

        self.assertEqual(
            len(self.page.pending_callbacks),
            1
        )

        self.engine.cancel()

        self.assertFalse(self.engine.is_busy)

        self.assertTrue(
            self.window.capture_button.isEnabled()
        )

    def test_12_close_cancels_capture(self):
        self.load_page(VIESHOW_URL)

        self.page.delay_callbacks = True

        self.window.capture_button.click()

        self.assertTrue(self.engine.is_busy)

        self.assertTrue(self.window.close())

        self.assertFalse(self.engine.is_busy)

        self.assertFalse(
            self.window.capture_button.isEnabled()
        )

        self.assertIsNone(
            self.window._capture_request_id
        )

        self.assertEqual(
            self.results[-1].status,
            CaptureStatus.ERROR
        )

        previous_count = len(self.results)

        callback = self.page.pending_callbacks.pop()

        callback(TEST_HTML)

        self.app.processEvents()

        self.assertEqual(
            len(self.results),
            previous_count
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
