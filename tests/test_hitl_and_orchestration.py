"""Tests for Multi-Agent Orchestration, Strategic Model Routing, Compaction, Persistence, and HITL."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from google.adk.agents import ParallelAgent, SequentialAgent
from google.adk.tools.tool_confirmation import ToolConfirmation

from travel_planner.agent import app, root_agent
from travel_planner.config import (
    AppConfig,
    ModelRoutingConfig,
    PersistenceSettings,
    TaskComplexityTier,
)
from travel_planner.services import create_session_service
from travel_planner.tools import (
    confirm_and_lock_trip_booking,
    confirm_and_lock_trip_booking_tool,
)


def test_multi_agent_patterns_and_strategic_model_routing() -> None:
    """Verify Coordinator -> Sequential -> Parallel + Critic + Pro/Flash strategic model routing."""
    assert root_agent.name == "travel_concierge_coordinator"
    assert len(root_agent.sub_agents) == 2

    pipeline = root_agent.sub_agents[0]
    assert isinstance(pipeline, SequentialAgent)
    assert pipeline.name == "trip_planning_pipeline"

    stage_names = [a.name for a in pipeline.sub_agents]
    assert stage_names == [
        "destination_advisor_agent",
        "parallel_trip_researcher",
        "itinerary_planner_agent",
        "itinerary_critic_agent",
        "itinerary_presenter_agent",
    ]

    parallel_stage = pipeline.sub_agents[1]
    assert isinstance(parallel_stage, ParallelAgent)
    assert [a.name for a in parallel_stage.sub_agents] == [
        "weather_analyst_agent",
        "flight_search_agent",
        "hotel_search_agent",
    ]

    # Strategic model routing: fast Flash for routing/research, Pro for itinerary planning.
    models = ModelRoutingConfig()
    assert root_agent.model == models.select_model(TaskComplexityTier.FAST_ROUTING)
    planner_agent = pipeline.sub_agents[2]
    assert planner_agent.model == models.select_model(TaskComplexityTier.COMPLEX_PLANNING)
    assert planner_agent.model != root_agent.model

    # Self-evaluation critic enforces structured Pydantic output_schema.
    critic_agent = pipeline.sub_agents[3]
    assert critic_agent.output_schema is not None


def test_app_configures_compaction_caching_resumability_and_plugins() -> None:
    """ADK App must configure EventsCompactionConfig, ContextCacheConfig, Resumability, and plugins."""
    assert app.events_compaction_config is not None
    assert app.events_compaction_config.compaction_interval >= 1
    assert app.events_compaction_config.token_threshold >= 1
    assert app.context_cache_config is not None
    assert app.resumability_config is not None
    assert app.resumability_config.is_resumable is True

    plugin_names = [p.name for p in app.plugins]
    assert "travel_guardrails_plugin" in plugin_names
    assert "observability_intent_outcome_plugin" in plugin_names
    assert "async_memory_consolidation_plugin" in plugin_names


def test_hitl_booking_confirmation_pause_approve_and_reject() -> None:
    """confirm_and_lock_trip_booking enforces Human-in-the-Loop confirmation before locking."""
    assert confirm_and_lock_trip_booking_tool._require_confirmation is True

    class _FakeToolContext:
        def __init__(self, confirmation: ToolConfirmation | None = None) -> None:
            self.tool_confirmation = confirmation
            self.state: dict = {}
            self.requested: list[dict] = []

        def request_confirmation(self, *, hint: str | None = None, payload=None) -> None:
            self.requested.append({"hint": hint, "payload": payload})

    # 1. Initial call without confirmation pauses and emits confirmation request.
    pause_ctx = _FakeToolContext(confirmation=None)
    paused = confirm_and_lock_trip_booking(
        destination="Cancun",
        flight_id="FL-CUN-102",
        hotel_id="HT-CUN-202",
        travel_month="July",
        num_nights=4,
        total_estimated_cost_usd=1340.0,
        tool_context=pause_ctx,  # type: ignore[arg-type]
    )
    assert paused["status"] == "awaiting_human_confirmation"
    assert paused["booking_reference"] is None
    assert len(pause_ctx.requested) == 1

    # 2. Human rejects confirmation -> returns rejection without booking.
    reject_ctx = _FakeToolContext(confirmation=ToolConfirmation(confirmed=False))
    rejected = confirm_and_lock_trip_booking(
        destination="Cancun",
        flight_id="FL-CUN-102",
        hotel_id="HT-CUN-202",
        travel_month="July",
        num_nights=4,
        total_estimated_cost_usd=1340.0,
        tool_context=reject_ctx,  # type: ignore[arg-type]
    )
    assert rejected["status"] == "rejected_by_user"
    assert rejected["booking_reference"] is None

    # 3. Human approves confirmation -> locks booking and stores reference in state.
    approve_ctx = _FakeToolContext(confirmation=ToolConfirmation(confirmed=True))
    confirmed = confirm_and_lock_trip_booking(
        destination="Cancun",
        flight_id="FL-CUN-102",
        hotel_id="HT-CUN-202",
        travel_month="July",
        num_nights=4,
        total_estimated_cost_usd=1340.0,
        tool_context=approve_ctx,  # type: ignore[arg-type]
    )
    assert confirmed["status"] == "confirmed"
    assert confirmed["booking_reference"].startswith("TRV-")
    assert approve_ctx.state["confirmed_booking_reference"] == confirmed["booking_reference"]


@pytest.mark.asyncio
async def test_persistent_database_session_service_survives_reload(tmp_path: Path) -> None:
    """DatabaseSessionService persists session state to SQLite across fresh service instances."""
    db_file = tmp_path / "sessions.db"
    cfg = AppConfig(
        persistence=PersistenceSettings(
            session_db_url=f"sqlite+aiosqlite:///{db_file}",
            use_vertex_ai_sessions=False,
        )
    )
    service_a = create_session_service(cfg)
    created = await service_a.create_session(
        app_name=cfg.app_name,
        user_id="u_persist",
        session_id="sess_persist_1",
        state={"user:preferred_category": "mountain"},
    )
    assert created.id == "sess_persist_1"

    # Re-open a brand new session service pointing to the same database file.
    service_b = create_session_service(cfg)
    reloaded = await service_b.get_session(
        app_name=cfg.app_name,
        user_id="u_persist",
        session_id="sess_persist_1",
    )
    assert reloaded is not None
    assert reloaded.state.get("user:preferred_category") == "mountain"

    # Verify clean SimpleNamespace helper isn't unused
    _ = SimpleNamespace(ok=True)
