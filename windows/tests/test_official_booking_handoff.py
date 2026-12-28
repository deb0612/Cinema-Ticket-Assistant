"""Offline tests; all URLs use synthetic identifiers, no navigation."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta
from unittest import TestCase, main

from windows.browser.vieshow_public_seat_preview import (
    TAIPEI, PreviewIdentity, PreviewSnapshot,
)
from windows.core.official_booking_handoff import (
    HANDOFF_VERSION, BookingHandoffPlan, EntryObservation, HandoffRejected,
    prepare_booking_handoff, confirmed_film_url, observe_booking_entry,
)
from windows.core.task_model import BookingTask, Cinema, TaskStatus
from windows.storage.public_preview_binding import SavedPreviewBinding

NOW = datetime(2030, 1, 1, 12, 0, tzinfo=TAIPEI)
FILM = "https://www.vscinemas.com.tw/VsWeb/film/detail.aspx?id=12345"
ENTRY = "https://sales.vscinemas.com.tw/VieShowTicketT2/?cinemacode=99&txtSessionId=123456789"
PREVIEW = "https://sales.vscinemas.com.tw/VoucherTicketing/SessionSeats.aspx?CinemaCode=99&txtSessionId=123456789"


class HandoffTests(TestCase):
    def setUp(self):
        self.task = BookingTask(movie_name="Fixture movie", preferred_location="Fixture cinema",
                                movie_date="2030-01-02", preferred_showtime="19:45",
                                ticket_type="愛心票", ticket_count=2,
                                seat_preference="中間區域優先")
        self.task.monitoring.require_adjacent_seats = True
        self.identity = PreviewIdentity("99", "123456789", "Fixture movie", "Fixture cinema",
                                       "Fixture hall", datetime(2030, 1, 2, 19, 45, tzinfo=TAIPEI))
        snapshot = PreviewSnapshot(self.identity, NOW, 20, 2, 2, 0)
        self.binding = SavedPreviewBinding.from_snapshot(self.task, snapshot, now=NOW, source_url=FILM)

    def plan(self, task=None, binding=None, now=NOW):
        return prepare_booking_handoff(self.task if task is None else task,
                                       self.binding if binding is None else binding, now=now)

    def reject(self, reason, callable, *args, **kwargs):
        with self.assertRaises(HandoffRejected) as ctx:
            callable(*args, **kwargs)
        self.assertEqual(ctx.exception.reason, reason)

    def launch(self, plan, **kwargs):
        return confirmed_film_url(plan, kwargs.pop("task", self.task),
                                  kwargs.pop("binding", self.binding),
                                  now=kwargs.pop("now", NOW), **kwargs)

    def observe(self, plan, url=ENTRY, **kwargs):
        return observe_booking_entry(plan, kwargs.pop("task", self.task),
                                     kwargs.pop("binding", self.binding), url,
                                     now=kwargs.pop("now", NOW),
                                     user_navigation_confirmed=kwargs.pop("user_navigation_confirmed", True),
                                     **kwargs)

    def test_version(self):
        self.assertEqual(HANDOFF_VERSION, "1.0.0")

    def test_exact_plan(self):
        p = self.plan()
        self.assertIsInstance(p, BookingHandoffPlan)
        self.assertEqual(p.identity, self.identity)
        self.assertEqual(p.task_id, self.task.task_id)
        self.assertEqual(p.film_url, FILM)

    def test_preferences_retained(self):
        p = self.plan()
        self.assertEqual((p.ticket_type, p.ticket_count, p.seat_preference, p.require_adjacent),
                         ("愛心票", 2, "中間區域優先", True))

    def test_no_booking_or_availability_inferred(self):
        p = self.plan()
        self.assertFalse(p.booking_ready)
        self.assertFalse(p.availability_confirmed)
        self.assertEqual(self.observe(p), EntryObservation.ENTRY_IDS_MATCH)
        self.assertFalse(p.booking_ready)

    def test_no_mutation_or_private_url_logging(self):
        before = deepcopy(self.task.to_dict())
        saved = self.binding.payload()
        p = self.plan()
        self.launch(p, user_confirmed=True)
        self.observe(p)
        self.assertEqual(before, self.task.to_dict())
        self.assertEqual(saved, self.binding.payload())
        for value in (FILM, self.task.movie_name, self.task.task_id, self.identity.session_id):
            self.assertNotIn(value, repr(p))

    def test_task_required(self):
        self.reject("TASK_REQUIRED", prepare_booking_handoff, None, self.binding, now=NOW)

    def test_missing_binding(self):
        self.reject("SCREENING_REQUIRED", prepare_booking_handoff, self.task, None, now=NOW)

    def test_legacy_binding_without_film(self):
        self.reject("FILM_SOURCE_REQUIRED", self.plan, binding=replace(self.binding, source_url=""))

    def test_malicious_or_non_film_source(self):
        for source in (PREVIEW, ENTRY, "https://example.org/movie", FILM.replace("https:", "http:"),
                       FILM.replace("www.vscinemas.com.tw", "www.vscinemas.com.tw.evil.example"),
                       FILM + "&id=999", FILM + "&token=123"):
            with self.subTest(source=source):
                self.reject("FILM_SOURCE_REQUIRED", self.plan, binding=replace(self.binding, source_url=source))

    def test_film_tracking_parameters_removed(self):
        p = self.plan(binding=replace(self.binding, source_url=FILM + "&utm_source=fixture"))
        self.assertEqual(p.film_url, FILM)

    def test_task_booking_url_is_not_used(self):
        self.task.booking_url = "https://example.org/untrusted"
        p = self.plan()
        self.assertEqual(self.launch(p, user_confirmed=True), FILM)

    def test_other_provider_rejected(self):
        self.task.cinema = Cinema.SHOWTIMES.value
        self.reject("UNSUPPORTED_PROVIDER", self.plan)

    def test_inactive_or_presale_status_rejected(self):
        for status in (TaskStatus.PRESALE, TaskStatus.COMPLETED, TaskStatus.EXPIRED, TaskStatus.ERROR):
            with self.subTest(status=status):
                self.task.status = status.value
                self.reject("TASK_NOT_READY", self.plan)

    def test_user_stopped_task_can_prepare(self):
        self.task.status = TaskStatus.STOPPED.value
        self.assertEqual(self.plan().film_url, FILM)

    def test_wrong_task_id(self):
        self.reject("SCREENING_CHANGED_OR_EXPIRED", self.plan,
                    task=replace(self.task, task_id="different"))

    def test_wrong_movie_cinema_date_or_time(self):
        for change in (dict(movie_name="Other"), dict(preferred_location="Other"),
                       dict(movie_date="2030-01-03"), dict(preferred_showtime="20:30")):
            with self.subTest(change=change):
                self.reject("SCREENING_CHANGED_OR_EXPIRED", self.plan,
                            task=replace(self.task, **change))

    def test_expired_screening_rejected(self):
        self.reject("SCREENING_CHANGED_OR_EXPIRED", self.plan, now=self.identity.showtime)

    def test_naive_clock_rejected(self):
        self.reject("INVALID_CLOCK", self.plan, now=NOW.replace(tzinfo=None))

    def test_malformed_identity(self):
        bad = replace(self.binding, identity=replace(self.identity, session_id="invalid"))
        self.reject("SCREENING_CHANGED_OR_EXPIRED", self.plan, binding=bad)

    def test_formal_task_custom_labels_are_preserved(self):
        for ticket, seat in (("學生票", "走道旁優先"), ("敬老票", "自訂座位偏好")):
            with self.subTest(ticket=ticket, seat=seat):
                self.task.ticket_type = ticket
                self.task.seat_preference = seat
                plan = self.plan()
                self.assertEqual((plan.ticket_type, plan.seat_preference), (ticket, seat))

    def test_invalid_preferences_rejected(self):
        self.task.ticket_type = ""
        self.reject("INVALID_PREFERENCES", self.plan)
        self.task.ticket_type = "愛心票"
        self.task.seat_preference = "bad\nlabel"
        self.reject("INVALID_PREFERENCES", self.plan)
        self.task.seat_preference = "有位就買"
        self.task.monitoring.require_adjacent_seats = "yes"
        self.reject("INVALID_PREFERENCES", self.plan)

    def test_bad_ticket_count_rejected(self):
        for count in (0, 5, True, "2"):
            with self.subTest(count=count):
                self.task.ticket_count = count
                self.reject("SCREENING_CHANGED_OR_EXPIRED", self.plan)

    def test_explicit_launch_confirmation_required(self):
        p = self.plan()
        for flag in (False, 1, "yes", None):
            with self.subTest(flag=flag):
                self.reject("USER_CONFIRMATION_REQUIRED", self.launch, p, user_confirmed=flag)
        self.assertEqual(self.launch(p, user_confirmed=True), FILM)

    def test_changed_preferences_invalidate_plan(self):
        p = self.plan()
        self.task.ticket_count = 1
        self.reject("CONTEXT_CHANGED", self.launch, p, user_confirmed=True)
        self.assertEqual(self.observe(p), EntryObservation.CONTEXT_CHANGED)

    def test_changed_task_context_invalidate_plan(self):
        p = self.plan()
        self.task.notes = "changed"
        self.reject("CONTEXT_CHANGED", self.launch, p, user_confirmed=True)

    def test_rebound_same_time_other_session_or_hall_invalidate_plan(self):
        p = self.plan()
        for identity in (replace(self.identity, session_id="123456780"), replace(self.identity, hall="Other hall")):
            with self.subTest(identity=identity):
                b = replace(self.binding, identity=identity)
                self.reject("CONTEXT_CHANGED", self.launch, p, binding=b, user_confirmed=True)
                self.assertEqual(self.observe(p, binding=b), EntryObservation.CONTEXT_CHANGED)

    def test_changed_source_invalidate_plan(self):
        p = self.plan()
        b = replace(self.binding, source_url=FILM.replace("12345", "98765"))
        self.reject("CONTEXT_CHANGED", self.launch, p, binding=b, user_confirmed=True)

    def test_expired_after_prepare(self):
        p = self.plan()
        later = self.identity.showtime + timedelta(seconds=1)
        self.reject("CONTEXT_CHANGED", self.launch, p, now=later, user_confirmed=True)
        self.assertEqual(self.observe(p, now=later), EntryObservation.CONTEXT_CHANGED)

    def test_forged_plan_fails_revalidation(self):
        p = replace(self.plan(), film_url="https://example.org")
        self.reject("CONTEXT_CHANGED", self.launch, p, user_confirmed=True)

    def test_user_navigation_required(self):
        p = self.plan()
        for flag in (False, 1, None, "yes"):
            with self.subTest(flag=flag):
                self.assertEqual(self.observe(p, user_navigation_confirmed=flag),
                                 EntryObservation.NO_USER_NAVIGATION)

    def test_observed_exact_same_entry(self):
        self.assertEqual(self.observe(self.plan()), EntryObservation.ENTRY_IDS_MATCH)

    def test_observed_other_cinema_or_session(self):
        p = self.plan()
        for url in (ENTRY.replace("cinemacode=99", "cinemacode=98"),
                    ENTRY.replace("123456789", "123456780")):
            self.assertEqual(self.observe(p, url), EntryObservation.DIFFERENT_SCREENING)

    def test_unrecognized_or_preview_url_never_matches(self):
        p = self.plan()
        for url in (None, "", FILM, PREVIEW, ENTRY.replace("https:", "http:"),
                    ENTRY.replace("sales.vscinemas.com.tw", "sales.vscinemas.com.tw.evil.example"),
                    ENTRY + "&txtSessionId=999", ENTRY + "&token=abc",
                    ENTRY.split("?")[0]):
            with self.subTest(url=url):
                self.assertEqual(self.observe(p, url), EntryObservation.UNRECOGNIZED_ENTRY)


if __name__ == "__main__":
    main(verbosity=2)
