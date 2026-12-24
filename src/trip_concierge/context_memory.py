"""Context bloat management: ADK event compaction, caching config, and sliding window."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from trip_concierge.config import AppConfig
from trip_concierge.pii_redactor import redact_pii


@dataclass(frozen=True)
class CompactionResult:
  """Outcome of running sliding-window compaction on conversation turns."""

  summary: str
  retained_turns: list[dict[str, str]]
  compacted_turn_count: int
  estimated_tokens_before: int
  estimated_tokens_after: int


def estimate_tokens(text: str) -> int:
  """Deterministic token estimate (~4 characters per token)."""
  return max(1, (len(text) + 3) // 4) if text else 0


class ConversationCompactor:
  """Bounds context window growth via sliding-window retention + rolling summary."""

  def __init__(
      self,
      *,
      max_tokens: int = 4000,
      keep_recent_turns: int = 4,
  ) -> None:
    self._max_tokens = max_tokens
    self._keep_recent_turns = keep_recent_turns

  def compact(
      self,
      turns: list[dict[str, str]],
      existing_summary: str = "",
  ) -> CompactionResult:
    """Compacts older turns into a PII-redacted rolling summary when over budget."""
    before_tokens = estimate_tokens(existing_summary) + sum(
        estimate_tokens(t.get("content", "")) for t in turns
    )
    if before_tokens <= self._max_tokens or len(turns) <= self._keep_recent_turns:
      return CompactionResult(
          summary=existing_summary,
          retained_turns=list(turns),
          compacted_turn_count=0,
          estimated_tokens_before=before_tokens,
          estimated_tokens_after=before_tokens,
      )

    cutoff = len(turns) - self._keep_recent_turns
    older = turns[:cutoff]
    recent = list(turns[cutoff:])

    bullet_lines = [existing_summary.strip()] if existing_summary.strip() else []
    for turn in older:
      role = turn.get("role", "user")
      snippet = redact_pii(turn.get("content", "")).replace("\n", " ")[:90]
      bullet_lines.append(f"- [{role}] {snippet}")

    # Keep the rolling summary bounded so repeated compactions stay small.
    merged_summary = "\n".join(bullet_lines[-8:])
    after_tokens = estimate_tokens(merged_summary) + sum(
        estimate_tokens(t.get("content", "")) for t in recent
    )
    return CompactionResult(
        summary=merged_summary,
        retained_turns=recent,
        compacted_turn_count=len(older),
        estimated_tokens_before=before_tokens,
        estimated_tokens_after=after_tokens,
    )


def build_adk_compaction_config(config: AppConfig) -> Any:
  """Constructs ADK ``EventsCompactionConfig`` when ``google-adk`` is installed."""
  from google.adk.apps.app import EventsCompactionConfig  # pylint: disable=g-import-not-at-top

  return EventsCompactionConfig(
      compaction_interval=config.compaction_interval,
      overlap_size=config.compaction_overlap,
  )


def build_adk_context_cache_config() -> Any:
  """Constructs ADK ``ContextCacheConfig`` for Gemini prefix caching."""
  from google.adk.agents.context_cache_config import ContextCacheConfig  # pylint: disable=g-import-not-at-top

  return ContextCacheConfig(
      min_tokens=2048,
      ttl_seconds=1800,
      cache_intervals=10,
  )
