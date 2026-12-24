"""Persistent session state and long-term traveler memory storage.

Provides:
- :class:`PersistentSessionStore`: durable SQLite-backed conversation history,
  compacted rolling summaries, and traveler preferences (all scrubbed for PII
  before persistence).
- :func:`create_adk_session_service`: factory returning
  ``VertexAiSessionService`` in Vertex AI deployments or
  ``DatabaseSessionService`` for local persistent runs.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from typing import Any

from trip_concierge.config import AppConfig
from trip_concierge.pii_redactor import redact_pii


class PersistentSessionStore:
  """SQLite-backed durable store for sessions, summaries, and preferences."""

  def __init__(self, db_path: str = "./sessions.db") -> None:
    self._db_path = db_path
    self._conn = sqlite3.connect(db_path, check_same_thread=False)
    self._conn.row_factory = sqlite3.Row
    self._init_schema()

  def _init_schema(self) -> None:
    self._conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY,
            traveler_id TEXT NOT NULL,
            rolling_summary TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS turns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(session_id) REFERENCES sessions(session_id)
        );
        CREATE TABLE IF NOT EXISTS traveler_preferences (
            traveler_id TEXT NOT NULL,
            preference_key TEXT NOT NULL,
            preference_value TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY(traveler_id, preference_key)
        );
        CREATE TABLE IF NOT EXISTS consolidated_memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            traveler_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            memory_note TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    self._conn.commit()

  def _now(self) -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()

  def upsert_session(self, session_id: str, traveler_id: str) -> None:
    self._conn.execute(
        """
        INSERT INTO sessions (session_id, traveler_id, rolling_summary, updated_at)
        VALUES (?, ?, '', ?)
        ON CONFLICT(session_id) DO UPDATE SET updated_at = excluded.updated_at
        """,
        (session_id, traveler_id, self._now()),
    )
    self._conn.commit()

  def append_turn(
      self, session_id: str, traveler_id: str, role: str, content: str
  ) -> None:
    self.upsert_session(session_id, traveler_id)
    scrubbed = redact_pii(content)
    self._conn.execute(
        """
        INSERT INTO turns (session_id, role, content, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (session_id, role, scrubbed, self._now()),
    )
    self._conn.commit()

  def get_turns(self, session_id: str) -> list[dict[str, str]]:
    rows = self._conn.execute(
        "SELECT role, content, created_at FROM turns WHERE session_id = ? ORDER BY id ASC",
        (session_id,),
    ).fetchall()
    return [dict(row) for row in rows]

  def save_summary(self, session_id: str, summary: str) -> None:
    self._conn.execute(
        "UPDATE sessions SET rolling_summary = ?, updated_at = ? WHERE session_id = ?",
        (redact_pii(summary), self._now(), session_id),
    )
    self._conn.commit()

  def get_summary(self, session_id: str) -> str:
    row = self._conn.execute(
        "SELECT rolling_summary FROM sessions WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    return str(row["rolling_summary"]) if row else ""

  def save_preference(
      self, traveler_id: str, preference_key: str, preference_value: str
  ) -> None:
    self._conn.execute(
        """
        INSERT INTO traveler_preferences (
            traveler_id, preference_key, preference_value, updated_at
        ) VALUES (?, ?, ?, ?)
        ON CONFLICT(traveler_id, preference_key) DO UPDATE SET
            preference_value = excluded.preference_value,
            updated_at = excluded.updated_at
        """,
        (traveler_id, preference_key, redact_pii(preference_value), self._now()),
    )
    self._conn.commit()

  def get_preferences(self, traveler_id: str) -> dict[str, str]:
    rows = self._conn.execute(
        "SELECT preference_key, preference_value FROM traveler_preferences WHERE traveler_id = ?",
        (traveler_id,),
    ).fetchall()
    return {str(r["preference_key"]): str(r["preference_value"]) for r in rows}

  def save_consolidated_memory(
      self, traveler_id: str, session_id: str, memory_note: str
  ) -> None:
    self._conn.execute(
        """
        INSERT INTO consolidated_memories (traveler_id, session_id, memory_note, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (traveler_id, session_id, redact_pii(memory_note), self._now()),
    )
    self._conn.commit()

  def get_consolidated_memories(self, traveler_id: str) -> list[str]:
    rows = self._conn.execute(
        "SELECT memory_note FROM consolidated_memories WHERE traveler_id = ? ORDER BY id ASC",
        (traveler_id,),
    ).fetchall()
    return [str(r["memory_note"]) for r in rows]

  def close(self) -> None:
    self._conn.close()


def create_adk_session_service(config: AppConfig) -> Any:
  """Creates the configured ADK session backend (Vertex AI or Database)."""
  if config.session_backend == "vertex" and config.project_id:
    from google.adk.sessions import VertexAiSessionService  # pylint: disable=g-import-not-at-top

    return VertexAiSessionService(
        project=config.project_id,
        location=config.location,
    )
  from google.adk.sessions import DatabaseSessionService  # pylint: disable=g-import-not-at-top

  return DatabaseSessionService(db_url=f"sqlite:///{config.session_db_path}")
