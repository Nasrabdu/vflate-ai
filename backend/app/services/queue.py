"""Durable task queue on top of the SQL database.

* Works with SQLite (single atomic UPDATE ... RETURNING) and PostgreSQL (FOR UPDATE SKIP LOCKED).
* Each page is an independent task => a crash on page 743 only retries page 743.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import text, update
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import IS_SQLITE
from ..models import Event, Task, utcnow

settings = get_settings()


def enqueue(
    db: Session,
    kind: str,
    queue: str = "cpu",
    document_id: str | None = None,
    page_id: str | None = None,
    payload: dict[str, Any] | None = None,
    priority: int = 100,
) -> Task:
    t = Task(
        kind=kind,
        queue=queue,
        document_id=document_id,
        page_id=page_id,
        payload=payload or {},
        priority=priority,
        max_attempts=settings.task_max_attempts,
    )
    db.add(t)
    return t


def claim(db: Session, worker_id: str, queues: list[str], kinds: list[str] | None = None, limit: int = 1) -> list[Task]:
    """Atomically claim up to `limit` pending tasks. Returns claimed Task objects."""
    now = utcnow()
    q_params = {f"q{i}": q for i, q in enumerate(queues)}
    q_in = ",".join(f":q{i}" for i in range(len(queues)))
    kind_filter = ""
    k_params: dict[str, str] = {}
    if kinds:
        k_params = {f"k{i}": k for i, k in enumerate(kinds)}
        kind_filter = f" AND kind IN ({','.join(f':k{i}' for i in range(len(kinds)))})"

    # tasks of paused/cancelled documents are not claimed
    doc_filter = (
        " AND (document_id IS NULL OR document_id NOT IN "
        "(SELECT id FROM documents WHERE status IN ('paused','cancelled')))"
    )
    sub = (
        f"SELECT id FROM tasks WHERE status='pending' AND queue IN ({q_in}) AND run_after <= :now"
        f"{kind_filter}{doc_filter} ORDER BY priority, id LIMIT :lim"
    )
    if not IS_SQLITE:
        sub += " FOR UPDATE SKIP LOCKED"
    sql = text(
        f"UPDATE tasks SET status='running', locked_by=:w, locked_at=:now, attempts=attempts+1 "
        f"WHERE id IN ({sub}) RETURNING id"
    )
    ids = [r[0] for r in db.execute(sql, {"w": worker_id, "now": now, "lim": limit, **q_params, **k_params})]
    db.commit()
    if not ids:
        return []
    return list(db.query(Task).filter(Task.id.in_(ids)).order_by(Task.priority, Task.id))


def complete(db: Session, task: Task) -> None:
    task.status = "done"
    task.finished_at = utcnow()
    task.error = None
    db.commit()


def fail(db: Session, task: Task, error: str, retry: bool = True) -> bool:
    """Mark failure. Returns True if the task will be retried."""
    task.error = error[-4000:]
    if retry and task.attempts < task.max_attempts:
        task.status = "pending"
        task.locked_by = None
        task.run_after = utcnow() + timedelta(seconds=5 * (2 ** (task.attempts - 1)))
        db.commit()
        return True
    task.status = "failed"
    task.finished_at = utcnow()
    db.commit()
    return False


def requeue_stale(db: Session) -> int:
    """Return tasks locked by crashed workers to the queue."""
    cutoff = utcnow() - timedelta(seconds=settings.task_lock_timeout_s)
    res = db.execute(
        update(Task)
        .where(Task.status == "running", Task.locked_at < cutoff)
        .values(status="pending", locked_by=None)
    )
    db.commit()
    return res.rowcount or 0


def cancel_document_tasks(db: Session, document_id: str) -> None:
    db.execute(
        update(Task)
        .where(Task.document_id == document_id, Task.status == "pending")
        .values(status="cancelled", finished_at=utcnow())
    )


def log_event(
    db: Session,
    document_id: str,
    kind: str,
    message: str = "",
    level: str = "info",
    page_id: str | None = None,
    data: dict | None = None,
) -> None:
    db.add(Event(document_id=document_id, kind=kind, message=message, level=level, page_id=page_id, data=data or {}))
