"""Offline tests with real SQLite files and synthetic public preview snapshots."""
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock

from windows.browser.vieshow_public_seat_preview import TAIPEI, parse_preview
from windows.core.presale_plan import build_presale_task
from windows.core.presale_screening import prepare_presale_screening, confirmation_text
from windows.core.task_model import BookingTask, TaskStatus
from windows.core.public_preview_monitor import PreviewMonitor
from windows.storage.database import TaskDatabase
from windows.storage.presale_screening_link import save_presale_screening
from windows.storage.public_preview_binding import PreviewBindingStore
from windows.tests.test_vieshow_public_seat_preview import fixture, URL

FILM = "https://www.vscinemas.com.tw/VsWeb/film/detail.aspx?id=123"


class PresaleScreeningTests(TestCase):
    def setUp(self):
        self.now = datetime(2030, 1, 2, 12, 0, tzinfo=TAIPEI)
        snap = parse_preview(fixture(), URL)
        self.snap = replace(snap, server_time=self.now,
                            identity=replace(snap.identity, showtime=self.now+timedelta(days=1)))
        self.plan = build_presale_task(
            cinema="威秀影城", ticket_type="愛心票", ticket_count=2,
            seat_preference="中間區域優先", adjacent=True, sound=False,
            notification=True, sale_datetime="2030-01-02 12:00")
        self.plan.notes = "記住備註"
        self.plan.priority = "高"
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = TaskDatabase(Path(self.tmp.name)/"tasks.db")
        self.db.save_task(self.plan)
        self.store = PreviewBindingStore(self.db.db_path)

    def prepare(self, plan=None, snap=None, now=None):
        return prepare_presale_screening(
            self.plan if plan is None else plan, self.snap if snap is None else snap,
            now=self.now if now is None else now)

    def save(self, plan=None, snap=None, clock=None):
        return save_presale_screening(
            self.db, self.plan if plan is None else plan,
            self.snap if snap is None else snap,
            clock=clock or (lambda: self.now), source_url=FILM)

    def test_prepare_no_mutation(self):
        old = self.plan.to_dict()
        linked = self.prepare()
        self.assertEqual(self.plan.to_dict(), old)
        self.assertEqual(linked.task_id, self.plan.task_id)
        self.assertEqual(linked.created_at, self.plan.created_at)
        self.assertEqual(linked.status, TaskStatus.PENDING.value)
        self.assertEqual(linked.movie_name, self.snap.identity.movie)
        self.assertEqual(linked.preferred_location, self.snap.identity.cinema)
        self.assertEqual(linked.movie_date, "2030-01-03")
        self.assertEqual(linked.preferred_showtime, "12:00")
        self.assertFalse(linked.monitoring.enabled or linked.booking_url)
        self.assertNotEqual(linked.task_name, self.plan.task_name)
        self.assertIsNone(self.store.load(self.plan, now=self.now))
        self.assertEqual(self.db.get_task(self.plan.task_id).to_dict(), old)

    def test_all_preferences_preserved(self):
        self.plan.monitoring.interval_seconds = 120
        self.plan.monitoring.duration_hours = 3
        linked = self.prepare()
        for key in ("ticket_type", "ticket_count", "seat_preference", "sale_datetime",
                    "priority", "notes", "bonus_priority", "bonus_notes"):
            self.assertEqual(getattr(linked, key), getattr(self.plan, key))
        self.assertEqual(linked.monitoring, self.plan.monitoring)
        self.assertIsNot(linked.monitoring, self.plan.monitoring)

    def test_custom_name_preserved(self):
        self.plan.task_name = "我的電影任務"
        self.assertEqual(self.prepare().task_name, self.plan.task_name)

    def test_mismatch_explicit_in_confirmation(self):
        self.plan.movie_name = "其他電影"
        self.plan.preferred_location = "其他影城"
        message = confirmation_text(self.plan, self.prepare(), self.snap.identity)
        for phrase in ("其他電影", "其他影城", "注意", self.snap.identity.movie,
                       self.snap.identity.cinema, self.snap.identity.hall,
                       self.snap.identity.session_id, "愛心票", "需要連號：是"):
            self.assertIn(phrase, message)

    def test_unknown_hints_not_mismatch(self):
        message = confirmation_text(self.plan, self.prepare(), self.snap.identity)
        self.assertNotIn("注意：", message)

    def test_showtimes_refused(self):
        with self.assertRaises(ValueError):
            self.prepare(plan=build_presale_task(cinema="秀泰影城"))

    def test_formal_task_refused(self):
        with self.assertRaises(ValueError):
            self.prepare(plan=BookingTask())

    def test_malformed_presale_refused(self):
        for fields in ({"movie_date":"2030-01-03"}, {"preferred_showtime":"12:00"},
                       {"booking_url":"https://example.invalid"}, {"alternative_locations":["Other"]},
                       {"ticket_count":0}, {"ticket_type":"unknown"}, {"alternative_showtimes":["13:00"]}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.prepare(plan=replace(self.plan, **fields))
        with self.assertRaises(ValueError):
            self.prepare(plan=replace(self.plan, monitoring=replace(self.plan.monitoring, enabled=True)))

    def test_stale_future_and_past_screening_refused(self):
        for snap in (replace(self.snap, server_time=self.now-timedelta(seconds=121)),
                     replace(self.snap, server_time=self.now+timedelta(seconds=1)),
                     replace(self.snap, identity=replace(self.snap.identity, showtime=self.now))):
            with self.subTest(snap=snap), self.assertRaises(ValueError):
                self.prepare(snap=snap)

    def test_atomic_link_exact_identity_no_duplicate(self):
        linked, policy = self.save()
        self.assertEqual(self.db.count_tasks(), 1)
        self.assertEqual(self.db.get_task(self.plan.task_id).to_dict(), linked.to_dict())
        self.assertEqual(policy.expected_identity, self.snap.identity)
        self.assertEqual(policy.source_url, FILM)
        self.assertEqual(self.store.load(linked, now=self.now).identity, self.snap.identity)
        self.assertEqual(policy.ticket_count, 2)
        self.assertEqual(PreviewMonitor(policy).state, "IDLE")
        self.assertFalse(self.snap.booking_ready)
        self.assertTrue(policy.adjacent)
        self.assertFalse(policy.sound)
        self.assertTrue(policy.notification)
        self.assertFalse(policy.matches(replace(self.snap, identity=replace(
            self.snap.identity, session_id="999999"))))

    def test_reopen_real_database_keeps_binding_and_preferences(self):
        linked, _ = self.save()
        db = TaskDatabase(self.db.db_path)
        restored = db.get_task(linked.task_id)
        self.assertEqual(restored.to_dict(), linked.to_dict())
        self.assertEqual(PreviewBindingStore(db.db_path).load(restored, now=self.now).identity,
                         self.snap.identity)

    def test_changed_plan_rejected(self):
        modified = self.db.get_task(self.plan.task_id)
        modified.ticket_count = 3
        self.db.save_task(modified)
        with self.assertRaises(ValueError):
            self.save()
        self.assertEqual(self.db.get_task(self.plan.task_id).to_dict(), modified.to_dict())

    def test_deleted_plan_not_recreated(self):
        self.assertTrue(self.db.delete_task(self.plan.task_id))
        with self.assertRaises(ValueError):
            self.save()
        self.assertEqual(self.db.count_tasks(), 0)

    def test_cannot_repeat_conversion(self):
        linked, _ = self.save()
        with self.assertRaises(ValueError):
            self.save()
        self.assertEqual(self.db.get_task(self.plan.task_id).to_dict(), linked.to_dict())
        self.assertEqual(self.db.count_tasks(), 1)

    def test_sidecar_write_failure_rolls_back_task(self):
        with closing(sqlite3.connect(str(self.store.path))) as conn, conn:
            conn.execute("CREATE TABLE preview_bindings (invalid TEXT)")
        with self.assertRaises(sqlite3.OperationalError):
            self.save()
        self.assertEqual(self.db.get_task(self.plan.task_id).to_dict(), self.plan.to_dict())

    def test_staleness_revalidated_after_lock(self):
        clock = Mock(side_effect=[self.now, self.now, self.now+timedelta(seconds=121)])
        with self.assertRaises(ValueError):
            self.save(clock=clock)
        self.assertEqual(self.db.get_task(self.plan.task_id).to_dict(), self.plan.to_dict())

    def test_nonrollback_journal_rejected(self):
        with closing(sqlite3.connect(str(self.db.db_path))) as conn, conn:
            mode = conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            self.assertEqual(mode.lower(), "wal")
        with self.assertRaises(ValueError):
            self.save()
        self.assertEqual(self.db.get_task(self.plan.task_id).status, TaskStatus.PRESALE.value)

    def test_invalid_binding_never_changes_task(self):
        invalid = replace(self.snap, identity=replace(self.snap.identity, session_id="bad"))
        with self.assertRaises(ValueError):
            self.save(snap=invalid)
        self.assertEqual(self.db.get_task(self.plan.task_id).to_dict(), self.plan.to_dict())


if __name__ == "__main__":
    main(verbosity=2)
