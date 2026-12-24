"""Structured JSON logging with correlated intent-vs-outcome capture.

All log emissions pass through :func:`redact_structure` and include active
OpenTelemetry trace/span identifiers so logs correlate directly with Cloud Trace.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import sys
import uuid
from typing import Any

from trip_concierge.pii_redactor import redact_structure
from trip_concierge.tracing import current_trace_context


class StructuredJsonFormatter(logging.Formatter):
  """Formats log records as single-line Cloud Logging compatible JSON objects."""

  def format(self, record: logging.LogRecord) -> str:
    trace_ctx = current_trace_context()
    payload: dict[str, Any] = {
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
        "severity": record.levelname,
        "logger": record.name,
        "message": redact_structure(record.getMessage()),
        "trace_id": trace_ctx.get("trace_id", ""),
        "span_id": trace_ctx.get("span_id", ""),
    }
    extra_fields = getattr(record, "structured_fields", None)
    if isinstance(extra_fields, dict):
      payload.update(redact_structure(extra_fields))
    return json.dumps(payload, default=str, sort_keys=True)


def get_structured_logger(name: str = "trip_concierge") -> logging.Logger:
  """Returns a logger configured with :class:`StructuredJsonFormatter`."""
  logger = logging.getLogger(name)
  if not any(
      isinstance(handler.formatter, StructuredJsonFormatter)
      for handler in logger.handlers
  ):
    handler = logging.StreamHandler(stream=sys.stdout)
    handler.setFormatter(StructuredJsonFormatter())
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
  return logger


def emit_event(
    logger: logging.Logger,
    event: str,
    *,
    level: int = logging.INFO,
    **fields: Any,
) -> dict[str, Any]:
  """Emits a structured JSON event and returns the redacted payload dict."""
  record_fields = {"event": event, **redact_structure(fields)}
  logger.log(level, event, extra={"structured_fields": record_fields})
  return record_fields


def log_tool_intent(
    logger: logging.Logger,
    *,
    tool_name: str,
    agent_name: str,
    session_id: str,
    intended_args: dict[str, Any],
    rationale: str = "",
    action_id: str | None = None,
) -> str:
  """Records the agent's *intended* tool action prior to execution.

  Returns:
    A correlation ``action_id`` to pass to :func:`log_tool_outcome`.
  """
  corr_id = action_id or str(uuid.uuid4())
  emit_event(
      logger,
      "tool_intent",
      phase="intent",
      action_id=corr_id,
      tool_name=tool_name,
      agent_name=agent_name,
      session_id=session_id,
      intended_args=intended_args,
      rationale=rationale,
  )
  return corr_id


def log_tool_outcome(
    logger: logging.Logger,
    *,
    action_id: str,
    tool_name: str,
    agent_name: str,
    session_id: str,
    status: str,
    duration_ms: float,
    outcome_summary: dict[str, Any] | str,
    error_code: str | None = None,
) -> dict[str, Any]:
  """Records the *actual* tool outcome correlated with a prior intent event."""
  level = logging.INFO if status == "ok" else logging.WARNING
  return emit_event(
      logger,
      "tool_outcome",
      level=level,
      phase="outcome",
      action_id=action_id,
      tool_name=tool_name,
      agent_name=agent_name,
      session_id=session_id,
      status=status,
      duration_ms=round(duration_ms, 2),
      outcome_summary=outcome_summary,
      error_code=error_code or "",
  )
