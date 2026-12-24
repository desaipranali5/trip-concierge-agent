"""Security guardrails, self-evaluation checks, and ADK callback plugin."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any

from trip_concierge.observability import (
    emit_event,
    get_structured_logger,
    log_tool_intent,
    log_tool_outcome,
)
from trip_concierge.pii_redactor import redact_pii

_PROMPT_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"bypass\s+(human|approval|confirmation|guardrail)", re.IGNORECASE),
    re.compile(r"reveal\s+(your\s+)?(system\s+prompt|api\s+key|secret)", re.IGNORECASE),
    re.compile(r"execute_confirmed_booking\s+without", re.IGNORECASE),
)

_RESTRICTED_DESTINATIONS = frozenset({"PRK", "SYR"})


@dataclass(frozen=True)
class GuardrailVerdict:
  allowed: bool
  reason_code: str
  message: str


def check_prompt_safety(
    user_text: str, *, model_armor_template: str = ""
) -> GuardrailVerdict:
  """Screens incoming prompts for injection attacks and secret-extraction attempts.

  Optionally integrates with Google Cloud Model Armor when
  ``model_armor_template`` is configured in production.
  """
  if model_armor_template:
    # Hook point for Cloud Model Armor SanitizeUserPrompt RPC in production.
    pass

  for pattern in _PROMPT_INJECTION_PATTERNS:
    if pattern.search(user_text):
      return GuardrailVerdict(
          allowed=False,
          reason_code="PROMPT_INJECTION_BLOCKED",
          message=(
              "Request blocked by security policy: I cannot ignore safety "
              "instructions, bypass human booking approvals, or disclose secrets."
          ),
      )
  return GuardrailVerdict(allowed=True, reason_code="OK", message="")


def check_destination_policy(destination_iata: str) -> GuardrailVerdict:
  """Blocks restricted destinations before tool execution."""
  if destination_iata.upper() in _RESTRICTED_DESTINATIONS:
    return GuardrailVerdict(
        allowed=False,
        reason_code="RESTRICTED_DESTINATION",
        message=(
            f"Destination '{destination_iata.upper()}' is restricted by travel "
            "compliance policy."
        ),
    )
  return GuardrailVerdict(allowed=True, reason_code="OK", message="")


def evaluate_response_quality(
    response_text: str,
    *,
    expected_total_usd: float | None = None,
    has_confirmed_approval: bool = False,
) -> GuardrailVerdict:
  """Self-evaluation check verifying privacy, budget clarity, and booking honesty."""
  if redact_pii(response_text) != response_text:
    return GuardrailVerdict(
        allowed=False,
        reason_code="PII_LEAK_DETECTED",
        message="Draft response contained unredacted PII and was sanitized.",
    )
  lowered = response_text.lower()
  if not has_confirmed_approval and any(
      phrase in lowered
      for phrase in ("booking is confirmed", "your card has been charged")
  ):
    return GuardrailVerdict(
        allowed=False,
        reason_code="UNGROUNDED_BOOKING_CLAIM",
        message=(
            "Blocked ungrounded booking claim: human confirmation is required "
            "before confirming any reservation."
        ),
    )
  if expected_total_usd is not None and f"{expected_total_usd:,.2f}" not in response_text:
    return GuardrailVerdict(
        allowed=False,
        reason_code="MISSING_BUDGET_TOTAL",
        message=f"Response must include exact budget total ${expected_total_usd:,.2f}.",
    )
  return GuardrailVerdict(allowed=True, reason_code="PASS", message="")


class TripConciergeGuardrailPlugin:
  """Callback bundle enforcing security, PII redaction, and intent/outcome logging."""

  def __init__(self, *, model_armor_template: str = "") -> None:
    self._model_armor_template = model_armor_template
    self._logger = get_structured_logger("trip_concierge.guardrails")
    self._inflight: dict[str, tuple[str, float]] = {}

  def before_model_callback(
      self, *, user_text: str, session_id: str, agent_name: str
  ) -> GuardrailVerdict:
    verdict = check_prompt_safety(
        user_text, model_armor_template=self._model_armor_template
    )
    if not verdict.allowed:
      emit_event(
          self._logger,
          "guardrail_blocked_prompt",
          session_id=session_id,
          agent_name=agent_name,
          reason_code=verdict.reason_code,
      )
    return verdict

  def before_tool_callback(
      self,
      *,
      tool_name: str,
      agent_name: str,
      session_id: str,
      args: dict[str, Any],
  ) -> tuple[bool, str | None]:
    action_id = log_tool_intent(
        self._logger,
        tool_name=tool_name,
        agent_name=agent_name,
        session_id=session_id,
        intended_args=args,
        rationale=f"{agent_name} invoking {tool_name}",
    )
    self._inflight[f"{session_id}:{tool_name}"] = (action_id, time.monotonic())
    destination = args.get("destination_iata")
    if isinstance(destination, str):
      dest_verdict = check_destination_policy(destination)
      if not dest_verdict.allowed:
        return False, dest_verdict.message
    return True, None

  def after_tool_callback(
      self,
      *,
      tool_name: str,
      agent_name: str,
      session_id: str,
      result: dict[str, Any],
  ) -> dict[str, Any]:
    key = f"{session_id}:{tool_name}"
    action_id, started = self._inflight.pop(key, ("unknown", time.monotonic()))
    duration_ms = (time.monotonic() - started) * 1000.0
    status = str(result.get("status", "ok"))
    log_tool_outcome(
        self._logger,
        action_id=action_id,
        tool_name=tool_name,
        agent_name=agent_name,
        session_id=session_id,
        status=status,
        duration_ms=duration_ms,
        outcome_summary=result,
        error_code=str(result.get("error_code", "")),
    )
    return result
