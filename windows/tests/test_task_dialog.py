from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox
)

from windows.core.task_model import (
    BookingTask,
    Cinema,
    TaskStatus
)

from windows.ui.task_dialog import TaskDialog
from windows.storage.database import TaskDatabase


def check(condition, message):

    if not condition:
        raise AssertionError(message)

    print(f"[PASS] {message}")


def settings(dialog):

    return (
        dialog.ticket_type.currentText(),
        dialog.ticket_count.value(),
        dialog.require_adjacent.isChecked()
    )


def main():

    app = QApplication.instance() or QApplication([])

    print("=" * 55)
    print("Cinema Ticket Assistant")
    print("Task Dialog Integration Test")
    print("=" * 55)

    dialog = TaskDialog()

    check(
        dialog.tabs.count() == 4,
        "01 Four dialog tabs"
    )

    check(
        settings(dialog) == ("愛心票", 2, True),
        "02 Vieshow defaults"
    )

    dialog.cinema.setCurrentText(
        Cinema.SHOWTIMES.value
    )

    check(
        settings(dialog) == ("全票", 1, False),
        "03 Showtimes defaults"
    )

    dialog.cinema.setCurrentText(
        Cinema.VIESHOW.value
    )

    check(
        settings(dialog) == ("愛心票", 2, True),
        "04 Switch back to Vieshow"
    )

    check(
        len(dialog.validate_inputs()) == 2,
        "05 Required fields"
    )

    dialog.task_name.setText("Test Task")
    dialog.movie_name.setText("Test Movie")

    check(
        not dialog.validate_inputs(),
        "06 Valid basic task"
    )

    dialog.movie_date.setText("2026-02-30")

    check(
        bool(dialog.validate_inputs()),
        "07 Reject invalid date"
    )

    dialog.movie_date.setText("2026-12-25")
    dialog.preferred_showtime.setText("25:99")

    check(
        bool(dialog.validate_inputs()),
        "08 Reject invalid showtime"
    )

    dialog.preferred_showtime.setText("19:30")
    dialog.booking_url.setText("invalid-url")

    check(
        bool(dialog.validate_inputs()),
        "09 Reject invalid URL"
    )

    dialog.booking_url.setText(
        "https://www.vscinemas.com.tw/"
    )

    dialog.alternative_showtimes.setPlainText(
        "15:00\n99:99"
    )

    check(
        bool(dialog.validate_inputs()),
        "10 Reject invalid alternative showtime"
    )

    dialog.alternative_showtimes.setPlainText(
        "15:00\n21:30"
    )

    dialog.alternative_locations.setPlainText(
        "Location A\n\nLocation B"
    )

    dialog.interval.setCurrentIndex(
        dialog.interval.findData(120)
    )

    dialog.duration.setValue(12)

    check(
        not dialog.validate_inputs(),
        "11 Complete valid task"
    )

    dialog.buttons.button(
        QDialogButtonBox.StandardButton.Save
    ).click()

    task = dialog.get_task()

    check(
        dialog.result() == QDialog.DialogCode.Accepted,
        "12 Save new task"
    )

    check(
        task.task_name == "Test Task"
        and task.movie_name == "Test Movie"
        and task.movie_date == "2026-12-25"
        and task.preferred_showtime == "19:30",
        "13 Collect basic fields"
    )

    check(
        task.alternative_locations
        == ["Location A", "Location B"]
        and task.alternative_showtimes
        == ["15:00", "21:30"],
        "14 Collect alternative settings"
    )

    check(
        task.monitoring.interval_seconds == 120
        and task.monitoring.duration_hours == 12,
        "15 Collect monitoring settings"
    )

    task.status = TaskStatus.PAUSED.value

    editor = TaskDialog(task)

    check(
        settings(editor) == ("愛心票", 2, True)
        and editor.movie_name.text() == "Test Movie"
        and editor.interval.currentData() == 120,
        "16 Load existing task"
    )

    editor.movie_name.setText("Updated Movie")
    editor.ticket_count.setValue(3)

    editor.save_task()

    updated = editor.get_task()

    check(
        updated.movie_name == "Updated Movie"
        and updated.ticket_count == 3,
        "17 Edit existing task"
    )

    check(
        updated.task_id == task.task_id
        and updated.created_at == task.created_at
        and updated.status == task.status,
        "18 Preserve task identity and status"
    )

    check(
        task.movie_name == "Test Movie"
        and task.ticket_count == 2,
        "19 Preserve original task"
    )

    cancelled = TaskDialog(task)
    cancelled.movie_name.setText("Cancelled Change")
    cancelled.reject()

    check(
        cancelled.result() == QDialog.DialogCode.Rejected
        and cancelled.get_task().to_dict() == task.to_dict(),
        "20 Cancel without modifying task"
    )

    check(
        updated.monitoring.pause_on_rate_limit
        and updated.monitoring.pause_on_captcha,
        "21 Preserve safety settings"
    )

    custom = BookingTask.create(
        Cinema.SHOWTIMES.value
    )

    custom.ticket_count = 3
    custom.monitoring.require_adjacent_seats = True

    custom_editor = TaskDialog(custom)

    check(
        settings(custom_editor) == ("全票", 3, True),
        "22 Preserve custom cinema settings"
    )

    with TemporaryDirectory() as temp:

        db_path = Path(temp) / "test_dialog.db"

        db = TaskDatabase(db_path)
        db.save_task(task)

        restored = db.get_task(task.task_id)

        check(
            restored.to_dict() == task.to_dict(),
            "23 Save dialog task to SQLite"
        )

        db.save_task(updated)

        check(
            db.count_tasks() == 1,
            "24 Update without duplicate task"
        )

        reopened = TaskDatabase(db_path)

        restored = reopened.get_task(
            updated.task_id
        )

        check(
            restored.to_dict() == updated.to_dict(),
            "25 Restore updated task from SQLite"
        )

    print("=" * 55)
    print("ALL 25 TESTS PASSED")
    print("=" * 55)


if __name__ == "__main__":
    main()

