"""Local sale-time reminders. No network, browser actions or task mutation."""
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re

from windows.core.task_model import BookingTask, TaskStatus

SALE_REMINDER_VERSION = "1.0.1"
TAIPEI_TIME = timezone(timedelta(hours=8))
SALE_GRACE_SECONDS = 120
ACTIVE_STATUSES = frozenset((
    TaskStatus.PRESALE.value, TaskStatus.PENDING.value, TaskStatus.MONITORING.value,
    TaskStatus.PAUSED.value, TaskStatus.MATCH_FOUND.value,
))
_DATE_TIME = re.compile(
    r"\d{4}[-/]\d{2}[-/]\d{2}[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?"
    r"(?:Z|[+-]\d{2}:\d{2})?"
)


def parse_sale_datetime(value):
    """Blank is unscheduled; an offset-free date/time means Taiwan local time."""
    if not isinstance(value, str):
        raise ValueError("Invalid sale time type")
    value = value.strip()
    if not value:
        return None
    if len(value) > 64 or not _DATE_TIME.fullmatch(value):
        raise ValueError("Invalid sale datetime")
    # Allow the date separators used by calendar widgets, not arbitrary dates.
    value = value.replace("/", "-")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.utcoffset() is None:
        result = result.replace(tzinfo=TAIPEI_TIME)
    return result.astimezone(TAIPEI_TIME)


@dataclass(frozen=True)
class ScheduledSale:
    task_id: str
    label: str
    sale_at: datetime
    sound: bool
    window: bool


@dataclass(frozen=True)
class SaleNotice:
    sale: ScheduledSale
    stage: str


@dataclass(frozen=True)
class SaleReminderReport:
    next_sale: ScheduledSale | None
    scheduled_count: int
    invalid_count: int
    notices: tuple[SaleNotice, ...]


def _safe_label(task):
    label = task.task_name or task.movie_name or "未命名任務"
    # Avoid inserting line breaks or exceptionally long names into a log.
    if not isinstance(label, str):
        return "未命名任務"
    return " ".join(label.split())[:120] or "未命名任務"


class SaleReminder:
    """Deduplicate per task ID, exact normalized sale instant and stage.

    Startup or wake-up publishes only the currently relevant stage. Old
    stages are never replayed. A past sale may alert within the 120-second
    grace window; after that it expires. History is in-memory only.
    """
    def __init__(self):
        self._highest = {}

    def evaluate(self, tasks, *, now):
        if not isinstance(now, datetime) or now.utcoffset() is None:
            raise ValueError("An aware clock is required")
        now = now.astimezone(TAIPEI_TIME)
        tasks = tuple(tasks)
        ids = Counter(t.task_id for t in tasks
                      if isinstance(t, BookingTask)
                      and isinstance(t.task_id, str) and t.task_id)
        valid = []
        invalid = 0
        for task in tasks:
            if (not isinstance(task, BookingTask)
                    or not isinstance(task.task_id, str) or not task.task_id
                    or ids[task.task_id] != 1):
                invalid += 1
                continue
            if not isinstance(task.status, str):
                invalid += 1
                continue
            if task.status not in ACTIVE_STATUSES:
                continue
            try:
                sale_at = parse_sale_datetime(task.sale_datetime)
                if sale_at is None:
                    continue
                settings = task.monitoring
                sound, window = settings.sound_enabled, settings.notification_enabled
                if type(sound) is not bool or type(window) is not bool:
                    raise ValueError("Invalid notification options")
                valid.append(ScheduledSale(task.task_id, _safe_label(task),
                                           sale_at, sound, window))
            except (ValueError, TypeError, AttributeError, OverflowError):
                invalid += 1
        valid.sort(key=lambda s: (s.sale_at, s.task_id))
        future = [s for s in valid if s.sale_at > now]
        notices = []
        for sale in valid:
            remaining = (sale.sale_at - now).total_seconds()
            key = (sale.task_id, sale.sale_at)
            last = self._highest.get(key, -1)
            if remaining < -SALE_GRACE_SECONDS:
                # Do not re-arm an expired sale if the wall clock moves back.
                self._highest[key] = max(last, 3)
                continue
            if remaining > 600:
                continue
            stage = 0 if remaining > 60 else 1 if remaining > 0 else 2
            if stage > last:
                self._highest[key] = stage
                notices.append(SaleNotice(sale, ("TEN_MINUTES", "ONE_MINUTE", "SALE_TIME")[stage]))
        return SaleReminderReport(future[0] if future else None, len(future),
                                  invalid, tuple(notices))
