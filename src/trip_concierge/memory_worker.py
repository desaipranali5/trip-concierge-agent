"""Asynchronous background memory extraction and consolidation worker.

Expensive memory consolidation and compaction run off the user-facing request
path via an ``asyncio.Queue`` task so chat latency stays low.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from trip_concierge.context_memory import ConversationCompactor
from trip_concierge.observability import emit_event, get_structured_logger
from trip_concierge.pii_redactor import redact_pii
from trip_concierge.session_store import PersistentSessionStore


@dataclass(frozen=True)
class MemoryJob:
  session_id: str
  traveler_id: str
  latest_message: str


class AsyncMemoryConsolidator:
  """Runs compaction and memory note persistence in a background asyncio task."""

  def __init__(
      self,
      store: PersistentSessionStore,
      compactor: ConversationCompactor | None = None,
  ) -> None:
    self._store = store
    self._compactor = compactor or ConversationCompactor()
    self._queue: asyncio.Queue[MemoryJob | None] = asyncio.Queue()
    self._task: asyncio.Task[None] | None = None
    self._logger = get_structured_logger("trip_concierge.memory_worker")

  def start(self) -> None:
    if self._task is None or self._task.done():
      self._task = asyncio.create_task(self._worker_loop())

  def enqueue_turn(
      self, *, session_id: str, traveler_id: str, latest_message: str
  ) -> None:
    """Queues a non-blocking memory consolidation job."""
    self._queue.put_nowait(
        MemoryJob(
            session_id=session_id,
            traveler_id=traveler_id,
            latest_message=latest_message,
        )
    )

  async def _worker_loop(self) -> None:
    while True:
      job = await self._queue.get()
      if job is None:
        self._queue.task_done()
        break
      try:
        await self._process_job(job)
      except Exception as exc:  # noqa: BLE001
        emit_event(
            self._logger,
            "memory_consolidation_error",
            session_id=job.session_id,
            error=str(exc),
        )
      finally:
        self._queue.task_done()

  async def _process_job(self, job: MemoryJob) -> None:
    # Yield control to simulate/allow async I/O without blocking callers.
    await asyncio.sleep(0)
    turns = self._store.get_turns(job.session_id)
    summary = self._store.get_summary(job.session_id)
    compacted = self._compactor.compact(turns, existing_summary=summary)
    if compacted.compacted_turn_count > 0:
      self._store.save_summary(job.session_id, compacted.summary)

    sanitized_note = redact_pii(job.latest_message)[:240]
    self._store.save_consolidated_memory(
        job.traveler_id,
        job.session_id,
        f"Memory digest: {sanitized_note}",
    )
    emit_event(
        self._logger,
        "memory_consolidated",
        session_id=job.session_id,
        compacted_turns=compacted.compacted_turn_count,
    )

  async def flush_and_stop(self) -> None:
    """Drains queued memory jobs and terminates the background worker cleanly."""
    if self._task is None:
      return
    await self._queue.put(None)
    await self._queue.join()
    await self._task
