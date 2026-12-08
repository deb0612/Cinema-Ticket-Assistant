import json
import sqlite3
import sys

from pathlib import Path
from contextlib import contextmanager

from ..core.task_model import BookingTask


DATABASE_VERSION = 1
DATABASE_NAME = "cinema_assistant.db"


def get_application_directory():

    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent

    return Path(__file__).resolve().parents[1]


def get_default_database_path():

    return (
        get_application_directory()
        / "data"
        / DATABASE_NAME
    )


class TaskDatabase:

    def __init__(self, db_path=None):

        self.db_path = (
            Path(db_path)
            if db_path is not None
            else get_default_database_path()
        )

        self.db_path.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        self.initialize()

    @contextmanager
    def connect(self):

        conn = sqlite3.connect(
            str(self.db_path),
            timeout=10
        )

        conn.row_factory = sqlite3.Row

        try:
            yield conn
            conn.commit()

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()

    def initialize(self):

        with self.connect() as conn:

            version = conn.execute(
                "PRAGMA user_version"
            ).fetchone()[0]

            if version > DATABASE_VERSION:
                raise RuntimeError(
                    "Unsupported database version"
                )

            conn.execute("""
                CREATE TABLE IF NOT EXISTS booking_tasks (
                    task_id TEXT PRIMARY KEY,
                    task_name TEXT NOT NULL,
                    cinema TEXT NOT NULL,
                    movie_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    task_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_tasks_cinema
                ON booking_tasks(cinema)
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_tasks_status
                ON booking_tasks(status)
            """)

            conn.execute(
                f"PRAGMA user_version = {DATABASE_VERSION}"
            )

    def save_task(self, task):

        task.touch()

        task_json = json.dumps(
            task.to_dict(),
            ensure_ascii=False
        )

        with self.connect() as conn:

            conn.execute("""
                INSERT INTO booking_tasks (
                    task_id,
                    task_name,
                    cinema,
                    movie_name,
                    status,
                    priority,
                    task_json,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)

                ON CONFLICT(task_id) DO UPDATE SET
                    task_name = excluded.task_name,
                    cinema = excluded.cinema,
                    movie_name = excluded.movie_name,
                    status = excluded.status,
                    priority = excluded.priority,
                    task_json = excluded.task_json,
                    updated_at = excluded.updated_at
            """, (
                task.task_id,
                task.task_name,
                task.cinema,
                task.movie_name,
                task.status,
                task.priority,
                task_json,
                task.created_at,
                task.updated_at
            ))

        return task

    def get_task(self, task_id):

        with self.connect() as conn:

            row = conn.execute("""
                SELECT task_json
                FROM booking_tasks
                WHERE task_id = ?
            """, (task_id,)).fetchone()

        if row is None:
            return None

        return BookingTask.from_dict(
            json.loads(row["task_json"])
        )

    def get_all_tasks(self):

        with self.connect() as conn:

            rows = conn.execute("""
                SELECT task_json
                FROM booking_tasks
                ORDER BY
                    CASE priority
                        WHEN '高' THEN 1
                        WHEN '一般' THEN 2
                        WHEN '低' THEN 3
                        ELSE 4
                    END,
                    created_at,
                    task_id
            """).fetchall()

        return [
            BookingTask.from_dict(
                json.loads(row["task_json"])
            )
            for row in rows
        ]

    def delete_task(self, task_id):

        with self.connect() as conn:

            cursor = conn.execute("""
                DELETE FROM booking_tasks
                WHERE task_id = ?
            """, (task_id,))

            return cursor.rowcount > 0

    def count_tasks(self):

        with self.connect() as conn:

            return conn.execute("""
                SELECT COUNT(*)
                FROM booking_tasks
            """).fetchone()[0]

