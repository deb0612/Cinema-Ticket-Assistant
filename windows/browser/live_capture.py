from time import monotonic
from math import ceil
from uuid import uuid4

from PySide6.QtCore import QObject, QTimer, Signal, QUrl, Qt

from windows.core.capture_model import (
    CaptureRequest,
    CaptureResult,
    CaptureStatus,
    PageSnapshot,
    utc_now,
)

from windows.browser.page_detector import (
    PageDetector,
    PageType,
)


ENGINE_VERSION = "1.0.1"


class LiveCaptureEngine(QObject):

    capture_finished = Signal(object)

    def __init__(self, browser, parent=None):

        super().__init__(parent)

        self.browser = browser

        self._navigation_id = 0
        self._loading = False
        self._load_success = False
        self._active = None

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setTimerType(
            Qt.TimerType.PreciseTimer
        )

        self._timer.timeout.connect(
            self._on_timeout
        )

        self.browser.loadStarted.connect(
            self._on_load_started
        )

        self.browser.loadFinished.connect(
            self._on_load_finished
        )

        self.browser.urlChanged.connect(
            self._on_url_changed
        )

        self.browser.destroyed.connect(
            self._on_browser_destroyed
        )

    # ========================================
    # Public state
    # ========================================

    @property
    def navigation_id(self):
        return self._navigation_id

    @property
    def is_busy(self):
        return self._active is not None

    @property
    def is_loading(self):
        return self._loading

    @property
    def is_page_loaded(self):
        return (
            not self._loading
            and self._load_success
        )

    # ========================================
    # Browser navigation tracking
    # ========================================

    def _on_load_started(self):

        self._loading = True
        self._load_success = False
        self._navigation_id += 1

        self._invalidate_capture(
            CaptureStatus.PAGE_CHANGED,
            "Page loading started"
        )

    def _on_load_finished(self, success):

        self._loading = False
        self._load_success = bool(success)

        if not success:

            self._navigation_id += 1

            self._invalidate_capture(
                CaptureStatus.ERROR,
                "Browser page load failed"
            )

    def _on_url_changed(self, url):

        self._navigation_id += 1

        self._invalidate_capture(
            CaptureStatus.PAGE_CHANGED,
            "Browser URL changed"
        )

    def _on_browser_destroyed(self, *args):

        self.browser = None
        self._loading = False
        self._load_success = False
        self._navigation_id += 1

        self._invalidate_capture(
            CaptureStatus.ERROR,
            "Browser is no longer available"
        )

    # ========================================
    # Result handling
    # ========================================

    def _emit_result(
        self,
        request_id,
        status,
        message="",
        snapshot=None
    ):

        result = CaptureResult(
            request_id=request_id,
            status=status,
            snapshot=snapshot,
            message=message,
            completed_at=utc_now()
        )

        self.capture_finished.emit(result)

    def _finish_active(
        self,
        status,
        message="",
        snapshot=None
    ):

        active = self._active

        if active is None:
            return

        self._active = None

        self._timer.stop()

        self._emit_result(
            active["request"].request_id,
            status,
            message,
            snapshot
        )

    def _invalidate_capture(
        self,
        status,
        message
    ):

        if self.is_busy:

            self._finish_active(
                status,
                message
            )

    # ========================================
    # Timeout and cancellation
    # ========================================

    def _on_timeout(self):

        active = self._active

        if active is None:
            return

        remaining = (
            active["deadline"] - monotonic()
        )

        if remaining > 0:
            self._timer.start(
                max(
                    1,
                    min(
                        2147483647,
                        ceil(remaining * 1000)
                    )
                )
            )
            return

        self._finish_active(
            CaptureStatus.TIMEOUT,
            "HTML capture timed out"
        )

    def cancel(self):

        if not self.is_busy:
            return False

        self._finish_active(
            CaptureStatus.ERROR,
            "Capture cancelled"
        )

        return True

    # ========================================
    # URL handling
    # ========================================

    def _current_url(self):

        if self.browser is None:
            return ""

        return self.browser.url().toString(
            QUrl.ComponentFormattingOption.FullyEncoded
        )

    @staticmethod
    def _detection_status(detection):

        if detection.page_type in (
            PageType.INVALID_URL,
            PageType.UNSUPPORTED_SOURCE,
            PageType.SOURCE_MISMATCH,
        ):
            return CaptureStatus.UNSUPPORTED_SOURCE

        return CaptureStatus.WRONG_PAGE

    # ========================================
    # Start capture
    # ========================================

    def capture(self, request):

        if not isinstance(request, CaptureRequest):

            self._emit_result(
                "",
                CaptureStatus.ERROR,
                "Invalid capture request"
            )

            return False

        if not request.is_valid:

            self._emit_result(
                request.request_id,
                CaptureStatus.ERROR,
                "Invalid capture request"
            )

            return False

        if self.is_busy:

            self._emit_result(
                request.request_id,
                CaptureStatus.BUSY,
                "Another capture is active"
            )

            return False

        if self.browser is None:

            self._emit_result(
                request.request_id,
                CaptureStatus.ERROR,
                "Browser is unavailable"
            )

            return False

        if request.is_expired():

            self._emit_result(
                request.request_id,
                CaptureStatus.TIMEOUT,
                "Capture request has expired"
            )

            return False

        if self.is_loading:

            self._emit_result(
                request.request_id,
                CaptureStatus.PAGE_LOADING,
                "Browser page is loading"
            )

            return False

        if not self.is_page_loaded:

            self._emit_result(
                request.request_id,
                CaptureStatus.ERROR,
                "No successfully loaded page"
            )

            return False

        try:

            url = self._current_url()

            detection = PageDetector.detect(
                url,
                expected_source=request.expected_source
            )

        except Exception:

            self._emit_result(
                request.request_id,
                CaptureStatus.ERROR,
                "Browser URL inspection failed"
            )

            return False

        if not detection.is_seat_page_candidate:

            self._emit_result(
                request.request_id,
                self._detection_status(detection),
                "Unsupported capture page"
            )

            return False

        remaining = (
            request.timeout_seconds
            - (
                utc_now() - request.requested_at
            ).total_seconds()
        )

        if remaining <= 0:

            self._emit_result(
                request.request_id,
                CaptureStatus.TIMEOUT,
                "Capture request has expired"
            )

            return False

        token = str(uuid4())

        self._active = {
            "request": request,
            "token": token,
            "url": url,
            "source": detection.source,
            "navigation_id": self._navigation_id,
            "deadline": monotonic() + remaining,
        }

        try:

            timeout_ms = max(
                1,
                min(
                    2147483647,
                    ceil(remaining * 1000)
                )
            )

            self._timer.start(timeout_ms)

            self.browser.page().toHtml(
                lambda html, t=token:
                self._on_html_received(t, html)
            )

        except Exception:

            if (
                self._active is not None
                and self._active["token"] == token
            ):

                self._finish_active(
                    CaptureStatus.ERROR,
                    "HTML capture could not start"
                )

            return False

        return True

    # ========================================
    # HTML callback
    # ========================================

    def _on_html_received(self, token, html):

        active = self._active

        if active is None:
            return

        if active["token"] != token:
            return

        request = active["request"]

        if (
            monotonic() >= active["deadline"]
            or request.is_expired()
        ):

            self._finish_active(
                CaptureStatus.TIMEOUT,
                "HTML callback arrived too late"
            )

            return

        if self.browser is None:

            self._finish_active(
                CaptureStatus.ERROR,
                "Browser is unavailable"
            )

            return

        if (
            self.is_loading
            or not self.is_page_loaded
            or self._navigation_id
            != active["navigation_id"]
        ):

            self._finish_active(
                CaptureStatus.PAGE_CHANGED,
                "Browser page changed during capture"
            )

            return

        try:

            current_url = self._current_url()

        except Exception:

            self._finish_active(
                CaptureStatus.ERROR,
                "Browser URL inspection failed"
            )

            return

        if current_url != active["url"]:

            self._finish_active(
                CaptureStatus.PAGE_CHANGED,
                "Browser URL changed during capture"
            )

            return

        detection = PageDetector.detect(
            current_url,
            expected_source=request.expected_source
        )

        if not detection.is_seat_page_candidate:

            self._finish_active(
                self._detection_status(detection),
                "Capture page validation failed"
            )

            return

        if (
            not isinstance(html, str)
            or not html.strip()
        ):

            self._finish_active(
                CaptureStatus.EMPTY_HTML,
                "No HTML content received"
            )

            return

        snapshot = PageSnapshot(
            request_id=request.request_id,
            source=active["source"],
            page_url=current_url,
            html=html,
            session_id="",
            navigation_id=active["navigation_id"],
            captured_at=utc_now()
        )

        if not snapshot.is_valid:

            self._finish_active(
                CaptureStatus.ERROR,
                "Invalid page snapshot"
            )

            return

        self._finish_active(
            CaptureStatus.SUCCESS,
            "HTML captured; session not yet verified",
            snapshot
        )
