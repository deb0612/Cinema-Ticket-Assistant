"""One explicit conversion of a VieShow pre-sale plan into an exact screening."""
from copy import deepcopy

from windows.core.presale_plan import TICKET_TYPES, SEAT_PREFERENCES
from windows.core.task_model import BookingTask, Cinema, TaskStatus
from windows.core.public_preview_monitor import (
    draft_from_preview, imported_task_policy, _norm,
)

PRESALE_SCREENING_VERSION = "1.0.0"


def validate_presale_plan(task):
    if (not isinstance(task, BookingTask) or not task.task_id
            or task.status != TaskStatus.PRESALE.value
            or task.cinema != Cinema.VIESHOW.value
            or task.movie_date or task.preferred_showtime
            or task.booking_url or task.alternative_locations
            or task.alternative_showtimes or task.monitoring.enabled is not False):
        raise ValueError("An unbound VieShow pre-sale plan is required")
    if (task.ticket_type not in TICKET_TYPES
            or type(task.ticket_count) is not int
            or not 1 <= task.ticket_count <= 4
            or task.seat_preference not in SEAT_PREFERENCES):
        raise ValueError("Invalid pre-sale preferences")
    if not all(type(v) is bool for v in (
            task.monitoring.require_adjacent_seats,
            task.monitoring.sound_enabled,
            task.monitoring.notification_enabled)):
        raise ValueError("Invalid pre-sale monitoring options")


def prepare_presale_screening(task, snapshot, *, now):
    """Make a separate candidate; do not change the existing task."""
    validate_presale_plan(task)
    seed = draft_from_preview(snapshot, now=now)
    linked = deepcopy(task)
    automatic_name = (f"預約開賣｜{task.cinema}｜"
                      f"{task.movie_name or '電影待公布'}")
    if not task.task_name or task.task_name == automatic_name:
        linked.task_name = seed.task_name
    linked.movie_name = seed.movie_name
    linked.preferred_location = seed.preferred_location
    linked.movie_date = seed.movie_date
    linked.preferred_showtime = seed.preferred_showtime
    linked.status = TaskStatus.PENDING.value
    linked.monitoring.enabled = False
    # Retain task identity, ticket/seat/notification preferences, sale date,
    # creation timestamp, priority and notes. Never save a booking URL.
    imported_task_policy(linked, snapshot, draft_id=task.task_id, now=now)
    return linked


def confirmation_text(plan, linked, identity):
    """Plain text for an explicit user confirmation, including changed hints."""
    mismatch = (
        bool(_norm(plan.movie_name) and _norm(plan.movie_name) != _norm(identity.movie))
        or bool(_norm(plan.preferred_location)
                and _norm(plan.preferred_location) != _norm(identity.cinema))
    )
    parts = [
        f"原預約：{plan.task_name}",
        f"原電影：{plan.movie_name or '尚未公布'}",
        f"原影城：{plan.preferred_location or '未指定'}",
        "",
        "即將連結官網場次：",
        f"電影：{linked.movie_name}",
        f"影城：{linked.preferred_location}｜{identity.hall}",
        f"日期時間：{linked.movie_date} {linked.preferred_showtime}",
        f"場次 ID：{identity.session_id}",
        "",
        f"票種／張數：{linked.ticket_type} × {linked.ticket_count}",
        f"座位偏好：{linked.seat_preference}",
        f"需要連號：{'是' if linked.monitoring.require_adjacent_seats else '否'}",
        f"聲音提醒：{'是' if linked.monitoring.sound_enabled else '否'}",
        f"視窗提醒：{'是' if linked.monitoring.notification_enabled else '否'}",
    ]
    if mismatch:
        parts += ["", "注意：官網電影或影城與原預約不同，確認後以本次場次為準。"]
    parts += ["", "確認後更新原任務，不另外建立任務。不會自動開始監測或訂票。"]
    return "\n".join(parts)
