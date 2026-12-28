from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock

from windows.browser.vieshow_public_seat_preview import PreviewIdentity
from windows.core.public_preview_monitor import PUBLIC_CATALOG_URL
from windows.core.sale_reminder import TAIPEI_TIME
from windows.core.sale_preparation import make_plan, read_plan, SalePreparation, PreparationError
from windows.core.task_model import BookingTask, TaskStatus, Cinema
from windows.storage.database import TaskDatabase
from windows.storage.public_preview_binding import SavedPreviewBinding, PreviewBindingStore


class SalePreparationTests(TestCase):
    def setUp(self):
        self.sale = datetime(2030, 1, 2, 12, tzinfo=TAIPEI_TIME)
        self.now = self.sale - timedelta(minutes=1)
        self.task = BookingTask(task_name="預約", status=TaskStatus.PRESALE.value,
                                sale_datetime="2030-01-02 12:00", ticket_type="愛心票", ticket_count=2)
        self.plan = make_plan(self.task, None, now=self.now)
        self.clock = Mock(return_value=self.now)
        self.reader = Mock(return_value=self.plan)
        self.open = Mock(return_value=True)
        self.closing = Mock(return_value=False)
        self.session = SalePreparation(self.plan, reader=self.reader, clock=self.clock,
                                      opener=self.open, is_closing=self.closing)

    def formal(self):
        self.task.status = TaskStatus.PENDING.value
        self.task.movie_name = "測試電影"
        self.task.preferred_location = "測試影城"
        self.task.movie_date = "2030-01-03"
        self.task.preferred_showtime = "13:00"
        i = PreviewIdentity("19", "123456", self.task.movie_name, self.task.preferred_location,
                            "第3廳", datetime(2030, 1, 3, 13, tzinfo=TAIPEI_TIME))
        return SavedPreviewBinding(self.task.task_id, i,
                                   "https://www.vscinemas.com.tw/vsweb/film/detail.aspx?id=123")

    def arm(self):
        self.assertTrue(self.session.arm(confirmed=True))

    def due(self):
        self.clock.return_value = self.sale

    def test_presale_blank_movie_catalog(self):
        self.assertEqual(self.plan.target_url, PUBLIC_CATALOG_URL)
        self.assertEqual(self.plan.target_kind, "CATALOG")
        self.assertIn("愛心票 × 2", self.plan.preferences)

    def test_formal_exact_film(self):
        b = self.formal()
        p = make_plan(self.task, b, now=self.now)
        self.assertEqual(p.target_url, b.source_url)
        self.assertEqual(p.binding, b)
        self.assertEqual(p.target_kind, "FILM")

    def test_legacy_binding_catalog(self):
        b = replace(self.formal(), source_url="")
        self.assertEqual(make_plan(self.task, b, now=self.now).target_url, PUBLIC_CATALOG_URL)

    def test_transaction_url_never_used(self):
        self.task.booking_url = "https://sales.vscinemas.com.tw/VieShowTicketT2/?consent=yes"
        b = replace(self.formal(), source_url=self.task.booking_url)
        self.assertEqual(make_plan(self.task, b, now=self.now).target_url, PUBLIC_CATALOG_URL)

    def test_timezone(self):
        self.task.sale_datetime = "2030-01-02T04:00:00Z"
        self.assertEqual(make_plan(self.task, None, now=self.now).sale_at, self.sale)

    def test_missing_sale(self):
        self.task.sale_datetime = ""
        with self.assertRaisesRegex(PreparationError, "SALE_TIME_REQUIRED"):
            make_plan(self.task, None, now=self.now)

    def test_invalid_sale(self):
        self.task.sale_datetime = "tomorrow"
        with self.assertRaisesRegex(PreparationError, "INVALID_SALE_TIME"):
            make_plan(self.task, None, now=self.now)

    def test_naive_clock(self):
        with self.assertRaisesRegex(PreparationError, "INVALID_CLOCK"):
            make_plan(self.task, None, now=self.now.replace(tzinfo=None))

    def test_unsupported_provider(self):
        self.task.cinema = Cinema.SHOWTIMES.value
        with self.assertRaisesRegex(PreparationError, "UNSUPPORTED_PROVIDER"):
            make_plan(self.task, None, now=self.now)

    def test_completed(self):
        self.task.status = TaskStatus.COMPLETED.value
        with self.assertRaisesRegex(PreparationError, "TASK_NOT_READY"):
            make_plan(self.task, None, now=self.now)

    def test_wrong_binding(self):
        b = replace(self.formal(), task_id="other")
        with self.assertRaisesRegex(PreparationError, "CONTEXT_CHANGED"):
            make_plan(self.task, b, now=self.now)

    def test_showtime_before_sale(self):
        b = self.formal()
        self.task.sale_datetime = "2030-01-03 14:00"
        with self.assertRaisesRegex(PreparationError, "SCREENING_BEFORE_SALE"):
            make_plan(self.task, b, now=self.now)

    def test_not_armed_no_open(self):
        self.due()
        self.session.tick()
        self.open.assert_not_called()
        self.reader.assert_not_called()

    def test_requires_confirmation(self):
        self.assertFalse(self.session.arm())
        self.assertFalse(self.session.open_now())
        self.open.assert_not_called()

    def test_early_manual_open_does_not_arm(self):
        self.assertTrue(self.session.open_now(confirmed=True))
        self.assertEqual(self.session.state, "READY")
        self.due()
        self.session.tick()
        self.open.assert_called_once_with(PUBLIC_CATALOG_URL)

    def test_armed_manual_disabled(self):
        self.arm()
        self.assertFalse(self.session.open_now(confirmed=True))
        self.open.assert_not_called()

    def test_due_exactly_once(self):
        self.arm()
        self.session.tick()
        self.open.assert_not_called()
        self.due()
        for _ in range(3):
            self.assertEqual(self.session.tick(), "FIRED")
        self.open.assert_called_once_with(PUBLIC_CATALOG_URL)
        self.assertFalse(self.session.arm(confirmed=True))

    def test_cancel(self):
        self.arm()
        self.session.cancel()
        self.due()
        self.assertEqual(self.session.tick(), "CANCELLED")
        self.open.assert_not_called()

    def test_past_not_armed(self):
        self.due()
        self.assertFalse(self.session.arm(confirmed=True))
        self.open.assert_not_called()

    def test_late_missed(self):
        self.arm()
        self.clock.return_value = self.sale + timedelta(seconds=31)
        self.assertEqual(self.session.tick(), "MISSED")
        self.due()
        self.session.tick()
        self.open.assert_not_called()

    def test_late_within_grace(self):
        self.arm()
        self.clock.return_value = self.sale + timedelta(seconds=30)
        self.assertEqual(self.session.tick(), "FIRED")
        self.open.assert_called_once()

    def test_changed_task(self):
        self.arm()
        self.task.ticket_count = 3
        self.reader.return_value = make_plan(self.task, None, now=self.now)
        self.due()
        self.assertEqual(self.session.tick(), "CANCELLED")
        self.open.assert_not_called()

    def test_deleted_task(self):
        self.arm()
        self.reader.side_effect = PreparationError("TASK_REQUIRED")
        self.due()
        self.assertEqual(self.session.tick(), "CANCELLED")
        self.open.assert_not_called()

    def test_binding_added_after_arm(self):
        self.arm()
        b = self.formal()
        self.reader.return_value = make_plan(self.task, b, now=self.now)
        self.due()
        self.assertEqual(self.session.tick(), "CANCELLED")
        self.open.assert_not_called()

    def test_closing(self):
        self.arm()
        self.closing.return_value = True
        self.due()
        self.assertEqual(self.session.tick(), "CANCELLED")
        self.open.assert_not_called()

    def test_failure_no_retry(self):
        self.arm()
        self.due()
        self.open.return_value = False
        for _ in range(3):
            self.assertEqual(self.session.tick(), "FAILED")
        self.open.assert_called_once()

    def test_opener_exception_no_retry(self):
        self.arm()
        self.due()
        self.open.side_effect = OSError
        self.assertEqual(self.session.tick(), "FAILED")
        self.session.tick()
        self.open.assert_called_once()

    def test_reentrant_tick_consumed(self):
        self.arm()
        self.due()
        self.open.side_effect = lambda url: self.session.tick() == "FIRED"
        self.assertEqual(self.session.tick(), "FIRED")
        self.open.assert_called_once()

    def test_clock_after_read_deadline(self):
        self.arm()
        self.due()
        def slow_read(*args, **kwargs):
            self.clock.return_value = self.sale + timedelta(seconds=31)
            return self.plan
        self.reader.side_effect = slow_read
        self.assertEqual(self.session.tick(), "MISSED")
        self.open.assert_not_called()

    def test_clock_moves_back_during_read(self):
        self.arm()
        self.due()
        def slow_read(*args, **kwargs):
            self.clock.return_value = self.now
            return self.plan
        self.reader.side_effect = slow_read
        self.assertEqual(self.session.tick(), "MISSED")
        self.open.assert_not_called()

    def test_readonly_missing_no_creation(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)/"missing.db"
            with self.assertRaisesRegex(PreparationError, "READ_FAILED"):
                read_plan(p, self.task.task_id, now=self.now)
            self.assertFalse(p.exists())

    def test_real_db_and_sidecar_readonly(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)/"tasks.db"
            b = self.formal()
            db = TaskDatabase(p)
            db.save_task(self.task)
            store = PreviewBindingStore(p)
            store.save(b)
            before = p.read_bytes(), store.path.read_bytes()
            plan = read_plan(p, self.task.task_id, now=self.now)
            self.assertEqual(plan.target_url, b.source_url)
            self.assertEqual(before, (p.read_bytes(), store.path.read_bytes()))
            with self.assertRaisesRegex(PreparationError, "TASK_REQUIRED"):
                read_plan(p, "nonexistent", now=self.now)


if __name__ == "__main__":
    main(verbosity=2)
