"""Regression tests for the recovered session validator."""

import unittest

from dataclasses import replace
from datetime import datetime, timedelta, timezone

from windows.core.seat_model import SeatSource

from windows.core.session_model import (
    SessionEvidence,
    SessionIdentity,
    SessionStatus,
    SessionValidationResult,
)

from windows.core.session_validator import (
    SessionValidator,
    VALIDATOR_VERSION,
    DEFAULT_SESSION_MAX_AGE,
)


NOW = datetime(
    2026, 12, 13, 12, 0, 0,
    tzinfo=timezone.utc,
)


class TestSessionValidator(unittest.TestCase):

    def setUp(self):
        self.expected = SessionIdentity(
            source=SeatSource.VIESHOW,
            session_id="TEST_SESSION_001",
            cinema_name="Test Cinema",
            movie_name="Test Movie IMAX",
            movie_date="2026-12-20",
            showtime="16:30",
            hall_name="IMAX",
            evidence=SessionEvidence.TASK_SELECTION,
            observed_at=NOW - timedelta(seconds=60),
        )

        self.observed = replace(
            self.expected,
            evidence=SessionEvidence.VISIBLE_PAGE,
            observed_at=NOW - timedelta(seconds=1),
        )

    def validate(self, expected=None, observed=None, **kwargs):
        kwargs.setdefault("now", NOW)

        return SessionValidator.validate(
            self.expected if expected is None else expected,
            self.observed if observed is None else observed,
            **kwargs,
        )

    def assert_status(self, status, **kwargs):
        result = self.validate(**kwargs)
        self.assertIs(result.status, status)
        return result

    # 01-02: Version and defaults

    def test_01_version(self):
        self.assertEqual(VALIDATOR_VERSION, "1.0.1")

    def test_02_default_maximum_age(self):
        self.assertEqual(DEFAULT_SESSION_MAX_AGE, 5.0)

    # 03-10: Valid identities

    def test_03_valid_vieshow(self):
        self.assert_status(SessionStatus.VERIFIED)

    def test_04_valid_showtimes(self):
        self.assert_status(
            SessionStatus.VERIFIED,
            expected=replace(
                self.expected,
                source=SeatSource.SHOWTIMES,
            ),
            observed=replace(
                self.observed,
                source=SeatSource.SHOWTIMES,
            ),
        )

    def test_05_structured_page_evidence(self):
        self.assert_status(
            SessionStatus.VERIFIED,
            observed=replace(
                self.observed,
                evidence=SessionEvidence.STRUCTURED_PAGE,
            ),
        )

    def test_06_optional_expected_hall(self):
        self.assert_status(
            SessionStatus.VERIFIED,
            expected=replace(self.expected, hall_name=""),
        )

    def test_07_both_halls_empty(self):
        self.assert_status(
            SessionStatus.VERIFIED,
            expected=replace(self.expected, hall_name=""),
            observed=replace(self.observed, hall_name=""),
        )

    def test_08_cinema_outer_whitespace(self):
        self.assert_status(
            SessionStatus.VERIFIED,
            observed=replace(
                self.observed,
                cinema_name=" Test Cinema ",
            ),
        )

    def test_09_movie_and_hall_whitespace(self):
        self.assert_status(
            SessionStatus.VERIFIED,
            observed=replace(
                self.observed,
                movie_name=" Test Movie IMAX ",
                hall_name=" IMAX ",
            ),
        )

    def test_10_old_expected_identity(self):
        self.assert_status(
            SessionStatus.VERIFIED,
            expected=replace(
                self.expected,
                observed_at=NOW - timedelta(days=1),
            ),
        )

    # 11-20: Invalid inputs

    def test_11_missing_expected(self):
        result = SessionValidator.validate(
            None, self.observed, now=NOW
        )
        self.assertIs(result.status, SessionStatus.INVALID)

    def test_12_missing_observed(self):
        result = SessionValidator.validate(
            self.expected, None, now=NOW
        )
        self.assertIs(result.status, SessionStatus.INVALID)

    def test_13_wrong_expected_type(self):
        self.assert_status(
            SessionStatus.INVALID,
            expected="invalid",
        )

    def test_14_wrong_observed_type(self):
        self.assert_status(
            SessionStatus.INVALID,
            observed={},
        )

    def test_15_naive_validation_time(self):
        self.assert_status(
            SessionStatus.INVALID,
            now=NOW.replace(tzinfo=None),
        )

    def test_16_invalid_validation_time(self):
        self.assert_status(
            SessionStatus.INVALID,
            now="invalid",
        )

    def test_17_invalid_maximum_age(self):
        for value in (
            0, -1, True, "5", None,
            float("nan"), float("inf"), 86401,
        ):
            with self.subTest(value=value):
                self.assert_status(
                    SessionStatus.INVALID,
                    max_age_seconds=value,
                )

    def test_18_invalid_expected_source(self):
        self.assert_status(
            SessionStatus.INVALID,
            expected=replace(
                self.expected,
                source=SeatSource.MOCK,
            ),
        )

    def test_19_invalid_observed_metadata(self):
        for field, value in (
            ("movie_date", "2026-02-30"),
            ("showtime", "25:00"),
            ("cinema_name", None),
        ):
            with self.subTest(field=field):
                self.assert_status(
                    SessionStatus.INVALID,
                    observed=replace(
                        self.observed,
                        **{field: value},
                    ),
                )

    def test_20_naive_observation_timestamp(self):
        self.assert_status(
            SessionStatus.INVALID,
            observed=replace(
                self.observed,
                observed_at=NOW.replace(tzinfo=None),
            ),
        )

    # 21-30: Required fields

    def test_21_expected_session_missing(self):
        self.assert_status(
            SessionStatus.INCOMPLETE,
            expected=replace(self.expected, session_id=""),
        )

    def test_22_observed_session_missing(self):
        self.assert_status(
            SessionStatus.INCOMPLETE,
            observed=replace(self.observed, session_id=""),
        )

    def test_23_expected_cinema_missing(self):
        self.assert_status(
            SessionStatus.INCOMPLETE,
            expected=replace(self.expected, cinema_name=""),
        )

    def test_24_observed_cinema_missing(self):
        self.assert_status(
            SessionStatus.INCOMPLETE,
            observed=replace(self.observed, cinema_name=""),
        )

    def test_25_expected_movie_missing(self):
        self.assert_status(
            SessionStatus.INCOMPLETE,
            expected=replace(self.expected, movie_name=""),
        )

    def test_26_observed_movie_missing(self):
        self.assert_status(
            SessionStatus.INCOMPLETE,
            observed=replace(self.observed, movie_name=""),
        )

    def test_27_expected_date_missing(self):
        self.assert_status(
            SessionStatus.INCOMPLETE,
            expected=replace(self.expected, movie_date=""),
        )

    def test_28_observed_date_missing(self):
        self.assert_status(
            SessionStatus.INCOMPLETE,
            observed=replace(self.observed, movie_date=""),
        )

    def test_29_showtime_missing(self):
        self.assert_status(
            SessionStatus.INCOMPLETE,
            expected=replace(self.expected, showtime=""),
        )

        self.assert_status(
            SessionStatus.INCOMPLETE,
            observed=replace(self.observed, showtime=""),
        )

    def test_30_required_hall_missing(self):
        self.assert_status(
            SessionStatus.INCOMPLETE,
            observed=replace(self.observed, hall_name=""),
        )

    # 31-38: Identity mismatches

    def test_31_source_mismatch(self):
        self.assert_status(
            SessionStatus.SOURCE_MISMATCH,
            observed=replace(
                self.observed,
                source=SeatSource.SHOWTIMES,
            ),
        )

    def test_32_session_mismatch(self):
        self.assert_status(
            SessionStatus.SESSION_MISMATCH,
            observed=replace(
                self.observed,
                session_id="TEST_SESSION_002",
            ),
        )

    def test_33_session_id_exact_comparison(self):
        self.assert_status(
            SessionStatus.SESSION_MISMATCH,
            observed=replace(
                self.observed,
                session_id="TEST_SESSION_001 ",
            ),
        )

    def test_34_cinema_mismatch(self):
        self.assert_status(
            SessionStatus.CINEMA_MISMATCH,
            observed=replace(
                self.observed,
                cinema_name="Another Cinema",
            ),
        )

    def test_35_movie_mismatch(self):
        self.assert_status(
            SessionStatus.MOVIE_MISMATCH,
            observed=replace(
                self.observed,
                movie_name="Another Movie",
            ),
        )

    def test_36_date_mismatch(self):
        self.assert_status(
            SessionStatus.DATE_MISMATCH,
            observed=replace(
                self.observed,
                movie_date="2026-12-21",
            ),
        )

    def test_37_showtime_mismatch(self):
        self.assert_status(
            SessionStatus.SHOWTIME_MISMATCH,
            observed=replace(
                self.observed,
                showtime="18:30",
            ),
        )

    def test_38_hall_mismatch(self):
        self.assert_status(
            SessionStatus.HALL_MISMATCH,
            observed=replace(
                self.observed,
                hall_name="Hall 2",
            ),
        )

    # 39-42: Evidence requirements

    def test_39_expected_unknown_evidence(self):
        self.assert_status(
            SessionStatus.INVALID,
            expected=replace(
                self.expected,
                evidence=SessionEvidence.UNKNOWN,
            ),
        )

    def test_40_expected_page_evidence(self):
        for evidence in (
            SessionEvidence.VISIBLE_PAGE,
            SessionEvidence.STRUCTURED_PAGE,
        ):
            with self.subTest(evidence=evidence):
                self.assert_status(
                    SessionStatus.INVALID,
                    expected=replace(
                        self.expected,
                        evidence=evidence,
                    ),
                )

    def test_41_observed_unknown_evidence(self):
        self.assert_status(
            SessionStatus.UNKNOWN,
            observed=replace(
                self.observed,
                evidence=SessionEvidence.UNKNOWN,
            ),
        )

    def test_42_observed_task_selection(self):
        self.assert_status(
            SessionStatus.UNKNOWN,
            observed=replace(
                self.observed,
                evidence=SessionEvidence.TASK_SELECTION,
            ),
        )

    # 43-48: Freshness

    def test_43_zero_age(self):
        self.assert_status(
            SessionStatus.VERIFIED,
            observed=replace(
                self.observed,
                observed_at=NOW,
            ),
        )

    def test_44_just_below_maximum_age(self):
        self.assert_status(
            SessionStatus.VERIFIED,
            observed=replace(
                self.observed,
                observed_at=NOW - timedelta(seconds=4.999),
            ),
        )

    def test_45_exact_maximum_age(self):
        self.assert_status(
            SessionStatus.STALE,
            observed=replace(
                self.observed,
                observed_at=NOW - timedelta(seconds=5),
            ),
        )

    def test_46_above_maximum_age(self):
        self.assert_status(
            SessionStatus.STALE,
            observed=replace(
                self.observed,
                observed_at=NOW - timedelta(seconds=6),
            ),
        )

        self.assert_status(
            SessionStatus.VERIFIED,
            observed=replace(
                self.observed,
                observed_at=NOW - timedelta(seconds=6),
            ),
            max_age_seconds=10,
        )

    def test_47_future_timestamps(self):
        self.assert_status(
            SessionStatus.STALE,
            observed=replace(
                self.observed,
                observed_at=NOW + timedelta(seconds=1),
            ),
        )

        self.assert_status(
            SessionStatus.INVALID,
            expected=replace(
                self.expected,
                observed_at=NOW + timedelta(seconds=1),
            ),
        )

    def test_48_observed_predates_selection(self):
        self.assert_status(
            SessionStatus.STALE,
            expected=replace(
                self.expected,
                observed_at=NOW - timedelta(seconds=1),
            ),
            observed=replace(
                self.observed,
                observed_at=NOW - timedelta(seconds=2),
            ),
        )

    # 49-50: Result and privacy

    def test_49_result_structure(self):
        result = self.validate()

        self.assertIsInstance(
            result, SessionValidationResult
        )

        self.assertIs(
            result.status, SessionStatus.VERIFIED
        )

        self.assertEqual(result.expected, self.expected)
        self.assertEqual(result.observed, self.observed)
        self.assertEqual(result.validated_at, NOW)

    def test_50_session_id_privacy(self):
        result = self.assert_status(
            SessionStatus.SESSION_MISMATCH,
            observed=replace(
                self.observed,
                session_id="PRIVATE_SESSION_999",
            ),
        )

        for output in (
            repr(result),
            repr(result.summary()),
            result.message,
        ):
            self.assertNotIn("TEST_SESSION_001", output)
            self.assertNotIn("PRIVATE_SESSION_999", output)


if __name__ == "__main__":
    unittest.main(verbosity=2)
