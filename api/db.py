"""SQLite storage for users, sessions and jobs, plus the on-disk job folders."""
import os
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

# shortcut: SQLite + local files in one process, move to Postgres + object storage per README when scaling out
DATA_DIR = Path(os.environ.get("ENSHEET_DATA_DIR", "data"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    source_kind TEXT NOT NULL CHECK (source_kind IN ('file', 'youtube')),
    source_url TEXT,
    level INTEGER NOT NULL CHECK (level BETWEEN 1 AND 5),
    status TEXT NOT NULL CHECK (status IN ('queued', 'arranging', 'ready', 'failed')),
    error TEXT,
    created_at TEXT NOT NULL,
    heartbeat_at TEXT  -- heartbeat: the arranging worker refreshes this regularly to show it is still alive
);
CREATE INDEX IF NOT EXISTS jobs_by_user ON jobs (user_id, created_at);
"""

# the pipeline writes its results next to the upload, as source<suffix>
RESULT_SUFFIXES = {"midi": ".mid", "musicxml": ".musicxml", "pdf": ".pdf"}
JOB_FIELDS = "id, title, source_kind, source_url, level, status, error, created_at"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATA_DIR / "app.db")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with connection:  # commits on success, rolls back on error
            yield connection
    finally:
        connection.close()


def init() -> None:
    with connect() as connection:
        connection.execute("PRAGMA journal_mode = WAL")  # the API reads while a worker process writes
        connection.executescript(SCHEMA)
        if "heartbeat_at" not in {row["name"] for row in connection.execute("PRAGMA table_info(jobs)")}:
            connection.execute("ALTER TABLE jobs ADD COLUMN heartbeat_at TEXT")  # databases from before the column


def job_dir(job_id: str) -> Path:
    return DATA_DIR / "jobs" / job_id


def create_user(name: str, email: str, password_hash: str) -> dict:
    user = {"id": new_id(), "name": name, "email": email}
    with connect() as connection:
        connection.execute(
            "INSERT INTO users (id, name, email, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
            (user["id"], name, email, password_hash, utc_now()),
        )
    return user


def user_by_email(email: str) -> sqlite3.Row | None:
    with connect() as connection:
        return connection.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()


def create_job(job_id: str, user_id: str, title: str, source_kind: str, source_url: str | None, level: int) -> dict:
    with connect() as connection:
        connection.execute(
            "INSERT INTO jobs (id, user_id, title, source_kind, source_url, level, status, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, 'queued', ?)",
            (job_id, user_id, title, source_kind, source_url, level, utc_now()),
        )
    return get_job(job_id)


def get_job(job_id: str, user_id: str | None = None) -> dict | None:
    """The job, or None if it doesn't exist or (when user_id is given) belongs to someone else."""
    with connect() as connection:
        row = connection.execute(
            f"SELECT {JOB_FIELDS} FROM jobs WHERE id = ? AND user_id = coalesce(?, user_id)", (job_id, user_id)
        ).fetchone()
    return row and dict(row)


def list_jobs(user_id: str) -> list[dict]:
    with connect() as connection:
        rows = connection.execute(
            f"SELECT {JOB_FIELDS} FROM jobs WHERE user_id = ? ORDER BY created_at DESC, rowid DESC", (user_id,)
        ).fetchall()
    return [dict(row) for row in rows]


def update_job(job_id: str, **fields: object) -> None:
    updatable = {"status", "error", "title"}
    if not fields or not set(fields) <= updatable:  # the names go into the SQL text, so only known columns
        raise ValueError(f"can only update {updatable}")
    assignments = ", ".join(f"{name} = ?" for name in fields)
    with connect() as connection:
        connection.execute(f"UPDATE jobs SET {assignments} WHERE id = ?", (*fields.values(), job_id))


def set_video_title(job_id: str, title: str) -> None:
    """Replaces the placeholder title (the url) only, so a name the user gave or renamed to is kept."""
    with connect() as connection:
        connection.execute("UPDATE jobs SET title = ? WHERE id = ? AND title = source_url", (title, job_id))


def mark_ready(job_id: str, title: str) -> bool:
    """Finish the job if its title is still the one printed in its files; False if it was renamed meanwhile."""
    with connect() as connection:
        return connection.execute("UPDATE jobs SET status = 'ready' WHERE id = ? AND title = ?", (job_id, title)).rowcount == 1


def delete_job(job_id: str) -> bool:
    """False if a worker is arranging the job. Checked in the DELETE itself, as a worker may claim it at any moment."""
    with connect() as connection:
        return connection.execute("DELETE FROM jobs WHERE id = ? AND status != 'arranging'", (job_id,)).rowcount == 1


def retry_job(job_id: str) -> bool:
    """Queue a failed job again; False if it isn't failed (any more)."""
    with connect() as connection:
        return connection.execute(
            "UPDATE jobs SET status = 'queued', error = NULL WHERE id = ? AND status = 'failed'", (job_id,)
        ).rowcount == 1


def change_level(job_id: str, level: int) -> bool:
    """Queue the job to be arranged at another level; False if a worker is arranging it now."""
    with connect() as connection:
        return connection.execute(
            "UPDATE jobs SET level = ?, status = 'queued', error = NULL WHERE id = ? AND status != 'arranging'", (level, job_id)
        ).rowcount == 1


def next_queued() -> str | None:
    with connect() as connection:
        row = connection.execute("SELECT id FROM jobs WHERE status = 'queued' ORDER BY created_at, rowid LIMIT 1").fetchone()
    return row and row["id"]


def claim(job_id: str) -> bool:
    """Atomically move a queued job to arranging; False if another worker got it first or it isn't queued."""
    with connect() as connection:
        return connection.execute(
            "UPDATE jobs SET status = 'arranging', error = NULL, heartbeat_at = ? WHERE id = ? AND status = 'queued'",
            (utc_now(), job_id),
        ).rowcount == 1


def record_heartbeat(job_id: str) -> None:
    with connect() as connection:
        connection.execute("UPDATE jobs SET heartbeat_at = ? WHERE id = ?", (utc_now(), job_id))


def requeue_stale(older_than: str) -> None:
    """A stale job is one still marked arranging whose worker died (no heartbeat since older_than): queue it again.
    A NULL heartbeat is a job left arranging from before the column existed."""
    with connect() as connection:
        connection.execute("UPDATE jobs SET status = 'queued' WHERE status = 'arranging' "
                           "AND (heartbeat_at IS NULL OR heartbeat_at < ?)", (older_than,))
