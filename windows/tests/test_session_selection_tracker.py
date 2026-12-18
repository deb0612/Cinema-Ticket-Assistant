import unittest
from dataclasses import replace
from datetime import timedelta

from windows.browser.session_selection_tracker import (
    TRACKER_VERSION, DEFAULT_BINDING_MAX_AGE, SessionSelectionTracker,
    parse_entry_identifiers,
)
from windows.core.session_model import SessionStatus
from windows.core.seat_model import SeatSource
from windows.core.task_model import BookingTask, Cinema
from windows.tests.test_session_identity_bridge import (
    NOW, URL, CINEMA, MOVIE, HTML, capture,
)

ENTRY = (
    "https://sales.vscinemas.com.tw/VieShowTicketT2/"
    "?agree=on&cinemacode=15&txtSessionId=551392"
)
ENTRY_NO_QUERY = ENTRY.split("?")[0]
START = NOW - timedelta(seconds=2)


class TestSessionSelectionTracker(unittest.TestCase):
    def setUp(self):
        self.tracker = SessionSelectionTracker()
        self.task = BookingTask(
            cinema=Cinema.VIESHOW.value, movie_name=MOVIE,
            preferred_location=CINEMA, movie_date="2026-12-16",
            preferred_showtime="09:00",
        )

    def bind(self, url=ENTRY, task=None, **kwargs):
        return self.tracker.record_entry(
            self.task if task is None else task, url, 3,
            **{"now": START, **kwargs},
        )

    def seat(self, url=URL, navigation_id=7, **kwargs):
        return self.tracker.note_page(
            url, navigation_id, **{"now": NOW, **kwargs},
        )

    def ready(self, url=ENTRY):
        self.assertEqual(self.bind(url=url), "ENTRY_BOUND")
        self.assertEqual(self.seat(), "SEAT_PAGE_BOUND")

    def compare(self, c=None, task=None, **kwargs):
        r = self.tracker.compare(
            capture() if c is None else c,
            self.task if task is None else task,
            **{"current_navigation_id": 7, "now": NOW, **kwargs},
        )
        self.assertFalse(r.session_verified)
        self.assertFalse(r.is_booking_ready)
        return r

    def test_version(self):
        self.assertEqual(TRACKER_VERSION, "1.0.0")
        self.assertEqual(DEFAULT_BINDING_MAX_AGE, 600.0)

    def test_entry_parse(self):
        self.assertEqual(parse_entry_identifiers(ENTRY), ("15", "551392"))
        self.assertEqual(
            parse_entry_identifiers(ENTRY.replace("agree=on&", "")),
            ("15", "551392"),
        )

    def test_untrusted_origins(self):
        for url in (
            ENTRY.replace("https://", "http://"),
            ENTRY.replace("sales.vscinemas.com.tw", "evil.example"),
            ENTRY.replace("sales.vscinemas.com.tw", "sales.vscinemas.com.tw.evil.example"),
            ENTRY.replace("https://", "https://user@"),
            ENTRY.replace("sales.vscinemas.com.tw", "sales.vscinemas.com.tw:444"),
        ):
            with self.subTest(url=url):
                self.assertIsNone(parse_entry_identifiers(url))

    def test_malformed_queries(self):
        for url in (
            ENTRY + "&txtSessionId=9",
            ENTRY + "&cinemacode=9",
            ENTRY + "&unknown=secret",
            ENTRY.replace("txtSessionId=551392", "txtSessionId="),
            ENTRY.replace("cinemacode=15", "cinemacode=x"),
            ENTRY.replace("agree=on", "agree=off"),
            ENTRY + "#fragment",
            ENTRY.replace("551392", "%35%35%31%33%39%32"),
        ):
            with self.subTest(url=url):
                self.assertIsNone(parse_entry_identifiers(url))

    def test_seat_cannot_be_expected_entry(self):
        self.assertEqual(self.bind(url=URL + "?" + ENTRY.split("?")[1]), "INVALID_ENTRY")
        self.assertFalse(self.tracker.has_binding)

    def test_unvalidated_layout_is_not_bound(self):
        self.assertEqual(self.bind(url=ENTRY.replace("VieShowTicketT2", "LiveTicketT2")), "INVALID_ENTRY")

    def test_incomplete_task(self):
        self.assertEqual(self.bind(task=replace(self.task, movie_name="")), "INVALID_OR_INCOMPLETE_TASK")

    def test_wrong_provider(self):
        self.assertEqual(self.bind(task=replace(self.task, cinema=Cinema.SHOWTIMES.value)), "INVALID_TASK")

    def test_explicit_alternative_allowed(self):
        task = replace(self.task, preferred_location="Primary", alternative_locations=[CINEMA])
        self.assertEqual(self.bind(task=task, selected_location=CINEMA), "ENTRY_BOUND")
        self.assertEqual(self.seat(), "SEAT_PAGE_BOUND")
        self.assertTrue(self.compare(task=task).comparison_passed)

    def test_unlisted_alternative_rejected(self):
        self.assertEqual(self.bind(selected_showtime="10:00"), "INVALID_OR_INCOMPLETE_TASK")

    def test_entry_redirect_without_query(self):
        self.assertEqual(self.bind(), "ENTRY_BOUND")
        self.assertEqual(self.seat(url=ENTRY_NO_QUERY, navigation_id=5), "ENTRY_BOUND")
        self.assertEqual(self.seat(), "SEAT_PAGE_BOUND")
        self.assertTrue(self.compare().comparison_passed)

    def test_positive_comparison(self):
        self.ready()
        r = self.compare()
        self.assertEqual(r.status, "BOUND_COMPARISON_MATCH")
        self.assertTrue(r.comparison_passed)
        self.assertIs(r.task_report.comparison.status, SessionStatus.VERIFIED)

    def test_session_id_mismatch(self):
        self.ready(url=ENTRY.replace("551392", "999"))
        r = self.compare()
        self.assertFalse(r.comparison_passed)
        self.assertIs(r.task_report.comparison.status, SessionStatus.SESSION_MISMATCH)
        self.assertFalse(self.tracker.has_binding)

    def test_cinema_code_mismatch(self):
        self.ready(url=ENTRY.replace("cinemacode=15", "cinemacode=16"))
        self.assertEqual(self.compare().status, "CINEMA_CODE_MISMATCH")
        self.assertFalse(self.tracker.has_binding)

    def test_direct_seat_without_entry(self):
        self.assertEqual(self.seat(), "NO_BINDING")
        self.assertEqual(self.compare().status, "EXPECTED_SELECTION_REQUIRED")

    def test_capture_without_seat_navigation(self):
        self.assertEqual(self.bind(), "ENTRY_BOUND")
        self.assertEqual(self.compare().status, "SEAT_PAGE_NOT_BOUND")

    def test_task_edit_invalidates(self):
        self.ready()
        self.assertEqual(
            self.compare(task=replace(self.task, movie_name="Other")).status,
            "TASK_CHANGED",
        )
        self.assertFalse(self.tracker.has_binding)

    def test_task_switch_invalidates(self):
        self.ready()
        self.assertEqual(
            self.compare(task=replace(self.task, task_id="different")).status,
            "TASK_CHANGED",
        )

    def test_unrelated_navigation_invalidates(self):
        self.assertEqual(self.bind(), "ENTRY_BOUND")
        self.assertEqual(self.seat(url="https://www.vscinemas.com.tw/"), "FLOW_LEFT")
        self.assertEqual(self.compare().status, "EXPECTED_SELECTION_REQUIRED")

    def test_changed_entry_invalidates(self):
        self.assertEqual(self.bind(), "ENTRY_BOUND")
        self.assertEqual(self.seat(url=ENTRY.replace("551392", "999")), "ENTRY_CHANGED")

    def test_failed_load_invalidates(self):
        self.assertEqual(self.bind(), "ENTRY_BOUND")
        self.assertEqual(self.seat(success=False), "LOAD_FAILED")

    def test_backward_navigation_rejected(self):
        self.assertEqual(self.bind(), "ENTRY_BOUND")
        self.assertEqual(self.seat(navigation_id=2), "PAGE_CHANGED")

    def test_binding_expiry(self):
        self.ready()
        r = self.compare(now=START + timedelta(seconds=600))
        self.assertEqual(r.status, "BINDING_EXPIRED")

    def test_snapshot_stale_but_retry_allowed(self):
        self.ready()
        self.assertEqual(self.compare(now=NOW + timedelta(seconds=5)).status, "STALE")
        self.assertTrue(self.tracker.has_binding)

    def test_navigation_identity_mismatch(self):
        self.ready()
        self.assertEqual(self.compare(current_navigation_id=8).status, "PAGE_CHANGED")
        self.assertFalse(self.tracker.has_binding)

    def test_new_seat_refresh_rechecks_navigation(self):
        self.ready()
        self.assertEqual(self.seat(navigation_id=9), "SEAT_PAGE_BOUND")
        self.assertTrue(self.compare(
            c=capture(navigation_id=9), current_navigation_id=9
        ).comparison_passed)

    def test_capture_predates_binding(self):
        self.ready()
        c = capture(captured_at=START)
        self.assertEqual(self.compare(c=c).status, "OBSERVATION_PREDATES_BINDING")

    def test_privacy_and_no_mutation(self):
        before = self.task.to_dict()
        self.ready()
        report = self.compare()
        for value in ("551392", CINEMA, MOVIE, ENTRY):
            self.assertNotIn(value, repr(report) + repr(self.tracker))
        self.assertEqual(self.task.to_dict(), before)
        self.tracker.clear()
        self.assertEqual(self.compare().status, "EXPECTED_SELECTION_REQUIRED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
