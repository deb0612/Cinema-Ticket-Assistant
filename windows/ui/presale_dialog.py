"""Quick local pre-sale setup; no network or screening selection."""
from datetime import datetime, timedelta
from PySide6.QtCore import QDate, QDateTime, QTime
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QLineEdit,
    QComboBox, QSpinBox, QDateTimeEdit, QCheckBox, QPushButton,
    QDialogButtonBox, QMessageBox,
)
from windows.core.presale_plan import build_presale_task, TICKET_TYPES, SEAT_PREFERENCES
from windows.core.task_model import Cinema
from windows.core.sale_reminder import TAIPEI_TIME, parse_sale_datetime


class PresaleDialog(QDialog):
    def __init__(self, task=None, parent=None, *, clock=None):
        super().__init__(parent)
        self._existing = task
        self._task = None
        self.clock = clock or (lambda: datetime.now(TAIPEI_TIME))
        self.setWindowTitle("預約開賣")
        self.resize(620, 420)
        main = QVBoxLayout(self)
        note = QLabel("先設定已知的購票偏好。電影與場次尚未公布也可儲存；\n"
                      "到開賣時間只提醒，須另外選擇官網正式場次。")
        note.setWordWrap(True)
        main.addWidget(note)
        form = QFormLayout()
        main.addLayout(form)
        self.cinema = QComboBox()
        self.cinema.addItems([c.value for c in Cinema])
        form.addRow("影城品牌", self.cinema)
        self.movie = QLineEdit()
        self.movie.setPlaceholderText("電影尚未公布可留空")
        form.addRow("電影名稱（選填）", self.movie)
        self.location = QLineEdit()
        self.location.setPlaceholderText("尚未決定可留空")
        form.addRow("偏好影城（選填）", self.location)
        self.ticket_type = QComboBox()
        self.ticket_type.addItems(TICKET_TYPES)
        form.addRow("票種", self.ticket_type)
        self.ticket_count = QSpinBox()
        self.ticket_count.setRange(1, 4)
        form.addRow("張數", self.ticket_count)
        self.seat_preference = QComboBox()
        self.seat_preference.addItems(SEAT_PREFERENCES)
        form.addRow("座位偏好", self.seat_preference)
        self.adjacent = QCheckBox("需要連號")
        form.addRow("", self.adjacent)
        self.sale_enabled = QCheckBox("已知開賣時間")
        self.sale_time = QDateTimeEdit()
        self.sale_time.setCalendarPopup(True)
        self.sale_time.setDisplayFormat("yyyy-MM-dd HH:mm")
        self._set_wall_time(self.clock().astimezone(TAIPEI_TIME) + timedelta(days=1))
        self.sale_enabled.toggled.connect(self.sale_time.setEnabled)
        self.sale_time.setEnabled(False)
        form.addRow("開賣時間（台灣）", self.sale_enabled)
        form.addRow("", self.sale_time)
        shortcuts = QHBoxLayout()
        for minutes in (2, 5, 10, 60):
            button = QPushButton(f"{minutes} 分鐘後")
            button.clicked.connect(lambda checked=False, n=minutes: self.set_relative_time(n))
            shortcuts.addWidget(button)
        form.addRow("", shortcuts)
        self.sound = QCheckBox("聲音提醒")
        self.sound.setChecked(True)
        self.notification = QCheckBox("視窗提醒")
        self.notification.setChecked(True)
        channels = QHBoxLayout()
        channels.addWidget(self.sound)
        channels.addWidget(self.notification)
        form.addRow("提醒方式", channels)
        self.name = QLineEdit()
        self.name.setPlaceholderText("不填則自動命名")
        form.addRow("任務名稱（選填）", self.name)
        if task is not None:
            self.cinema.setCurrentText(task.cinema)
            self.movie.setText(task.movie_name)
            self.location.setText(task.preferred_location)
            self.name.setText(task.task_name)
            self.ticket_type.setCurrentText(task.ticket_type)
            self.ticket_count.setValue(task.ticket_count)
            self.seat_preference.setCurrentText(task.seat_preference)
            self.adjacent.setChecked(task.monitoring.require_adjacent_seats)
            self.sound.setChecked(task.monitoring.sound_enabled)
            self.notification.setChecked(task.monitoring.notification_enabled)
            sale = parse_sale_datetime(task.sale_datetime)
            if sale is not None:
                self._set_wall_time(sale)
                self.sale_enabled.setChecked(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("儲存預約")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        main.addWidget(buttons)

    def _set_wall_time(self, when):
        # Qt displays Taipei wall-clock fields, independent of host time zone.
        when = when.astimezone(TAIPEI_TIME)
        self.sale_time.setDateTime(QDateTime(QDate(when.year, when.month, when.day),
                                            QTime(when.hour, when.minute)))

    def set_relative_time(self, minutes):
        target = self.clock().astimezone(TAIPEI_TIME) + timedelta(minutes=minutes)
        if target.second or target.microsecond:
            target += timedelta(minutes=1)
        self._set_wall_time(target)
        self.sale_enabled.setChecked(True)

    def _accept(self):
        try:
            self._task = build_presale_task(
                cinema=self.cinema.currentText(), movie=self.movie.text(),
                location=self.location.text(), name=self.name.text(),
                sale_datetime=(self.sale_time.dateTime().toString("yyyy-MM-dd HH:mm")
                               if self.sale_enabled.isChecked() else ""),
                ticket_type=self.ticket_type.currentText(),
                ticket_count=self.ticket_count.value(),
                seat_preference=self.seat_preference.currentText(),
                adjacent=self.adjacent.isChecked(), sound=self.sound.isChecked(),
                notification=self.notification.isChecked(), existing=self._existing,
            )
        except (ValueError, TypeError) as exc:
            QMessageBox.warning(self, "預約無法儲存", str(exc))
            return
        self.accept()

    def get_task(self):
        if self.result() != QDialog.DialogCode.Accepted or self._task is None:
            raise ValueError("尚未確認儲存")
        return self._task
