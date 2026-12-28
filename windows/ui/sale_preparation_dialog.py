"""Modeless one-task launch preparation with an explicit arm button."""
from datetime import datetime
from math import ceil
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout, QHBoxLayout, QMessageBox

from windows.core.sale_reminder import TAIPEI_TIME
from windows.core.sale_preparation import SalePreparation, PreparationError, read_plan

GUI_VERSION = "1.0.0"
ERRORS = {
    "TASK_REQUIRED": "請先選擇購票或預約任務。",
    "UNSUPPORTED_PROVIDER": "此功能目前僅支援威秀影城。",
    "TASK_NOT_READY": "此任務狀態不支援開賣準備。",
    "SALE_TIME_REQUIRED": "請先在任務設定開賣日期及時間。",
    "INVALID_SALE_TIME": "開賣日期及時間格式不正確。",
    "SCREENING_BEFORE_SALE": "開賣時間不早於已連結場次。",
    "READ_FAILED": "無法讀取任務資料，請重新開啟。",
    "CONTEXT_CHANGED": "任務或場次已變更，請關閉後重新確認。",
    "SALE_ALREADY_STARTED": "開賣時間已到或已過，請手動開啟官網。",
    "WINDOW_CLOSING": "程式正在關閉。",
    "INVALID_CLOCK": "無法確認系統時間。",
    "USER_CANCELLED": "已取消。",
}


def _clock():
    return datetime.now(TAIPEI_TIME)


class SalePreparationDialog(QDialog):
    def __init__(self, owner, session):
        super().__init__(owner)
        self.owner = owner
        self.session = session
        self.setWindowTitle("威秀｜開賣準備")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.resize(560, 270)
        layout = QVBoxLayout(self)
        self.info = QLabel(self)
        self.info.setTextFormat(Qt.TextFormat.PlainText)
        self.info.setWordWrap(True)
        p = session.plan
        target = "已連結的官方電影頁" if p.target_kind == "FILM" else "威秀官方電影清單"
        self.info.setText(f"{p.label}\n{p.preferences}\n開賣：{p.sale_at:%Y-%m-%d %H:%M:%S}（台灣時間）\n開啟目標：{target}")
        layout.addWidget(self.info)
        self.countdown = QLabel(self)
        self.countdown.setTextFormat(Qt.TextFormat.PlainText)
        self.countdown.setStyleSheet("font-size: 24px; font-weight: bold;")
        layout.addWidget(self.countdown)
        self.status = QLabel(self)
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        note = QLabel("可先手動開啟官網準備。啟用後須保持程式及此視窗開啟；可最小化。時間到只開啟一次，排隊、選場次、購票均由你操作。")
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QHBoxLayout()
        self.now_button = QPushButton("現在開啟官網")
        self.arm_button = QPushButton("啟用定時開啟")
        self.cancel_button = QPushButton("取消定時開啟")
        self.close_button = QPushButton("關閉")
        for b in (self.now_button, self.arm_button, self.cancel_button, self.close_button):
            b.setAutoDefault(False)
            buttons.addWidget(b)
        layout.addLayout(buttons)
        self.now_button.clicked.connect(self._open_now)
        self.arm_button.clicked.connect(self._arm)
        self.cancel_button.clicked.connect(self._cancel)
        self.close_button.clicked.connect(self.close)
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self._render()

    def _log(self):
        self.owner.write_log("Sale preparation: " + self.session.state)

    def _open_now(self):
        self.session.open_now(confirmed=True)
        self._render()

    def _arm(self):
        self.session.arm(confirmed=True)
        self._log()
        self._render()

    def _cancel(self):
        self.session.cancel()
        self._log()
        self._render()

    def _tick(self):
        before = self.session.state
        self.session.tick()
        if before != self.session.state:
            self._log()
        self._render()

    def _render(self):
        s = self.session
        try:
            n = max(0, ceil((s.plan.sale_at - s.clock()).total_seconds()))
            self.countdown.setText(f"距開賣 {n // 86400} 天 {n // 3600 % 24:02d}:{n // 60 % 60:02d}:{n % 60:02d}")
        except Exception:
            n = 0
            self.countdown.setText("時間無法確認")
        status = {
            "READY": "尚未啟用。請確認時間及目標後點擊啟用。",
            "ARMED": "已啟用；開賣時間到將請求系統預設瀏覽器開啟。",
            "FIRED": "已送出開啟請求。請至瀏覽器確認官網是否載入。",
            "FAILED": "瀏覽器開啟請求失敗；不自動重試。",
            "MISSED": "已超過容許延遲，不會補開官網。",
            "CANCELLED": ERRORS.get(s.detail, "已取消，請重新開啟準備視窗。"),
        }[s.state]
        if s.state == "READY":
            if s.detail == "MANUAL_OPEN_SENT":
                status = "已送出手動開啟請求；尚未啟用定時開啟。"
            elif s.detail == "MANUAL_OPEN_FAILED":
                status = "手動開啟請求失敗；尚未啟用定時開啟。"
        self.status.setText(status)
        self.now_button.setEnabled(s.state == "READY")
        self.arm_button.setEnabled(s.state == "READY" and n > 0)
        self.cancel_button.setEnabled(s.state == "ARMED")

    def done(self, result):
        self.timer.stop()
        self.session.cancel()
        super().done(result)

    def closeEvent(self, event):
        self.timer.stop()
        self.session.cancel()
        super().closeEvent(event)


def open_sale_preparation(owner, *_):
    existing = getattr(owner, "_sale_preparation_dialog", None)
    if existing is not None:
        existing.showNormal()
        existing.raise_()
        existing.activateWindow()
        return
    try:
        db = owner.database
        selected = owner.selected_task_id()
        if getattr(owner, "_capture_closing", True):
            raise PreparationError("WINDOW_CLOSING")
        if db is None or not selected:
            raise PreparationError("TASK_REQUIRED")
        path = Path(db.db_path).resolve()
        plan = read_plan(path, selected, now=_clock())
        def is_closing():
            return (getattr(owner, "_capture_closing", True)
                    or owner.database is not db or Path(db.db_path).resolve() != path)
        session = SalePreparation(plan, reader=lambda tid, now: read_plan(path, tid, now=now),
                                  clock=_clock, opener=lambda url: QDesktopServices.openUrl(QUrl(url)),
                                  is_closing=is_closing)
        dialog = SalePreparationDialog(owner, session)
        owner._sale_preparation_dialog = dialog
        dialog.destroyed.connect(lambda *_: setattr(owner, "_sale_preparation_dialog", None))
        dialog.show()
    except Exception as exc:
        owner.write_log("Sale preparation: OPEN_FAILED")
        QMessageBox.warning(owner, "開賣準備", ERRORS.get(str(exc), "無法開啟準備視窗，請確認任務及開賣時間。"))
