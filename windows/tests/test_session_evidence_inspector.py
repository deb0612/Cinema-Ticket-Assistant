"""Unit tests for the read-only session evidence inspector."""

import json
import unittest

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from windows.core.capture_model import (
    CaptureResult,
    CaptureStatus,
    PageSnapshot,
)

from windows.core.seat_model import SeatSource

from windows.browser.session_evidence_inspector import (
    INSPECTOR_VERSION,
    MAX_HTML_LENGTH,
    InspectionStatus,
    EvidenceLocation,
    EvidenceHTMLParser,
    SessionEvidenceInspector,
)


NOW = datetime(
    2026, 12, 14, 12, 0, 0,
    tzinfo=timezone.utc,
)

VIESHOW_URL = (
    "https://sales.vscinemas.com.tw"
    "/VieShowTicketT2/Home/SelectSeats"
)

SHOWTIMES_URL = (
    "https://www.showtimes.com.tw"
    "/ticketing/cart/selectSeats"
)


def make_capture(
    html="<html><body>Test</body></html>",
    source=SeatSource.VIESHOW,
    url=VIESHOW_URL,
    navigation_id=7,
    captured_at=NOW,
    completed_at=NOW,
    session_id="",
):

    snapshot = PageSnapshot(
        request_id="test-request",
        source=source,
        page_url=url,
        html=html,
        session_id=session_id,
        navigation_id=navigation_id,
        captured_at=captured_at,
    )

    return CaptureResult(
        request_id="test-request",
        status=CaptureStatus.SUCCESS,
        snapshot=snapshot,
        completed_at=completed_at,
    )


def inspect(capture, **kwargs):

    options = {
        "current_navigation_id": 7,
        "now": NOW,
    }

    options.update(kwargs)

    return SessionEvidenceInspector.analyze(
        capture,
        **options,
    )


class TestBasic(unittest.TestCase):

    def test_01_version(self):
        self.assertEqual(INSPECTOR_VERSION, "1.0.0")

    def test_02_empty_inventory(self):

        report = inspect(make_capture())

        self.assertTrue(report.is_success)
        self.assertEqual(report.candidate_count, 0)

    def test_03_source_and_length(self):

        html = "<div>Example</div>"
        report = inspect(make_capture(html))

        self.assertEqual(report.source, "VIESHOW")
        self.assertEqual(report.html_length, len(html))

    def test_04_summary(self):

        report = inspect(make_capture())
        summary = report.summary()

        self.assertEqual(summary["status"], "SUCCESS")
        self.assertEqual(summary["candidates"], [])
        self.assertEqual(summary["candidate_count"], 0)


class TestCaptureValidation(unittest.TestCase):

    def test_05_none_capture(self):

        self.assertIs(
            inspect(None).status,
            InspectionStatus.INVALID_CAPTURE,
        )

    def test_06_wrong_capture_type(self):

        self.assertIs(
            inspect({}).status,
            InspectionStatus.INVALID_CAPTURE,
        )

    def test_07_failed_capture(self):

        capture = replace(
            make_capture(),
            status=CaptureStatus.ERROR,
        )

        self.assertIs(
            inspect(capture).status,
            InspectionStatus.INVALID_CAPTURE,
        )

    def test_08_missing_snapshot(self):

        capture = replace(
            make_capture(),
            snapshot=None,
        )

        self.assertIs(
            inspect(capture).status,
            InspectionStatus.INVALID_CAPTURE,
        )

    def test_09_wrong_page(self):

        capture = make_capture(
            url="https://sales.vscinemas.com.tw/"
        )

        self.assertIs(
            inspect(capture).status,
            InspectionStatus.WRONG_PAGE,
        )


class TestNavigation(unittest.TestCase):

    def test_10_matching_navigation(self):

        self.assertTrue(
            inspect(
                make_capture(),
                current_navigation_id=7,
            ).is_success
        )

    def test_11_missing_navigation(self):

        self.assertIs(
            inspect(
                make_capture(),
                current_navigation_id=None,
            ).status,
            InspectionStatus.PAGE_CHANGED,
        )

    def test_12_changed_navigation(self):

        self.assertIs(
            inspect(
                make_capture(),
                current_navigation_id=8,
            ).status,
            InspectionStatus.PAGE_CHANGED,
        )

    def test_13_negative_navigation(self):

        self.assertIs(
            inspect(
                make_capture(),
                current_navigation_id=-1,
            ).status,
            InspectionStatus.PAGE_CHANGED,
        )

    def test_14_boolean_navigation(self):

        self.assertIs(
            inspect(
                make_capture(navigation_id=1),
                current_navigation_id=True,
            ).status,
            InspectionStatus.PAGE_CHANGED,
        )


