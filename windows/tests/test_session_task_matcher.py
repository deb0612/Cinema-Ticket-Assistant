import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from windows.core.session_task_matcher import (
    MATCHER_VERSION, TaskMatchStatus as S, match_task,
)

from windows.core.session_model import (
    SessionIdentity, SessionEvidence,
)

from windows.core.seat_model import SeatSource
from windows.core.task_model import BookingTask, Cinema

NOW = datetime(2026, 12, 16, 1, 0, tzinfo=timezone.utc)


class TestSessionTaskMatcher(unittest.TestCase):

    def setUp(self):
        self.task = BookingTask(
            cinema=Cinema.VIESHOW.value,
            movie_name="(IV)Example Movie",
            preferred_location="Cinema A",
            movie_date="2026-12-16",
            preferred_showtime="09:00",
        )

        self.observed = SessionIdentity(
            source=SeatSource.VIESHOW,
            session_id="12345",
            cinema_name="Cinema A",
            movie_name="(IV)Example Movie",
            movie_date="2026-12-16",
            showtime="09:00",
            evidence=SessionEvidence.STRUCTURED_PAGE,
            observed_at=NOW,
        )

    def check(self, expected, task=None, observed=None, **kwargs):
        report = match_task(
            self.task if task is None else task,
            self.observed if observed is None else observed,
            **{"now": NOW, **kwargs},
        )

        self.assertIs(report.status, expected)
        self.assertFalse(report.session_verified)
        self.assertFalse(report.is_booking_ready)

        self.assertEqual(
            report.matches_task,
            expected is S.CANDIDATE_MATCH,
        )

        return report

    def test_version(self):
        self.assertEqual(MATCHER_VERSION, "1.0.0")

    def test_exact(self):
        self.check(S.CANDIDATE_MATCH)

    def test_alternative_cinema(self):
        task = replace(
            self.task, alternative_locations=["Cinema B"]
        )
        self.check(
            S.CANDIDATE_MATCH, task,
            replace(self.observed, cinema_name="Cinema B"),
        )

    def test_alternative_time(self):
        task = replace(
            self.task, alternative_showtimes=["12:00"]
        )
        self.check(
            S.CANDIDATE_MATCH, task,
            replace(self.observed, showtime="12:00"),
        )

    def test_alternatives_only(self):
        task = replace(
            self.task,
            preferred_location="",
            preferred_showtime="",
            alternative_locations=["Cinema A"],
            alternative_showtimes=["09:00"],
        )
        self.check(S.CANDIDATE_MATCH, task)

    def test_format_prefix(self):
        self.check(
            S.MOVIE_MISMATCH,
            replace(self.task, movie_name="Example Movie"),
        )

    def test_source(self):
        self.check(
            S.SOURCE_MISMATCH,
            replace(self.task, cinema=Cinema.SHOWTIMES.value),
        )

    def test_cinema(self):
        self.check(
            S.CINEMA_MISMATCH,
            replace(self.task, preferred_location="Cinema B"),
        )

    def test_movie(self):
        self.check(
            S.MOVIE_MISMATCH,
            replace(self.task, movie_name="Another Movie"),
        )

    def test_date(self):
        self.check(
            S.DATE_MISMATCH,
            replace(self.task, movie_date="2026-12-17"),
        )

    def test_showtime(self):
        self.check(
            S.SHOWTIME_MISMATCH,
            replace(self.task, preferred_showtime="10:00"),
        )

    def test_missing_filters(self):
        for field in (
            "preferred_location",
            "movie_name",
            "movie_date",
            "preferred_showtime",
        ):
            with self.subTest(field=field):
                self.check(
                    S.INCOMPLETE_TASK,
                    replace(self.task, **{field: ""}),
                )

    def test_invalid_alternatives(self):
        for value in ("Cinema A", [None], [""]):
            with self.subTest(value=value):
                self.check(
                    S.INVALID_TASK,
                    replace(self.task, alternative_locations=value),
                )

    def test_invalid_date_time(self):
        self.check(
            S.INVALID_TASK,
            replace(self.task, movie_date="2026-02-30"),
        )
        self.check(
            S.INVALID_TASK,
            replace(self.task, alternative_showtimes=["25:00"]),
        )

    def test_invalid_task(self):
        self.check(S.INVALID_TASK, task=object())

    def test_invalid_observed(self):
        self.check(S.INVALID_OBSERVED, observed=object())

    def test_no_page_evidence(self):
        self.check(
            S.NO_PAGE_EVIDENCE,
            observed=replace(
                self.observed,
                evidence=SessionEvidence.TASK_SELECTION,
            ),
        )

    def test_incomplete_observed(self):
        self.check(
            S.INCOMPLETE_OBSERVED,
            observed=replace(self.observed, session_id=""),
        )

    def test_age_boundary(self):
        for seconds in (-5, -6, 1):
            with self.subTest(seconds=seconds):
                self.check(
                    S.STALE_OBSERVED,
                    observed=replace(
                        self.observed,
                        observed_at=NOW + timedelta(seconds=seconds),
                    ),
                )

        self.check(
            S.CANDIDATE_MATCH,
            observed=replace(
                self.observed,
                observed_at=NOW - timedelta(seconds=4),
            ),
        )

    def test_invalid_context(self):
        self.check(S.INVALID_CONTEXT, max_age_seconds=0)
        self.check(
            S.INVALID_CONTEXT,
            now=NOW.replace(tzinfo=None),
        )

    def test_no_mutation_or_authorization(self):
        before = self.task.to_dict()
        report = self.check(S.CANDIDATE_MATCH)

        self.assertEqual(self.task.to_dict(), before)
        self.assertFalse(report.session_verified)
        self.assertFalse(report.is_booking_ready)

    def test_other_provider_comparison_only(self):
        self.check(
            S.CANDIDATE_MATCH,
            replace(self.task, cinema=Cinema.SHOWTIMES.value),
            replace(self.observed, source=SeatSource.SHOWTIMES),
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)