"""Root ADK Coordinator agent and production App configuration for Travel Planner."""

from __future__ import annotations

from google.adk.agents import LlmAgent
from google.adk.agents.context_cache_config import ContextCacheConfig
from google.adk.apps.app import App, EventsCompactionConfig, ResumabilityConfig
from google.adk.apps.llm_event_summarizer import LlmEventSummarizer
from google.adk.models.google_llm import Gemini
from google.adk.tools import preload_memory

from .config import AppConfig, TaskComplexityTier, get_config
from .observability import PiiRedactor, configure_structured_logging, configure_tracing
from .plugins import (
    AsyncMemoryConsolidationPlugin,
    ObservabilityPlugin,
    TravelGuardrailsPlugin,
)
from .prompts import COORDINATOR_INSTRUCTION
from .sub_agents import build_feedback_reassignment_agent, build_trip_planning_pipeline
from .tools import confirm_and_lock_trip_booking_tool


def build_travel_planner_app(
    config: AppConfig | None = None,
) -> tuple[LlmAgent, App, AsyncMemoryConsolidationPlugin]:
    """Assemble the complete Travel Planner Coordinator, ADK App, and observability stack.

    Wires:
    - Structured JSON logging with PII redaction + OpenTelemetry distributed tracing.
    - Multi-agent hierarchy: Coordinator -> Sequential + Parallel Pipeline + Feedback Reassigner.
    - Strategic Model Routing (Flash for fast routing/lookups/critic/compaction, Pro for planning).
    - ADK ``EventsCompactionConfig`` + ``ContextCacheConfig`` for context bloat management.
    - ADK ``ResumabilityConfig(is_resumable=True)`` for Human-in-the-Loop booking confirmation.
    - Global ADK plugins: Guardrails, Intent-vs-Outcome Observability, and Async Memory Consolidation.
    """
    cfg = config or get_config()
    redactor = PiiRedactor(
        project_id=cfg.persistence.gcp_project_id,
        enable_cloud_dlp=cfg.security.enable_cloud_dlp,
    )
    configure_structured_logging(level=cfg.security.log_level, redactor=redactor)
    tracer = configure_tracing(cfg)

    trip_planning_pipeline = build_trip_planning_pipeline(cfg)
    feedback_reassignment_agent = build_feedback_reassignment_agent(cfg)

    coordinator = LlmAgent(
        name="travel_concierge_coordinator",
        model=cfg.models.select_model(TaskComplexityTier.FAST_ROUTING),
        description=(
            "Root Travel Planner Concierge that gathers destination category (beach/mountain/city) "
            "and budget caps, orchestrates research and itinerary synthesis, handles user feedback "
            "and reassignment, and gates booking behind human-in-the-loop confirmation."
        ),
        instruction=COORDINATOR_INSTRUCTION,
        tools=[
            confirm_and_lock_trip_booking_tool,
            preload_memory,
        ],
        sub_agents=[
            trip_planning_pipeline,
            feedback_reassignment_agent,
        ],
    )

    guardrails_plugin = TravelGuardrailsPlugin(config=cfg, redactor=redactor)
    observability_plugin = ObservabilityPlugin(tracer=tracer, redactor=redactor)
    memory_plugin = AsyncMemoryConsolidationPlugin(redactor=redactor, tracer=tracer)

    compaction_llm = Gemini(
        model=cfg.models.select_model(TaskComplexityTier.HISTORY_COMPACTION)
    )
    compaction_config = EventsCompactionConfig(
        summarizer=LlmEventSummarizer(llm=compaction_llm),
        compaction_interval=cfg.compaction.compaction_interval,
        overlap_size=cfg.compaction.overlap_size,
        token_threshold=cfg.compaction.token_threshold,
        event_retention_size=cfg.compaction.event_retention_size,
    )

    context_cache_config = ContextCacheConfig(
        cache_intervals=10,
        ttl_seconds=1800,
        min_tokens=2048,
    )

    travel_app = App(
        name=cfg.app_name,
        root_agent=coordinator,
        plugins=[
            guardrails_plugin,
            observability_plugin,
            memory_plugin,
        ],
        events_compaction_config=compaction_config,
        context_cache_config=context_cache_config,
        resumability_config=ResumabilityConfig(is_resumable=True),
    )
    return coordinator, travel_app, memory_plugin


# Export both `root_agent` and `app` for `adk web`, `adk run`, `adk eval`, and `adk deploy`.
root_agent, app, memory_consolidation_plugin = build_travel_planner_app()