class TestFreshness(unittest.TestCase):

    def test_15_fresh_snapshot(self):

        capture = make_capture(
            captured_at=NOW - timedelta(seconds=4),
        )

        self.assertTrue(inspect(capture).is_success)

    def test_16_expiration_boundary(self):

        capture = make_capture(
            captured_at=NOW - timedelta(seconds=5),
        )

        self.assertIs(
            inspect(capture).status,
            InspectionStatus.STALE_CAPTURE,
        )

    def test_17_future_snapshot(self):

        future = NOW + timedelta(seconds=1)

        capture = make_capture(
            captured_at=future,
            completed_at=future,
        )

        self.assertIs(
            inspect(capture).status,
            InspectionStatus.STALE_CAPTURE,
        )

    def test_18_future_completion(self):

        capture = make_capture(
            completed_at=NOW + timedelta(seconds=1),
        )

        self.assertIs(
            inspect(capture).status,
            InspectionStatus.STALE_CAPTURE,
        )

    def test_19_expires_during_analysis(self):

        capture = make_capture()

        with patch(
            "windows.browser.session_evidence_inspector.utc_now",
            side_effect=[
                NOW,
                NOW + timedelta(seconds=5),
            ],
        ):

            report = inspect(capture, now=None)

        self.assertIs(
            report.status,
            InspectionStatus.STALE_CAPTURE,
        )

        self.assertEqual(report.candidates, ())


class TestHTML(unittest.TestCase):

    def test_20_data_attribute(self):

        report = inspect(make_capture(
            '<div data-session-id="12345"></div>'
        ))

        candidate = report.candidates[0]

        self.assertEqual(candidate.category, "SESSION")
        self.assertEqual(candidate.field_name, "sessionid")

        self.assertIs(
            candidate.location,
            EvidenceLocation.DATA_ATTRIBUTE,
        )

    def test_21_element_id(self):

        report = inspect(make_capture(
            '<div id="cinemaName">Example</div>'
        ))

        candidate = report.candidates[0]

        self.assertEqual(candidate.category, "CINEMA")
        self.assertEqual(candidate.element_type, "div")

        self.assertIs(
            candidate.location,
            EvidenceLocation.ELEMENT_ID,
        )

    def test_22_element_name(self):

        report = inspect(make_capture(
            '<input name="movieTitle">'
        ))

        candidate = report.candidates[0]

        self.assertEqual(candidate.category, "MOVIE")

        self.assertIs(
            candidate.location,
            EvidenceLocation.ELEMENT_NAME,
        )

    def test_23_hidden_input(self):

        report = inspect(make_capture(
            '<input type="hidden" '
            'name="txtSessionId" value="12345">'
        ))

        candidate = report.candidates[0]

        self.assertEqual(candidate.field_name, "txtsessionid")

        self.assertIs(
            candidate.location,
            EvidenceLocation.HIDDEN_INPUT,
        )

    def test_24_meta_property(self):

        report = inspect(make_capture(
            '<meta property="movieDate" content="2026-12-20">'
        ))

        candidate = report.candidates[0]

        self.assertEqual(candidate.category, "DATE")

        self.assertIs(
            candidate.location,
            EvidenceLocation.META_PROPERTY,
        )

    def test_25_date_pattern(self):

        report = inspect(make_capture(
            "<div>2026-12-20</div>"
        ))

        candidate = report.candidates[0]

        self.assertEqual(candidate.field_name, "date_pattern")

        self.assertIs(
            candidate.location,
            EvidenceLocation.TEXT_PATTERN,
        )

    def test_26_time_pattern(self):

        report = inspect(make_capture(
            "<div>16:30</div>"
        ))

        self.assertEqual(
            report.candidates[0].field_name,
            "time_pattern",
        )

    def test_27_occurrence_count(self):

        report = inspect(make_capture(
            '<div data-movie-id="1"></div>'
            '<div data-movie-id="2"></div>'
        ))

        self.assertEqual(report.candidate_count, 1)

        self.assertEqual(
            report.candidates[0].occurrence_count,
            2,
        )


