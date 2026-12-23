"""Local pre-sale plans. A plan is not a selected screening."""
from copy import deepcopy

from windows.core.task_model import BookingTask, Cinema, TaskStatus
from windows.core.sale_reminder import parse_sale_datetime

PRESALE_VERSION = "1.0.0"
TICKET_TYPES = ("全票", "愛心票")
SEAT_PREFERENCES = ("有位就買", "不限座位", "前排優先", "中間區域優先", "後排優先")


def _text(value):
    if not isinstance(value, str):
        raise ValueError("文字欄位格式錯誤")
    return value.strip()


def build_presale_task(*, cinema, movie="", location="", name="", sale_datetime="",
                       ticket_type="全票", ticket_count=1, seat_preference="有位就買",
                       adjacent=False, sound=True, notification=True, existing=None):
    if cinema not in tuple(c.value for c in Cinema):
        raise ValueError("請選擇影城品牌")
    if ticket_type not in TICKET_TYPES:
        raise ValueError("請選擇票種")
    if type(ticket_count) is not int or not 1 <= ticket_count <= 4:
        raise ValueError("張數必須為 1 至 4")
    if seat_preference not in SEAT_PREFERENCES:
        raise ValueError("請選擇座位偏好")
    if not all(type(v) is bool for v in (adjacent, sound, notification)):
        raise ValueError("通知或座位條件錯誤")
    movie, location, name = map(_text, (movie, location, name))
    sale = parse_sale_datetime(sale_datetime)
    if existing is not None:
        if (not isinstance(existing, BookingTask)
                or existing.status != TaskStatus.PRESALE.value
                or existing.movie_date or existing.preferred_showtime
                or existing.alternative_showtimes or existing.booking_url):
            raise ValueError("此任務不是尚未綁定場次的預約")
        task = deepcopy(existing)
    else:
        task = BookingTask.create(cinema)
    task.cinema = cinema
    task.movie_name = movie
    task.preferred_location = location
    task.task_name = name or f"預約開賣｜{cinema}｜{movie or '電影待公布'}"
    task.sale_datetime = sale.isoformat(timespec="seconds") if sale else ""
    task.ticket_type = ticket_type
    task.ticket_count = ticket_count
    task.seat_preference = seat_preference
    task.monitoring.require_adjacent_seats = adjacent
    task.monitoring.sound_enabled = sound
    task.monitoring.notification_enabled = notification
    task.monitoring.enabled = False
    task.status = TaskStatus.PRESALE.value
    task.touch()
    return task
