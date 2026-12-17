import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from windows.browser.session_identity_bridge import (
    BRIDGE_VERSION, ExpectedSessionSelection, observe_session,
    inspect_task_session,
)
from windows.browser.session_identity_extractor import SessionIdentityExtractor
from windows.browser.vieshow_session_parser import SessionCandidates
from windows.core.capture_model import CaptureResult, CaptureStatus, PageSnapshot
from windows.core.session_extraction_model import ExtractionStatus
from windows.core.seat_model import SeatSource
from windows.core.session_model import SessionIdentity, SessionEvidence, SessionStatus
from windows.core.session_task_matcher import TaskMatchStatus
from windows.core.task_model import BookingTask, Cinema

NOW = datetime(2026, 12, 16, 1, 0, tzinfo=timezone.utc)
URL = "https://sales.vscinemas.com.tw/VieShowTicketT2/Home/SelectSeats"
CINEMA = "\u53f0\u4e2d\u5927\u9060\u767e\u5a01\u79c0\u5f71\u57ce"
MOVIE = "(IV)Example Movie"
HTML = f"""
<html><body><form>
<a data-cinemacode="15" data-txtsessionid="551392"></a>
<div class="main col-lg-8 col-lg-pull-4 col-sm-6 col-sm-pull-6">
<div class="tab-content clear-style">
<div id="pill-1" class="tab-pane active">
<div class="listing-item mb-20">
<div class="row grid-space-0">
<div class="col-sm-9 col-lg-7 col-md-6 col-xs-9">
<h3><strong>{MOVIE}</strong></h3><p>English Name</p>
</div></div></div>
<div class="listing-item mb-20 section dark-translucent-bg">
<div class="row grid-space-0"><div class="call-to-action text-center">
<h2 class="title">\u9078\u64c7\u5ea7\u4f4d</h2>
</div></div></div>
<div class="col-lg-3 col-md-4 col-sm-12 col-xs-12">
<p class="text-primary">{CINEMA}</p>
<p class="text-primary">2026/12/16 09:00</p>
<p class="text-primary">\u7b2c3\u5ef3</p>
</div></div></div></div>
<aside class="col-lg-4 col-sm-6"><h4>Countdown<label>03:42</label></h4></aside>
</form></body></html>
"""


def capture(**kwargs):
    snapshot = PageSnapshot(
        **{
            "request_id": "test-request", "source": SeatSource.VIESHOW,
            "page_url": URL, "html": HTML, "navigation_id": 7,
            "captured_at": NOW, **kwargs,
        }
    )
    return CaptureResult(
        request_id="test-request", status=CaptureStatus.SUCCESS,
        snapshot=snapshot, completed_at=NOW,
    )


