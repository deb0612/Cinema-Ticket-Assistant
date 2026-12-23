"""Offline policy, request-gate and timer lifecycle tests."""
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import json
import unittest

from windows.browser.vieshow_public_seat_preview import parse_preview
from windows.core.public_preview_monitor import (
    PUBLIC_MONITOR_VERSION, PreviewMonitor, PreviewPolicy, RequestGate,
    film_detail_url, task_fingerprint, draft_from_preview, imported_task_policy,
    PUBLIC_CATALOG_URL, PUBLIC_COMING_URL, catalog_page_allowed, catalog_popup_kind,
    saved_film_detail_url,
)
from windows.core.task_model import BookingTask
from windows.storage.public_preview_binding import (
    SavedPreviewBinding, PreviewBindingStore, preview_identity_url,
)
from windows.tests.test_vieshow_public_seat_preview import fixture, URL, seat, image

FILM = "https://www.vscinemas.com.tw/VsWeb/film/detail.aspx?id=123"


class TestPublicPreviewMonitor(unittest.TestCase):
    def setUp(self):
        self.snap = parse_preview(fixture(), URL)
        self.now = self.snap.server_time + timedelta(seconds=1)
        self.task = BookingTask(movie_name=self.snap.identity.movie,
                                preferred_location=self.snap.identity.cinema,
                                movie_date="2026-12-29", preferred_showtime="19:45")
        self.policy = PreviewPolicy.from_task(self.task)
        self.monitor = PreviewMonitor(self.policy)

    def start(self, **changes):
        args = dict(now=self.now, clock=0, context_ok=True, get_confirmed=True)
        args.update(changes)
        return self.monitor.start(self.snap, **args)

    def tick(self, clock, context=True):
        return self.monitor.tick(now=self.now+timedelta(seconds=clock),
                                 clock=clock, context_ok=context)

    def finish(self, snap=None, **changes):
        if snap is None:
            snap = replace(self.snap, server_time=self.snap.server_time+timedelta(seconds=61))
        args = dict(now=self.now+timedelta(seconds=62), clock=62,
                    context_ok=True, get_confirmed=True)
        args.update(changes)
        return self.monitor.finish(snap, **args)

    def begin(self):
        self.assertEqual(self.start(), "BASELINE")
        self.assertEqual(self.tick(60), "REFRESH_DUE")

    def test_version(self):
        self.assertEqual(PUBLIC_MONITOR_VERSION, "1.4.2")

    def test_saved_film_url_canonical_public_detail_only(self):
        self.assertEqual(saved_film_detail_url(FILM+"&p=2&utm_source=test#showtime"), FILM)
        for value in (URL, PUBLIC_CATALOG_URL, "https://www.vscinemas.com.tw/",
                      FILM+"&unknown=1", FILM+"&id=124", FILM.replace("https:", "http:"),
                      FILM.replace("www.vscinemas.com.tw", "www.vscinemas.com.tw.example.org"),
                      "", None):
            with self.subTest(value=value):
                self.assertEqual(saved_film_detail_url(value), "")

    def test_saved_binding_legacy_json_retains_identity(self):
        saved = SavedPreviewBinding.from_snapshot(self.task, self.snap, now=self.now)
        data = json.loads(saved.payload())
        del data["source_url"]
        previous = SavedPreviewBinding.from_payload(saved.task_id, json.dumps(data))
        self.assertEqual(previous.identity, saved.identity)
        self.assertEqual(previous.policy_for(self.task, now=self.now).source_url, "")

    def test_saved_film_binding_roundtrip_and_exact_session(self):
        with TemporaryDirectory() as directory:
            store = PreviewBindingStore(Path(directory)/"tasks.db")
            saved = SavedPreviewBinding.from_snapshot(
                self.task, self.snap, now=self.now, source_url=FILM+"&utm_source=test")
            store.save(saved)
            loaded = store.load(self.task, now=self.now)
            self.assertEqual(loaded, saved)
            policy = loaded.policy_for(self.task, now=self.now)
            self.assertEqual(policy.source_url, FILM)
            self.assertTrue(policy.matches(self.snap))
            self.assertFalse(policy.matches(replace(
                self.snap, identity=replace(self.snap.identity, session_id="494675"))))

    def test_saved_binding_invalid_source_is_not_loaded(self):
        saved = SavedPreviewBinding.from_snapshot(
            self.task, self.snap, now=self.now, source_url=URL)
        self.assertEqual(saved.source_url, "")
        data = json.loads(saved.payload())
        data["source_url"] = "https://example.org/"
        previous = SavedPreviewBinding.from_payload(saved.task_id, json.dumps(data))
        self.assertEqual(previous.identity, saved.identity)
        self.assertEqual(previous.source_url, "")

    def test_saved_binding_exact_identity_and_url(self):
        saved = SavedPreviewBinding.from_snapshot(self.task, self.snap, now=self.now)
        self.assertEqual(preview_identity_url(saved.identity), URL)
        bound = saved.policy_for(self.task, now=self.now)
        self.assertTrue(bound.matches(self.snap))
        self.assertFalse(bound.matches(replace(self.snap, identity=replace(
            self.snap.identity, hall="Different hall"))))
        self.assertFalse(bound.matches(replace(self.snap, identity=replace(
            self.snap.identity, session_id="494675"))))

    def test_saved_binding_pins_gate_before_first_navigation(self):
        saved = SavedPreviewBinding.from_snapshot(self.task, self.snap, now=self.now)
        g = RequestGate("PREVIEW")
        g.ids = (saved.identity.cinema_code, saved.identity.session_id)
        self.assertFalse(g.allow(URL.replace("492425", "494675"), "GET", True))
        self.assertTrue(g.blocked)
        self.assertFalse(g.confirms(URL))

    def test_saved_binding_rejects_modified_primary_task(self):
        saved = SavedPreviewBinding.from_snapshot(self.task, self.snap, now=self.now)
        for field, value in (("movie_name", "Other"), ("preferred_location", "Other"),
                             ("movie_date", "2026-12-30"), ("preferred_showtime", "19:00"),
                             ("task_id", "Other"), ("cinema", "Other")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                saved.policy_for(replace(self.task, **{field: value}), now=self.now)

    def test_saved_binding_preserves_ticket_preference_edits(self):
        saved = SavedPreviewBinding.from_snapshot(self.task, self.snap, now=self.now)
        bound = saved.policy_for(replace(self.task, ticket_count=2), now=self.now)
        self.assertTrue(bound.matches(self.snap))
        self.assertEqual(bound.ticket_count, 2)

    def test_saved_binding_rejects_alternative_screening(self):
        task = replace(self.task, preferred_showtime="19:00",
                       alternative_showtimes=["19:45"])
        self.assertTrue(PreviewPolicy.from_task(task).matches(self.snap))
        with self.assertRaises(ValueError):
            SavedPreviewBinding.from_snapshot(task, self.snap, now=self.now)

    def test_saved_binding_rejects_stale_or_past(self):
        with self.assertRaises(ValueError):
            SavedPreviewBinding.from_snapshot(self.task, self.snap,
                                              now=self.now+timedelta(seconds=121))
        saved = SavedPreviewBinding.from_snapshot(self.task, self.snap, now=self.now)
        with self.assertRaises(ValueError):
            saved.policy_for(self.task, now=self.snap.identity.showtime)

    def test_saved_binding_invalid_ids_rejected(self):
        for bad in ("1&extra=2", "abc", "", "1234567890123"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                preview_identity_url(replace(self.snap.identity, session_id=bad))

    def test_saved_binding_storage_roundtrip(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / "tasks.db"
            db.write_bytes(b"unchanged database")
            store = PreviewBindingStore(db)
            self.assertIsNone(store.load(self.task, now=self.now))
            self.assertFalse(store.path.exists())
            saved = SavedPreviewBinding.from_snapshot(self.task, self.snap, now=self.now)
            store.save(saved)
            loaded = PreviewBindingStore(db).load(self.task, now=self.now)
            self.assertEqual(loaded, saved)
            self.assertEqual(db.read_bytes(), b"unchanged database")
            self.assertEqual(preview_identity_url(loaded.identity), URL)
            self.assertIsNone(store.load(replace(self.task, task_id="unbound"), now=self.now))
            self.assertIsNone(store.load(replace(self.task, movie_name="Other"), now=self.now))

    def test_saved_binding_storage_corrupt_record_rejected(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / "tasks.db"
            store = PreviewBindingStore(db)
            saved = SavedPreviewBinding.from_snapshot(self.task, self.snap, now=self.now)
            store.save(saved)
            conn = sqlite3.connect(str(store.path))
            try:
                conn.execute("UPDATE preview_bindings SET identity_json = ?", ("{}",))
                conn.commit()
            finally:
                conn.close()
            self.assertIsNone(store.load(self.task, now=self.now))

    def test_saved_binding_storage_sold_out_allowed(self):
        snap = replace(self.snap, sold=2, non_sold_candidates=0)
        saved = SavedPreviewBinding.from_snapshot(self.task, snap, now=self.now)
        self.assertEqual(saved.identity, self.snap.identity)

    def test_catalog_known_pages(self):
        for url in (PUBLIC_CATALOG_URL, PUBLIC_COMING_URL, FILM,
                    PUBLIC_CATALOG_URL+"?p=2", FILM+"&p=1"):
            self.assertTrue(catalog_page_allowed(url), url)

    def test_catalog_rejects_nonpublic_destinations(self):
        for url in (URL, "http://www.vscinemas.com.tw/vsweb/film/index.aspx",
                    "https://www.vscinemas.com.tw/vsTicketing/ticketing/booking.aspx",
                    "https://www.vscinemas.com.tw.evil.org/vsweb/film/index.aspx",
                    FILM+"&id=2", FILM+"&redirect=other", PUBLIC_CATALOG_URL+"?id=1"):
            self.assertFalse(catalog_page_allowed(url), url)

    def test_catalog_gate_navigation(self):
        gate = RequestGate("CATALOG")
        self.assertTrue(gate.allow(PUBLIC_CATALOG_URL, "GET", True))
        self.assertTrue(gate.allow(FILM, "GET", True))
        self.assertTrue(gate.allow(PUBLIC_COMING_URL, "GET", True))
        self.assertFalse(gate.allow(URL, "GET", True))

    def test_catalog_gate_blocks_main_post(self):
        gate = RequestGate("CATALOG")
        self.assertFalse(gate.allow(FILM, "POST", True))

    def test_catalog_background_transaction_denied(self):
        gate = RequestGate("CATALOG")
        self.assertFalse(gate.allow(URL, "GET", False))
        self.assertFalse(gate.allow(URL, "POST", False))
        self.assertFalse(gate.allow("https://www.vscinemas.com.tw/vsTicketing/ticketing/booking.aspx",
                                    "POST", False))

    def test_catalog_popup_routing(self):
        self.assertEqual(catalog_popup_kind(FILM, True), "CATALOG")
        self.assertEqual(catalog_popup_kind(URL, True), "PREVIEW")
        self.assertEqual(catalog_popup_kind(URL, False), "BLOCK")
        self.assertEqual(catalog_popup_kind("about:blank", True), "PREVIEW")
        self.assertEqual(catalog_popup_kind("https://sales.vscinemas.com.tw/VieShowTicketT2/", True), "BLOCK")

    def test_catalog_cannot_confirm_preview(self):
        gate = RequestGate("CATALOG")
        self.assertTrue(gate.allow(FILM, "GET", True))
        self.assertFalse(gate.confirms(FILM))
        self.assertFalse(gate.begin_refresh())

    def test_draft_imports_all_four_fields(self):
        draft = draft_from_preview(self.snap, now=self.now)
        self.assertEqual(draft.movie_name, self.snap.identity.movie)
        self.assertEqual(draft.preferred_location, self.snap.identity.cinema)
        self.assertEqual(draft.movie_date, "2026-12-29")
        self.assertEqual(draft.preferred_showtime, "19:45")
        self.assertFalse(draft.booking_url)
        self.assertFalse(draft.monitoring.enabled)

    def test_sold_out_preview_can_create_draft(self):
        snap = replace(self.snap, sold=2, non_sold_candidates=0)
        self.assertTrue(draft_from_preview(snap, now=self.now).task_id)

    def test_import_stale_rejected(self):
        with self.assertRaises(ValueError):
            draft_from_preview(self.snap, now=self.now+timedelta(seconds=121))

    def test_import_past_showtime_rejected(self):
        snap = replace(self.snap, identity=replace(self.snap.identity, showtime=self.now))
        with self.assertRaises(ValueError):
            draft_from_preview(snap, now=self.now)

    def test_import_confirmed_preferences(self):
        task = draft_from_preview(self.snap, now=self.now)
        task.ticket_count = 2
        policy = imported_task_policy(task, self.snap, draft_id=task.task_id, now=self.now)
        self.assertEqual(policy.ticket_count, 2)

    def test_import_changed_primary_fields_rejected(self):
        task = draft_from_preview(self.snap, now=self.now)
        for field, value in (("movie_name", "wrong"), ("preferred_location", "wrong"),
                             ("movie_date", "2026-12-30"), ("preferred_showtime", "20:45"),
                             ("booking_url", "https://example.org"),
                             ("alternative_showtimes", ["20:45"])):
            with self.subTest(field=field), self.assertRaises(ValueError):
                imported_task_policy(replace(task, **{field: value}), self.snap,
                                     draft_id=task.task_id, now=self.now)

    def test_import_changed_id_rejected(self):
        task = draft_from_preview(self.snap, now=self.now)
        with self.assertRaises(ValueError):
            imported_task_policy(task, self.snap, draft_id="different", now=self.now)

    def test_unbound_monitor_cannot_start(self):
        m = PreviewMonitor(None)
        self.assertEqual(m.start(self.snap, now=self.now, clock=0, context_ok=True,
                                 get_confirmed=True), "UNVERIFIED_OR_STALE_PREVIEW")
        self.assertFalse(m.running)

    def test_film_url(self):
        self.assertEqual(film_detail_url(FILM+"&utm_source=x"), FILM)

    def test_unsafe_film_url(self):
        for url in (FILM.replace("https:", "http:"), FILM.replace("www.vscinemas.com.tw", "example.com"),
                    URL, FILM+"&id=2", FILM+"&token=other"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                film_detail_url(url)

    def test_listing_gate(self):
        g = RequestGate("LISTING", FILM)
        self.assertTrue(g.allow(FILM, "GET", True))
        self.assertFalse(g.allow(URL, "GET", True))

    def test_preview_gate(self):
        g = RequestGate("PREVIEW")
        self.assertTrue(g.allow(URL, "GET", True))
        self.assertTrue(g.confirms(URL))
        self.assertTrue(g.begin_refresh())
        self.assertFalse(g.confirms(URL))
        self.assertTrue(g.allow(URL, "GET", True))
        self.assertTrue(g.confirms(URL))

    def test_preview_post_denied(self):
        g = RequestGate("PREVIEW")
        self.assertFalse(g.allow(URL, "POST", True))
        self.assertFalse(g.confirms(URL))

    def test_preview_subresource_post_denied(self):
        g = RequestGate("PREVIEW")
        self.assertTrue(g.allow(URL, "GET", True))
        self.assertFalse(g.allow(URL, "POST", False))
        self.assertFalse(g.confirms(URL))

    def test_mpulse_observed_beacon_blocked_nonfatal(self):
        g = RequestGate("PREVIEW")
        self.assertTrue(g.allow(URL, "GET", True))
        self.assertFalse(g.allow("https://ace8e1a3.akstat.io/", "POST", False))
        self.assertFalse(g.blocked)
        self.assertIsNone(g.block_reason)
        self.assertEqual(g.measurement_blocked_count, 1)
        self.assertTrue(g.confirms(URL))
        self.assertTrue(g.begin_refresh())
        self.assertTrue(g.allow(URL, "GET", True))
        self.assertTrue(g.confirms(URL))

    def test_mpulse_rotated_beacon_blocked_nonfatal(self):
        g = RequestGate("PREVIEW")
        self.assertTrue(g.allow(URL, "GET", True))
        self.assertFalse(g.allow("https://36d71138.akstat.io/?opaque=1", "POST", False))
        self.assertFalse(g.blocked)
        self.assertTrue(g.confirms(URL))

    def test_mpulse_main_frame_still_fatal(self):
        g = RequestGate("PREVIEW")
        self.assertTrue(g.allow(URL, "GET", True))
        self.assertFalse(g.allow("https://ace8e1a3.akstat.io/", "POST", True))
        self.assertTrue(g.blocked)
        self.assertFalse(g.confirms(URL))
        self.assertFalse(g.begin_refresh())

    def test_mpulse_unexpected_endpoints_still_fatal(self):
        urls = (
            "https://ace8e1a3.akstat.io/unknown",
            "https://ace8e1a3.akstat.io.example.org/",
            "https://example.akstat.io/",
            "https://akstat.io/",
            "http://ace8e1a3.akstat.io/",
            "https://ace8e1a3.akstat.io:444/",
            "https://ace8e1a3.akstat.io@other.example/",
            "https://other@ace8e1a3.akstat.io/",
            "https://ace8e1a3.akstat.io/#unexpected",
        )
        for target in urls:
            with self.subTest(target=target):
                g = RequestGate("PREVIEW")
                self.assertTrue(g.allow(URL, "GET", True))
                self.assertFalse(g.allow(target, "POST", False))
                self.assertTrue(g.blocked)
                self.assertFalse(g.confirms(URL))
                self.assertEqual(g.measurement_blocked_count, 0)

    def test_mpulse_non_measurement_method_still_fatal(self):
        g = RequestGate("PREVIEW")
        self.assertTrue(g.allow(URL, "GET", True))
        self.assertFalse(g.allow("https://ace8e1a3.akstat.io/", "PUT", False))
        self.assertTrue(g.blocked)
        self.assertEqual(g.measurement_blocked_count, 0)

    def test_mpulse_does_not_clear_previous_fatal_request(self):
        g = RequestGate("PREVIEW")
        self.assertTrue(g.allow(URL, "GET", True))
        self.assertFalse(g.allow(URL, "POST", False))
        reason = g.block_reason
        self.assertFalse(g.allow("https://ace8e1a3.akstat.io/", "POST", False))
        self.assertTrue(g.blocked)
        self.assertEqual(g.block_reason, reason)
        self.assertFalse(g.confirms(URL))
        self.assertFalse(g.begin_refresh())

    def test_analytics_post_blocked_nonfatal(self):
        g = RequestGate("PREVIEW")
        self.assertTrue(g.allow(URL, "GET", True))
        self.assertFalse(g.allow("https://www.google-analytics.com/g/collect", "POST", False))
        self.assertFalse(g.blocked)
        self.assertEqual(g.measurement_blocked_count, 1)
        self.assertTrue(g.confirms(URL))
        self.assertTrue(g.begin_refresh())

    def test_google_measurement_post_blocked_nonfatal(self):
        g = RequestGate("PREVIEW")
        self.assertTrue(g.allow(URL, "GET", True))
        self.assertFalse(g.allow("https://www.google.com/ccm/collect?x=1", "POST", False))
        self.assertTrue(g.confirms(URL))
        self.assertEqual(g.measurement_blocked_count, 1)

    def test_recaptcha_still_fatal(self):
        g = RequestGate("PREVIEW")
        self.assertTrue(g.allow(URL, "GET", True))
        self.assertFalse(g.allow("https://www.google.com/recaptcha/api2/reload?k=private", "POST", False))
        self.assertTrue(g.blocked)
        self.assertFalse(g.confirms(URL))
        self.assertNotIn("private", g.block_reason)

    def test_unknown_google_path_still_fatal(self):
        g = RequestGate("PREVIEW")
        self.assertTrue(g.allow(URL, "GET", True))
        self.assertFalse(g.allow("https://www.google.com/unknown", "POST", False))
        self.assertTrue(g.blocked)

    def test_analytics_main_frame_still_fatal(self):
        g = RequestGate("PREVIEW")
        self.assertTrue(g.allow(URL, "GET", True))
        self.assertFalse(g.allow("https://www.google-analytics.com/g/collect", "POST", True))
        self.assertTrue(g.blocked)
        self.assertFalse(g.confirms(URL))

    def test_lookalike_analytics_host_still_fatal(self):
        g = RequestGate("PREVIEW")
        self.assertTrue(g.allow(URL, "GET", True))
        self.assertFalse(g.allow("https://www.google-analytics.com.example.org/g/collect", "POST", False))
        self.assertTrue(g.blocked)

    def test_measurement_never_clears_previous_block(self):
        g = RequestGate("PREVIEW")
        self.assertTrue(g.allow(URL, "GET", True))
        self.assertFalse(g.allow(URL, "POST", False))
        self.assertFalse(g.allow("https://www.google-analytics.com/g/collect", "POST", False))
        self.assertTrue(g.blocked)
        self.assertFalse(g.confirms(URL))

    def test_different_session_denied(self):
        g = RequestGate("PREVIEW")
        self.assertTrue(g.allow(URL, "GET", True))
        self.assertFalse(g.allow(URL.replace("492425", "494675"), "GET", True))

    def test_booking_page_denied(self):
        g = RequestGate("PREVIEW")
        self.assertFalse(g.allow("https://sales.vscinemas.com.tw/VieShowTicketT2/Home/SelectSeats",
                                 "GET", True))

    def test_policy_match(self):
        self.assertTrue(self.policy.matches(self.snap))

    def test_policy_wrong_movie(self):
        self.task.movie_name = "WRONG"
        self.assertFalse(PreviewPolicy.from_task(self.task).matches(self.snap))

    def test_wrong_provider(self):
        self.task.cinema = "秀泰影城"
        with self.assertRaises(ValueError):
            PreviewPolicy.from_task(self.task)

    def test_incomplete_task(self):
        self.task.preferred_location = ""
        with self.assertRaises(ValueError):
            PreviewPolicy.from_task(self.task)

    def test_invalid_interval(self):
        self.task.monitoring.interval_seconds = 59
        with self.assertRaises(ValueError):
            PreviewPolicy.from_task(self.task)

    def test_duration_cap(self):
        self.task.monitoring.duration_hours = 12
        self.assertEqual(PreviewPolicy.from_task(self.task).duration, 21600)

    def test_fingerprint_changes(self):
        old = task_fingerprint(self.task)
        self.task.movie_name = "Changed"
        self.assertNotEqual(old, task_fingerprint(self.task))

    def test_start_requires_get(self):
        self.assertEqual(self.start(get_confirmed=False), "UNVERIFIED_OR_STALE_PREVIEW")
        self.assertEqual(self.monitor.state, "STOPPED")

    def test_start_requires_context(self):
        self.assertEqual(self.start(context_ok=False), "UNVERIFIED_OR_STALE_PREVIEW")

    def test_no_stale_start(self):
        self.assertEqual(self.start(now=self.now+timedelta(seconds=121)), "UNVERIFIED_OR_STALE_PREVIEW")

    def test_minimum_interval_and_single_flight(self):
        self.assertEqual(self.start(), "BASELINE")
        self.assertIsNone(self.tick(59))
        self.assertEqual(self.tick(60), "REFRESH_DUE")
        self.assertIsNone(self.tick(61))
        self.assertEqual(self.monitor.pause(), "REFRESH_IN_FLIGHT")

    def test_window_override_preserves_task_policy(self):
        self.assertEqual(self.monitor.interval, 60)
        self.assertTrue(self.monitor.configure_interval(5))
        self.assertEqual(self.monitor.interval, 5)
        self.assertEqual(self.monitor.policy.interval, 60)
        self.assertIs(self.monitor.policy, self.policy)
        self.assertTrue(self.monitor.configure_interval(None))
        self.assertEqual(self.monitor.interval, 60)

    def test_window_override_invalid_bounds(self):
        for value in (0, 4, 601, -1, 5.0, True, "5"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.monitor.configure_interval(value)
        self.assertEqual(self.monitor.interval, 60)

    def test_five_second_single_flight(self):
        self.monitor.configure_interval(5)
        self.assertEqual(self.start(), "BASELINE")
        self.assertIsNone(self.tick(4.999))
        self.assertEqual(self.tick(5), "REFRESH_DUE")
        self.assertIsNone(self.tick(10))
        self.assertIsNone(self.tick(15))
        self.assertFalse(self.monitor.configure_interval(10))
        self.assertEqual(self.monitor.pause(), "REFRESH_IN_FLIGHT")

    def test_five_second_wait_after_completion(self):
        self.monitor.configure_interval(5)
        self.assertEqual(self.start(), "BASELINE")
        self.assertEqual(self.tick(5), "REFRESH_DUE")
        snap = replace(self.snap, server_time=self.snap.server_time+timedelta(seconds=9))
        self.assertEqual(self.finish(snap, now=self.now+timedelta(seconds=10), clock=10),
                         "UNCHANGED")
        self.assertIsNone(self.tick(14.999))
        self.assertEqual(self.tick(15), "REFRESH_DUE")

    def test_five_second_resume_without_catchup(self):
        self.monitor.configure_interval(5)
        self.assertEqual(self.start(), "BASELINE")
        self.assertEqual(self.monitor.pause(), "PAUSED")
        self.assertFalse(self.monitor.configure_interval(60))
        self.assertIsNone(self.tick(100))
        self.assertEqual(self.monitor.resume(now=self.now+timedelta(seconds=100),
                                             clock=100, context_ok=True, get_confirmed=True), "RESUMED")
        self.assertIsNone(self.tick(104.999))
        self.assertEqual(self.tick(105), "REFRESH_DUE")

    def test_five_second_timeout_is_terminal(self):
        self.monitor.configure_interval(5)
        self.assertEqual(self.start(), "BASELINE")
        self.assertEqual(self.tick(5), "REFRESH_DUE")
        self.assertIsNone(self.tick(34))
        self.assertEqual(self.tick(35), "REFRESH_TIMEOUT")
        self.assertIsNone(self.tick(36))
        self.assertFalse(self.monitor.configure_interval(5))

    def test_five_second_invalid_refresh_is_terminal(self):
        self.monitor.configure_interval(5)
        self.assertEqual(self.start(), "BASELINE")
        self.assertEqual(self.tick(5), "REFRESH_DUE")
        self.assertEqual(self.finish(self.snap, now=self.now+timedelta(seconds=6), clock=6),
                         "INVALID_OR_STALE_REFRESH")
        self.assertIsNone(self.tick(12))

    def test_unchanged(self):
        self.begin()
        self.assertEqual(self.finish(), "UNCHANGED")
        self.assertIsNone(self.tick(121))
        self.assertEqual(self.tick(122), "REFRESH_DUE")

    def test_increase(self):
        self.begin()
        snap = replace(self.snap, sold=0, non_sold_candidates=2,
                       server_time=self.snap.server_time+timedelta(seconds=61))
        self.assertEqual(self.finish(snap), "CANDIDATE_INCREASE")
        self.assertFalse(snap.booking_ready)
        self.assertFalse(snap.availability_confirmed)

    def test_decrease(self):
        self.begin()
        snap = replace(self.snap, sold=2, non_sold_candidates=0,
                       server_time=self.snap.server_time+timedelta(seconds=61))
        self.assertEqual(self.finish(snap), "CANDIDATE_DECREASE")

    def test_repeated_timestamp(self):
        self.begin()
        self.assertEqual(self.finish(self.snap), "INVALID_OR_STALE_REFRESH")

    def test_identity_changed(self):
        self.begin()
        snap = replace(self.snap, identity=replace(self.snap.identity, hall="第8廳"),
                       server_time=self.snap.server_time+timedelta(seconds=61))
        self.assertEqual(self.finish(snap), "INVALID_OR_STALE_REFRESH")

    def test_grid_changed(self):
        self.begin()
        snap = replace(self.snap, wheelchair=2, server_time=self.snap.server_time+timedelta(seconds=61))
        self.assertEqual(self.finish(snap), "INVALID_OR_STALE_REFRESH")

    def test_refresh_requires_get(self):
        self.begin()
        self.assertEqual(self.finish(get_confirmed=False), "INVALID_OR_STALE_REFRESH")

    def test_context_changed(self):
        self.begin()
        self.assertEqual(self.tick(61, False), "CONTEXT_EXPIRED_OR_CHANGED")

    def test_timeout(self):
        self.begin()
        self.assertEqual(self.tick(90), "REFRESH_TIMEOUT")
        self.assertIsNone(self.finish())

    def test_pause_resume(self):
        self.assertEqual(self.start(), "BASELINE")
        self.assertEqual(self.monitor.pause(), "PAUSED")
        self.assertIsNone(self.tick(65))
        self.assertEqual(self.monitor.resume(now=self.now+timedelta(seconds=70),
                                             clock=70, context_ok=True, get_confirmed=True), "RESUMED")
        self.assertIsNone(self.tick(129))
        self.assertEqual(self.tick(130), "REFRESH_DUE")

    def test_expiry(self):
        self.start()
        self.assertEqual(self.tick(self.policy.duration), "CONTEXT_EXPIRED_OR_CHANGED")

    def test_no_restart_after_stop(self):
        self.start()
        self.assertEqual(self.monitor.stop(), "USER_STOPPED")
        self.assertEqual(self.start(), "START_NOT_ALLOWED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
