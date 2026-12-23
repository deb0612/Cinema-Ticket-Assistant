from datetime import datetime
from unittest import TestCase, main
from windows.core.presale_plan import build_presale_task
from windows.core.task_model import BookingTask, TaskStatus
from windows.core.sale_reminder import SaleReminder, TAIPEI_TIME
from windows.core.public_preview_monitor import PreviewPolicy


class PresalePlanTests(TestCase):
    def create(self, **kwargs):
        return build_presale_task(**dict({"cinema": "威秀影城"}, **kwargs))

    def test_unknown_movie_and_time(self):
        task = self.create()
        self.assertEqual(task.status, TaskStatus.PRESALE.value)
        self.assertIn("電影待公布", task.task_name)
        self.assertFalse(task.movie_name or task.movie_date or task.preferred_showtime
                         or task.sale_datetime or task.booking_url or task.monitoring.enabled)

    def test_known_preferences_and_time(self):
        task = self.create(movie="五月天", location="新店", ticket_type="愛心票",
                           ticket_count=2, seat_preference="中間區域優先", adjacent=True,
                           sale_datetime="2030-01-02 12:00")
        self.assertEqual(task.movie_name, "五月天")
        self.assertEqual(task.preferred_location, "新店")
        self.assertEqual(task.ticket_type, "愛心票")
        self.assertEqual(task.ticket_count, 2)
        self.assertTrue(task.monitoring.require_adjacent_seats)
        self.assertEqual(task.sale_datetime, "2030-01-02T12:00:00+08:00")

    def test_unknown_provider(self):
        with self.assertRaises(ValueError):
            self.create(cinema="unknown")

    def test_showtime_provider(self):
        self.assertEqual(self.create(cinema="秀泰影城").cinema, "秀泰影城")

    def test_invalid_ticket_options(self):
        for options in ({"ticket_count": 0}, {"ticket_count": True},
                        {"ticket_count": 5}, {"ticket_type": "未知"},
                        {"seat_preference": "未知"}, {"sound": "yes"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.create(**options)

    def test_invalid_sale_date(self):
        with self.assertRaises(ValueError):
            self.create(sale_datetime="2030-02-30 12:00")

    def test_roundtrip_model(self):
        original = self.create(ticket_count=2)
        self.assertEqual(BookingTask.from_dict(original.to_dict()).to_dict(),
                         original.to_dict())

    def test_edit_preserves_identity(self):
        original = self.create()
        before = original.to_dict()
        edited = self.create(existing=original, movie="五月天")
        self.assertEqual(original.to_dict(), before)
        self.assertEqual(edited.task_id, original.task_id)
        self.assertEqual(edited.created_at, original.created_at)
        self.assertEqual(edited.status, original.status)
        self.assertEqual(edited.movie_name, "五月天")

    def test_refuse_formal_task_edit(self):
        with self.assertRaises(ValueError):
            self.create(existing=BookingTask())

    def test_refuse_bound_presale_edit(self):
        task = self.create()
        task.movie_date = "2030-01-01"
        with self.assertRaises(ValueError):
            self.create(existing=task)

    def test_preview_rejected_even_with_fields(self):
        task = self.create()
        task.movie_name, task.preferred_location = "Movie", "Cinema"
        task.movie_date, task.preferred_showtime = "2030-01-02", "12:00"
        with self.assertRaisesRegex(ValueError, "Pre-sale"):
            PreviewPolicy.from_task(task)

    def test_presale_reminder(self):
        task = self.create(sale_datetime="2030-01-02 12:00")
        result = SaleReminder().evaluate([task], now=datetime(2030,1,2,11,59,tzinfo=TAIPEI_TIME))
        self.assertEqual(result.notices[0].stage, "ONE_MINUTE")

    def test_unscheduled_presale_no_notice(self):
        result = SaleReminder().evaluate([self.create()], now=datetime.now(TAIPEI_TIME))
        self.assertFalse(result.notices)
        self.assertEqual(result.invalid_count, 0)


if __name__ == "__main__":
    main(verbosity=2)
