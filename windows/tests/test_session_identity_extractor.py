"""Regression tests for the recovered session identity extractor."""

import unittest

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from windows.core.capture_model import (
    CaptureResult,
    CaptureStatus,
    PageSnapshot,
    DEFAULT_SNAPSHOT_MAX_AGE,
)

from windows.core.seat_model import SeatSource

from windows.core.session_extraction_model import (
    ExtractionStatus,
    SessionExtractionResult,
)

from windows.browser.session_identity_extractor import (
    SessionIdentityExtractor,
    EXTRACTOR_VERSION,
    MAX_HTML_LENGTH,
)


NOW = datetime(
    2026, 12, 14, 12, 0, 0,
    tzinfo=timezone.utc,
)

VIESHOW_URL = (
    "https://sales.vscinemas.com.tw/"
    "VieShowTicketT2/Home/SelectSeats"
)

SHOWTIMES_URL = (
    "https://www.showtimes.com.tw/"
    "ticketing/cart/selectSeats"
)

EXTRACTOR_MODULE = (
    "windows.browser.session_identity_extractor"
)


class TestSessionIdentityExtractor(unittest.TestCase):

    def setUp(self):

        self.snapshot = PageSnapshot(
            request_id="PRIVATE_REQUEST_001",
            source=SeatSource.VIESHOW,
            page_url=VIESHOW_URL,
            html="<html><body>Test page</body></html>",
            session_id="",
            navigation_id=1,
            captured_at=NOW - timedelta(seconds=1),
        )

        self.capture = CaptureResult(
            request_id=self.snapshot.request_id,
            status=CaptureStatus.SUCCESS,
            snapshot=self.snapshot,
            completed_at=NOW,
        )

        self.assertTrue(self.capture.is_success)

    def extract(self, capture=None, **kwargs):

        kwargs.setdefault("now", NOW)
        kwargs.setdefault("current_navigation_id", 1)

        return SessionIdentityExtractor.extract(
            self.capture if capture is None else capture,
            **kwargs,
        )

    def with_snapshot(self, **kwargs):

        return replace(
            self.capture,
            snapshot=replace(
                self.snapshot,
                **kwargs,
            ),
        )

    def assert_status(self, expected, **kwargs):

        result = self.extract(**kwargs)

        self.assertIs(result.status, expected)

        self.assertFalse(result.is_success)
        self.assertFalse(result.session_verified)
        self.assertFalse(result.is_booking_ready)
        self.assertIsNone(result.identity)

        return result

    # 01-02: Version and configuration

    def test_01_extractor_version(self):

        self.assertEqual(
            EXTRACTOR_VERSION, "1.1.0"
        )

    def test_02_default_configuration(self):

        self.assertEqual(MAX_HTML_LENGTH, 5_000_000)
        self.assertEqual(DEFAULT_SNAPSHOT_MAX_AGE, 5.0)

    # 03-10: Capture input validation

    def test_03_none_capture(self):

        result = SessionIdentityExtractor.extract(
            None,
            current_navigation_id=1,
            now=NOW,
        )

        self.assertIs(
            result.status,
            ExtractionStatus.INVALID_CAPTURE,
        )

        self.assertFalse(result.is_booking_ready)

    def test_04_wrong_capture_type(self):

        for capture in ("invalid", {}, 1):

            with self.subTest(capture=capture):

                self.assert_status(
                    ExtractionStatus.INVALID_CAPTURE,
                    capture=capture,
                )

    def test_05_missing_snapshot(self):

        self.assert_status(
            ExtractionStatus.INVALID_CAPTURE,
            capture=replace(
                self.capture,
                snapshot=None,
            ),
        )

    def test_06_wrong_snapshot_type(self):

        self.assert_status(
            ExtractionStatus.INVALID_CAPTURE,
            capture=replace(
                self.capture,
                snapshot="invalid",
            ),
        )

    def test_07_unsupported_source(self):

        for source in (
            None,
            SeatSource.MOCK,
            SeatSource.VIESHOW.value,
        ):

            with self.subTest(source=source):

                self.assert_status(
                    ExtractionStatus.UNSUPPORTED_SOURCE,
                    capture=self.with_snapshot(
                        source=source,
                    ),
                )

    def test_08_unsuccessful_capture(self):

        for status in (
            CaptureStatus.ERROR,
            CaptureStatus.TIMEOUT,
            CaptureStatus.CAPTCHA,
            CaptureStatus.RATE_LIMITED,
            CaptureStatus.LOGIN_REQUIRED,
            CaptureStatus.BLOCKED,
            CaptureStatus.SESSION_EXPIRED,
        ):

            with self.subTest(status=status):

                self.assert_status(
                    ExtractionStatus.INVALID_CAPTURE,
                    capture=replace(
                        self.capture,
                        status=status,
                    ),
                )

    def test_09_request_id_mismatch(self):

        self.assert_status(
            ExtractionStatus.INVALID_CAPTURE,
            capture=replace(
                self.capture,
                request_id="ANOTHER_REQUEST",
            ),
        )

    def test_10_invalid_capture_timestamp(self):

        self.assert_status(
            ExtractionStatus.INVALID_CAPTURE,
            capture=self.with_snapshot(
                captured_at=NOW.replace(tzinfo=None),
            ),
        )

    # 11-16: Navigation identity

    def test_11_matching_navigation(self):

        self.assert_status(
            ExtractionStatus.NO_EVIDENCE,
            current_navigation_id=1,
        )

    def test_12_navigation_mismatch(self):

        self.assert_status(
            ExtractionStatus.PAGE_CHANGED,
            current_navigation_id=2,
        )

    def test_13_missing_navigation_id(self):

        self.assert_status(
            ExtractionStatus.PAGE_CHANGED,
            current_navigation_id=None,
        )

        result = SessionIdentityExtractor.extract(
            self.capture,
            now=NOW,
        )

        self.assertIs(
            result.status,
            ExtractionStatus.PAGE_CHANGED,
        )

    def test_14_negative_navigation_id(self):

        self.assert_status(
            ExtractionStatus.PAGE_CHANGED,
            current_navigation_id=-1,
        )

    def test_15_invalid_navigation_type(self):

        for value in (True, False, "1", 1.0):

            with self.subTest(value=value):

                self.assert_status(
                    ExtractionStatus.PAGE_CHANGED,
                    current_navigation_id=value,
                )

    def test_16_zero_navigation_id(self):

        self.assert_status(
            ExtractionStatus.NO_EVIDENCE,
            capture=self.with_snapshot(
                navigation_id=0,
            ),
            current_navigation_id=0,
        )

    # 17-24: Freshness and time parameters

    def test_17_invalid_validation_time(self):

        for value in (
            "invalid",
            NOW.replace(tzinfo=None),
        ):

            with self.subTest(value=value):

                self.assert_status(
                    ExtractionStatus.INVALID_CAPTURE,
                    now=value,
                )

    def test_18_invalid_maximum_age(self):

        for value in (
            0, -1, True, "5", None,
            float("nan"), float("inf"), 86401,
        ):

            with self.subTest(value=value):

                self.assert_status(
                    ExtractionStatus.INVALID_CAPTURE,
                    max_age_seconds=value,
                )

    def test_19_zero_snapshot_age(self):

        self.assert_status(
            ExtractionStatus.NO_EVIDENCE,
            capture=self.with_snapshot(
                captured_at=NOW,
            ),
        )

    def test_20_just_below_age_limit(self):

        self.assert_status(
            ExtractionStatus.NO_EVIDENCE,
            capture=self.with_snapshot(
                captured_at=NOW - timedelta(
                    seconds=4.999
                ),
            ),
        )

    def test_21_exact_age_limit(self):

        self.assert_status(
            ExtractionStatus.STALE,
            capture=self.with_snapshot(
                captured_at=NOW - timedelta(seconds=5),
            ),
        )

    def test_22_custom_age_limit(self):

        capture = self.with_snapshot(
            captured_at=NOW - timedelta(seconds=6),
        )

        self.assert_status(
            ExtractionStatus.STALE,
            capture=capture,
        )

        self.assert_status(
            ExtractionStatus.NO_EVIDENCE,
            capture=capture,
            max_age_seconds=10,
        )

    def test_23_future_capture_times(self):

        future = NOW + timedelta(seconds=1)

        future_capture = replace(
            self.with_snapshot(captured_at=future),
            completed_at=future,
        )

        self.assert_status(
            ExtractionStatus.STALE,
            capture=future_capture,
        )

        self.assert_status(
            ExtractionStatus.STALE,
            capture=replace(
                self.capture,
                completed_at=future,
            ),
        )

    def test_24_expiration_during_extraction(self):

        later = NOW + timedelta(seconds=5)

        with patch(
            EXTRACTOR_MODULE + ".utc_now",
            side_effect=[NOW, later, later],
        ):

            result = SessionIdentityExtractor.extract(
                self.capture,
                current_navigation_id=1,
            )

        self.assertIs(
            result.status,
            ExtractionStatus.STALE,
        )

        self.assertFalse(result.is_booking_ready)

    # 25-30: HTML and page validation

    def test_25_empty_html(self):

        self.assert_status(
            ExtractionStatus.INVALID_CAPTURE,
            capture=self.with_snapshot(html=""),
        )

    def test_26_html_exact_size_limit(self):

        self.assert_status(
            ExtractionStatus.NO_EVIDENCE,
            capture=self.with_snapshot(
                html="x" * MAX_HTML_LENGTH,
            ),
        )

    def test_27_html_exceeds_size_limit(self):

        self.assert_status(
            ExtractionStatus.HTML_TOO_LARGE,
            capture=self.with_snapshot(
                html="x" * (MAX_HTML_LENGTH + 1),
            ),
        )

    def test_28_wrong_page(self):

        self.assert_status(
            ExtractionStatus.WRONG_PAGE,
            capture=self.with_snapshot(
                page_url="https://www.vscinemas.com.tw/",
            ),
        )

    def test_29_unsupported_voucher_page(self):

        self.assert_status(
            ExtractionStatus.WRONG_PAGE,
            capture=self.with_snapshot(
                page_url=(
                    "https://sales.vscinemas.com.tw/"
                    "VoucherTicketing/SelectSeats.aspx"
                ),
            ),
        )

    def test_30_untrusted_origin(self):

        self.assert_status(
            ExtractionStatus.INVALID_CAPTURE,
            capture=self.with_snapshot(
                page_url=(
                    "https://example.com/"
                    "VieShowTicketT2/Home/SelectSeats"
                ),
            ),
        )

    # 31-36: Provider dispatch

    def test_31_vieshow_no_evidence(self):

        result = self.assert_status(
            ExtractionStatus.NO_EVIDENCE,
        )

        self.assertTrue(result.is_valid)

        self.assertIs(
            result.source,
            SeatSource.VIESHOW,
        )

    def test_32_showtimes_no_evidence(self):

        result = self.assert_status(
            ExtractionStatus.NO_EVIDENCE,
            capture=self.with_snapshot(
                source=SeatSource.SHOWTIMES,
                page_url=SHOWTIMES_URL,
            ),
        )

        self.assertTrue(result.is_valid)

        self.assertIs(
            result.source,
            SeatSource.SHOWTIMES,
        )

    def test_33_vieshow_dispatch(self):

        with patch.object(
            SessionIdentityExtractor,
            "_extract_vieshow",
            return_value=(
                ExtractionStatus.NO_EVIDENCE,
                "No evidence",
            ),
        ) as vieshow:

            with patch.object(
                SessionIdentityExtractor,
                "_extract_showtimes",
            ) as showtimes:

                self.assert_status(
                    ExtractionStatus.NO_EVIDENCE,
                )

                vieshow.assert_called_once_with(
                    self.snapshot
                )

                showtimes.assert_not_called()

    def test_34_showtimes_dispatch(self):

        capture = self.with_snapshot(
            source=SeatSource.SHOWTIMES,
            page_url=SHOWTIMES_URL,
        )

        with patch.object(
            SessionIdentityExtractor,
            "_extract_showtimes",
            return_value=(
                ExtractionStatus.NO_EVIDENCE,
                "No evidence",
            ),
        ) as showtimes:

            with patch.object(
                SessionIdentityExtractor,
                "_extract_vieshow",
            ) as vieshow:

                self.assert_status(
                    ExtractionStatus.NO_EVIDENCE,
                    capture=capture,
                )

                showtimes.assert_called_once_with(
                    capture.snapshot
                )

                vieshow.assert_not_called()

    def test_35_unexpected_provider_success(self):

        with patch.object(
            SessionIdentityExtractor,
            "_extract_vieshow",
            return_value=(
                ExtractionStatus.SUCCESS,
                "Unexpected success",
            ),
        ):

            self.assert_status(
                ExtractionStatus.ERROR,
            )

    def test_36_provider_exception(self):

        with patch.object(
            SessionIdentityExtractor,
            "_extract_vieshow",
            side_effect=RuntimeError(
                "PRIVATE_EXCEPTION_001"
            ),
        ):

            result = self.assert_status(
                ExtractionStatus.ERROR,
            )

        self.assertNotIn(
            "PRIVATE_EXCEPTION_001",
            result.message,
        )

    # 37-40: Result integrity, privacy and safety

    def test_37_result_structure(self):

        result = self.extract()

        self.assertIsInstance(
            result,
            SessionExtractionResult,
        )

        self.assertEqual(
            result.request_id,
            self.snapshot.request_id,
        )

        self.assertEqual(
            result.navigation_id,
            self.snapshot.navigation_id,
        )

        self.assertEqual(
            result.captured_at,
            self.snapshot.captured_at,
        )

        self.assertEqual(
            result.extracted_at,
            NOW,
        )

        self.assertEqual(
            result.detected_fields,
            (),
        )

        self.assertIsNone(result.identity)

    def test_38_existing_session_id_not_trusted(self):

        result = self.assert_status(
            ExtractionStatus.NO_EVIDENCE,
            capture=self.with_snapshot(
                session_id="PRIVATE_SESSION_001",
            ),
        )

        self.assertIsNone(result.identity)

        self.assertEqual(
            result.detected_fields,
            (),
        )

    def test_39_summary_privacy(self):

        result = self.extract(
            capture=self.with_snapshot(
                html="<html>PRIVATE_HTML_001</html>",
                session_id="PRIVATE_SESSION_001",
                page_url=VIESHOW_URL + "?token=PRIVATE_TOKEN_001",
            ),
        )

        self.assertIs(
            result.status,
            ExtractionStatus.NO_EVIDENCE,
        )

        summary = result.summary()

        self.assertEqual(
            summary["status"],
            "NO_EVIDENCE",
        )

        self.assertFalse(summary["session_verified"])
        self.assertFalse(summary["booking_ready"])

        for private_value in (
            "PRIVATE_REQUEST_001",
            "PRIVATE_HTML_001",
            "PRIVATE_SESSION_001",
            "PRIVATE_TOKEN_001",
            VIESHOW_URL,
        ):

            self.assertNotIn(
                private_value,
                repr(summary),
            )

            self.assertNotIn(
                private_value,
                result.message,
            )

    def test_40_never_authorizes_booking(self):

        cases = (
            self.extract(),
            self.extract(current_navigation_id=2),
            self.extract(
                now=NOW + timedelta(seconds=10),
            ),
            self.extract(
                capture=replace(
                    self.capture,
                    status=CaptureStatus.ERROR,
                ),
            ),
            self.extract(
                capture=self.with_snapshot(
                    source=SeatSource.SHOWTIMES,
                    page_url=SHOWTIMES_URL,
                ),
            ),
        )

        for result in cases:

            with self.subTest(status=result.status):

                self.assertFalse(result.is_success)
                self.assertFalse(result.session_verified)
                self.assertFalse(result.is_booking_ready)
                self.assertIsNone(result.identity)

                summary = result.summary()

                self.assertFalse(
                    summary["session_verified"]
                )

                self.assertFalse(
                    summary["booking_ready"]
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
