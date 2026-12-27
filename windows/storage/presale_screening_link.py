"""Atomically update one existing task and its public-preview sidecar.

Both SQLite databases keep their existing schema. The transaction requires
rollback-journal modes; a configuration that cannot guarantee a multi-file
atomic commit is rejected. No requests or booking actions are performed.
"""
from datetime import datetime
import json

from windows.browser.vieshow_public_seat_preview import TAIPEI
from windows.core.task_model import BookingTask
from windows.core.public_preview_monitor import task_fingerprint
from windows.core.presale_screening import prepare_presale_screening
from windows.storage.public_preview_binding import PreviewBindingStore, SavedPreviewBinding

PRESALE_LINK_STORE_VERSION = "1.0.0"
_ROLLBACK_JOURNALS = {"delete", "truncate", "persist"}


def save_presale_screening(database, plan, snapshot, *, clock=None, source_url=""):
    """Commit both records only if the exact pre-confirmation plan is unchanged.

    Caller must independently confirm the public GET and user selection.
    """
    clock = clock or (lambda: datetime.now(TAIPEI))
    expected = task_fingerprint(plan)
    # Validate before any I/O; repeat freshness validation after acquiring locks.
    approved = prepare_presale_screening(plan, snapshot, now=clock())
    SavedPreviewBinding.from_snapshot(approved, snapshot, now=clock(), source_url=source_url)
    sidecar = PreviewBindingStore(database.db_path)
    with database.connect() as conn:
        conn.execute("ATTACH DATABASE ? AS presale_preview", (str(sidecar.path),))
        conn.execute("BEGIN IMMEDIATE")
        for schema in ("main", "presale_preview"):
            mode = conn.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0]
            if mode.lower() not in _ROLLBACK_JOURNALS:
                raise ValueError("Atomic multi-database commit requires rollback journals")
        row = conn.execute(
            "SELECT task_json FROM booking_tasks WHERE task_id = ?", (plan.task_id,)
        ).fetchone()
        if row is None:
            raise ValueError("Pre-sale task was deleted")
        current = BookingTask.from_dict(json.loads(row["task_json"]))
        if task_fingerprint(current) != expected:
            raise ValueError("Pre-sale task changed")
        now = clock()
        linked = prepare_presale_screening(current, snapshot, now=now)
        binding = SavedPreviewBinding.from_snapshot(linked, snapshot, now=now,
                                                   source_url=source_url)
        policy = binding.policy_for(linked, now=now)
        linked.touch()
        # Same task schema and update semantics as TaskDatabase.save_task.
        cursor = conn.execute("""
            UPDATE booking_tasks SET task_name=?, cinema=?, movie_name=?,
                status=?, priority=?, task_json=?, updated_at=?
            WHERE task_id=? AND task_json=?
        """, (linked.task_name, linked.cinema, linked.movie_name, linked.status,
              linked.priority, json.dumps(linked.to_dict(), ensure_ascii=False),
              linked.updated_at, linked.task_id, row["task_json"]))
        if cursor.rowcount != 1:
            raise ValueError("Pre-sale task cannot be updated")
        conn.execute("CREATE TABLE IF NOT EXISTS presale_preview.preview_bindings "
                     "(task_id TEXT PRIMARY KEY, identity_json TEXT NOT NULL)")
        conn.execute("INSERT OR REPLACE INTO presale_preview.preview_bindings "
                     "(task_id, identity_json) VALUES (?, ?)",
                     (binding.task_id, binding.payload()))
    return linked, policy
