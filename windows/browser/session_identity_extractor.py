"""Read-only session identity extraction framework."""

from windows.core.capture_model import (
    CaptureResult,
    PageSnapshot,
    DEFAULT_SNAPSHOT_MAX_AGE,
    elapsed_seconds,
    is_aware,
    utc_now,
    valid_duration,
)

from windows.core.seat_model import SeatSource

from windows.core.session_extraction_model import (
    ExtractionStatus,
    SessionExtractionResult,
)

from windows.browser.page_detector import PageDetector


EXTRACTOR_VERSION = "1.1.0"

MAX_HTML_LENGTH = 5_000_000


class SessionIdentityExtractor:
    """Validate captured pages before extracting session evidence.

    Provider-specific extraction rules remain disabled until
    verified against actual page evidence.

    This class performs no browser navigation, network requests,
    seat selection, reservation, or payment operations.
    """

    @classmethod
    def extract(
        cls,
        capture,
        *,
        current_navigation_id=None,
        max_age_seconds=DEFAULT_SNAPSHOT_MAX_AGE,
        now=None,
    ):

        validation_time = utc_now() if now is None else now

        snapshot = (
            capture.snapshot
            if isinstance(capture, CaptureResult)
            and isinstance(capture.snapshot, PageSnapshot)
            else None
        )

        def result(status, message):

            extracted_at = (
                utc_now()
                if now is None
                else validation_time
            )

            if not is_aware(extracted_at):
                extracted_at = utc_now()

            return SessionExtractionResult(
                request_id=(
                    snapshot.request_id
                    if snapshot is not None
                    else ""
                ),
                source=(
                    snapshot.source
                    if snapshot is not None
                    else None
                ),
                status=status,
                identity=None,
                navigation_id=(
                    snapshot.navigation_id
                    if snapshot is not None
                    else 0
                ),
                captured_at=(
                    snapshot.captured_at
                    if snapshot is not None
                    else extracted_at
                ),
                extracted_at=extracted_at,
                detected_fields=(),
                message=message,
            )

        try:

            # 01: Capture object validation

            if not isinstance(capture, CaptureResult):
                return result(
                    ExtractionStatus.INVALID_CAPTURE,
                    "Invalid capture result",
                )

            if snapshot is None:
                return result(
                    ExtractionStatus.INVALID_CAPTURE,
                    "Capture snapshot is missing",
                )

            # 02: Supported cinema provider

            if (
                not isinstance(snapshot.source, SeatSource)
                or snapshot.source not in (
                    SeatSource.VIESHOW,
                    SeatSource.SHOWTIMES,
                )
            ):
                return result(
                    ExtractionStatus.UNSUPPORTED_SOURCE,
                    "Unsupported cinema provider",
                )

            # 03: Capture success requirements

            if not capture.is_success:
                return result(
                    ExtractionStatus.INVALID_CAPTURE,
                    "Capture was not successful",
                )

            # 04: Validation parameters

            if not is_aware(validation_time):
                return result(
                    ExtractionStatus.INVALID_CAPTURE,
                    "Invalid validation timestamp",
                )

            if not valid_duration(max_age_seconds):
                return result(
                    ExtractionStatus.INVALID_CAPTURE,
                    "Invalid maximum snapshot age",
                )

            # 05: Navigation identity is mandatory

            if (
                type(current_navigation_id) is not int
                or current_navigation_id < 0
            ):
                return result(
                    ExtractionStatus.PAGE_CHANGED,
                    "Current navigation identity is missing or invalid",
                )

            if snapshot.navigation_id != current_navigation_id:
                return result(
                    ExtractionStatus.PAGE_CHANGED,
                    "Page navigation identity changed",
                )

            # 06: Snapshot freshness

            if not snapshot.is_fresh(
                max_age_seconds,
                validation_time,
            ):
                return result(
                    ExtractionStatus.STALE,
                    "Capture snapshot is not fresh",
                )

            if elapsed_seconds(
                capture.completed_at,
                validation_time,
            ) < 0:
                return result(
                    ExtractionStatus.STALE,
                    "Capture completion is in the future",
                )

            # 07: HTML size restriction

            if len(snapshot.html) > MAX_HTML_LENGTH:
                return result(
                    ExtractionStatus.HTML_TOO_LARGE,
                    "Captured HTML exceeds the size limit",
                )

            # 08: Official seat page candidate

            detection = PageDetector.detect(
                snapshot.page_url,
                expected_source=snapshot.source,
            )

            if not detection.is_seat_page_candidate:
                return result(
                    ExtractionStatus.WRONG_PAGE,
                    "Page is not a supported seat page",
                )

            # 09: Provider-specific extraction

            if snapshot.source is SeatSource.VIESHOW:

                status, message = cls._extract_vieshow(
                    snapshot
                )

            elif snapshot.source is SeatSource.SHOWTIMES:

                status, message = cls._extract_showtimes(
                    snapshot
                )

            else:

                return result(
                    ExtractionStatus.UNSUPPORTED_SOURCE,
                    "Unsupported cinema provider",
                )

            # 10: Recheck freshness after processing

            final_time = (
                utc_now()
                if now is None
                else validation_time
            )

            if not snapshot.is_fresh(
                max_age_seconds,
                final_time,
            ):
                return result(
                    ExtractionStatus.STALE,
                    "Capture expired during extraction",
                )

            # 11: Fail closed until provider rules are verified

            if status is not ExtractionStatus.NO_EVIDENCE:
                return result(
                    ExtractionStatus.ERROR,
                    "Unexpected provider extraction result",
                )

            return result(
                status,
                message,
            )

        except Exception:

            # Never expose raw HTML, URLs, or exception details.

            return result(
                ExtractionStatus.ERROR,
                "Session identity extraction failed",
            )


    @classmethod
    def inspect_candidates(
        cls,
        capture,
        *,
        current_navigation_id=None,
        max_age_seconds=DEFAULT_SNAPSHOT_MAX_AGE,
        now=None,
    ):
        """Experimental diagnostics; never return verified identity."""

        from windows.browser.vieshow_session_parser import (
            SessionCandidates,
            parse_vieshow_session_candidates,
        )

        try:
            validation = cls.extract(
                capture,
                current_navigation_id=current_navigation_id,
                max_age_seconds=max_age_seconds,
                now=now,
            )

            if validation.status is not ExtractionStatus.NO_EVIDENCE:
                return SessionCandidates(validation.status.value)

            snapshot = capture.snapshot

            if snapshot.source is not SeatSource.VIESHOW:
                return SessionCandidates("NOT_ENABLED")

            report = parse_vieshow_session_candidates(snapshot.html)

            final_time = utc_now() if now is None else now

            if not snapshot.is_fresh(max_age_seconds, final_time):
                return SessionCandidates("STALE")

            return report

        except Exception:
            return SessionCandidates("ERROR")

    @staticmethod
    def _extract_vieshow(snapshot):

        return (
            ExtractionStatus.NO_EVIDENCE,
            "VieShow extraction rules not yet verified",
        )

    @staticmethod
    def _extract_showtimes(snapshot):

        return (
            ExtractionStatus.NO_EVIDENCE,
            "Showtimes extraction rules not yet verified",
        )