class TestJSON(unittest.TestCase):

    def test_28_json_key(self):

        report = inspect(make_capture(
            '<script type="application/json">'
            '{"sessionId":"12345"}'
            '</script>'
        ))

        self.assertEqual(report.json_blocks, 1)
        self.assertEqual(report.skipped_json_blocks, 0)

        self.assertIs(
            report.candidates[0].location,
            EvidenceLocation.JSON_KEY,
        )

    def test_29_nested_json(self):

        payload = json.dumps({
            "screenings": [
                {"movieTitle": "Example"},
                {"movieTitle": "Example2"},
            ]
        })

        report = inspect(make_capture(
            '<script type="application/json">'
            + payload
            + '</script>'
        ))

        self.assertEqual(
            report.candidates[0].occurrence_count,
            2,
        )

    def test_30_invalid_json(self):

        report = inspect(make_capture(
            '<script type="application/json">'
            '{invalid'
            '</script>'
        ))

        self.assertTrue(report.is_success)
        self.assertEqual(report.skipped_json_blocks, 1)
        self.assertEqual(report.candidate_count, 0)

    def test_31_javascript_not_parsed(self):

        report = inspect(make_capture(
            '<script>'
            'var sessionId = "12345";'
            'var showtime = "16:30";'
            '</script>'
        ))

        self.assertEqual(report.json_blocks, 0)
        self.assertEqual(report.candidate_count, 0)

    def test_32_json_size_limit(self):

        html = (
            '<script type="application/json">'
            '{"sessionId":"123456789"}'
            '</script>'
        )

        with patch(
            "windows.browser.session_evidence_inspector.MAX_JSON_LENGTH",
            10,
        ):

            report = inspect(make_capture(html))

        self.assertEqual(report.skipped_json_blocks, 1)
        self.assertEqual(report.candidate_count, 0)

    def test_33_json_depth_limit(self):

        html = (
            '<script type="application/json">'
            '{"outer":{"inner":{"sessionId":"12345"}}}'
            '</script>'
        )

        with patch(
            "windows.browser.session_evidence_inspector.MAX_JSON_DEPTH",
            1,
        ):

            report = inspect(make_capture(html))

        self.assertEqual(report.skipped_json_blocks, 1)
        self.assertEqual(report.candidate_count, 0)


class TestPrivacyAndSafety(unittest.TestCase):

    def test_34_unsupported_provider(self):

        capture = make_capture(
            source=SeatSource.SHOWTIMES,
            url=SHOWTIMES_URL,
        )

        self.assertIs(
            inspect(capture).status,
            InspectionStatus.UNSUPPORTED_SOURCE,
        )

    def test_35_html_size_limit(self):

        capture = make_capture(
            "x" * (MAX_HTML_LENGTH + 1)
        )

        self.assertIs(
            inspect(capture).status,
            InspectionStatus.HTML_TOO_LARGE,
        )

    def test_36_sensitive_values_not_exported(self):

        html = (
            '<input type="hidden" name="sessionId" '
            'value="PRIVATE_SESSION_VALUE">'
            '<input name="password" value="PRIVATE_PASSWORD">'
            '<input name="csrfToken" value="PRIVATE_TOKEN">'
            '<script type="application/json">'
            '{"movieTitle":"PRIVATE_MOVIE_VALUE",'
            '"paymentToken":"PRIVATE_PAYMENT_TOKEN"}'
            '</script>'
        )

        report = inspect(make_capture(html))

        exported = json.dumps(report.summary())
        exported += repr(report)

        for secret in (
            "PRIVATE_SESSION_VALUE",
            "PRIVATE_PASSWORD",
            "PRIVATE_TOKEN",
            "PRIVATE_MOVIE_VALUE",
            "PRIVATE_PAYMENT_TOKEN",
        ):

            self.assertNotIn(secret, exported)

        self.assertNotIn("csrfToken", exported)
        self.assertNotIn("paymentToken", exported)

    def test_37_snapshot_session_not_trusted(self):

        capture = make_capture(
            session_id="UNVERIFIED_SESSION"
        )

        report = inspect(capture)

        self.assertEqual(report.candidate_count, 0)

        self.assertNotIn(
            "UNVERIFIED_SESSION",
            repr(report.summary()),
        )

    def test_38_never_booking_ready(self):

        html = (
            '<div data-session-id="12345" '
            'data-cinema-name="Cinema" '
            'data-movie-title="Movie" '
            'data-movie-date="2026-12-20" '
            'data-showtime="16:30" '
            'data-hall-name="Hall"></div>'
        )

        report = inspect(make_capture(html))

        self.assertTrue(report.is_success)
        self.assertEqual(len(report.detected_categories), 6)

        self.assertFalse(report.session_verified)
        self.assertFalse(report.is_booking_ready)

        self.assertFalse(
            report.summary()["session_verified"]
        )

        self.assertFalse(
            report.summary()["booking_ready"]
        )

    def test_39_generic_exception(self):

        with patch.object(
            EvidenceHTMLParser,
            "feed",
            side_effect=RuntimeError("PRIVATE_ERROR"),
        ):

            report = inspect(make_capture())

        self.assertIs(
            report.status,
            InspectionStatus.ERROR,
        )

        self.assertNotIn(
            "PRIVATE_ERROR",
            repr(report.summary()),
        )

        self.assertEqual(report.candidates, ())

    def test_40_style_content_ignored(self):

        report = inspect(make_capture(
            '<style>'
            '.example { content: "2026-12-20 16:30"; }'
            '</style>'
        ))

        self.assertEqual(report.candidate_count, 0)


if __name__ == "__main__":

    unittest.main(verbosity=2)
