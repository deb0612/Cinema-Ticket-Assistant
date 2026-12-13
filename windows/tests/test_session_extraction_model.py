"""Regression tests for the recovered session extraction model."""

import unittest

from dataclasses import replace, FrozenInstanceError
from datetime import datetime, timedelta, timezone

from windows.core.seat_model import SeatSource

from windows.core.session_model import (
    SessionEvidence,
    SessionIdentity,
)

from windows.core.session_extraction_model import (
    MODEL_VERSION,
    ExtractionStatus,
    EvidenceField,
    REQUIRED_FIELDS,
    SessionExtractionResult,
)


NOW = datetime(
    2026, 12, 14, 12, 0, 0,
    tzinfo=timezone.utc,
)

CAPTURED_AT = NOW - timedelta(seconds=1)

REQUIRED = tuple(
    sorted(
        REQUIRED_FIELDS,
        key=lambda item: item.value,
    )
)

ALL_FIELDS = REQUIRED + (
    EvidenceField.HALL_NAME,
)


class TestSessionExtractionModel(unittest.TestCase):

    def setUp(self):

        self.identity = SessionIdentity(
            source=SeatSource.VIESHOW,
            session_id="PRIVATE_SESSION_001",
            cinema_name="Test Cinema",
            movie_name="Test Movie IMAX",
            movie_date="2026-12-20",
            showtime="16:30",
            hall_name="IMAX",
            evidence=SessionEvidence.VISIBLE_PAGE,
            observed_at=CAPTURED_AT,
        )

        self.result = SessionExtractionResult(
            request_id="PRIVATE_REQUEST_001",
            source=SeatSource.VIESHOW,
            status=ExtractionStatus.SUCCESS,
            identity=self.identity,
            navigation_id=1,
            captured_at=CAPTURED_AT,
            extracted_at=NOW,
            detected_fields=ALL_FIELDS,
            message="PRIVATE_MESSAGE_001",
        )

    # 01-04: Version and model specification

    def test_01_model_version(self):
        self.assertEqual(MODEL_VERSION, "1.0.0")

    def test_02_extraction_statuses(self):
        self.assertEqual(
            {item.value for item in ExtractionStatus},
            {
                "SUCCESS",
                "NO_EVIDENCE",
                "INCOMPLETE",
                "AMBIGUOUS",
                "CONFLICT",
                "INVALID_CAPTURE",
                "WRONG_PAGE",
                "UNSUPPORTED_SOURCE",
                "STALE",
                "PAGE_CHANGED",
                "HTML_TOO_LARGE",
                "ERROR",
            },
        )

    def test_03_evidence_fields(self):
        self.assertEqual(
            {item.value for item in EvidenceField},
            {
                "SESSION_ID",
                "CINEMA_NAME",
                "MOVIE_NAME",
                "MOVIE_DATE",
                "SHOWTIME",
                "HALL_NAME",
            },
        )

    def test_04_required_fields(self):
        self.assertIsInstance(
            REQUIRED_FIELDS, frozenset
        )

        self.assertEqual(
            REQUIRED_FIELDS,
            frozenset({
                EvidenceField.SESSION_ID,
                EvidenceField.CINEMA_NAME,
                EvidenceField.MOVIE_NAME,
                EvidenceField.MOVIE_DATE,
                EvidenceField.SHOWTIME,
            }),
        )

    # 05-08: Default safety

    def test_05_default_status(self):
        result = SessionExtractionResult()

        self.assertIs(
            result.status,
            ExtractionStatus.NO_EVIDENCE,
        )

        self.assertIsNone(result.identity)

    def test_06_default_not_valid(self):
        self.assertFalse(
            SessionExtractionResult().is_valid
        )

    def test_07_default_not_successful(self):
        self.assertFalse(
            SessionExtractionResult().is_success
        )

    def test_08_default_not_booking_ready(self):
        result = SessionExtractionResult()

        self.assertFalse(result.session_verified)
        self.assertFalse(result.is_booking_ready)

    # 09-16: Evidence fields

    def test_09_empty_fields(self):
        result = replace(
            self.result,
            detected_fields=(),
        )

        self.assertTrue(result.has_valid_fields)
        self.assertFalse(result.has_required_fields)

    def test_10_required_fields_present(self):
        result = replace(
            self.result,
            detected_fields=REQUIRED,
        )

        self.assertTrue(result.has_valid_fields)
        self.assertTrue(result.has_required_fields)

    def test_11_all_fields_present(self):
        self.assertTrue(
            self.result.has_valid_fields
        )

        self.assertTrue(
            self.result.has_required_fields
        )

        self.assertEqual(
            self.result.missing_fields,
            (),
        )

    def test_12_missing_each_required_field(self):

        for missing in REQUIRED_FIELDS:

            with self.subTest(missing=missing):

                result = replace(
                    self.result,
                    detected_fields=tuple(
                        item for item in ALL_FIELDS
                        if item is not missing
                    ),
                )

                self.assertTrue(
                    result.has_valid_fields
                )

                self.assertFalse(
                    result.has_required_fields
                )

                self.assertEqual(
                    result.missing_fields,
                    (missing,),
                )

    def test_13_duplicate_fields(self):
        result = replace(
            self.result,
            detected_fields=ALL_FIELDS + (
                EvidenceField.SESSION_ID,
            ),
        )

        self.assertFalse(result.has_valid_fields)
        self.assertFalse(result.has_required_fields)
        self.assertFalse(result.is_valid)

    def test_14_list_instead_of_tuple(self):
        result = replace(
            self.result,
            detected_fields=list(ALL_FIELDS),
        )

        self.assertFalse(result.has_valid_fields)
        self.assertFalse(result.is_valid)

    def test_15_invalid_field_types(self):

        for value in (
            "SESSION_ID",
            None,
            1,
            [],
        ):

            with self.subTest(value=value):

                result = replace(
                    self.result,
                    detected_fields=(value,),
                )

                self.assertFalse(
                    result.has_valid_fields
                )

                self.assertFalse(
                    result.has_required_fields
                )

                self.assertFalse(result.is_valid)

    def test_16_missing_fields_sorted(self):
        result = replace(
            self.result,
            detected_fields=(),
        )

        self.assertEqual(
            result.missing_fields,
            REQUIRED,
        )

        invalid = replace(
            self.result,
            detected_fields=["INVALID"],
        )

        self.assertEqual(
            invalid.missing_fields,
            REQUIRED,
        )

    # 17-26: Result structural validation

    def test_17_valid_result_structure(self):
        self.assertTrue(self.result.is_valid)

    def test_18_invalid_request_id(self):

        for value in ("", " ", None, 123):

            with self.subTest(value=value):

                self.assertFalse(
                    replace(
                        self.result,
                        request_id=value,
                    ).is_valid
                )

    def test_19_invalid_source(self):

        for value in (
            None,
            SeatSource.MOCK,
            SeatSource.VIESHOW.value,
        ):

            with self.subTest(value=value):

                self.assertFalse(
                    replace(
                        self.result,
                        source=value,
                    ).is_valid
                )

    def test_20_invalid_status(self):

        for value in (
            "SUCCESS",
            None,
            1,
        ):

            with self.subTest(value=value):

                self.assertFalse(
                    replace(
                        self.result,
                        status=value,
                    ).is_valid
                )

    def test_21_invalid_navigation_id(self):

        for value in (-1, True, 1.5, "1", None):

            with self.subTest(value=value):

                self.assertFalse(
                    replace(
                        self.result,
                        navigation_id=value,
                    ).is_valid
                )

        self.assertTrue(
            replace(
                self.result,
                navigation_id=0,
            ).is_valid
        )

    def test_22_invalid_capture_timestamp(self):

        for value in (
            None,
            "invalid",
            NOW.replace(tzinfo=None),
        ):

            with self.subTest(value=value):

                self.assertFalse(
                    replace(
                        self.result,
                        captured_at=value,
                    ).is_valid
                )

    def test_23_invalid_extraction_timestamp(self):

        for value in (
            None,
            "invalid",
            NOW.replace(tzinfo=None),
        ):

            with self.subTest(value=value):

                self.assertFalse(
                    replace(
                        self.result,
                        extracted_at=value,
                    ).is_valid
                )

    def test_24_extraction_before_capture(self):
        result = replace(
            self.result,
            extracted_at=CAPTURED_AT - timedelta(
                microseconds=1
            ),
        )

        self.assertFalse(result.is_valid)

        equal_time = replace(
            self.result,
            extracted_at=CAPTURED_AT,
        )

        self.assertTrue(equal_time.is_valid)

    def test_25_invalid_identity(self):

        for identity in (
            "invalid",
            {},
            replace(
                self.identity,
                movie_date="2026-02-30",
            ),
            replace(
                self.identity,
                source=SeatSource.SHOWTIMES,
            ),
        ):

            with self.subTest(identity=identity):

                self.assertFalse(
                    replace(
                        self.result,
                        identity=identity,
                    ).is_valid
                )

    def test_26_invalid_message(self):

        for value in (None, 1, []):

            with self.subTest(value=value):

                self.assertFalse(
                    replace(
                        self.result,
                        message=value,
                    ).is_valid
                )

    # 27-36: Extraction success requirements

    def test_27_successful_vieshow_extraction(self):
        self.assertTrue(self.result.is_success)

    def test_28_successful_showtimes_extraction(self):
        result = replace(
            self.result,
            source=SeatSource.SHOWTIMES,
            identity=replace(
                self.identity,
                source=SeatSource.SHOWTIMES,
            ),
        )

        self.assertTrue(result.is_valid)
        self.assertTrue(result.is_success)

    def test_29_non_success_statuses(self):

        for status in ExtractionStatus:

            if status is ExtractionStatus.SUCCESS:
                continue

            with self.subTest(status=status):

                result = replace(
                    self.result,
                    status=status,
                )

                self.assertTrue(result.is_valid)
                self.assertFalse(result.is_success)

    def test_30_missing_identity(self):
        result = replace(
            self.result,
            identity=None,
        )

        self.assertTrue(result.is_valid)
        self.assertFalse(result.is_success)

    def test_31_incomplete_identity(self):

        for field in (
            "session_id",
            "cinema_name",
            "movie_name",
            "movie_date",
            "showtime",
        ):

            with self.subTest(field=field):

                result = replace(
                    self.result,
                    identity=replace(
                        self.identity,
                        **{field: ""},
                    ),
                )

                self.assertTrue(result.is_valid)
                self.assertFalse(result.is_success)

    def test_32_missing_page_evidence(self):

        for evidence in (
            SessionEvidence.UNKNOWN,
            SessionEvidence.TASK_SELECTION,
        ):

            with self.subTest(evidence=evidence):

                result = replace(
                    self.result,
                    identity=replace(
                        self.identity,
                        evidence=evidence,
                    ),
                )

                self.assertTrue(result.is_valid)
                self.assertFalse(result.is_success)

    def test_33_structured_page_evidence(self):
        result = replace(
            self.result,
            identity=replace(
                self.identity,
                evidence=SessionEvidence.STRUCTURED_PAGE,
            ),
        )

        self.assertTrue(result.is_success)

    def test_34_missing_required_evidence(self):

        for missing in REQUIRED_FIELDS:

            with self.subTest(missing=missing):

                result = replace(
                    self.result,
                    detected_fields=tuple(
                        item for item in ALL_FIELDS
                        if item is not missing
                    ),
                )

                self.assertTrue(result.is_valid)
                self.assertFalse(result.is_success)

    def test_35_observation_timestamp_mismatch(self):

        for delta in (-1, 1):

            with self.subTest(delta=delta):

                result = replace(
                    self.result,
                    identity=replace(
                        self.identity,
                        observed_at=CAPTURED_AT + timedelta(
                            seconds=delta
                        ),
                    ),
                )

                self.assertTrue(result.is_valid)
                self.assertFalse(result.is_success)

    def test_36_hall_evidence_consistency(self):

        no_hall = replace(
            self.result,
            identity=replace(
                self.identity,
                hall_name="",
            ),
            detected_fields=REQUIRED,
        )

        self.assertTrue(no_hall.is_success)

        unexpected_hall_field = replace(
            no_hall,
            detected_fields=ALL_FIELDS,
        )

        self.assertFalse(
            unexpected_hall_field.is_success
        )

        missing_hall_field = replace(
            self.result,
            detected_fields=REQUIRED,
        )

        self.assertFalse(
            missing_hall_field.is_success
        )

    # 37-40: Privacy and safety

    def test_37_frozen_result(self):

        with self.assertRaises(FrozenInstanceError):
            self.result.navigation_id = 2

    def test_38_sensitive_data_not_in_repr(self):
        output = repr(self.result)

        self.assertNotIn(
            "PRIVATE_SESSION_001", output
        )

        self.assertNotIn(
            "PRIVATE_MESSAGE_001", output
        )

        self.assertNotIn(
            "Test Movie IMAX", output
        )

    def test_39_summary_privacy_and_structure(self):
        summary = self.result.summary()

        self.assertEqual(
            summary["status"], "SUCCESS"
        )

        self.assertEqual(
            summary["source"],
            SeatSource.VIESHOW.value,
        )

        self.assertEqual(
            summary["navigation_id"], 1
        )

        self.assertEqual(
            summary["captured_at"],
            CAPTURED_AT.isoformat(),
        )

        self.assertEqual(
            summary["extracted_at"],
            NOW.isoformat(),
        )

        self.assertTrue(summary["has_identity"])
        self.assertTrue(summary["is_valid"])
        self.assertTrue(summary["is_success"])

        self.assertEqual(
            set(summary["detected_fields"]),
            {item.value for item in ALL_FIELDS},
        )

        self.assertEqual(
            summary["missing_fields"], []
        )

        output = repr(summary)

        for private_value in (
            "PRIVATE_SESSION_001",
            "PRIVATE_REQUEST_001",
            "PRIVATE_MESSAGE_001",
            "Test Cinema",
            "Test Movie IMAX",
        ):
            self.assertNotIn(private_value, output)

    def test_40_success_never_authorizes_booking(self):

        for status in ExtractionStatus:

            with self.subTest(status=status):

                result = replace(
                    self.result,
                    status=status,
                )

                self.assertFalse(
                    result.session_verified
                )

                self.assertFalse(
                    result.is_booking_ready
                )

                summary = result.summary()

                self.assertFalse(
                    summary["session_verified"]
                )

                self.assertFalse(
                    summary["booking_ready"]
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
