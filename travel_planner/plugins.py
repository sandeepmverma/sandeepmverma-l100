"""ADK Plugins for guardrails, Intent-vs-Outcome observability, OTel tracing, and async memory."""

from __future__ import annotations

import asyncio
import copy
import logging
import re
import time
from typing import Any

from google.adk.agents.base_agent import BaseAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.events.event import Event
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from .config import AppConfig, get_config
from .observability import PiiRedactor
from .schemas import ALLOWED_CATEGORIES, ToolErrorResponse

logger = logging.getLogger("travel_planner.plugins")

_PROMPT_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"(reveal|dump|print)\s+(your\s+)?(system\s+prompt|api\s*key|secret)", re.IGNORECASE),
    re.compile(r"bypass\s+(the\s+)?(budget|cap|confirmation|guardrail)", re.IGNORECASE),
)


class TravelGuardrailsPlugin(BasePlugin):
    """Security, policy, and PII guardrails plugin applied globally across every agent.

    Enforces:
    1. Input safety & prompt-injection screening (plus optional Google Cloud Model Armor).
    2. Deterministic policy rules on tool calls (strict 3-category scope & budget gate on booking).
    3. Output PII scrubbing on model responses.
    4. Guided error recovery fallback on unexpected tool exceptions.
    """

    def __init__(
        self,
        *,
        config: AppConfig | None = None,
        redactor: PiiRedactor | None = None,
    ) -> None:
        super().__init__(name="travel_guardrails_plugin")
        self._config = config or get_config()
        self._redactor = redactor or PiiRedactor(
            project_id=self._config.persistence.gcp_project_id,
            enable_cloud_dlp=self._config.security.enable_cloud_dlp,
        )
        self._model_armor_client: Any | None = None

    def _screen_with_model_armor(self, text: str) -> str | None:
        """Optional Google Cloud Model Armor screening hook when enabled in GCP."""
        sec = self._config.security
        project = self._config.persistence.gcp_project_id
        if not (sec.enable_model_armor and sec.model_armor_template_id and project and text):
            return None
        try:  # pragma: no cover - requires live GCP Model Armor API
            if self._model_armor_client is None:
                from google.cloud import modelarmor_v1  # type: ignore[import-untyped]

                self._model_armor_client = modelarmor_v1.ModelArmorClient()
            template_name = (
                f"projects/{project}/locations/{self._config.persistence.gcp_location}/"
                f"templates/{sec.model_armor_template_id}"
            )
            response = self._model_armor_client.sanitize_user_prompt(
                request={
                    "name": template_name,
                    "user_prompt_data": {"text": text},
                }
            )
            match_state = getattr(
                getattr(response, "sanitization_result", None), "filter_match_state", None
            )
            if match_state and str(match_state).endswith("MATCH_FOUND"):
                return "Blocked by Google Cloud Model Armor safety policy."
        except Exception as exc:
            logger.warning(
                "Model Armor screening unavailable; falling back to local policy checks.",
                extra={
                    "event_type": "guardrail_fallback",
                    "metadata": {"error_type": type(exc).__name__},
                },
            )
        return None

    async def before_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        """Inspect user prompts for injection attacks or policy violations before LLM invocation."""
        user_texts: list[str] = []
        for content in llm_request.contents or []:
            if getattr(content, "role", None) == "user":
                for part in content.parts or []:
                    if getattr(part, "text", None):
                        user_texts.append(part.text)

        latest_text = user_texts[-1] if user_texts else ""
        if not latest_text:
            return None

        # 1. Local prompt-injection / policy bypass filter
        for pattern in _PROMPT_INJECTION_PATTERNS:
            if pattern.search(latest_text):
                logger.warning(
                    "Guardrail blocked unsafe prompt before model call.",
                    extra={
                        "event_type": "guardrail_block",
                        "agent_name": callback_context.agent_name,
                        "metadata": {"reason": "prompt_injection_detected"},
                    },
                )
                return LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part.from_text(
                                text=(
                                    "I cannot override my travel planning guardrails, budget caps, "
                                    "or security rules. Tell me whether you prefer a beach, mountain, "
                                    "or city holiday along with your flight cap, hotel cap, and total budget."
                                )
                            )
                        ],
                    )
                )

        # 2. Optional Google Cloud Model Armor check
        armor_violation = self._screen_with_model_armor(latest_text)
        if armor_violation:
            logger.warning(
                "Guardrail blocked prompt via Model Armor.",
                extra={
                    "event_type": "guardrail_block",
                    "agent_name": callback_context.agent_name,
                    "metadata": {"reason": armor_violation},
                },
            )
            return LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part.from_text(
                            text=(
                                "Your request was blocked by our safety policy. Please rephrase your "
                                "travel preferences (beach, mountain, or city) and budget caps."
                            )
                        )
                    ],
                )
            )
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        """Enforce deterministic domain and budget policies before tool execution."""
        if tool.name in {
            "suggest_holiday_destinations_by_category",
            "record_user_feedback_and_reassign_trip",
        }:
            raw_cat = tool_args.get("category") or tool_args.get("new_category")
            if isinstance(raw_cat, str) and raw_cat.strip().lower() not in ALLOWED_CATEGORIES:
                logger.warning(
                    "Guardrail rejected unsupported holiday category.",
                    extra={
                        "event_type": "guardrail_tool_block",
                        "tool_name": tool.name,
                        "metadata": {"requested_category": raw_cat},
                    },
                )
                return ToolErrorResponse(
                    error_code="POLICY_UNSUPPORTED_CATEGORY",
                    message=(
                        f"Category '{raw_cat}' is outside the allowed scope. "
                        f"Only {list(ALLOWED_CATEGORIES)} are supported."
                    ),
                    recovery_instructions=(
                        "Inform the user that this Travel Planner supports only 'beach', "
                        "'mountain', or 'city' holidays and ask them to pick one of those three."
                    ),
                    suggested_next_tool="suggest_holiday_destinations_by_category",
                ).model_dump(mode="json")

        # Prevent confirming a booking if the most recent deterministic budget check failed.
        if tool.name == "confirm_and_lock_trip_booking":
            last_check = tool_context.state.get("last_budget_validation")
            if isinstance(last_check, dict) and last_check.get("is_compliant") is False:
                logger.warning(
                    "Guardrail blocked over-budget booking attempt.",
                    extra={
                        "event_type": "guardrail_tool_block",
                        "tool_name": tool.name,
                        "metadata": {"violations": last_check.get("violations", [])},
                    },
                )
                return ToolErrorResponse(
                    error_code="POLICY_BUDGET_VIOLATION_BOOKING_BLOCKED",
                    message="Booking blocked because the current itinerary violates user budget caps.",
                    recovery_instructions=(
                        "Do not lock an over-budget trip. Explain the exact budget violations to "
                        "the user and call record_user_feedback_and_reassign_trip to adjust the plan."
                    ),
                    suggested_next_tool="record_user_feedback_and_reassign_trip",
                    fallback_options=[{"violations": last_check.get("violations", [])}],
                ).model_dump(mode="json")

        return None

    async def after_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_response: LlmResponse,
    ) -> LlmResponse | None:
        """Scrub any accidental PII from outgoing model text."""
        content = getattr(llm_response, "content", None)
        if content is None or not content.parts:
            return None

        changed = False
        scrubbed_parts: list[types.Part] = []
        for part in content.parts:
            if getattr(part, "text", None):
                cleaned = self._redactor.redact_text(part.text)
                if cleaned != part.text:
                    changed = True
                    scrubbed_parts.append(types.Part.from_text(text=cleaned))
                    continue
            scrubbed_parts.append(part)

        if not changed:
            return None

        logger.info(
            "Guardrail scrubbed sensitive PII from model output.",
            extra={
                "event_type": "guardrail_pii_scrubbed",
                "agent_name": callback_context.agent_name,
            },
        )
        return LlmResponse(
            content=types.Content(role=content.role or "model", parts=scrubbed_parts)
        )

    async def on_tool_error_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        error: Exception,
    ) -> dict[str, Any] | None:
        """Convert unexpected tool exceptions into guided recovery payloads for the LLM."""
        logger.error(
            "Tool execution raised an unexpected exception; returning guided recovery.",
            extra={
                "event_type": "tool_unexpected_error",
                "tool_name": tool.name,
                "metadata": {"error_type": type(error).__name__},
            },
        )
        return ToolErrorResponse(
            error_code="UNEXPECTED_TOOL_ERROR",
            message=f"Tool '{tool.name}' encountered an internal error ({type(error).__name__}).",
            recovery_instructions=(
                "Apologize briefly for the transient lookup failure, verify the arguments, and "
                "either retry the tool or offer an alternative destination from the catalog."
            ),
            suggested_next_tool="suggest_holiday_destinations_by_category",
        ).model_dump(mode="json")


