from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtWidgets import (
    QApplication,
    QDialog
)

from windows.ui.main_window import MainWindow
from windows.ui.task_dialog import TaskDialog
from windows.storage.database import TaskDatabase
from windows.core.task_model import (
    BookingTask,
    Cinema,
    TaskPriority,
    TaskStatus
)


def check(condition, message):

    if not condition:
        raise AssertionError(message)

    print("[PASS]", message)


def main():

    app = QApplication.instance() or QApplication([])

    print("=" * 55)
    print("Cinema Ticket Assistant")
    print("Main Window Integration Test")
    print("=" * 55)

    with TemporaryDirectory() as temp:

        db_path = Path(temp) / "test_main_window.db"
        db = TaskDatabase(db_path)

        with patch(
            "windows.ui.main_window.TaskDatabase",
            return_value=db
        ):

            window = MainWindow()

            check(
                window.database is db,
                "01 Database connection"
            )

            check(
                window.database.db_path.exists(),
                "02 Database file exists"
            )

            check(
                window.task_list.count() == 0,
                "03 Empty task list"
            )

            check(
                window.toolbar_actions["新增任務"].isEnabled(),
                "04 Add action enabled"
            )

            check(
                not window.toolbar_actions["編輯任務"].isEnabled(),
                "05 Edit disabled without selection"
            )

            check(
                not window.toolbar_actions["刪除任務"].isEnabled(),
                "06 Delete disabled without selection"
            )

            check(
                window.task_details.isReadOnly(),
                "07 Read-only task details"
            )

            a = BookingTask.create(
                Cinema.VIESHOW.value
            )

            a.task_name = "Test A"
            a.movie_name = "Movie A"
            a.priority = TaskPriority.NORMAL.value

            b = BookingTask.create(
                Cinema.SHOWTIMES.value
            )

            b.task_name = "Test B"
            b.movie_name = "Movie B"
            b.priority = TaskPriority.HIGH.value

            for task in [a, b]:

                with patch(
                    "windows.ui.main_window.TaskDialog"
                ) as dialog_class:

                    dialog = dialog_class.return_value

                    dialog.exec.return_value = (
                        QDialog.DialogCode.Accepted
                    )

                    dialog.get_task.return_value = task

                    check(
                        window.add_task(),
                        f"Create {task.task_name}"
                    )

            check(
                db.count_tasks() == 2,
                "10 Two tasks stored"
            )

            check(
                window.task_list.count() == 2,
                "11 Two tasks displayed"
            )

            check(
                window.task_list.item(0).text().startswith(
                    "Test B"
                ),
                "12 Priority sorting"
            )

            check(
                window.selected_task_id() == b.task_id,
                "13 Select newly created task"
            )

            check(
                window.toolbar_actions["編輯任務"].isEnabled(),
                "14 Edit action enabled"
            )

            check(
                window.toolbar_actions["刪除任務"].isEnabled(),
                "15 Delete action enabled"
            )

            details = window.task_details.toPlainText()

            check(
                "Test B" in details
                and "秀泰影城" in details
                and "購票張數：1 張" in details,
                "16 Correct task details"
            )

            with patch(
                "windows.ui.main_window.TaskDialog"
            ) as dialog_class:

                dialog_class.return_value.exec.return_value = (
                    QDialog.DialogCode.Rejected
                )

                check(
                    not window.add_task()
                    and db.count_tasks() == 2,
                    "17 Cancel add"
                )

            updated = db.get_task(b.task_id)
            updated.task_name = "Test B Updated"
            updated.ticket_count = 3

            with patch(
                "windows.ui.main_window.TaskDialog"
            ) as dialog_class:

                dialog = dialog_class.return_value

                dialog.exec.return_value = (
                    QDialog.DialogCode.Accepted
                )

                dialog.get_task.return_value = updated

                check(
                    window.edit_task(),
                    "18 Edit existing task"
                )

            check(
                db.count_tasks() == 2,
                "19 No duplicate after edit"
            )

            restored = db.get_task(b.task_id)

            check(
                restored.task_id == b.task_id
                and restored.created_at == b.created_at,
                "20 Preserve task identity"
            )

            check(
                "Test B Updated"
                in window.task_details.toPlainText()
                and "購票張數：3 張"
                in window.task_details.toPlainText(),
                "21 Refresh task details"
            )

            with patch(
                "windows.ui.main_window.TaskDialog"
            ) as dialog_class:

                dialog_class.return_value.exec.return_value = (
                    QDialog.DialogCode.Rejected
                )

                check(
                    not window.edit_task(),
                    "22 Cancel edit"
                )

            check(
                db.get_task(b.task_id).ticket_count == 3,
                "23 Preserve data after cancel"
            )

            window.select_task_by_id(a.task_id)

            with patch(
                "windows.ui.main_window.QMessageBox"
            ) as message_class:

                confirm = message_class.return_value

                delete_button = object()
                cancel_button = object()

                confirm.addButton.side_effect = [
                    delete_button,
                    cancel_button
                ]

                confirm.clickedButton.return_value = (
                    cancel_button
                )

                check(
                    not window.delete_task()
                    and db.count_tasks() == 2,
                    "24 Cancel delete"
                )

                confirm.setDefaultButton.assert_called_once_with(
                    cancel_button
                )

                check(
                    True,
                    "25 Safe default delete button"
                )

            a.status = TaskStatus.MONITORING.value
            db.save_task(a)

            window.refresh_task_list()
            window.select_task_by_id(a.task_id)

            check(
                window.monitor_count.text().endswith("1"),
                "26 Monitoring count"
            )

            with patch(
                "windows.ui.main_window.QMessageBox.warning"
            ):

                check(
                    not window.delete_task()
                    and db.get_task(a.task_id) is not None,
                    "27 Protect monitoring task"
                )

            a.status = TaskStatus.STOPPED.value
            db.save_task(a)

            window.refresh_task_list()

            check(
                window.monitor_count.text().endswith("0"),
                "28 Stopped monitoring count"
            )

            with patch(
                "windows.ui.main_window.QMessageBox"
            ) as message_class:

                confirm = message_class.return_value

                delete_button = object()
                cancel_button = object()

                confirm.addButton.side_effect = [
                    delete_button,
                    cancel_button
                ]

                confirm.clickedButton.return_value = (
                    delete_button
                )

                check(
                    window.delete_task(),
                    "29 Confirm delete"
                )

            check(
                db.count_tasks() == 1
                and db.get_task(a.task_id) is None,
                "30 Deleted task absent"
            )

            check(
                window.task_list.count() == 1
                and window.task_count.text().endswith("1"),
                "31 Refresh task count"
            )

            window.close()

        reopened_db = TaskDatabase(db_path)

        with patch(
            "windows.ui.main_window.TaskDatabase",
            return_value=reopened_db
        ):

            reopened = MainWindow()

            check(
                reopened.task_list.count() == 1,
                "32 Restore tasks after restart"
            )

            check(
                reopened.task_list.item(0).text().startswith(
                    "Test B Updated"
                ),
                "33 Restore updated task"
            )

            reopened.select_task_by_id(b.task_id)

            check(
                "購票張數：3 張"
                in reopened.task_details.toPlainText(),
                "34 Restore task details"
            )

            check(
                reopened.browser is not None,
                "35 Embedded browser preserved"
            )

            check(
                not reopened.toolbar_actions["開始監測"].isEnabled(),
                "36 Monitoring remains disabled"
            )

            reopened.close()

    print("=" * 55)
    print("ALL 36 TESTS PASSED")
    print("=" * 55)


if __name__ == "__main__":
    main()

