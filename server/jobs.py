"""The job record: a local database of each job's steps, files, model versions and results.

A chat is a job too. Each message and its reply is one step, so the record of a
chat and the chat itself are the same thing.
"""

import fcntl
import hashlib
import json
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# Every step ends in one of these states. "running" is the only other state.
END_STATES = ("done", "stopped", "failed")
INTERRUPTED = "The app closed before this step finished."

TABLES = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    created TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('running', 'done', 'stopped', 'failed')),
    started TEXT NOT NULL,
    finished TEXT,
    input TEXT,
    result TEXT,
    error TEXT,
    details TEXT NOT NULL DEFAULT '{}',
    model_name TEXT,
    model_id TEXT,
    model_digest TEXT,
    model_reason TEXT,
    runtime_version TEXT
);
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    step_id INTEGER NOT NULL REFERENCES steps(id) ON DELETE CASCADE,
    direction TEXT NOT NULL CHECK (direction IN ('input', 'output')),
    name TEXT NOT NULL,
    path TEXT NOT NULL,
    size INTEGER NOT NULL,
    sha256 TEXT NOT NULL
);
"""


class NotFound(Exception):
    """There is no such job or step."""


class InUse(Exception):
    """Another copy of the app has this job record open."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class JobRecord:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        # A second copy of the app would take the first one's running steps for broken ones.
        self._in_use = open(path.with_suffix(".lock"), "w")
        try:
            fcntl.flock(self._in_use, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._in_use.close()
            raise InUse("Secure Workbench is already running. Close the other copy first.") from None
        # Only this user may read the file.
        os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        os.chmod(path, 0o600)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA secure_delete = ON")  # Deleted text is overwritten, not just unlinked.
        self._db.executescript(TABLES)
        with self._write() as db:
            db.execute("UPDATE steps SET state = 'failed', error = ?, finished = ? WHERE state = 'running'",
                       (INTERRUPTED, now()))

    def close(self) -> None:
        self._db.close()
        self._in_use.close()

    @contextmanager
    def _write(self):
        with self._lock, self._db:
            yield self._db

    def _read(self, query: str, *values) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(row) for row in self._db.execute(query, values)]

    # Jobs

    def add_job(self, kind: str, title: str) -> str:
        job_id, time = uuid.uuid4().hex, now()
        with self._write() as db:
            db.execute("INSERT INTO jobs VALUES (?, ?, ?, ?, ?)", (job_id, kind, title, time, time))
        return job_id

    def list_jobs(self, kind: str) -> List[Dict[str, Any]]:
        return self._read("SELECT * FROM jobs WHERE kind = ? ORDER BY updated DESC, rowid DESC", kind)

    def job(self, job_id: str) -> Dict[str, Any]:
        """One job with its steps, and the files of each step."""
        found = self._read("SELECT * FROM jobs WHERE id = ?", job_id)
        if not found:
            raise NotFound("That job does not exist.")
        steps = self._read("SELECT * FROM steps WHERE job_id = ? ORDER BY id", job_id)
        files = self._read("SELECT files.* FROM files JOIN steps ON steps.id = step_id WHERE job_id = ? "
                           "ORDER BY files.id", job_id)
        for step in steps:
            step["details"] = json.loads(step["details"])
            step["files"] = [f for f in files if f["step_id"] == step["id"]]
        return {**found[0], "steps": steps}

    def delete_job(self, job_id: str) -> None:
        with self._write() as db:
            if not db.execute("DELETE FROM jobs WHERE id = ?", (job_id,)).rowcount:
                raise NotFound("That job does not exist.")

    # Steps

    def start_step(self, job_id: str, name: str, *, input: str = "", details: Optional[Dict[str, Any]] = None,
                   model: Optional[Dict[str, str]] = None) -> int:
        """Records that a step began. model holds name, id, digest, reason and runtime_version."""
        model, time = model or {}, now()
        with self._write() as db:
            if not db.execute("UPDATE jobs SET updated = ? WHERE id = ?", (time, job_id)).rowcount:
                raise NotFound("That job does not exist.")
            return db.execute(
                "INSERT INTO steps (job_id, name, state, started, input, details, model_name, model_id, "
                "model_digest, model_reason, runtime_version) VALUES (?, ?, 'running', ?, ?, ?, ?, ?, ?, ?, ?)",
                (job_id, name, time, input, json.dumps(details or {}), model.get("name"), model.get("id"),
                 model.get("digest"), model.get("reason"), model.get("runtime_version"))).lastrowid

    def end_step(self, step_id: int, state: str, *, result: str = "", error: Optional[str] = None,
                 details: Optional[Dict[str, Any]] = None) -> str:
        """Records how a step ended and returns the time. A finished step is never changed again."""
        if state not in END_STATES:
            raise ValueError(f"A step cannot end as {state!r}")
        time = now()
        with self._write() as db:
            row = db.execute("SELECT job_id, details FROM steps WHERE id = ? AND state = 'running'",
                             (step_id,)).fetchone()
            if row is None:
                raise NotFound("That step is not running.")
            merged = json.dumps({**json.loads(row["details"]), **(details or {})})
            db.execute("UPDATE steps SET state = ?, finished = ?, result = ?, error = ?, details = ? WHERE id = ?",
                       (state, time, result, error, merged, step_id))
            db.execute("UPDATE jobs SET updated = ? WHERE id = ?", (time, row["job_id"]))
        return time

    # Files

    def add_file(self, step_id: int, direction: str, path: Path) -> None:
        """Records a file a step read or made, with a fingerprint of its contents."""
        data = Path(path).read_bytes()
        with self._write() as db:
            if not db.execute("SELECT 1 FROM steps WHERE id = ? AND state = 'running'", (step_id,)).fetchone():
                raise NotFound("That step is not running.")
            db.execute("INSERT INTO files (step_id, direction, name, path, size, sha256) VALUES (?, ?, ?, ?, ?, ?)",
                       (step_id, direction, Path(path).name, str(path), len(data), hashlib.sha256(data).hexdigest()))