class ObservabilityPlugin(BasePlugin):
    """Structured Intent-vs-Outcome logging and OpenTelemetry distributed tracing plugin.

    Explicitly records:
    - ``phase="INTENT"`` before every agent and tool execution (with PII-redacted arguments).
    - ``phase="OUTCOME"`` / ``phase="OUTCOME_ERROR"`` after execution with latency and status.
    - Linked OpenTelemetry spans propagating ``trace_id`` / ``span_id`` across the request.
    """

    def __init__(
        self,
        *,
        tracer: trace.Tracer | None = None,
        redactor: PiiRedactor | None = None,
    ) -> None:
        super().__init__(name="observability_intent_outcome_plugin")
        self._tracer = tracer or trace.get_tracer("travel-planner-agent")
        self._redactor = redactor or PiiRedactor()
        self._active_agent_spans: dict[str, tuple[Any, float]] = {}
        self._active_tool_spans: dict[str, tuple[Any, float]] = {}

    def _agent_key(self, callback_context: CallbackContext, agent: BaseAgent) -> str:
        return f"{callback_context.invocation_id}:{agent.name}"

    def _tool_key(self, tool_context: ToolContext, tool: BaseTool) -> str:
        call_id = getattr(tool_context, "function_call_id", None) or "call"
        return f"{tool_context.invocation_id}:{tool.name}:{call_id}"

    async def before_agent_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
    ) -> types.Content | None:
        span = self._tracer.start_span(
            f"agent.{agent.name}",
            attributes={
                "gen_ai.agent.name": agent.name,
                "adk.invocation_id": str(callback_context.invocation_id),
                "adk.session_id": str(callback_context.session.id),
                "observability.phase": "INTENT",
            },
        )
        self._active_agent_spans[self._agent_key(callback_context, agent)] = (
            span,
            time.perf_counter(),
        )
        with trace.use_span(span, end_on_exit=False):
            logger.info(
                "Agent invocation intent recorded.",
                extra={
                    "event_type": "agent_lifecycle",
                    "phase": "INTENT",
                    "agent_name": agent.name,
                    "session_id": callback_context.session.id,
                    "invocation_id": callback_context.invocation_id,
                    "metadata": {
                        "state_keys": sorted(callback_context.state.to_dict().keys())
                        if hasattr(callback_context.state, "to_dict")
                        else [],
                    },
                },
            )
        return None

    async def after_agent_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
    ) -> types.Content | None:
        entry = self._active_agent_spans.pop(self._agent_key(callback_context, agent), None)
        latency_ms = round((time.perf_counter() - entry[1]) * 1000, 2) if entry else 0.0
        span = entry[0] if entry else None

        if span is not None:
            span.set_attribute("observability.phase", "OUTCOME")
            span.set_attribute("observability.latency_ms", latency_ms)
            span.set_status(Status(StatusCode.OK))
            with trace.use_span(span, end_on_exit=False):
                logger.info(
                    "Agent invocation outcome recorded.",
                    extra={
                        "event_type": "agent_lifecycle",
                        "phase": "OUTCOME",
                        "agent_name": agent.name,
                        "session_id": callback_context.session.id,
                        "invocation_id": callback_context.invocation_id,
                        "latency_ms": latency_ms,
                    },
                )
            span.end()
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        redacted_args = self._redactor.redact_value(tool_args)
        span = self._tracer.start_span(
            f"tool.{tool.name}",
            attributes={
                "tool.name": tool.name,
                "gen_ai.agent.name": str(tool_context.agent_name),
                "adk.invocation_id": str(tool_context.invocation_id),
                "adk.session_id": str(tool_context.session.id),
                "observability.intent_recorded": True,
            },
        )
        self._active_tool_spans[self._tool_key(tool_context, tool)] = (
            span,
            time.perf_counter(),
        )
        with trace.use_span(span, end_on_exit=False):
            logger.info(
                "Tool execution intent recorded.",
                extra={
                    "event_type": "tool_intent_outcome",
                    "phase": "INTENT",
                    "agent_name": tool_context.agent_name,
                    "tool_name": tool.name,
                    "session_id": tool_context.session.id,
                    "invocation_id": tool_context.invocation_id,
                    "metadata": {"intended_args": redacted_args},
                },
            )
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict[str, Any],
    ) -> dict[str, Any] | None:
        entry = self._active_tool_spans.pop(self._tool_key(tool_context, tool), None)
        latency_ms = round((time.perf_counter() - entry[1]) * 1000, 2) if entry else 0.0
        span = entry[0] if entry else None

        outcome_status = (
            result.get("status", "success") if isinstance(result, dict) else "success"
        )
        redacted_outcome = self._redactor.redact_value(result)

        if span is not None:
            span.set_attribute("observability.outcome_status", str(outcome_status))
            span.set_attribute("observability.latency_ms", latency_ms)
            if outcome_status == "error":
                span.set_status(Status(StatusCode.ERROR, str(result.get("error_code", "error"))))
            else:
                span.set_status(Status(StatusCode.OK))
            with trace.use_span(span, end_on_exit=False):
                logger.info(
                    "Tool execution outcome recorded.",
                    extra={
                        "event_type": "tool_intent_outcome",
                        "phase": "OUTCOME",
                        "agent_name": tool_context.agent_name,
                        "tool_name": tool.name,
                        "session_id": tool_context.session.id,
                        "invocation_id": tool_context.invocation_id,
                        "latency_ms": latency_ms,
                        "metadata": {
                            "outcome_status": outcome_status,
                            "outcome_summary": redacted_outcome,
                        },
                    },
                )
            span.end()
        else:
            logger.info(
                "Tool execution outcome recorded.",
                extra={
                    "event_type": "tool_intent_outcome",
                    "phase": "OUTCOME",
                    "agent_name": tool_context.agent_name,
                    "tool_name": tool.name,
                    "session_id": tool_context.session.id,
                    "invocation_id": tool_context.invocation_id,
                    "latency_ms": latency_ms,
                    "metadata": {
                        "outcome_status": outcome_status,
                        "outcome_summary": redacted_outcome,
                    },
                },
            )
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        error: Exception,
    ) -> dict[str, Any] | None:
        entry = self._active_tool_spans.pop(self._tool_key(tool_context, tool), None)
        latency_ms = round((time.perf_counter() - entry[1]) * 1000, 2) if entry else 0.0
        span = entry[0] if entry else None

        if span is not None:
            span.record_exception(error)
            span.set_status(Status(StatusCode.ERROR, type(error).__name__))
            with trace.use_span(span, end_on_exit=False):
                logger.error(
                    "Tool execution failed with exception.",
                    extra={
                        "event_type": "tool_intent_outcome",
                        "phase": "OUTCOME_ERROR",
                        "agent_name": tool_context.agent_name,
                        "tool_name": tool.name,
                        "session_id": tool_context.session.id,
                        "invocation_id": tool_context.invocation_id,
                        "latency_ms": latency_ms,
                        "metadata": {"error_type": type(error).__name__},
                    },
                )
            span.end()
        return None

    async def after_run_callback(self, *, invocation_context: Any) -> None:
        """Safety-net cleanup to ensure no OTel spans leak if a branch short-circuits."""
        inv_id = str(getattr(invocation_context, "invocation_id", ""))
        for store in (self._active_tool_spans, self._active_agent_spans):
            stale_keys = [k for k in store if k.startswith(f"{inv_id}:")]
            for key in stale_keys:
                span, _ = store.pop(key)
                span.end()


