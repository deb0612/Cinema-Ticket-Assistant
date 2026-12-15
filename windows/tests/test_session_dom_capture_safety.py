"""Permanent Capture safety tests for DOM inspection."""

import unittest

from datetime import timedelta
from unittest.mock import patch

from windows.browser import session_dom_inspector as dom

from windows.tests.test_session_evidence_inspector import (
    make_capture,
    NOW,
    SHOWTIMES_URL,
)

from windows.core.seat_model import SeatSource


class TestDOMCaptureSafety(unittest.TestCase):

    def inspect(self, capture, **kwargs):

        options = {
            "current_navigation_id": 7,
            "now": NOW,
        }

        options.update(kwargs)

        report = dom.SessionDOMInspector.analyze(
            capture, **options
        )

        self.assertFalse(report.session_verified)
        self.assertFalse(report.is_booking_ready)

        return report

    def test_01_valid_capture(self):

        report = self.inspect(
            make_capture(
                html="<div>2026/12/16 08:15</div>"
            )
        )

        self.assertTrue(report.is_success)

        self.assertEqual(
            {c.category for c in report.candidates},
            {"DATE", "TIME"},
        )

    def test_02_missing_navigation(self):

        report = self.inspect(
            make_capture(),
            current_navigation_id=None,
        )

        self.assertEqual(
            report.status,
            dom.InspectionStatus.PAGE_CHANGED,
        )

    def test_03_navigation_mismatch(self):

        report = self.inspect(
            make_capture(),
            current_navigation_id=8,
        )

        self.assertEqual(
            report.status,
            dom.InspectionStatus.PAGE_CHANGED,
        )

    def test_04_stale_snapshot(self):

        report = self.inspect(
            make_capture(
                captured_at=NOW - timedelta(seconds=10)
            )
        )

        self.assertFalse(report.is_success)
        self.assertEqual(report.candidates, ())

    def test_05_wrong_provider(self):

        report = self.inspect(
            make_capture(
                source=SeatSource.SHOWTIMES,
                url=SHOWTIMES_URL,
            )
        )

        self.assertFalse(report.is_success)
        self.assertEqual(report.candidates, ())

    def test_06_wrong_page(self):

        report = self.inspect(
            make_capture(
                url="https://sales.vscinemas.com.tw/"
            )
        )

        self.assertFalse(report.is_success)

    def test_07_html_limit(self):

        capture = make_capture(
            html="<div>Example</div>"
        )

        with patch.object(dom, "MAX_HTML_LENGTH", 5):
            report = self.inspect(capture)

        self.assertFalse(report.is_success)

    def test_08_future_completion(self):

        report = self.inspect(
            make_capture(
                completed_at=NOW + timedelta(seconds=1)
            )
        )

        self.assertFalse(report.is_success)

    def test_09_live_ticket_path(self):

        report = self.inspect(
            make_capture(
                url=(
                    "https://sales.vscinemas.com.tw"
                    "/LiveTicketT2/Home/SelectSeats"
                )
            )
        )

        self.assertTrue(report.is_success)

    def test_10_no_sensitive_output(self):

        report = self.inspect(
            make_capture(
                html=(
                    '<a data-txtsessionid="PRIVATE_VALUE" '
                    'id="PRIVATE_ID" '
                    'href="/?token=PRIVATE_TOKEN">'
                    'PRIVATE_TEXT</a>'
                )
            )
        )

        self.assertTrue(report.is_success)
        self.assertNotIn("PRIVATE", repr(report))

    def test_11_parser_exception(self):

        with patch.object(
            dom.SessionDOMParser,
            "feed",
            side_effect=RuntimeError("PRIVATE_ERROR"),
        ):
            report = self.inspect(make_capture())

        self.assertFalse(report.is_success)
        self.assertEqual(report.candidates, ())
        self.assertNotIn("PRIVATE_ERROR", repr(report))

    def test_12_empty_candidates(self):

        report = self.inspect(
            make_capture(
                html="<div>Nothing</div>"
            )
        )

        self.assertTrue(report.is_success)
        self.assertEqual(report.candidate_count, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
