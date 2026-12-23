"""Qt status-bar reminders from local saved tasks; no browser or booking action."""
from datetime import datetime, timedelta
from math import ceil
from html import escape

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QLabel, QDialog, QVBoxLayout, QPushButton

from windows.core.sale_reminder import SaleReminder, TAIPEI_TIME, parse_sale_datetime
from windows.core.task_model import BookingTask, TaskStatus


_STAGE_LABEL = {
    "TEN_MINUTES": "即將開賣（10 分鐘內）",
    "ONE_MINUTE": "即將開賣（1 分鐘內）",
    "SALE_TIME": "已到設定開賣時間，請自行確認官網",
}


# Version of the GUI controller; alarm timing core is unchanged.
SALE_REMINDER_CONTROLLER_VERSION = "1.0.2"


class SaleReminderTestDialog(QDialog):
    """Visible, non-modal local alarm test. Closing cancels the test only."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("測試開賣提醒")
        self.setModal(False)
        self.resize(420, 240)
        layout = QVBoxLayout(self)
        note = QLabel("本機測試｜不新增任務、不連線影城、不訂票")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.countdown = QLabel("02:00")
        self.countdown.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = self.countdown.font()
        font.setPointSize(34)
        font.setBold(True)
        self.countdown.setFont(font)
        layout.addWidget(self.countdown)
        self.stage = QLabel("準備啟動提醒測試…")
        self.stage.setWordWrap(True)
        layout.addWidget(self.stage)
        self.close_button = QPushButton("取消測試")
        self.close_button.clicked.connect(self.reject)
        layout.addWidget(self.close_button)

    def show_progress(self, seconds, notices):
        minutes, remainder = divmod(max(0, seconds), 60)
        self.countdown.setText(f"{minutes:02}:{remainder:02}")
        if notices:
            self.stage.setText("測試：" + _STAGE_LABEL[notices[-1].stage])

    def show_failed(self):
        self.stage.setText("測試中斷，請查看執行紀錄後重試。")
        self.close_button.setText("關閉")

    def show_completed(self, sale_notice):
        self.countdown.setText("00:00")
        self.stage.setText("測試結束，請確認聲音及視窗提醒。" if sale_notice
                           else "倒數結束，但未取得開賣時間提醒。請重試。")
        self.close_button.setText("關閉")


class SaleReminderController:
    def __init__(self, owner, *, clock=None):
        self.owner = owner
        self.clock = clock or (lambda: datetime.now(TAIPEI_TIME))
        self.scheduler = SaleReminder()
        self._read_failed = False
        self._test_task = None
        self._test_scheduler = SaleReminder()
        self._test_window = None
        self.label = QLabel("開賣提醒：讀取任務中", owner)
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.owner.statusBar().addPermanentWidget(self.label)
        self.timer = QTimer(owner)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()

    def open_test_window(self):
        """The toolbar action always shows a visible window before testing."""
        if getattr(self.owner, "_capture_closing", False):
            raise RuntimeError("Main window is closing")
        if self._test_window is not None and self._test_task is not None:
            self._test_window.showNormal()
            self._test_window.raise_()
            self._test_window.activateWindow()
            return
        if self._test_window is not None:
            self._test_window.close()
        view = SaleReminderTestDialog(self.owner)
        self._test_window = view
        view.finished.connect(lambda _result, current=view: self._test_window_closed(current))
        view.show()
        view.raise_()
        view.activateWindow()
        try:
            # Ensure a prior stopped GUI timer cannot leave the countdown frozen.
            if not self.timer.isActive():
                self.timer.start()
            if self._test_task is not None:
                self._tick_test(self.clock())
            elif not self.start_test():
                raise RuntimeError("Test reminder did not start")
        except Exception:
            view.close()
            raise

    def _test_window_closed(self, view):
        if self._test_window is view:
            self._test_window = None
            if self._test_task is not None:
                self._test_task = None
                self.owner.write_log("Sale reminder test: CANCELLED")
        view.deleteLater()

    def start_test(self):
        if getattr(self.owner, "_capture_closing", False):
            return False
        if self._test_task is not None:
            self.owner.write_log("Sale reminder test: ALREADY_RUNNING")
            return False
        now = self.clock()
        self._test_scheduler = SaleReminder()
        self._test_task = BookingTask(
            task_name="【測試】開賣提醒",
            sale_datetime=(now + timedelta(minutes=2)).isoformat(timespec="seconds"),
            status=TaskStatus.PRESALE.value,
        )
        self.owner.write_log("Sale reminder test: STARTED (2 minutes, local only)")
        # A local test never reads a task database or affects real reminder history.
        self._tick_test(now)
        return True

    def _tick_test(self, now):
        task = self._test_task
        if task is None:
            return
        sale_at = parse_sale_datetime(task.sale_datetime)
        seconds = max(0, ceil((sale_at - now).total_seconds()))
        report = self._test_scheduler.evaluate((task,), now=now)
        view = self._test_window
        if view is not None:
            view.show_progress(seconds, report.notices)
        self._publish_notices(report.notices, status_banner=False, target=view)
        if now >= sale_at:
            sale_notice = any(n.stage == "SALE_TIME" for n in report.notices)
            self._test_task = None
            if view is not None:
                view.show_completed(sale_notice)
            self.owner.write_log("Sale reminder test: " +
                                 ("COMPLETED" if sale_notice else "ENDED_WITHOUT_SALE_NOTICE"))

    def tick(self):
        if getattr(self.owner, "_capture_closing", False):
            return
        try:
            now = self.clock()
        except Exception:
            self.label.setText("開賣提醒：本機時間讀取失敗")
            if not self._read_failed:
                self.owner.write_log("Sale reminder: CLOCK_READ_FAILED")
            self._read_failed = True
            return
        # Keep test failures isolated from formal reminders, and vice versa.
        try:
            self._tick_test(now)
        except Exception as exc:
            self._test_task = None
            self.owner.write_log(f"Sale reminder test: FAILED ({type(exc).__name__})")
            if self._test_window is not None:
                try:
                    self._test_window.show_failed()
                except RuntimeError:
                    self._test_window = None
        if self.owner.database is None:
            self.label.setText("開賣提醒：資料庫未連接")
            return
        try:
            report = self.scheduler.evaluate(self.owner.database.get_all_tasks(), now=now)
        except Exception:
            self.label.setText("開賣提醒：任務讀取失敗")
            if not self._read_failed:
                self.owner.write_log("Sale reminder: LOCAL_READ_FAILED")
            self._read_failed = True
            return
        self._read_failed = False
        if report.next_sale is None:
            message = "開賣提醒：無待開賣任務"
        else:
            sale = report.next_sale
            seconds = max(0, ceil((sale.sale_at-now).total_seconds()))
            hours, remainder = divmod(seconds, 3600)
            minutes, seconds = divmod(remainder, 60)
            message = (f"距下次開賣 {hours:02}:{minutes:02}:{seconds:02}"
                       f"｜共 {report.scheduled_count} 筆")
            self.label.setToolTip(f"<p>{escape(sale.label)}<br>{sale.sale_at:%Y-%m-%d %H:%M:%S} (台灣時間)</p>")
        if report.next_sale is None:
            self.label.setToolTip("")
        if report.invalid_count:
            message += f"｜無效 {report.invalid_count}"
        self.label.setText(message)

        self._publish_notices(report.notices)

    def _publish_notices(self, notices, *, status_banner=True, target=None):
        if not notices:
            return
        for notice in notices:
            sale = notice.sale
            text = f"{_STAGE_LABEL[notice.stage]}：{sale.label}｜{sale.sale_at:%m/%d %H:%M:%S}"
            self.owner.write_log("Sale reminder: " + text)
        first = notices[0]
        banner = f"{_STAGE_LABEL[first.stage]}：{first.sale.label}"
        if len(notices) > 1:
            banner += f"（另有 {len(notices)-1} 筆，詳見執行紀錄）"
        if status_banner:
            self.owner.statusBar().showMessage(banner, 30000)
        # Multiple simultaneous reminders yield one sound and one flash.
        if any(n.sale.sound for n in notices):
            try:
                QApplication.beep()
                self.owner.write_log("Sale reminder sound: REQUESTED")
            except Exception:
                self.owner.write_log("Sale reminder sound: FAILED")
        if any(n.sale.window for n in notices):
            try:
                QApplication.alert(self.owner if target is None else target, 5000)
                self.owner.write_log("Sale reminder window: REQUESTED")
            except Exception:
                self.owner.write_log("Sale reminder window: FAILED")
