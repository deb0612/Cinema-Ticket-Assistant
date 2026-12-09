from copy import deepcopy
from datetime import datetime
from urllib.parse import urlsplit
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QFormLayout,
    QTabWidget,
    QWidget,
    QLabel,
    QLineEdit,
    QComboBox,
    QSpinBox,
    QCheckBox,
    QPlainTextEdit,
    QDialogButtonBox,
    QMessageBox
)

from windows.core.task_model import (
    BookingTask,
    Cinema,
    TaskPriority,
    BonusPriority
)


DIALOG_VERSION = "1.0.0"


class TaskDialog(QDialog):

    def __init__(self, task=None, parent=None):

        super().__init__(parent)

        self.is_edit_mode = task is not None

        self.task = (
            deepcopy(task)
            if task is not None
            else BookingTask.create()
        )

        self.setWindowTitle(
            "編輯購票任務"
            if self.is_edit_mode
            else "新增購票任務"
        )

        self.resize(720, 650)
        self.setMinimumSize(600, 560)

        self.create_ui()
        self.load_task()

        self.cinema.currentTextChanged.connect(
            self.on_cinema_changed
        )

    def create_ui(self):

        layout = QVBoxLayout(self)

        title = QLabel(
            "編輯購票任務"
            if self.is_edit_mode
            else "新增購票任務"
        )

        title.setStyleSheet(
            "font-size: 22px; font-weight: bold;"
        )

        layout.addWidget(title)

        description = QLabel(
            "設定電影、影城、購票條件及座位監測偏好"
        )

        layout.addWidget(description)

        self.tabs = QTabWidget()

        self.tabs.addTab(
            self.create_basic_tab(),
            "基本資訊"
        )

        self.tabs.addTab(
            self.create_ticket_tab(),
            "購票設定"
        )

        self.tabs.addTab(
            self.create_bonus_tab(),
            "候補與特典"
        )

        self.tabs.addTab(
            self.create_monitor_tab(),
            "監測設定"
        )

        layout.addWidget(self.tabs)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )

        self.buttons.button(
            QDialogButtonBox.StandardButton.Save
        ).setText("儲存任務")

        self.buttons.button(
            QDialogButtonBox.StandardButton.Cancel
        ).setText("取消")

        self.buttons.button(
            QDialogButtonBox.StandardButton.Save
        ).setEnabled(True)

        self.buttons.accepted.connect(
            self.save_task
        )

        self.buttons.rejected.connect(self.reject)

        layout.addWidget(self.buttons)

    def create_basic_tab(self):

        page = QWidget()
        form = QFormLayout(page)

        self.task_name = QLineEdit()
        self.task_name.setPlaceholderText(
            "例如：電影首映特典購票"
        )

        self.movie_name = QLineEdit()
        self.movie_name.setPlaceholderText(
            "輸入電影名稱"
        )

        self.cinema = QComboBox()

        self.cinema.addItems([
            Cinema.VIESHOW.value,
            Cinema.SHOWTIMES.value
        ])

        self.preferred_location = QLineEdit()
        self.preferred_location.setPlaceholderText(
            "例如：台中大遠百威秀"
        )

        self.movie_date = QLineEdit()
        self.movie_date.setPlaceholderText(
            "YYYY-MM-DD"
        )

        self.preferred_showtime = QLineEdit()
        self.preferred_showtime.setPlaceholderText(
            "HH:MM"
        )

        self.sale_datetime = QLineEdit()
        self.sale_datetime.setPlaceholderText(
            "YYYY-MM-DD HH:MM"
        )

        self.booking_url = QLineEdit()
        self.booking_url.setPlaceholderText(
            "https://..."
        )

        form.addRow("任務名稱", self.task_name)
        form.addRow("電影名稱", self.movie_name)
        form.addRow("影城品牌", self.cinema)
        form.addRow("優先影城", self.preferred_location)
        form.addRow("電影日期", self.movie_date)
        form.addRow("優先場次", self.preferred_showtime)
        form.addRow("開賣日期及時間", self.sale_datetime)
        form.addRow("訂票網址", self.booking_url)

        return page

    def create_ticket_tab(self):

        page = QWidget()
        form = QFormLayout(page)

        self.ticket_type = QComboBox()
        self.ticket_type.setEditable(True)

        self.ticket_type.addItems([
            "全票",
            "愛心票",
            "學生票",
            "敬老票",
            "其他"
        ])

        self.ticket_count = QSpinBox()
        self.ticket_count.setRange(1, 6)
        self.ticket_count.setSuffix(" 張")

        self.require_adjacent = QCheckBox(
            "要求相鄰座位"
        )

        self.seat_preference = QComboBox()
        self.seat_preference.setEditable(True)

        self.seat_preference.addItems([
            "有位就買",
            "中間區域優先",
            "後排優先",
            "前排優先",
            "走道旁優先",
            "不限座位"
        ])

        form.addRow("票種", self.ticket_type)
        form.addRow("購票張數", self.ticket_count)
        form.addRow("座位要求", self.require_adjacent)
        form.addRow("座位偏好", self.seat_preference)

        return page

    def create_bonus_tab(self):

        page = QWidget()
        form = QFormLayout(page)

        self.alternative_locations = QPlainTextEdit()
        self.alternative_locations.setPlaceholderText(
            "每行輸入一間候補影城"
        )

        self.alternative_locations.setMaximumHeight(90)

        self.alternative_showtimes = QPlainTextEdit()
        self.alternative_showtimes.setPlaceholderText(
            "每行輸入一個候補場次"
        )

        self.alternative_showtimes.setMaximumHeight(90)

        self.bonus_priority = QComboBox()

        self.bonus_priority.addItems([
            item.value for item in BonusPriority
        ])

        self.bonus_notes = QPlainTextEdit()

        self.bonus_notes.setPlaceholderText(
            "例如：首週 A3 海報、角色特典"
        )

        self.bonus_notes.setMaximumHeight(100)

        self.priority = QComboBox()

        self.priority.addItems([
            item.value for item in TaskPriority
        ])

        form.addRow(
            "候補影城",
            self.alternative_locations
        )

        form.addRow(
            "候補場次",
            self.alternative_showtimes
        )

        form.addRow(
            "特典優先程度",
            self.bonus_priority
        )

        form.addRow("特典備註", self.bonus_notes)
        form.addRow("任務優先程度", self.priority)

        return page

    def create_monitor_tab(self):

        page = QWidget()
        form = QFormLayout(page)

        self.monitor_enabled = QCheckBox(
            "啟用座位監測"
        )

        self.interval = QComboBox()

        for seconds in [60, 120, 180, 300]:

            self.interval.addItem(
                f"{seconds} 秒",
                seconds
            )

        self.duration = QSpinBox()
        self.duration.setRange(1, 24)
        self.duration.setSuffix(" 小時")

        self.sound_enabled = QCheckBox(
            "聲音提醒"
        )

        self.notification_enabled = QCheckBox(
            "Windows 桌面通知"
        )

        self.stop_on_match = QCheckBox(
            "找到符合條件的座位後停止監測"
        )

        self.pause_on_rate_limit = QCheckBox(
            "遇到網站頻率限制時暫停"
        )

        self.pause_on_rate_limit.setChecked(True)
        self.pause_on_rate_limit.setEnabled(False)

        self.pause_on_captcha = QCheckBox(
            "遇到 CAPTCHA 時暫停"
        )

        self.pause_on_captcha.setChecked(True)
        self.pause_on_captcha.setEnabled(False)

        self.stop_after_purchase = QCheckBox(
            "完成購票後停止監測"
        )

        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText(
            "輸入其他注意事項"
        )

        self.notes.setMaximumHeight(90)

        form.addRow("監測功能", self.monitor_enabled)
        form.addRow("監測間隔", self.interval)
        form.addRow("監測期限", self.duration)

        form.addRow(self.sound_enabled)
        form.addRow(self.notification_enabled)
        form.addRow(self.stop_on_match)
        form.addRow(self.pause_on_rate_limit)
        form.addRow(self.pause_on_captcha)
        form.addRow(self.stop_after_purchase)

        form.addRow("其他備註", self.notes)

        return page

    def load_task(self):

        task = self.task
        monitor = task.monitoring

        self.task_name.setText(task.task_name)
        self.movie_name.setText(task.movie_name)
        self.cinema.setCurrentText(task.cinema)

        self.preferred_location.setText(
            task.preferred_location
        )

        self.movie_date.setText(task.movie_date)

        self.preferred_showtime.setText(
            task.preferred_showtime
        )

        self.sale_datetime.setText(
            task.sale_datetime
        )

        self.booking_url.setText(task.booking_url)

        self.ticket_type.setCurrentText(
            task.ticket_type
        )

        self.ticket_count.setValue(task.ticket_count)

        self.require_adjacent.setChecked(
            monitor.require_adjacent_seats
        )

        self.seat_preference.setCurrentText(
            task.seat_preference
        )

        self.alternative_locations.setPlainText(
            "\n".join(task.alternative_locations)
        )

        self.alternative_showtimes.setPlainText(
            "\n".join(task.alternative_showtimes)
        )

        self.bonus_priority.setCurrentText(
            task.bonus_priority
        )

        self.bonus_notes.setPlainText(
            task.bonus_notes
        )

        self.priority.setCurrentText(task.priority)

        self.monitor_enabled.setChecked(
            monitor.enabled
        )

        index = self.interval.findData(
            monitor.interval_seconds
        )

        if index >= 0:
            self.interval.setCurrentIndex(index)

        self.duration.setValue(
            monitor.duration_hours
        )

        self.sound_enabled.setChecked(
            monitor.sound_enabled
        )

        self.notification_enabled.setChecked(
            monitor.notification_enabled
        )

        self.stop_on_match.setChecked(
            monitor.stop_on_match
        )

        self.stop_after_purchase.setChecked(
            monitor.stop_after_purchase
        )

        self.notes.setPlainText(task.notes)

    def on_cinema_changed(self, cinema):

        defaults = BookingTask.create(cinema)

        self.ticket_type.setCurrentText(
            defaults.ticket_type
        )

        self.ticket_count.setValue(
            defaults.ticket_count
        )

        self.require_adjacent.setChecked(
            defaults.monitoring.require_adjacent_seats
        )

        self.seat_preference.setCurrentText(
            defaults.seat_preference
        )

    @staticmethod
    def valid_datetime(value, pattern, date_format):

        if not re.fullmatch(pattern, value):
            return False

        try:
            datetime.strptime(value, date_format)
            return True

        except ValueError:
            return False

    @staticmethod
    def valid_booking_url(value):

        if any(c.isspace() for c in value):
            return False

        try:
            parsed = urlsplit(value)

            return (
                parsed.scheme.lower() in ("http", "https")
                and bool(parsed.hostname)
                and parsed.username is None
                and parsed.password is None
                and (parsed.port is None or parsed.port > 0)
            )

        except ValueError:
            return False

    def validate_inputs(self):

        errors = []

        if not self.task_name.text().strip():
            errors.append("?????????")

        if not self.movie_name.text().strip():
            errors.append("?????????")

        if self.cinema.currentText() not in [
            Cinema.VIESHOW.value,
            Cinema.SHOWTIMES.value
        ]:
            errors.append("?????????")

        movie_date = self.movie_date.text().strip()

        if movie_date and not self.valid_datetime(
            movie_date,
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}",
            "%Y-%m-%d"
        ):
            errors.append(
                "???????????? YYYY-MM-DD?"
            )

        showtime = self.preferred_showtime.text().strip()

        if showtime and not self.valid_datetime(
            showtime,
            r"[0-9]{2}:[0-9]{2}",
            "%H:%M"
        ):
            errors.append(
                "???????????? HH:MM?"
            )

        sale_datetime = self.sale_datetime.text().strip()

        if sale_datetime and not self.valid_datetime(
            sale_datetime,
            r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}",
            "%Y-%m-%d %H:%M"
        ):
            errors.append(
                "???????????? YYYY-MM-DD HH:MM?"
            )

        booking_url = self.booking_url.text().strip()

        if booking_url and not self.valid_booking_url(
            booking_url
        ):
            errors.append("?????????")

        if not self.ticket_type.currentText().strip():
            errors.append("???????")

        if not 1 <= self.ticket_count.value() <= 6:
            errors.append("???????? 1 ? 6 ??")

        for line in (
            self.alternative_showtimes
            .toPlainText()
            .splitlines()
        ):

            value = line.strip()

            if value and not self.valid_datetime(
                value,
                r"[0-9]{2}:[0-9]{2}",
                "%H:%M"
            ):
                errors.append(
                    f"?????????{value}"
                )

        if self.interval.currentData() not in [
            60, 120, 180, 300
        ]:
            errors.append("?????????")

        if not 1 <= self.duration.value() <= 24:
            errors.append("???????? 1 ? 24 ???")

        return errors

    @staticmethod
    def read_lines(widget):

        return [
            line.strip()
            for line in widget.toPlainText().splitlines()
            if line.strip()
        ]

    def collect_task(self):

        task = deepcopy(self.task)

        task.task_name = self.task_name.text().strip()
        task.movie_name = self.movie_name.text().strip()

        task.cinema = self.cinema.currentText()

        task.preferred_location = (
            self.preferred_location.text().strip()
        )

        task.movie_date = self.movie_date.text().strip()

        task.preferred_showtime = (
            self.preferred_showtime.text().strip()
        )

        task.sale_datetime = (
            self.sale_datetime.text().strip()
        )

        task.booking_url = (
            self.booking_url.text().strip()
        )

        task.ticket_type = (
            self.ticket_type.currentText().strip()
        )

        task.ticket_count = self.ticket_count.value()

        task.seat_preference = (
            self.seat_preference.currentText().strip()
        )

        task.alternative_locations = self.read_lines(
            self.alternative_locations
        )

        task.alternative_showtimes = self.read_lines(
            self.alternative_showtimes
        )

        task.bonus_priority = (
            self.bonus_priority.currentText()
        )

        task.bonus_notes = (
            self.bonus_notes.toPlainText().strip()
        )

        task.priority = self.priority.currentText()

        task.notes = self.notes.toPlainText().strip()

        monitor = task.monitoring

        monitor.enabled = (
            self.monitor_enabled.isChecked()
        )

        monitor.interval_seconds = int(
            self.interval.currentData()
        )

        monitor.duration_hours = self.duration.value()

        monitor.require_adjacent_seats = (
            self.require_adjacent.isChecked()
        )

        monitor.sound_enabled = (
            self.sound_enabled.isChecked()
        )

        monitor.notification_enabled = (
            self.notification_enabled.isChecked()
        )

        monitor.stop_on_match = (
            self.stop_on_match.isChecked()
        )

        monitor.pause_on_rate_limit = True
        monitor.pause_on_captcha = True

        monitor.stop_after_purchase = (
            self.stop_after_purchase.isChecked()
        )

        task.touch()

        return task

    def save_task(self):

        errors = self.validate_inputs()

        if errors:

            QMessageBox.warning(
                self,
                "????",
                "??????????\n\n"
                + "\n".join(errors)
            )

            return

        self.task = self.collect_task()

        self.accept()

    def get_task(self):

        return deepcopy(self.task)