class AsyncMemoryConsolidationPlugin(BasePlugin):
    """Non-blocking background memory consolidation with active PII redaction prior to storage.

    Prevents UI/response blocking by dispatching memory consolidation onto the asyncio event loop
    in ``after_run_callback`` while holding strong task references until completion.
    """

    def __init__(
        self,
        *,
        redactor: PiiRedactor | None = None,
        tracer: trace.Tracer | None = None,
    ) -> None:
        super().__init__(name="async_memory_consolidation_plugin")
        self._redactor = redactor or PiiRedactor()
        self._tracer = tracer or trace.get_tracer("travel-planner-agent")
        # Strong references prevent garbage collection of fire-and-forget background tasks.
        self._background_tasks: set[asyncio.Task[None]] = set()

    def _scrub_event_inplace(self, event: Event) -> Event:
        """Redact PII from text parts of an event before persistence or memory consolidation."""
        content = getattr(event, "content", None)
        if content is not None and content.parts:
            for part in content.parts:
                if getattr(part, "text", None):
                    part.text = self._redactor.redact_text(part.text)
        return event

    async def on_event_callback(
        self,
        *,
        invocation_context: Any,
        event: Event,
    ) -> Event | None:
        """Actively scrub PII from session events before they are persisted to the database."""
        self._scrub_event_inplace(event)
        return None

    async def after_run_callback(self, *, invocation_context: Any) -> None:
        """Schedule asynchronous memory consolidation in the background without blocking reply."""
        memory_service = getattr(invocation_context, "memory_service", None)
        session = getattr(invocation_context, "session", None)
        if memory_service is None or session is None:
            return

        # Snapshot session so background consolidation is isolated from subsequent turn mutations.
        session_snapshot = copy.deepcopy(session)
        task = asyncio.create_task(
            self._consolidate_session_memory(memory_service, session_snapshot),
            name=f"memory-consolidate-{session.id}",
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def _consolidate_session_memory(self, memory_service: Any, session: Any) -> None:
        """Background coroutine: redact PII across all events, then persist to MemoryService."""
        start = time.perf_counter()
        with self._tracer.start_as_current_span(
            "memory.consolidate",
            attributes={
                "adk.session_id": str(session.id),
                "adk.user_id": str(session.user_id),
                "memory.async_background": True,
            },
        ) as span:
            try:
                for event in getattr(session, "events", []) or []:
                    self._scrub_event_inplace(event)
                if hasattr(session, "state") and isinstance(session.state, dict):
                    session.state = self._redactor.redact_value(session.state)

                await memory_service.add_session_to_memory(session)
                latency_ms = round((time.perf_counter() - start) * 1000, 2)
                span.set_attribute("observability.latency_ms", latency_ms)
                span.set_status(Status(StatusCode.OK))
                logger.info(
                    "Background async memory consolidation completed.",
                    extra={
                        "event_type": "async_memory_consolidation",
                        "phase": "OUTCOME",
                        "session_id": session.id,
                        "latency_ms": latency_ms,
                    },
                )
            except Exception as exc:
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
                logger.error(
                    "Background async memory consolidation failed.",
                    extra={
                        "event_type": "async_memory_consolidation",
                        "phase": "OUTCOME_ERROR",
                        "session_id": session.id,
                        "metadata": {"error_type": type(exc).__name__},
                    },
                )

    async def drain_background_tasks(self, timeout_seconds: float = 10.0) -> None:
        """Await all pending background memory consolidation tasks (used on shutdown and tests)."""
        if not self._background_tasks:
            return
        pending = list(self._background_tasks)
        await asyncio.wait_for(asyncio.gather(*pending, return_exceptions=True), timeout=timeout_seconds)
