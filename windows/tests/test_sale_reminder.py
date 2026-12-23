"""Offline local scheduling tests."""
from datetime import datetime, timedelta, timezone
from unittest import TestCase, main

from windows.core.sale_reminder import SaleReminder, parse_sale_datetime, TAIPEI_TIME
from windows.core.task_model import BookingTask, TaskStatus


class TestSaleReminder(TestCase):
    def setUp(self):
        self.sale = datetime(2030, 1, 2, 12, 0, tzinfo=TAIPEI_TIME)
        self.task = BookingTask(task_name="五月天", sale_datetime="2030-01-02 12:00")
        self.engine = SaleReminder()

    def report(self, offset, tasks=None):
        return self.engine.evaluate([self.task] if tasks is None else tasks,
                                    now=self.sale+timedelta(seconds=offset))

    def stages(self, offset, tasks=None):
        return [n.stage for n in self.report(offset,tasks).notices]

    def test_parse_local(self):
        self.assertEqual(parse_sale_datetime("2030-01-02T12:00"), self.sale)
        self.assertEqual(parse_sale_datetime("2030/01/02 12:00:00"), self.sale)

    def test_parse_offset(self):
        self.assertEqual(parse_sale_datetime("2030-01-02T04:00:00Z"), self.sale)
        self.assertEqual(parse_sale_datetime("2030-01-02T12:00:00+08:00"), self.sale)

    def test_invalid_formats(self):
        for value in (None, "2030-01-02", "2030-99-02 12:00", "bad", "12:00", "2030-01-02 25:00"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_sale_datetime(value)

    def test_empty_unscheduled(self):
        self.task.sale_datetime = ""
        report = self.report(0)
        self.assertEqual((report.next_sale, report.invalid_count, report.notices), (None,0,()))

    def test_countdown_before_reminder(self):
        r = self.report(-601)
        self.assertEqual(r.notices, ())
        self.assertEqual(r.next_sale.sale_at, self.sale)
        self.assertEqual(r.scheduled_count,1)

    def test_all_three_stages_once(self):
        self.assertEqual(self.stages(-600), ["TEN_MINUTES"])
        self.assertEqual(self.stages(-599), [])
        self.assertEqual(self.stages(-60), ["ONE_MINUTE"])
        self.assertEqual(self.stages(-1), [])
        self.assertEqual(self.stages(0), ["SALE_TIME"])
        self.assertEqual(self.stages(1), [])

    def test_startup_within_one_minute(self):
        self.assertEqual(self.stages(-45), ["ONE_MINUTE"])
        self.assertEqual(self.stages(-44), [])

    def test_no_catchup_after_sleep(self):
        self.assertEqual(self.stages(-601), [])
        self.assertEqual(self.stages(25), ["SALE_TIME"])

    def test_grace_boundary(self):
        self.assertEqual(self.stages(120), ["SALE_TIME"])

    def test_expired_no_alert(self):
        self.assertEqual(self.stages(121), [])
        self.assertEqual(self.stages(122), [])
        self.assertIsNone(self.report(123).next_sale)

    def test_clock_rollback_does_not_rearm(self):
        self.assertEqual(self.stages(-59), ["ONE_MINUTE"])
        self.assertEqual(self.stages(-300), [])
        self.assertEqual(self.stages(-30), [])
        self.assertEqual(self.stages(0), ["SALE_TIME"])
        self.assertEqual(self.stages(-1), [])

    def test_edited_sale_time_rearms(self):
        self.assertEqual(self.stages(-60), ["ONE_MINUTE"])
        self.task.sale_datetime = "2030-01-02 12:10"
        self.assertEqual(self.stages(1), ["TEN_MINUTES"])

    def test_unrelated_edit_does_not_rearm(self):
        self.assertEqual(self.stages(-60), ["ONE_MINUTE"])
        self.task.task_name = "已修改"
        self.assertEqual(self.stages(-59), [])

    def test_same_instant_different_encoding_does_not_rearm(self):
        self.assertEqual(self.stages(-60), ["ONE_MINUTE"])
        self.task.sale_datetime = "2030-01-02T04:00:00Z"
        self.assertEqual(self.stages(-59), [])

    def test_multiple_tasks_sorted(self):
        other = BookingTask(task_name="另一部", sale_datetime="2030-01-02 12:01")
        report = self.report(-30,[other,self.task])
        self.assertEqual([n.sale.task_id for n in report.notices], [self.task.task_id,other.task_id])
        self.assertEqual(report.next_sale.task_id,self.task.task_id)
        self.assertEqual(report.scheduled_count,2)

    def test_deleted_task_no_notification(self):
        self.assertEqual(self.stages(-601), [])
        self.assertEqual(self.stages(0,[]), [])

    def test_inactive_tasks_skipped(self):
        for status in (TaskStatus.COMPLETED,TaskStatus.STOPPED,TaskStatus.EXPIRED,TaskStatus.ERROR):
            self.task.status = status.value
            self.assertEqual(self.stages(0), [])

    def test_disabled_channels_preserve_visible_reminder(self):
        self.task.monitoring.sound_enabled = False
        self.task.monitoring.notification_enabled = False
        notices = self.report(0).notices
        self.assertEqual(len(notices),1)
        self.assertFalse(notices[0].sale.sound)
        self.assertFalse(notices[0].sale.window)

    def test_duplicate_id_rejected(self):
        r = self.report(0,[self.task,self.task])
        self.assertEqual((r.invalid_count,r.notices),(2,()))

    def test_invalid_task_does_not_block_valid(self):
        bad = BookingTask(sale_datetime="invalid")
        r = self.report(0,[bad,self.task])
        self.assertEqual(r.invalid_count,1)
        self.assertEqual(len(r.notices),1)

    def test_naive_clock_rejected(self):
        with self.assertRaises(ValueError):
            self.engine.evaluate([self.task],now=self.sale.replace(tzinfo=None))

    def test_read_only(self):
        before = self.task.to_dict()
        self.report(0)
        self.assertEqual(self.task.to_dict(),before)

    def test_reminder_is_not_automatic_monitoring(self):
        self.task.monitoring.enabled = False
        self.assertEqual(self.stages(0),["SALE_TIME"])
        self.assertFalse(self.task.monitoring.enabled)
        self.assertEqual(self.task.status,TaskStatus.PENDING.value)


if __name__ == "__main__":
    main(verbosity=2)
