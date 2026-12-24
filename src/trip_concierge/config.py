"""Typed runtime configuration loaded strictly from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class AppConfig:
  """Runtime configuration for the Trip Concierge multi-agent system.

  Attributes:
    project_id: GCP project ID used for Secret Manager, Cloud Trace, and Vertex AI.
    location: Vertex AI location (defaults to ``global`` for Gemini models).
    use_vertex_ai: Whether to route model calls through Vertex AI.
    fast_model_id: Low-latency model for lookups, routing, and formatting.
    reasoning_model_id: High-capability model for planning, policy audit, and critique.
    summary_model_id: Fast model for asynchronous memory summarization.
    session_backend: Session storage backend (``sqlite`` or ``vertex``).
    session_db_path: Local SQLite file path when ``session_backend`` is ``sqlite``.
    max_context_tokens: Token ceiling before sliding-window history compaction runs.
    compaction_interval: Turn count between ADK event compaction sweeps.
    compaction_overlap: Number of recent turns preserved verbatim during compaction.
    enable_cloud_dlp: Whether to invoke Google Cloud DLP in addition to local regex scrubbing.
    enable_cloud_trace: Whether to export OpenTelemetry spans to Cloud Trace.
    model_armor_template: Optional Cloud Model Armor template resource name.
    max_trip_budget_usd: Default hard ceiling enforced by policy guardrails.
    partner_api_secret_id: Secret Manager secret ID for simulated partner booking APIs.
    secret_cache_ttl_seconds: In-memory TTL for fetched Secret Manager values.
  """

  project_id: str = ""
  location: str = "global"
  use_vertex_ai: bool = True
  fast_model_id: str = "gemini-2.5-flash"
  reasoning_model_id: str = "gemini-2.5-pro"
  summary_model_id: str = "gemini-2.5-flash"
  session_backend: str = "sqlite"
  session_db_path: str = "./sessions.db"
  max_context_tokens: int = 4000
  compaction_interval: int = 6
  compaction_overlap: int = 2
  enable_cloud_dlp: bool = False
  enable_cloud_trace: bool = False
  model_armor_template: str = ""
  max_trip_budget_usd: float = 5000.0
  partner_api_secret_id: str = "trip-concierge-partner-api-key"
  secret_cache_ttl_seconds: int = 300


def _as_bool(raw: str | None, default: bool) -> bool:
  if raw is None:
    return default
  return raw.strip().lower() in {"1", "true", "yes", "on"}


def load_config() -> AppConfig:
  """Constructs an :class:`AppConfig` from process environment variables."""
  return AppConfig(
      project_id=os.getenv("GOOGLE_CLOUD_PROJECT", ""),
      location=os.getenv("GOOGLE_CLOUD_LOCATION", "global"),
      use_vertex_ai=_as_bool(os.getenv("USE_VERTEX_AI"), True),
      fast_model_id=os.getenv("FAST_MODEL_ID", "gemini-2.5-flash"),
      reasoning_model_id=os.getenv("REASONING_MODEL_ID", "gemini-2.5-pro"),
      summary_model_id=os.getenv("SUMMARY_MODEL_ID", "gemini-2.5-flash"),
      session_backend=os.getenv("SESSION_BACKEND", "sqlite").strip().lower(),
      session_db_path=os.getenv("SESSION_DB_PATH", "./sessions.db"),
      max_context_tokens=int(os.getenv("MAX_CONTEXT_TOKENS", "4000")),
      compaction_interval=int(os.getenv("COMPACTION_INTERVAL", "6")),
      compaction_overlap=int(os.getenv("COMPACTION_OVERLAP", "2")),
      enable_cloud_dlp=_as_bool(os.getenv("ENABLE_CLOUD_DLP"), False),
      enable_cloud_trace=_as_bool(os.getenv("ENABLE_CLOUD_TRACE"), False),
      model_armor_template=os.getenv("MODEL_ARMOR_TEMPLATE", ""),
      max_trip_budget_usd=float(os.getenv("MAX_TRIP_BUDGET_USD", "5000")),
      partner_api_secret_id=os.getenv(
          "PARTNER_API_SECRET_ID", "trip-concierge-partner-api-key"
      ),
      secret_cache_ttl_seconds=int(os.getenv("SECRET_CACHE_TTL_SECONDS", "300")),
  )
