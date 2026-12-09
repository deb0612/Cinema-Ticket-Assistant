import unittest

from dataclasses import replace
from datetime import datetime

from windows.core.seat_model import SeatSource

from windows.core.capture_model import utc_now

from windows.core.session_model import (
    MODEL_VERSION,
    SessionStatus,
    SessionEvidence,
    SessionIdentity,
    SessionValidationResult,
    nonempty,
    valid_date,
    valid_showtime,
)


class SessionModelTests(unittest.TestCase):

    def setUp(self):

        self.identity = SessionIdentity(
            source=SeatSource.VIESHOW,
            session_id="SECRET-SESSION-ID",
            cinema_name="Test Cinema",
            movie_name="Test Movie",
            movie_date="2026-12-12",
            showtime="10:00",
            hall_name="Hall 1",
            evidence=SessionEvidence.STRUCTURED_PAGE,
            observed_at=utc_now()
        )

    # ========================================
    # Version and default state
    # ========================================

    def test_01_model_version(self):

        self.assertEqual(
            MODEL_VERSION,
            "1.0.0"
        )

    def test_02_status_count(self):

        self.assertEqual(
            len(SessionStatus),
            13
        )

    def test_03_evidence_count(self):

        self.assertEqual(
            len(SessionEvidence),
            4
        )

    def test_04_default_identity(self):

        identity = SessionIdentity()

        self.assertFalse(identity.is_valid)
        self.assertFalse(identity.is_complete)
        self.assertFalse(identity.has_session_id)
        self.assertFalse(identity.has_metadata)
        self.assertFalse(identity.has_page_evidence)

    def test_05_default_validation_result(self):

        result = SessionValidationResult()

        self.assertEqual(
            result.status,
            SessionStatus.UNKNOWN
        )

        self.assertIsNone(result.expected)
        self.assertIsNone(result.observed)

    # ========================================
    # Cinema source validation
    # ========================================

    def test_06_vieshow_source(self):

        self.assertTrue(
            self.identity.is_valid
        )

    def test_07_showtimes_source(self):

        identity = replace(
            self.identity,
            source=SeatSource.SHOWTIMES
        )

        self.assertTrue(identity.is_valid)
        self.assertTrue(identity.is_complete)

    def test_08_mock_source_rejected(self):

        identity = replace(
            self.identity,
            source=SeatSource.MOCK
        )

        self.assertFalse(identity.is_valid)

    def test_09_missing_source_rejected(self):

        identity = replace(
            self.identity,
            source=None
        )

        self.assertFalse(identity.is_valid)

    def test_10_string_source_rejected(self):

        identity = replace(
            self.identity,
            source=SeatSource.VIESHOW.value
        )

        self.assertFalse(identity.is_valid)

    # ========================================
    # Date validation
    # ========================================

    def test_11_valid_iso_date(self):

        self.assertTrue(
            valid_date("2026-12-12")
        )

    def test_12_invalid_calendar_date(self):

        self.assertFalse(
            valid_date("2026-02-30")
        )

    def test_13_leap_year(self):

        self.assertTrue(
            valid_date("2028-02-29")
        )

        self.assertFalse(
            valid_date("2026-02-29")
        )

    def test_14_noncanonical_date(self):

        for value in (
            "2026/12/12",
            "20261212",
            "2026-1-2",
            " 2026-12-12",
            "2026-12-12 "
        ):

            with self.subTest(value=value):

                self.assertFalse(
                    valid_date(value)
                )

    def test_15_empty_or_nonstring_date(self):

        for value in ("", None, 20261212):

            with self.subTest(value=value):

                self.assertFalse(
                    valid_date(value)
                )

    def test_16_invalid_date_in_identity(self):

        identity = replace(
            self.identity,
            movie_date="2026-13-01"
        )

        self.assertFalse(identity.is_valid)
        self.assertFalse(identity.is_complete)

    # ========================================
    # Showtime validation
    # ========================================

    def test_17_valid_showtime(self):

        self.assertTrue(
            valid_showtime("10:00")
        )

    def test_18_showtime_boundaries(self):

        self.assertTrue(
            valid_showtime("00:00")
        )

        self.assertTrue(
            valid_showtime("23:59")
        )

    def test_19_invalid_hour(self):

        self.assertFalse(
            valid_showtime("24:00")
        )

    def test_20_invalid_minute(self):

        self.assertFalse(
            valid_showtime("10:60")
        )

    def test_21_noncanonical_showtime(self):

        for value in (
            "9:00",
            "10:00:00",
            "10:00+08:00",
            "1000",
            "10:00 AM",
            " 10:00",
            "",
            None
        ):

            with self.subTest(value=value):

                self.assertFalse(
                    valid_showtime(value)
                )

    def test_22_invalid_showtime_in_identity(self):

        identity = replace(
            self.identity,
            showtime="25:00"
        )

        self.assertFalse(identity.is_valid)
        self.assertFalse(identity.is_complete)

    # ========================================
    # Identity completeness
    # ========================================

    def test_23_complete_identity(self):

        self.assertTrue(self.identity.is_valid)
        self.assertTrue(self.identity.is_complete)
        self.assertTrue(self.identity.has_metadata)
        self.assertTrue(self.identity.has_session_id)

    def test_24_missing_session_id(self):

        identity = replace(
            self.identity,
            session_id=""
        )

        self.assertTrue(identity.is_valid)
        self.assertFalse(identity.has_session_id)
        self.assertFalse(identity.is_complete)

    def test_25_whitespace_session_id(self):

        identity = replace(
            self.identity,
            session_id="   "
        )

        self.assertFalse(identity.has_session_id)
        self.assertFalse(identity.is_complete)

    def test_26_missing_cinema_name(self):

        identity = replace(
            self.identity,
            cinema_name=""
        )

        self.assertFalse(identity.has_metadata)
        self.assertFalse(identity.is_complete)

    def test_27_missing_movie_name(self):

        identity = replace(
            self.identity,
            movie_name=""
        )

        self.assertFalse(identity.has_metadata)
        self.assertFalse(identity.is_complete)

    def test_28_missing_movie_date(self):

        identity = replace(
            self.identity,
            movie_date=""
        )

        self.assertTrue(identity.is_valid)
        self.assertFalse(identity.is_complete)

    def test_29_missing_showtime(self):

        identity = replace(
            self.identity,
            showtime=""
        )

        self.assertTrue(identity.is_valid)
        self.assertFalse(identity.is_complete)

    def test_30_optional_hall_and_field_types(self):

        identity = replace(
            self.identity,
            hall_name=""
        )

        self.assertTrue(identity.is_complete)

        for field_name in (
            "session_id",
            "cinema_name",
            "movie_name",
            "movie_date",
            "showtime",
            "hall_name"
        ):

            with self.subTest(field=field_name):

                invalid = replace(
                    self.identity,
                    **{field_name: None}
                )

                self.assertFalse(invalid.is_valid)

        self.assertFalse(nonempty(""))
        self.assertFalse(nonempty("   "))
        self.assertFalse(nonempty(None))
        self.assertTrue(nonempty("TEST"))

    # ========================================
    # Evidence and timestamps
    # ========================================

    def test_31_unknown_evidence(self):

        identity = replace(
            self.identity,
            evidence=SessionEvidence.UNKNOWN
        )

        self.assertTrue(identity.is_valid)
        self.assertFalse(identity.is_complete)
        self.assertFalse(identity.has_page_evidence)

    def test_32_task_selection_evidence(self):

        identity = replace(
            self.identity,
            evidence=SessionEvidence.TASK_SELECTION
        )

        self.assertTrue(identity.is_complete)
        self.assertFalse(identity.has_page_evidence)

    def test_33_visible_page_evidence(self):

        identity = replace(
            self.identity,
            evidence=SessionEvidence.VISIBLE_PAGE
        )

        self.assertTrue(identity.is_complete)
        self.assertTrue(identity.has_page_evidence)

    def test_34_structured_page_evidence(self):

        self.assertTrue(
            self.identity.has_page_evidence
        )

    def test_35_invalid_evidence_type(self):

        identity = replace(
            self.identity,
            evidence="STRUCTURED_PAGE"
        )

        self.assertFalse(identity.is_valid)
        self.assertFalse(identity.has_page_evidence)

    def test_36_invalid_timestamp(self):

        for value in (
            datetime(2026, 12, 12, 10, 0),
            None,
            "2026-12-12T10:00:00"
        ):

            with self.subTest(value=value):

                identity = replace(
                    self.identity,
                    observed_at=value
                )

                self.assertFalse(identity.is_valid)
                self.assertFalse(identity.is_complete)

    # ========================================
    # Validation result and privacy
    # ========================================

    def test_37_identity_summary(self):

        summary = self.identity.summary()

        self.assertTrue(summary["is_valid"])
        self.assertTrue(summary["is_complete"])
        self.assertTrue(summary["has_session_id"])
        self.assertTrue(summary["has_page_evidence"])

        self.assertEqual(
            summary["movie_date"],
            "2026-12-12"
        )

        self.assertEqual(
            summary["showtime"],
            "10:00"
        )

        self.assertNotIn(
            "session_id",
            summary
        )

    def test_38_validation_result_summary(self):

        expected = replace(
            self.identity,
            evidence=SessionEvidence.TASK_SELECTION
        )

        result = SessionValidationResult(
            status=SessionStatus.SESSION_MISMATCH,
            expected=expected,
            observed=self.identity
        )

        summary = result.summary()

        self.assertEqual(
            summary["status"],
            "SESSION_MISMATCH"
        )

        self.assertEqual(
            summary["expected"]["evidence"],
            "TASK_SELECTION"
        )

        self.assertEqual(
            summary["observed"]["evidence"],
            "STRUCTURED_PAGE"
        )

    def test_39_invalid_status_summary(self):

        result = SessionValidationResult(
            status="INVALID-STATUS"
        )

        self.assertEqual(
            result.summary()["status"],
            "INVALID"
        )

    def test_40_sensitive_data_not_in_summary(self):

        result = SessionValidationResult(
            status=SessionStatus.UNKNOWN,
            expected=self.identity,
            observed=self.identity,
            message="SECRET-MESSAGE"
        )

        for output in (
            repr(self.identity),
            str(self.identity.summary()),
            repr(result),
            str(result.summary())
        ):

            self.assertNotIn(
                "SECRET-SESSION-ID",
                output
            )

            self.assertNotIn(
                "SECRET-MESSAGE",
                output
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
