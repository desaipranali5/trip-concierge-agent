"""Google ADK multi-agent orchestration wiring.

Implements:
- Coordinator (``LlmAgent``): ``trip_concierge_coordinator``
- Sequential pipeline (``SequentialAgent``): research -> budget/policy audit
- Refinement loop (``LoopAgent``): itinerary drafter <-> quality critic
- Booking agent (``LlmAgent``) gated behind ``LongRunningFunctionTool`` HITL stop
- ADK ``App`` configured with ``EventsCompactionConfig`` and ``ContextCacheConfig``
"""

from __future__ import annotations

from typing import Any

from trip_concierge.config import AppConfig, load_config
from trip_concierge.context_memory import (
    build_adk_compaction_config,
    build_adk_context_cache_config,
)
from trip_concierge.guardrails import TripConciergeGuardrailPlugin
from trip_concierge.model_router import select_model
from trip_concierge.prompts import (
    BOOKING_INSTRUCTION,
    BUDGET_AUDITOR_INSTRUCTION,
    COORDINATOR_INSTRUCTION,
    CRITIC_INSTRUCTION,
    DRAFTER_INSTRUCTION,
    RESEARCH_INSTRUCTION,
)
from trip_concierge.secrets import SecretManagerProvider
from trip_concierge.tools import (
    calculate_itinerary_budget,
    check_travel_policy_compliance,
    execute_confirmed_booking,
    request_booking_confirmation,
    retrieve_traveler_preferences,
    save_traveler_preference,
    search_flight_options,
    search_hotel_availability,
)
from trip_concierge.tracing import configure_tracing


def build_agent_app(config: AppConfig | None = None) -> tuple[Any, Any]:
  """Builds the ADK ``root_agent`` and ``App`` with full observability and guardrails."""
  from google.adk.agents import LlmAgent, LoopAgent, SequentialAgent  # pylint: disable=g-import-not-at-top
  from google.adk.apps.app import App  # pylint: disable=g-import-not-at-top
  from google.adk.tools import LongRunningFunctionTool  # pylint: disable=g-import-not-at-top

  cfg = config or load_config()
  configure_tracing(
      "trip-concierge-agent",
      enable_cloud_trace=cfg.enable_cloud_trace,
      project_id=cfg.project_id,
  )
  _ = SecretManagerProvider(
      project_id=cfg.project_id, ttl_seconds=cfg.secret_cache_ttl_seconds
  )
  guardrail_plugin = TripConciergeGuardrailPlugin(
      model_armor_template=cfg.model_armor_template
  )

  def _adk_before_tool(tool: Any, args: dict[str, Any], tool_context: Any) -> Any:
    allowed, error_msg = guardrail_plugin.before_tool_callback(
        tool_name=getattr(tool, "name", "unknown_tool"),
        agent_name=getattr(tool_context, "agent_name", "unknown_agent"),
        session_id=str(getattr(tool_context, "session_id", "default")),
        args=args,
    )
    if not allowed:
      return {"status": "error", "error_code": "POLICY_BLOCKED", "message": error_msg}
    return None

  def _adk_after_tool(
      tool: Any, args: dict[str, Any], tool_context: Any, tool_response: dict[str, Any]
  ) -> dict[str, Any]:
    del args
    return guardrail_plugin.after_tool_callback(
        tool_name=getattr(tool, "name", "unknown_tool"),
        agent_name=getattr(tool_context, "agent_name", "unknown_agent"),
        session_id=str(getattr(tool_context, "session_id", "default")),
        result=tool_response,
    )

  # Stage 1: Sequential research -> budget & policy audit pipeline.
  research_agent = LlmAgent(
      name="itinerary_researcher",
      model=select_model("lookup", cfg),
      instruction=RESEARCH_INSTRUCTION,
      tools=[
          search_flight_options,
          search_hotel_availability,
          retrieve_traveler_preferences,
          save_traveler_preference,
      ],
      before_tool_callback=_adk_before_tool,
      after_tool_callback=_adk_after_tool,
  )

  budget_auditor_agent = LlmAgent(
      name="budget_and_policy_auditor",
      model=select_model("policy_audit", cfg),
      instruction=BUDGET_AUDITOR_INSTRUCTION,
      tools=[calculate_itinerary_budget, check_travel_policy_compliance],
      before_tool_callback=_adk_before_tool,
      after_tool_callback=_adk_after_tool,
  )

  trip_planning_pipeline = SequentialAgent(
      name="trip_planning_pipeline",
      sub_agents=[research_agent, budget_auditor_agent],
  )

  # Stage 2: Bounded self-evaluation refinement loop.
  itinerary_drafter = LlmAgent(
      name="itinerary_drafter",
      model=select_model("formatting", cfg),
      instruction=DRAFTER_INSTRUCTION,
  )
  itinerary_critic = LlmAgent(
      name="itinerary_quality_critic",
      model=select_model("self_evaluation", cfg),
      instruction=CRITIC_INSTRUCTION,
  )
  itinerary_quality_loop = LoopAgent(
      name="itinerary_quality_loop",
      sub_agents=[itinerary_drafter, itinerary_critic],
      max_iterations=2,
  )

  # Stage 3: Human-in-the-loop gated booking execution agent.
  booking_agent = LlmAgent(
      name="booking_execution_agent",
      model=select_model("booking_review", cfg),
      instruction=BOOKING_INSTRUCTION,
      tools=[
          LongRunningFunctionTool(func=request_booking_confirmation),
          execute_confirmed_booking,
      ],
      before_tool_callback=_adk_before_tool,
      after_tool_callback=_adk_after_tool,
  )

  # Root Coordinator Agent.
  coordinator = LlmAgent(
      name="trip_concierge_coordinator",
      model=select_model("planning", cfg),
      instruction=COORDINATOR_INSTRUCTION,
      sub_agents=[trip_planning_pipeline, itinerary_quality_loop, booking_agent],
  )

  app = App(
      name="trip_concierge",
      root_agent=coordinator,
      events_compaction_config=build_adk_compaction_config(cfg),
      context_cache_config=build_adk_context_cache_config(),
  )
  return coordinator, app


def get_root_agent() -> Any:
  """Lazy entrypoint for ``adk web`` / ``adk deploy`` tooling."""
  root, _ = build_agent_app()
  return root
