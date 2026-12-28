"""Explicit, single-shot local sale preparation. No booking or network polling."""
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
import json
from pathlib import Path
import sqlite3

from windows.core.sale_reminder import ACTIVE_STATUSES, TAIPEI_TIME, parse_sale_datetime
from windows.core.task_model import BookingTask, Cinema
from windows.core.public_preview_monitor import PUBLIC_CATALOG_URL, task_fingerprint, saved_film_detail_url
from windows.storage.public_preview_binding import PreviewBindingStore, SavedPreviewBinding

VERSION = "1.0.0"
LATE_SECONDS = 30


class PreparationError(ValueError):
    pass


def aware_time(now):
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise PreparationError("INVALID_CLOCK")
    return now.astimezone(TAIPEI_TIME)


@dataclass(frozen=True)
class SalePlan:
    task_id: str = field(repr=False)
    fingerprint: str = field(repr=False)
    sale_at: datetime
    target_url: str = field(repr=False)
    binding: SavedPreviewBinding | None = field(repr=False)
    label: str
    preferences: str

    @property
    def target_kind(self):
        return "CATALOG" if self.target_url == PUBLIC_CATALOG_URL else "FILM"


def make_plan(task, binding, *, now):
    now = aware_time(now)
    if not isinstance(task, BookingTask) or not isinstance(task.task_id, str) or not task.task_id:
        raise PreparationError("TASK_REQUIRED")
    if task.cinema != Cinema.VIESHOW.value:
        raise PreparationError("UNSUPPORTED_PROVIDER")
    if task.status not in ACTIVE_STATUSES:
        raise PreparationError("TASK_NOT_READY")
    try:
        sale = parse_sale_datetime(task.sale_datetime)
    except (TypeError, ValueError, OverflowError):
        raise PreparationError("INVALID_SALE_TIME") from None
    if sale is None:
        raise PreparationError("SALE_TIME_REQUIRED")
    target = PUBLIC_CATALOG_URL
    if binding is not None:
        if not isinstance(binding, SavedPreviewBinding):
            raise PreparationError("CONTEXT_CHANGED")
        try:
            policy = binding.policy_for(task, now=now)
        except (TypeError, ValueError, AttributeError, OverflowError):
            raise PreparationError("CONTEXT_CHANGED") from None
        if binding.identity.showtime <= sale:
            raise PreparationError("SCREENING_BEFORE_SALE")
        target = saved_film_detail_url(policy.source_url) or PUBLIC_CATALOG_URL
    label = " ".join(str(task.task_name or task.movie_name or "電影待公布").split())[:160]
    prefs = f"{task.ticket_type} × {task.ticket_count}｜{task.seat_preference}"
    if task.monitoring.require_adjacent_seats:
        prefs += "｜需連號"
    return SalePlan(task.task_id, task_fingerprint(task), sale, target, binding, label, prefs)


def read_plan(db_path, task_id, *, now):
    """Read existing data only; mode=ro prevents creation of missing databases."""
    path = Path(db_path)
    if not path.is_file():
        raise PreparationError("READ_FAILED")
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as conn:
            row = conn.execute("SELECT task_json FROM booking_tasks WHERE task_id=?", (task_id,)).fetchone()
        if row is None:
            raise PreparationError("TASK_REQUIRED")
        task = BookingTask.from_dict(json.loads(row[0]))
        if task.task_id != task_id:
            raise PreparationError("CONTEXT_CHANGED")
        binding = PreviewBindingStore(path).load(task, now=now)
        return make_plan(task, binding, now=now)
    except PreparationError:
        raise
    except Exception:
        raise PreparationError("READ_FAILED") from None


class SalePreparation:
    """One immutable plan per window; consumed before opener, no retries."""
    def __init__(self, plan, *, reader, clock, opener, is_closing=lambda: False):
        self.plan = plan
        self.reader = reader
        self.clock = clock
        self.opener = opener
        self.is_closing = is_closing
        self.state = "READY"
        self.detail = ""
        self._opening = False

    def _now(self):
        return aware_time(self.clock())

    def _validate(self):
        if self.is_closing():
            raise PreparationError("WINDOW_CLOSING")
        current = self.reader(self.plan.task_id, now=self._now())
        if current != self.plan or self.is_closing():
            raise PreparationError("CONTEXT_CHANGED")
        return self._now()

    def _fail(self, error):
        self.state = "CANCELLED"
        self.detail = str(error) if isinstance(error, PreparationError) else "READ_FAILED"
        return False

    def arm(self, *, confirmed=False):
        if confirmed is not True or self.state != "READY" or self._opening:
            return False
        try:
            if self._validate() >= self.plan.sale_at:
                raise PreparationError("SALE_ALREADY_STARTED")
        except Exception as exc:
            return self._fail(exc)
        self.state = "ARMED"
        return True

    def cancel(self):
        if self.state in ("READY", "ARMED"):
            self.state = "CANCELLED"
            self.detail = "USER_CANCELLED"

    def open_now(self, *, confirmed=False):
        if confirmed is not True or self.state != "READY" or self._opening:
            return False
        try:
            self._validate()
        except Exception as exc:
            return self._fail(exc)
        self._opening = True
        try:
            self.detail = "MANUAL_OPEN_SENT" if self.opener(self.plan.target_url) is True else "MANUAL_OPEN_FAILED"
            return self.detail == "MANUAL_OPEN_SENT"
        except Exception:
            self.detail = "MANUAL_OPEN_FAILED"
            return False
        finally:
            self._opening = False

    def tick(self):
        if self.state != "ARMED" or self._opening:
            return self.state
        try:
            if self.is_closing():
                raise PreparationError("WINDOW_CLOSING")
            now = self._now()
            if now < self.plan.sale_at:
                return self.state
            if (now - self.plan.sale_at).total_seconds() > LATE_SECONDS:
                self.state = "MISSED"
                self.detail = "DEADLINE_MISSED"
                return self.state
            now = self._validate()
            if now < self.plan.sale_at or (now - self.plan.sale_at).total_seconds() > LATE_SECONDS:
                self.state = "MISSED"
                self.detail = "DEADLINE_MISSED"
                return self.state
        except Exception as exc:
            self._fail(exc)
            return self.state
        # Consume before calling external opener (including reentrant callbacks).
        self.state = "FIRED"
        try:
            if self.opener(self.plan.target_url) is not True:
                self.state = "FAILED"
        except Exception:
            self.state = "FAILED"
        return self.state
