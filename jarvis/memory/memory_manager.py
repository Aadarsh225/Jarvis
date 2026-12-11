"""Long-term memory: facts the user explicitly approved.

- Stored in JARVIS's own SQLite file (data/jarvis.db), separate from the
  audit log. The audit log records memory ids, never their content.
- A fact is only saved through the confirmed ``remember`` action.
- Sensitive content is refused (see security/content_policy.py).
- The user can list and delete facts at any time (Settings > Memory).
- Conversation history is not stored here. It lives in RAM only.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from jarvis.audit.audit_logger import AuditLogger, NullAuditLogger
from jarvis.security.action_validator import normalize_text
from jarvis.security.content_policy import memory_refusal_reason
from jarvis.tools.executor import ToolExecutionError, ToolExecutor

MAX_FACTS = 200
MAX_FACT_LENGTH = 500


@dataclass(frozen=True)
class MemoryFact:
    fact_id: int
    text: str
    created_at: float


class MemoryManager:
    def __init__(
        self,
        db_path: str | Path,
        audit: AuditLogger | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self.audit = audit or NullAuditLogger()
        self._clock = clock
        self._lock = threading.Lock()
        if str(db_path) != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(db_path), check_same_thread=False)
        self._db.execute("PRAGMA secure_delete = ON")  # overwrite deleted facts on disk
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS memories ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL UNIQUE, created_at REAL NOT NULL)"
        )
        self._db.commit()
        self.use_in_conversations = True

    def prompt_facts(self) -> list[str]:
        """Facts to include in the AI prompt (none if the user switched this off)."""
        return self.texts() if self.use_in_conversations else []

    def add(self, text: str) -> MemoryFact:
        text = normalize_text(text or "")  # identical to what the dialog showed
        if not text:
            raise ToolExecutionError("there's nothing to remember")
        if len(text) > MAX_FACT_LENGTH:
            raise ToolExecutionError("that's too long to remember")
        reason = memory_refusal_reason(text)
        if reason:
            raise ToolExecutionError(reason)
        with self._lock:
            existing = self._db.execute("SELECT id, text, created_at FROM memories WHERE text=?", (text,)).fetchone()
            if existing:
                return MemoryFact(*existing)
            count = self._db.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
            if count >= MAX_FACTS:
                raise ToolExecutionError(f"memory is full ({MAX_FACTS} facts); delete some in Settings")
            cursor = self._db.execute(
                "INSERT INTO memories (text, created_at) VALUES (?, ?)", (text, self._clock())
            )
            self._db.commit()
            fact = MemoryFact(cursor.lastrowid, text, self._clock())
        self.audit.record("memory_saved", memory_id=fact.fact_id)
        return fact

    def list(self) -> list[MemoryFact]:
        with self._lock:
            rows = self._db.execute("SELECT id, text, created_at FROM memories ORDER BY id").fetchall()
        return [MemoryFact(*row) for row in rows]

    def texts(self) -> list[str]:
        return [f.text for f in self.list()]

    def delete(self, fact_id: int) -> bool:
        with self._lock:
            cursor = self._db.execute("DELETE FROM memories WHERE id=?", (int(fact_id),))
            self._db.commit()
        if cursor.rowcount:
            self.audit.record("memory_deleted", memory_id=int(fact_id))
        return cursor.rowcount > 0

    def clear(self) -> int:
        with self._lock:
            cursor = self._db.execute("DELETE FROM memories")
            self._db.commit()
            self._db.execute("VACUUM")  # don't leave deleted text in free pages
        self.audit.record("memory_cleared", count=cursor.rowcount)
        return cursor.rowcount

    def remember(self, params: dict[str, Any]) -> str:
        # Reached only via run_confirmed() after the user approved this fact.
        fact = self.add(params["fact"])
        return f"I'll remember that: {fact.text}"

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def register(self, executor: ToolExecutor) -> None:
        executor.register("remember", self.remember)
