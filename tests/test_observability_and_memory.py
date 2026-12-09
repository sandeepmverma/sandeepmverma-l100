"""Unit tests for Structured JSON Logging, Intent vs Outcome capture, OTel tracing, and Async Memory."""

from __future__ import annotations

import asyncio
import json
import logging
from types import SimpleNamespace

import pytest
from google.adk.events.event import Event
from google.genai import types
from opentelemetry.sdk.trace import TracerProvider

from travel_planner.observability import (
    PiiRedactor,
    StructuredJsonFormatter,
    create_in_memory_span_processor,
)
from travel_planner.plugins import AsyncMemoryConsolidationPlugin, ObservabilityPlugin


class _ListLogHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(self.format(record))


@pytest.mark.asyncio
async def test_observability_plugin_logs_structured_json_intent_vs_outcome_and_otel_spans() -> None:
    """ObservabilityPlugin emits valid JSON Intent/Outcome logs with trace IDs and OTel spans."""
    exporter, processor = create_in_memory_span_processor()
    provider = TracerProvider()
    provider.add_span_processor(processor)
    tracer = provider.get_tracer("test-travel-planner")

    redactor = PiiRedactor()
    handler = _ListLogHandler()
    handler.setFormatter(StructuredJsonFormatter(redactor=redactor))

    plugin_logger = logging.getLogger("travel_planner.plugins")
    plugin_logger.setLevel(logging.INFO)
    plugin_logger.addHandler(handler)
    try:
        plugin = ObservabilityPlugin(tracer=tracer, redactor=redactor)
        tool = SimpleNamespace(name="search_flights_within_budget_cap")
        tool_ctx = SimpleNamespace(
            agent_name="flight_search_agent",
            invocation_id="inv-123",
            function_call_id="fc-1",
            session=SimpleNamespace(id="sess-456"),
        )

        await plugin.before_tool_callback(
            tool=tool,
            tool_args={"destination": "Cancun", "flight_cap_usd": 500, "email": "user@test.com"},
            tool_context=tool_ctx,
        )
        await plugin.after_tool_callback(
            tool=tool,
            tool_args={"destination": "Cancun", "flight_cap_usd": 500},
            tool_context=tool_ctx,
            result={"status": "success", "recommended_flight": {"flight_id": "FL-CUN-102"}},
        )
    finally:
        plugin_logger.removeHandler(handler)

    parsed_logs = [json.loads(line) for line in handler.records]
    assert len(parsed_logs) == 2

    intent_log, outcome_log = parsed_logs
    assert intent_log["phase"] == "INTENT"
    assert intent_log["tool_name"] == "search_flights_within_budget_cap"
    assert intent_log["trace_id"] is not None
    assert intent_log["span_id"] is not None
    # Verify PII was scrubbed from structured log metadata
    assert "user@test.com" not in json.dumps(intent_log)
    assert "[REDACTED_EMAIL]" in json.dumps(intent_log)

    assert outcome_log["phase"] == "OUTCOME"
    assert outcome_log["trace_id"] == intent_log["trace_id"]
    assert outcome_log["latency_ms"] >= 0
    assert outcome_log["metadata"]["outcome_status"] == "success"

    spans = exporter.get_finished_spans()
    assert any(s.name == "tool.search_flights_within_budget_cap" for s in spans)


@pytest.mark.asyncio
async def test_async_memory_plugin_runs_in_background_and_redacts_pii() -> None:
    """AsyncMemoryConsolidationPlugin must not block caller and must redact PII before storage."""
    saved_sessions: list[object] = []
    started = asyncio.Event()
    release = asyncio.Event()

    class _SlowMemoryService:
        async def add_session_to_memory(self, session: object) -> None:
            started.set()
            await release.wait()
            saved_sessions.append(session)

    plugin = AsyncMemoryConsolidationPlugin(redactor=PiiRedactor())
    event = Event(
        author="user",
        content=types.Content(
            role="user",
            parts=[types.Part.from_text(text="Book beach trip, email me at traveler@example.com")],
        ),
    )
    session = SimpleNamespace(
        id="sess-mem-1",
        user_id="user-1",
        app_name="travel_planner",
        events=[event],
        state={"notes": "Phone 415-555-0100"},
    )
    inv_ctx = SimpleNamespace(memory_service=_SlowMemoryService(), session=session)

    # after_run_callback must return immediately while memory consolidation awaits `release`.
    await plugin.after_run_callback(invocation_context=inv_ctx)
    await asyncio.wait_for(started.wait(), timeout=2.0)
    assert len(saved_sessions) == 0, "Memory consolidation should still be running in background"

    release.set()
    await plugin.drain_background_tasks(timeout_seconds=2.0)

    assert len(saved_sessions) == 1
    persisted = saved_sessions[0]
    persisted_text = persisted.events[0].content.parts[0].text
    assert "traveler@example.com" not in persisted_text
    assert "[REDACTED_EMAIL]" in persisted_text
    assert "415-555-0100" not in persisted.state["notes"]
