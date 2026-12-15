"""Offline tests for experimental session candidate integration."""

import unittest
from datetime import timedelta
from unittest.mock import patch

from windows.browser.session_identity_extractor import (
    SessionIdentityExtractor,
    EXTRACTOR_VERSION,
)

from windows.browser.vieshow_session_parser import (
    SessionCandidates,
)

from windows.core.session_extraction_model import ExtractionStatus
from windows.core.seat_model import SeatSource

from windows.tests.test_session_evidence_inspector import (
    make_capture,
    NOW,
    SHOWTIMES_URL,
)

from windows.tests.test_vieshow_session_parser import HTML


class TestSessionCandidateIntegration(unittest.TestCase):

    def inspect(self, capture, **kwargs):

        options = {
            "current_navigation_id": 7,
            "now": NOW,
        }

        options.update(kwargs)

        result = SessionIdentityExtractor.inspect_candidates(
            capture, **options
        )

        self.assertFalse(result.session_verified)
        self.assertFalse(result.is_booking_ready)

        return result

    def test_01_version(self):
        self.assertEqual(EXTRACTOR_VERSION, "1.1.0")

    def test_02_complete_candidates(self):
        result = self.inspect(make_capture(html=HTML))
        self.assertEqual(result.status, "CANDIDATE_COMPLETE")
        self.assertEqual(len(result.detected_fields), 7)

    def test_03_formal_extraction_disabled(self):

        result = SessionIdentityExtractor.extract(
            make_capture(html=HTML),
            current_navigation_id=7,
            now=NOW,
        )

        self.assertEqual(
            result.status,
            ExtractionStatus.NO_EVIDENCE,
        )

        self.assertIsNone(result.identity)

    def test_04_missing_navigation(self):
        result = self.inspect(
            make_capture(html=HTML),
            current_navigation_id=None,
        )
        self.assertEqual(result.status, "PAGE_CHANGED")

    def test_05_navigation_mismatch(self):
        result = self.inspect(
            make_capture(html=HTML),
            current_navigation_id=8,
        )
        self.assertEqual(result.status, "PAGE_CHANGED")

    def test_06_stale_snapshot(self):
        result = self.inspect(
            make_capture(
                html=HTML,
                captured_at=NOW - timedelta(seconds=10),
            )
        )
        self.assertEqual(result.status, "STALE")

    def test_07_wrong_page(self):
        result = self.inspect(
            make_capture(
                html=HTML,
                url="https://sales.vscinemas.com.tw/",
            )
        )
        self.assertEqual(result.status, "WRONG_PAGE")

    def test_08_showtimes_disabled(self):
        result = self.inspect(
            make_capture(
                html=HTML,
                source=SeatSource.SHOWTIMES,
                url=SHOWTIMES_URL,
            )
        )
        self.assertEqual(result.status, "NOT_ENABLED")

    def test_09_live_ticket_path(self):
        result = self.inspect(
            make_capture(
                html=HTML,
                url=(
                    "https://sales.vscinemas.com.tw"
                    "/LiveTicketT2/Home/SelectSeats"
                ),
            )
        )
        self.assertEqual(result.status, "CANDIDATE_COMPLETE")

    def test_10_parser_exception(self):

        with patch(
            "windows.browser.vieshow_session_parser."
            "parse_vieshow_session_candidates",
            side_effect=RuntimeError("PRIVATE_ERROR"),
        ):
            result = self.inspect(make_capture(html=HTML))

        self.assertEqual(result.status, "ERROR")
        self.assertNotIn("PRIVATE_ERROR", repr(result))

    def test_11_invalid_capture(self):
        result = self.inspect(None)
        self.assertEqual(result.status, "INVALID_CAPTURE")

    def test_12_no_evidence(self):
        result = self.inspect(
            make_capture(html="<html></html>")
        )
        self.assertEqual(result.status, "NO_EVIDENCE")

    def test_13_privacy(self):
        result = self.inspect(make_capture(html=HTML))
        self.assertNotIn("181374", repr(result))
        self.assertNotIn("Example Movie", repr(result))

    def test_14_rejected_capture_never_parsed(self):

        with patch(
            "windows.browser.vieshow_session_parser."
            "parse_vieshow_session_candidates"
        ) as parser:

            self.inspect(
                make_capture(html=HTML),
                current_navigation_id=99,
            )

        parser.assert_not_called()


if __name__ == "__main__":
    unittest.main()
