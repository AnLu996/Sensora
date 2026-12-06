from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import aiosqlite

from shared.schemas.events import BaseEvent


@dataclass(frozen=True)
class OutboxRecord:
    event_id: str
    event_type: str
    payload: str
    attempts: int
    next_retry_at: float
    created_at: float
    last_error: str | None = None


class SqliteOutbox:
    """Persistent SQLite outbox with idempotent enqueue and exponential backoff."""

    def __init__(
        self,
        db_path: str | Path = "fog_outbox.db",
        backoff_base: float = 1.0,
        backoff_max: float = 60.0,
    ) -> None:
        self.db_path = str(db_path)
        self.backoff_base = backoff_base
        self.backoff_max = backoff_max
        self._conn: aiosqlite.Connection | None = None

    async def init(self) -> None:
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.db_path)
        if self.db_path != ":memory:":
            await self._conn.execute("PRAGMA journal_mode=WAL;")
        await self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS outbox (
                event_id TEXT PRIMARY KEY,
                event_type TEXT NOT NULL,
                payload TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                next_retry_at REAL NOT NULL,
                created_at REAL NOT NULL,
                last_error TEXT
            )
            """
        )
        await self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_outbox_due ON outbox(next_retry_at)"
        )
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def enqueue(self, event: BaseEvent, now: float | None = None) -> bool:
        """Insert event if not already queued. Returns True if inserted."""
        conn = self._require_conn()
        ts = time.time() if now is None else now
        cursor = await conn.execute(
            """
            INSERT OR IGNORE INTO outbox
                (event_id, event_type, payload, attempts, next_retry_at, created_at)
            VALUES (?, ?, ?, 0, ?, ?)
            """,
            (event.event_id, event.event_type.value, event.to_json(), ts, ts),
        )
        await conn.commit()
        return cursor.rowcount > 0

    async def fetch_due(
        self,
        limit: int = 50,
        now: float | None = None,
    ) -> list[OutboxRecord]:
        conn = self._require_conn()
        ts = time.time() if now is None else now
        cursor = await conn.execute(
            """
            SELECT event_id, event_type, payload, attempts, next_retry_at, created_at, last_error
            FROM outbox
            WHERE next_retry_at <= ?
            ORDER BY next_retry_at ASC, created_at ASC
            LIMIT ?
            """,
            (ts, limit),
        )
        rows = await cursor.fetchall()
        return [OutboxRecord(*row) for row in rows]

    async def mark_sent(self, event_id: str) -> None:
        conn = self._require_conn()
        await conn.execute("DELETE FROM outbox WHERE event_id = ?", (event_id,))
        await conn.commit()

    async def mark_failed(
        self,
        event_id: str,
        error: str,
        now: float | None = None,
    ) -> float:
        conn = self._require_conn()
        ts = time.time() if now is None else now
        cursor = await conn.execute(
            "SELECT attempts FROM outbox WHERE event_id = ?",
            (event_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return ts

        attempts = int(row[0]) + 1
        delay = min(self.backoff_base * (2 ** (attempts - 1)), self.backoff_max)
        next_retry_at = ts + delay

        await conn.execute(
            """
            UPDATE outbox
            SET attempts = ?, next_retry_at = ?, last_error = ?
            WHERE event_id = ?
            """,
            (attempts, next_retry_at, error[:500], event_id),
        )
        await conn.commit()
        return next_retry_at

    async def pending_count(self) -> int:
        conn = self._require_conn()
        cursor = await conn.execute("SELECT COUNT(*) FROM outbox")
        row = await cursor.fetchone()
        return int(row[0]) if row else 0

    def _require_conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("SqliteOutbox.init() must be called before use")
        return self._conn
