"""Strategic model routing between fast Flash and reasoning Pro models."""

from __future__ import annotations

from typing import Literal

from trip_concierge.config import AppConfig

TaskComplexity = Literal[
    "lookup",
    "routing",
    "formatting",
    "summarization",
    "planning",
    "policy_audit",
    "self_evaluation",
    "booking_review",
]

_PRO_TASKS = frozenset({
    "planning",
    "policy_audit",
    "self_evaluation",
    "booking_review",
})


def select_model(task: TaskComplexity, config: AppConfig) -> str:
  """Selects the optimal Gemini model based on task complexity and latency needs.

  - Routes high-reasoning tasks (multi-step planning, policy audits, critique,
    and booking review) to ``config.reasoning_model_id`` (e.g., ``gemini-2.5-pro``).
  - Routes summarization to ``config.summary_model_id``.
  - Routes low-latency lookups, routing, and formatting to
    ``config.fast_model_id`` (e.g., ``gemini-2.5-flash``).
  """
  if task == "summarization":
    return config.summary_model_id
  if task in _PRO_TASKS:
    return config.reasoning_model_id
  return config.fast_model_id


def classify_prompt_complexity(user_prompt: str) -> TaskComplexity:
  """Heuristically classifies an incoming request for cost/latency routing."""
  lowered = user_prompt.lower()
  if any(word in lowered for word in ("policy", "compliance", "audit", "limit")):
    return "policy_audit"
  if any(word in lowered for word in ("book", "reserve", "purchase", "confirm")):
    return "booking_review"
  if any(
      word in lowered
      for word in ("itinerary", "compare", "multi-day", "optimize", "plan")
  ):
    return "planning"
  return "lookup"
