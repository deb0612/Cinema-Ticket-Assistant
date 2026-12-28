"""Qt-neutral, explicit click-to-official-film handoff for the main window."""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from html import escape

from windows.browser.vieshow_public_seat_preview import TAIPEI
from windows.core.official_booking_handoff import (
    HandoffRejected, prepare_booking_handoff, confirmed_film_url,
)
from windows.core.task_model import BookingTask, Cinema, TaskStatus
from windows.storage.public_preview_binding import PreviewBindingStore

HANDOFF_GUI_VERSION = "1.0.0"
_MESSAGES = {
    "WINDOW_CLOSING": "程式正在關閉。",
    "TASK_REQUIRED": "請選擇已連結場次的購票任務。",
    "UNSUPPORTED_PROVIDER": "目前快速入口僅支援威秀影城。",
    "PRESALE_REQUIRED": "請先使用「連結預約場次」。",
    "TASK_NOT_READY": "此任務目前無法使用快速入口。",
    "SCREENING_REQUIRED": "尚無有效場次連結；請先從場次新增任務或重新確認場次。",
    "SCREENING_CHANGED_OR_EXPIRED": "場次已變更或過期；請重新確認場次。",
    "FILM_SOURCE_REQUIRED": "舊任務尚無官方電影網址；請從公開座位監測重新選擇原場次。",
    "INVALID_PREFERENCES": "請確認票種、張數與座位偏好。",
    "INVALID_TASK": "任務資料不完整。",
    "INVALID_CLOCK": "無法確認目前時間。",
    "READ_FAILED": "無法讀取任務或場次連結。",
    "CONTEXT_CHANGED": "任務或場次已變更；請重新確認後再按一次。",
}
_HINT = "在系統預設瀏覽器開啟官方電影頁。請在官網選擇指定場次，不會自動訂票。"


@dataclass(frozen=True)
class HandoffViewState:
    enabled: bool
    text: str
    tooltip: str


class BookingHandoffController:
    """Read the saved task/binding and open only a validated official film URL."""

    def __init__(self, *, database, selected_id, closing, publish, open_url, log,
                 clock=None, store_factory=PreviewBindingStore):
        self._database = database
        self._selected_id = selected_id
        self._closing = closing
        self._publish = publish
        self._open_url = open_url
        self._log = log
        self._clock = clock or (lambda: datetime.now(TAIPEI))
        self._store_factory = store_factory
        self._plan = None
        self._plan_db = None
        self._opening = False

    def _read(self):
        if self._closing():
            raise HandoffRejected("WINDOW_CLOSING")
        db = self._database()
        selected = self._selected_id()
        if db is None or not selected:
            raise HandoffRejected("TASK_REQUIRED")
        # Do not let the ordinary task reader create a missing database.
        if not Path(db.db_path).is_file():
            raise HandoffRejected("READ_FAILED")
        task = db.get_task(selected)
        if not isinstance(task, BookingTask) or task.task_id != selected:
            raise HandoffRejected("TASK_REQUIRED")
        if task.cinema != Cinema.VIESHOW.value:
            raise HandoffRejected("UNSUPPORTED_PROVIDER")
        if task.status == TaskStatus.PRESALE.value:
            raise HandoffRejected("PRESALE_REQUIRED")
        now = self._clock()
        binding = self._store_factory(db.db_path).load(task, now=now)
        plan = prepare_booking_handoff(task, binding, now=self._clock())
        if (self._closing() or self._database() is not db
                or self._selected_id() != selected):
            raise HandoffRejected("CONTEXT_CHANGED")
        return db, task, binding, plan

    def _disabled(self, reason):
        self._plan = self._plan_db = None
        msg = _MESSAGES.get(reason, _MESSAGES["READ_FAILED"])
        self._publish(HandoffViewState(False, msg, msg))

    def _ready(self, plan, extra=""):
        i = plan.identity
        line = f"{i.hall}｜{i.showtime:%Y-%m-%d %H:%M}"
        preferences = f"{plan.ticket_type} × {plan.ticket_count}｜{plan.seat_preference}"
        if plan.require_adjacent:
            preferences += "｜需連號"
        tooltip = "<qt>" + escape(f"{i.movie}\n{i.cinema}｜{line}\n{preferences}\n{_HINT}").replace("\n", "<br>") + "</qt>"
        text = f"{line}\n{preferences}\n請於官網選擇此場次。"
        if extra:
            text += "\n" + extra
        self._publish(HandoffViewState(True, text, tooltip))

    def refresh(self, *_):
        """Refresh the action state; never navigate on selection or refresh."""
        try:
            db, _, _, plan = self._read()
        except HandoffRejected as exc:
            self._disabled(exc.reason)
            return False
        except Exception:
            self._disabled("READ_FAILED")
            return False
        self._plan_db, self._plan = db, plan
        self._ready(plan)
        return True

    def open_from_click(self, *_):
        """Called by the user-facing button only. Re-read and revalidate."""
        if self._opening or self._plan is None:
            return False
        expected, expected_db = self._plan, self._plan_db
        self._opening = True
        try:
            try:
                db, task, binding, current = self._read()
                if db is not expected_db or current != expected:
                    raise HandoffRejected("CONTEXT_CHANGED")
                url = confirmed_film_url(
                    expected, task, binding, now=self._clock(), user_confirmed=True)
                if (self._closing() or self._database() is not db
                        or self._selected_id() != current.task_id):
                    raise HandoffRejected("CONTEXT_CHANGED")
            except HandoffRejected as exc:
                self._disabled(exc.reason)
                self._log("Official handoff: REJECTED")
                # A changed but still valid task may be explicitly retried;
                # do not open the new target on the old click.
                if exc.reason == "CONTEXT_CHANGED" and self.refresh():
                    self._ready(self._plan, _MESSAGES["CONTEXT_CHANGED"])
                return False
            except Exception:
                self._disabled("READ_FAILED")
                self._log("Official handoff: READ_FAILED")
                return False
            try:
                opened = self._open_url(url) is True
            except Exception:
                opened = False
            if opened:
                self._log("Official handoff: BROWSER_OPEN_REQUESTED")
                message = "已請求開啟系統瀏覽器。"
            else:
                self._log("Official handoff: BROWSER_OPEN_FAILED")
                message = "無法開啟系統瀏覽器，請重試。"
            # Never overwrite a newer selection's status if the desktop
            # service happens to dispatch pending GUI events.
            if self._plan is expected and self._plan_db is expected_db:
                self._ready(expected, message)
            return opened
        finally:
            self._opening = False


def install_booking_handoff(window, button, label, *, opener, clock=None):
    """Connect one explicit button to the controller; no Qt/browser I/O here."""
    def publish(state):
        button.setEnabled(state.enabled)
        button.setToolTip(state.tooltip)
        label.setText(state.text)

    controller = BookingHandoffController(
        database=lambda: getattr(window, "database", None),
        selected_id=window.selected_task_id,
        closing=lambda: getattr(window, "_capture_closing", False),
        publish=publish, open_url=opener, log=window.write_log, clock=clock,
    )
    window._booking_handoff_controller = controller
    button.clicked.connect(controller.open_from_click)
    controller.refresh()
    return controller


def refresh_booking_handoff(window):
    """Optional refresh hook, safe for old mock windows and closing widgets."""
    controller = getattr(window, "_booking_handoff_controller", None)
    if controller is not None:
        try:
            controller.refresh()
        except Exception:
            # Never disrupt existing save, task-list, or monitoring callbacks.
            controller._plan = controller._plan_db = None
