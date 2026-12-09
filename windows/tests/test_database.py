import sqlite3

from pathlib import Path
from tempfile import TemporaryDirectory

from windows.core.task_model import (
    BookingTask,
    Cinema,
    TaskPriority,
    TaskStatus
)

from windows.storage.database import TaskDatabase


def check(condition, message):

    if not condition:
        raise AssertionError(message)

    print(f"[PASS] {message}")


def main():

    print("=" * 55)
    print("Cinema Ticket Assistant")
    print("Portable SQLite Database Test")
    print("=" * 55)

    with TemporaryDirectory() as temp:

        db_path = Path(temp) / "test_database.db"

        db = TaskDatabase(db_path)

        check(
            db_path.exists(),
            "01 Database initialization"
        )

        check(
            db.count_tasks() == 0,
            "02 Empty database"
        )

        task_a = BookingTask.create(
            Cinema.VIESHOW.value
        )

        task_a.task_name = "威秀測試任務"
        task_a.movie_name = "電影 A"
        task_a.priority = TaskPriority.NORMAL.value

        task_b = BookingTask.create(
            Cinema.SHOWTIMES.value
        )

        task_b.task_name = "秀泰測試任務"
        task_b.movie_name = "電影 B"
        task_b.priority = TaskPriority.HIGH.value

        db.save_task(task_a)
        db.save_task(task_b)

        check(
            db.count_tasks() == 2,
            "03 Create multiple tasks"
        )

        restored = db.get_task(task_a.task_id)

        check(
            restored is not None
            and restored.to_dict() == task_a.to_dict(),
            "04 Restore complete task"
        )

        restored_b = db.get_task(task_b.task_id)

        check(
            restored.ticket_type == "全票"
            and restored.ticket_count == 1
            and not restored.monitoring.require_adjacent_seats
            and restored_b is not None
            and restored_b.ticket_type == "全票"
            and restored_b.ticket_count == 1
            and not restored_b.monitoring.require_adjacent_seats,
            "05 Cinema default settings"
        )

        task_a.movie_name = "更新後的電影名稱"
        task_a.status = TaskStatus.PAUSED.value
        task_a.monitoring.interval_seconds = 120

        db.save_task(task_a)

        updated = db.get_task(task_a.task_id)

        check(
            updated.movie_name == task_a.movie_name
            and updated.status == TaskStatus.PAUSED.value
            and updated.monitoring.interval_seconds == 120
            and db.count_tasks() == 2,
            "06 Update existing task"
        )

        tasks = db.get_all_tasks()

        check(
            tasks[0].task_id == task_b.task_id,
            "07 Task priority sorting"
        )

        reopened = TaskDatabase(db_path)

        check(
            reopened.count_tasks() == 2
            and reopened.get_task(task_a.task_id).to_dict()
            == task_a.to_dict(),
            "08 Database persistence"
        )

        check(
            reopened.delete_task(task_a.task_id)
            and reopened.count_tasks() == 1
            and reopened.get_task(task_a.task_id) is None,
            "09 Delete task"
        )

        check(
            reopened.get_task("missing") is None
            and not reopened.delete_task("missing"),
            "10 Missing task handling"
        )

        with reopened.connect() as conn:

            integrity = conn.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]

            version = conn.execute(
                "PRAGMA user_version"
            ).fetchone()[0]

        check(
            integrity == "ok",
            "11 Database integrity"
        )

        check(
            version == 1,
            "12 Database schema version"
        )

    print("=" * 55)
    print("ALL 12 TESTS PASSED")
    print("=" * 55)


if __name__ == "__main__":
    main()

