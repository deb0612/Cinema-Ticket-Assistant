"""Local store for exact, user-selected public preview identities.

This sidecar does not modify the task database, store booking URLs, or make
network requests. Old tasks remain valid without a binding.
"""
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from datetime import datetime
import json
from pathlib import Path
import sqlite3

from windows.browser.vieshow_public_seat_preview import (
    PreviewIdentity, is_new_fresh_snapshot, preview_url_identity, TAIPEI,
)
from windows.core.public_preview_monitor import PreviewPolicy, _norm, saved_film_detail_url


def preview_identity_url(identity):
    """Return only the official read-only GET destination for two numeric IDs."""
    if not isinstance(identity, PreviewIdentity):
        raise ValueError("Invalid preview identity")
    url = ("https://sales.vscinemas.com.tw/VoucherTicketing/SessionSeats.aspx"
           f"?CinemaCode={identity.cinema_code}&txtSessionId={identity.session_id}")
    if preview_url_identity(url) != (identity.cinema_code, identity.session_id):
        raise ValueError("Invalid preview IDs")
    return url


def _validate_identity(identity):
    preview_identity_url(identity)
    if not all(_norm(v) for v in (identity.movie, identity.cinema, identity.hall)):
        raise ValueError("Incomplete preview identity")
    t = identity.showtime
    if (not isinstance(t, datetime) or t.utcoffset() != TAIPEI.utcoffset(None)
            or t.second or t.microsecond):
        raise ValueError("Invalid preview showtime")
    return identity


def _task_matches(task, identity):
    """Persist primary selections only, never infer an alternative hall."""
    return (
        task.cinema == "\u5a01\u79c0\u5f71\u57ce"
        and _norm(task.movie_name) == _norm(identity.movie)
        and _norm(task.preferred_location) == _norm(identity.cinema)
        and task.movie_date == identity.showtime.strftime("%Y-%m-%d")
        and task.preferred_showtime == identity.showtime.strftime("%H:%M")
    )


@dataclass(frozen=True)
class SavedPreviewBinding:
    task_id: str
    identity: PreviewIdentity
    source_url: str = ""

    @classmethod
    def from_snapshot(cls, task, snapshot, *, now, source_url=""):
        """Caller must have confirmed the matching GET at explicit user selection."""
        if not is_new_fresh_snapshot(snapshot, now=now):
            raise ValueError("Stale preview")
        i = _validate_identity(snapshot.identity)
        if (not _task_matches(task, i) or i.showtime <= now
                or not PreviewPolicy.from_task(task).matches(snapshot)):
            raise ValueError("Preview does not match the primary future task")
        if not isinstance(task.task_id, str) or not task.task_id:
            raise ValueError("Invalid task ID")
        return cls(task.task_id, i, saved_film_detail_url(source_url))

    def policy_for(self, task, *, now):
        i = _validate_identity(self.identity)
        if (self.task_id != task.task_id or not _task_matches(task, i)
                or not isinstance(now, datetime) or now.utcoffset() is None
                or i.showtime <= now):
            raise ValueError("Saved preview no longer matches task")
        return replace(PreviewPolicy.from_task(task), expected_identity=i,
                       source_url=saved_film_detail_url(self.source_url))

    def payload(self):
        i = _validate_identity(self.identity)
        data = asdict(i)
        data["showtime"] = i.showtime.isoformat()
        data["source_url"] = saved_film_detail_url(self.source_url)
        return json.dumps(data, ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_payload(cls, task_id, payload):
        if not isinstance(payload, str) or len(payload) > 16_384:
            raise ValueError("Invalid saved preview")
        data = json.loads(payload)
        required = {"cinema_code", "session_id", "movie", "cinema", "hall", "showtime"}
        if not isinstance(data, dict) or set(data) not in (
                required, required | {"source_url"}):
            raise ValueError("Invalid saved preview fields")
        source_url = saved_film_detail_url(data.pop("source_url", ""))
        if not all(isinstance(v, str) for v in data.values()):
            raise ValueError("Invalid saved preview values")
        data["showtime"] = datetime.fromisoformat(data["showtime"])
        return cls(task_id, _validate_identity(PreviewIdentity(**data)), source_url)


class PreviewBindingStore:
    """One small SQLite sidecar alongside the existing task database."""
    def __init__(self, task_db_path):
        db = Path(task_db_path)
        self.path = db.with_name(db.stem + ".public-preview.db")
        if db == self.path:
            raise ValueError("Invalid sidecar path")

    def save(self, binding):
        if not isinstance(binding, SavedPreviewBinding):
            raise ValueError("Invalid binding")
        payload = binding.payload()
        with closing(sqlite3.connect(str(self.path), timeout=2)) as conn:
            with conn:
                conn.execute("CREATE TABLE IF NOT EXISTS preview_bindings "
                             "(task_id TEXT PRIMARY KEY, identity_json TEXT NOT NULL)")
                conn.execute("INSERT OR REPLACE INTO preview_bindings "
                             "(task_id, identity_json) VALUES (?, ?)",
                             (binding.task_id, payload))

    def load(self, task, *, now):
        if not self.path.is_file():
            return None
        # Read-only access: missing/corrupt data cannot recreate a database.
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro",
                                     uri=True, timeout=2)) as conn:
            row = conn.execute("SELECT identity_json FROM preview_bindings "
                               "WHERE task_id = ?", (task.task_id,)).fetchone()
        if row is None:
            return None
        try:
            binding = SavedPreviewBinding.from_payload(task.task_id, row[0])
            binding.policy_for(task, now=now)
        except (TypeError, ValueError):
            return None
        return binding