class TestSessionIdentityBridge(unittest.TestCase):
    def setUp(self):
        self.task = BookingTask(
            cinema=Cinema.VIESHOW.value, movie_name=MOVIE,
            preferred_location=CINEMA, movie_date="2026-12-16",
            preferred_showtime="09:00",
        )
        # Independent synthetic expected values, not copied from an observation.
        self.expected = ExpectedSessionSelection(
            SessionIdentity(
                source=SeatSource.VIESHOW, session_id="551392",
                cinema_name=CINEMA, movie_name=MOVIE,
                movie_date="2026-12-16", showtime="09:00",
                hall_name="\u7b2c3\u5ef3", evidence=SessionEvidence.TASK_SELECTION,
                observed_at=NOW - timedelta(seconds=1),
            ),
            "15",
        )

    def observe(self, c=None, **kwargs):
        return observe_session(
            capture() if c is None else c,
            **{"current_navigation_id": 7, "now": NOW, **kwargs},
        )

    def inspect(self, c=None, task=None, **kwargs):
        r = inspect_task_session(
            capture() if c is None else c,
            self.task if task is None else task,
            **{"current_navigation_id": 7, "now": NOW, **kwargs},
        )
        self.assertFalse(r.session_verified)
        self.assertFalse(r.is_booking_ready)
        return r

    def test_version(self):
        self.assertEqual(BRIDGE_VERSION, "1.0.0")

    def test_observation(self):
        r = self.observe()
        self.assertEqual(r.status, "OBSERVATION_READY")
        self.assertTrue(r.extraction.is_success)
        self.assertFalse(r.extraction.session_verified)
        self.assertFalse(r.extraction.is_booking_ready)
        self.assertEqual(r.cinema_code, "15")
        self.assertEqual(r.identity.session_id, "551392")
        self.assertEqual(r.identity.cinema_name, CINEMA)
        self.assertEqual(r.identity.movie_name, MOVIE)
        self.assertEqual(r.identity.movie_date, "2026-12-16")
        self.assertEqual(r.identity.showtime, "09:00")
        self.assertEqual(r.identity.hall_name, "\u7b2c3\u5ef3")
        self.assertEqual(r.identity.observed_at, NOW)
        self.assertEqual(r.extraction.navigation_id, 7)
        self.assertEqual(r.extraction.request_id, "test-request")
        self.assertEqual(len(r.extraction.detected_fields), 6)

    def test_missing_capture(self):
        self.assertEqual(observe_session(None).status, "INVALID_CAPTURE")

    def test_navigation_mismatch(self):
        self.assertEqual(self.observe(current_navigation_id=8).status, "PAGE_CHANGED")

    def test_stale(self):
        self.assertEqual(self.observe(now=NOW + timedelta(seconds=5)).status, "STALE")

    def test_wrong_page(self):
        self.assertEqual(self.observe(capture(page_url=URL + "/other")).status, "WRONG_PAGE")

    def test_unvalidated_layout(self):
        self.assertEqual(
            self.observe(capture(page_url=URL.replace("VieShowTicketT2", "LiveTicketT2"))).status,
            "UNVALIDATED_LAYOUT",
        )

    def test_other_provider(self):
        c = capture(
            source=SeatSource.SHOWTIMES,
            page_url="https://www.showtimes.com.tw/ticketing/cart/selectSeats",
        )
        self.assertEqual(self.observe(c).status, "NOT_ENABLED")

    def test_missing_movie(self):
        self.assertEqual(self.observe(capture(html=HTML.replace(MOVIE, ""))).status, "INCOMPLETE")

    def test_missing_hall(self):
        self.assertEqual(self.observe(capture(html=HTML.replace("\u7b2c3\u5ef3", ""))).status, "INCOMPLETE")

    def test_duplicate_session(self):
        html = HTML.replace("</a>", '</a><a data-cinemacode="15" data-txtsessionid="2"></a>')
        self.assertEqual(self.observe(capture(html=html)).status, "AMBIGUOUS")

    def test_snapshot_session_conflict(self):
        self.assertEqual(self.observe(capture(session_id="999")).status, "CONFLICT")
        self.assertEqual(self.observe(capture(session_id="551392")).status, "OBSERVATION_READY")

    def test_task_matches_no_expected(self):
        r = self.inspect()
        self.assertEqual(r.status, "EXPECTED_SELECTION_REQUIRED")
        self.assertTrue(r.task_match.matches_task)
        self.assertFalse(r.comparison_passed)

    def test_task_mismatch(self):
        r = self.inspect(task=replace(self.task, movie_name="Other"), expected=self.expected)
        self.assertEqual(r.status, "TASK_NOT_MATCHED")
        self.assertIs(r.task_match.status, TaskMatchStatus.MOVIE_MISMATCH)
        self.assertIsNone(r.comparison)

    def test_independent_comparison(self):
        r = self.inspect(expected=self.expected)
        self.assertEqual(r.status, "SESSION_COMPARISON_MATCH")
        self.assertTrue(r.comparison_passed)
        self.assertIs(r.comparison.status, SessionStatus.VERIFIED)

    def test_expected_session_mismatch(self):
        expected = replace(self.expected, identity=replace(self.expected.identity, session_id="999"))
        r = self.inspect(expected=expected)
        self.assertEqual(r.status, "SESSION_COMPARISON_FAILED")
        self.assertIs(r.comparison.status, SessionStatus.SESSION_MISMATCH)

    def test_expected_cinema_code_mismatch(self):
        r = self.inspect(expected=replace(self.expected, cinema_code="16"))
        self.assertEqual(r.status, "CINEMA_CODE_MISMATCH")

    def test_expected_timestamp_order(self):
        for t in (NOW, NOW + timedelta(seconds=1)):
            with self.subTest(timestamp=t):
                expected = replace(self.expected, identity=replace(self.expected.identity, observed_at=t))
                self.assertEqual(self.inspect(expected=expected).status, "INVALID_EXPECTED_SELECTION")

    def test_expected_evidence(self):
        expected = replace(self.expected, identity=replace(
            self.expected.identity, evidence=SessionEvidence.STRUCTURED_PAGE))
        self.assertEqual(self.inspect(expected=expected).status, "INVALID_EXPECTED_SELECTION")

    def test_expected_hall_mismatch(self):
        expected = replace(self.expected, identity=replace(self.expected.identity, hall_name="Other Hall"))
        r = self.inspect(expected=expected)
        self.assertIs(r.comparison.status, SessionStatus.HALL_MISMATCH)

    def test_unexpected_selection_type(self):
        self.assertEqual(self.inspect(expected=object()).status, "INVALID_EXPECTED_SELECTION")

    def test_duplicate_candidate_fields_rejected(self):
        report = SessionIdentityExtractor.inspect_candidates(
            capture(), current_navigation_id=7, now=NOW)
        bad = SessionCandidates("CANDIDATE_COMPLETE", report.values + (("SESSION_ID", "3"),))
        with patch.object(SessionIdentityExtractor, "inspect_candidates", return_value=bad):
            self.assertEqual(self.observe().status, "AMBIGUOUS")

    def test_formal_extractor_remains_disabled(self):
        r = SessionIdentityExtractor.extract(capture(), current_navigation_id=7, now=NOW)
        self.assertIs(r.status, ExtractionStatus.NO_EVIDENCE)
        self.assertFalse(r.is_booking_ready)

    def test_privacy(self):
        r = self.inspect(expected=self.expected)
        for secret in ("551392", MOVIE, CINEMA, "test-request", URL):
            self.assertNotIn(secret, repr(r))


if __name__ == "__main__":
    unittest.main(verbosity=2)
