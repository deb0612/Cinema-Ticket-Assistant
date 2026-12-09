import unittest

from dataclasses import replace
from datetime import datetime, timezone, timedelta

from windows.core.seat_model import SeatSource

from windows.core.capture_model import (
    MODEL_VERSION,
    DEFAULT_CAPTURE_TIMEOUT,
    DEFAULT_SNAPSHOT_MAX_AGE,
    CaptureStatus,
    CaptureRequest,
    PageSnapshot,
    CaptureResult,
    utc_now,
    valid_duration,
    is_aware,
    elapsed_seconds,
    safe_page_origin,
)


class CaptureModelTests(unittest.TestCase):

    def setUp(self):

        self.now = datetime(
            2026, 12, 9, 12, 0, 0,
            tzinfo=timezone.utc
        )

        self.request = CaptureRequest(
            task_id="TEST-TASK-001",
            expected_source=SeatSource.VIESHOW,
            expected_session_id="TEST-SESSION-001",
            requested_at=self.now
        )

        self.snapshot = PageSnapshot(
            request_id=self.request.request_id,
            source=SeatSource.VIESHOW,
            page_url=(
                "https://sales.vscinemas.com.tw/"
                "VieShowTicketT2/Home/SelectSeats"
                "?token=SECRET_TOKEN"
            ),
            html="<html>SECRET_HTML</html>",
            session_id="TEST-SESSION-001",
            navigation_id=1,
            captured_at=self.now + timedelta(seconds=2)
        )

        self.result = CaptureResult(
            request_id=self.request.request_id,
            status=CaptureStatus.SUCCESS,
            snapshot=self.snapshot,
            completed_at=self.now + timedelta(seconds=2)
        )

        self.check_time = (
            self.now + timedelta(seconds=3)
        )

    # ========================================
    # Basic model and time helpers
    # ========================================

    def test_01_model_version(self):
        self.assertEqual(MODEL_VERSION, "1.0.1")

    def test_02_status_count(self):
        self.assertEqual(len(CaptureStatus), 18)

    def test_03_default_durations(self):
        self.assertEqual(DEFAULT_CAPTURE_TIMEOUT, 10.0)
        self.assertEqual(DEFAULT_SNAPSHOT_MAX_AGE, 5.0)

    def test_04_utc_timestamp(self):
        value = utc_now()
        self.assertTrue(is_aware(value))
        self.assertEqual(
            value.utcoffset(),
            timedelta(0)
        )

    def test_05_time_helpers(self):
        self.assertEqual(
            elapsed_seconds(
                self.now,
                self.now + timedelta(seconds=3)
            ),
            3.0
        )

        self.assertFalse(
            is_aware(datetime(2026, 12, 9))
        )

        for value in (
            0, -1, True, None, "10",
            float("inf"), float("nan")
        ):
            with self.subTest(value=value):
                self.assertFalse(valid_duration(value))

        self.assertTrue(valid_duration(10))
        self.assertTrue(valid_duration(0.5))

    # ========================================
    # CaptureRequest
    # ========================================

    def test_06_valid_request(self):
        self.assertTrue(self.request.is_valid)

    def test_07_unique_request_id(self):
        other = CaptureRequest(
            task_id=self.request.task_id,
            expected_source=SeatSource.VIESHOW
        )
        self.assertNotEqual(
            self.request.request_id,
            other.request_id
        )

    def test_08_missing_task_id(self):
        request = replace(self.request, task_id="")
        self.assertFalse(request.is_valid)

    def test_09_invalid_source(self):
        for source in (None, SeatSource.MOCK, "VIESHOW"):
            with self.subTest(source=source):
                request = replace(
                    self.request,
                    expected_source=source
                )
                self.assertFalse(request.is_valid)

    def test_10_showtimes_request(self):
        request = replace(
            self.request,
            expected_source=SeatSource.SHOWTIMES
        )
        self.assertTrue(request.is_valid)

    def test_11_missing_expected_session(self):
        request = replace(
            self.request,
            expected_session_id=""
        )
        self.assertTrue(request.is_valid)
        self.assertFalse(request.has_expected_session)

    def test_12_invalid_timeout(self):
        request = replace(
            self.request,
            timeout_seconds=0
        )
        self.assertFalse(request.is_valid)
        self.assertTrue(request.is_expired(self.now))

    def test_13_request_not_expired(self):
        self.assertFalse(
            self.request.is_expired(
                self.now + timedelta(seconds=9.999)
            )
        )

    def test_14_request_timeout_boundary(self):
        self.assertTrue(
            self.request.is_expired(
                self.now + timedelta(seconds=10)
            )
        )

    def test_15_future_or_naive_request(self):
        self.assertTrue(
            self.request.is_expired(
                self.now - timedelta(seconds=1)
            )
        )

        request = replace(
            self.request,
            requested_at=self.now.replace(tzinfo=None)
        )
        self.assertFalse(request.is_valid)

    # ========================================
    # PageSnapshot
    # ========================================

    def test_16_valid_snapshot(self):
        self.assertTrue(self.snapshot.is_valid)
        self.assertTrue(self.snapshot.has_html)
        self.assertTrue(self.snapshot.has_session)

    def test_17_empty_html(self):
        for html in ("", "   ", None):
            with self.subTest(html=html):
                snapshot = replace(
                    self.snapshot,
                    html=html
                )
                self.assertFalse(snapshot.is_valid)

    def test_18_html_length(self):
        self.assertEqual(
            self.snapshot.html_length,
            len(self.snapshot.html)
        )

    def test_19_invalid_navigation_id(self):
        for value in (-1, True, None, "1"):
            with self.subTest(value=value):
                snapshot = replace(
                    self.snapshot,
                    navigation_id=value
                )
                self.assertFalse(snapshot.is_valid)

    def test_20_fresh_snapshot(self):
        self.assertTrue(
            self.snapshot.is_fresh(
                now=self.check_time
            )
        )

    def test_21_snapshot_age_boundary(self):
        captured = self.snapshot.captured_at

        self.assertTrue(
            self.snapshot.is_fresh(
                now=captured + timedelta(seconds=4.999)
            )
        )

        self.assertFalse(
            self.snapshot.is_fresh(
                now=captured + timedelta(seconds=5)
            )
        )

    def test_22_future_snapshot(self):
        self.assertFalse(
            self.snapshot.is_fresh(
                now=self.now
            )
        )

    def test_23_matching_request(self):
        self.assertTrue(
            self.snapshot.matches_request(self.request)
        )

    def test_24_request_or_source_mismatch(self):
        for changes in (
            {"request_id": "OTHER-REQUEST"},
            {"source": SeatSource.SHOWTIMES}
        ):
            with self.subTest(changes=changes):
                snapshot = replace(
                    self.snapshot,
                    **changes
                )
                self.assertFalse(
                    snapshot.matches_request(self.request)
                )

    def test_25_session_and_capture_time_mismatch(self):
        for session in ("", "OTHER-SESSION"):
            with self.subTest(session=session):
                snapshot = replace(
                    self.snapshot,
                    session_id=session
                )
                self.assertFalse(
                    snapshot.matches_request(self.request)
                )

        for seconds in (-1, 10, 11):
            with self.subTest(seconds=seconds):
                snapshot = replace(
                    self.snapshot,
                    captured_at=(
                        self.now + timedelta(seconds=seconds)
                    )
                )
                self.assertFalse(
                    snapshot.matches_request(self.request)
                )

    # ========================================
    # CaptureResult
    # ========================================

    def test_26_successful_result(self):
        self.assertTrue(self.result.is_success)

    def test_27_non_success_status(self):
        for status in CaptureStatus:
            if status == CaptureStatus.SUCCESS:
                continue

            with self.subTest(status=status):
                result = replace(
                    self.result,
                    status=status
                )
                self.assertFalse(result.is_success)

    def test_28_missing_snapshot(self):
        result = replace(
            self.result,
            snapshot=None
        )
        self.assertFalse(result.is_success)

    def test_29_result_request_mismatch(self):
        result = replace(
            self.result,
            request_id="OTHER-REQUEST"
        )
        self.assertFalse(result.is_success)

    def test_30_invalid_completion_time(self):
        result = replace(
            self.result,
            completed_at=self.now
        )
        self.assertFalse(result.is_success)

    def test_31_usable_result(self):
        self.assertTrue(
            self.result.is_usable(
                self.request,
                current_navigation_id=1,
                now=self.check_time
            )
        )

    def test_32_changed_navigation(self):
        for navigation in (2, True, "1", None):
            with self.subTest(navigation=navigation):
                self.assertFalse(
                    self.result.is_usable(
                        self.request,
                        current_navigation_id=navigation,
                        now=self.check_time
                    )
                )

    def test_33_stale_result(self):
        self.assertFalse(
            self.result.is_usable(
                self.request,
                current_navigation_id=1,
                now=self.now + timedelta(seconds=7)
            )
        )

    def test_34_unverified_session(self):
        request = replace(
            self.request,
            expected_session_id=""
        )

        self.assertTrue(self.result.is_success)

        self.assertFalse(
            self.result.is_usable(
                request,
                current_navigation_id=1,
                now=self.check_time
            )
        )

    def test_35_invalid_max_age_or_future_completion(self):
        self.assertFalse(
            self.result.is_usable(
                self.request,
                current_navigation_id=1,
                max_age_seconds=0,
                now=self.check_time
            )
        )

        result = replace(
            self.result,
            completed_at=(
                self.now + timedelta(seconds=4)
            )
        )

        self.assertFalse(
            result.is_usable(
                self.request,
                current_navigation_id=1,
                now=self.check_time
            )
        )

    # ========================================
    # URL and privacy
    # ========================================

    def test_36_safe_https_origin(self):
        self.assertEqual(
            safe_page_origin(self.snapshot.page_url),
            "https://sales.vscinemas.com.tw"
        )

    def test_37_reject_insecure_url(self):
        for url in (
            "http://www.showtimes.com.tw/",
            "file:///test.html",
            "javascript:alert(1)",
            "",
            None
        ):
            with self.subTest(url=url):
                self.assertEqual(
                    safe_page_origin(url),
                    ""
                )

    def test_38_reject_credentials_and_ports(self):
        for url in (
            "https://user:pass@example.com/",
            "https://example.com:8080/",
            "https://example.com:invalid/"
        ):
            with self.subTest(url=url):
                self.assertEqual(
                    safe_page_origin(url),
                    ""
                )

    def test_39_snapshot_privacy(self):
        output = repr(self.snapshot)
        summary = str(self.snapshot.summary())

        for secret in (
            "SECRET_TOKEN",
            "SECRET_HTML",
            "TEST-SESSION-001"
        ):
            self.assertNotIn(secret, output)
            self.assertNotIn(secret, summary)

        self.assertNotIn(
            "TEST-SESSION-001",
            repr(self.request)
        )

    def test_40_result_privacy(self):
        result = replace(
            self.result,
            message="SECRET_ERROR_MESSAGE"
        )

        for output in (
            repr(result),
            str(result.summary())
        ):
            for secret in (
                "SECRET_TOKEN",
                "SECRET_HTML",
                "TEST-SESSION-001",
                "SECRET_ERROR_MESSAGE"
            ):
                self.assertNotIn(secret, output)


if __name__ == "__main__":
    unittest.main(verbosity=2)
