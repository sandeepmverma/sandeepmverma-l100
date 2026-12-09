"""Automated evaluation suite: golden dataset schema checks, offline FakeLlm regression, and ADK eval."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from google.adk.agents import LlmAgent
from google.adk.apps.app import App
from google.adk.evaluation.agent_evaluator import AgentEvaluator
from google.adk.evaluation.eval_set import EvalSet
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.genai import types

from travel_planner.plugins import TravelGuardrailsPlugin
from travel_planner.tools import (
    fetch_destination_weather_forecast,
    search_flights_within_budget_cap,
    search_hotels_within_budget_cap,
    suggest_holiday_destinations_by_category,
)

EVALS_DIR = Path(__file__).resolve().parent.parent / "evals"
GOLDEN_EVALSET = EVALS_DIR / "golden_dataset.evalset.json"
EVAL_CONFIG = EVALS_DIR / "test_config.json"


class _ScriptedFakeLlm(BaseLlm):
    """Deterministic fake LLM for offline ADK runner regression testing without API keys."""

    def __init__(self, responses: list[types.Content]) -> None:
        super().__init__(model="fake-gemini")
        self._responses = list(responses)

    async def generate_content_async(self, llm_request, stream: bool = False):  # type: ignore[override]
        content = self._responses.pop(0)
        yield LlmResponse(content=content)


def test_golden_evalset_and_config_are_valid_adk_schemas() -> None:
    """Validate golden dataset JSON against ADK's official EvalSet Pydantic schema."""
    raw_evalset = json.loads(GOLDEN_EVALSET.read_text(encoding="utf-8"))
    parsed = EvalSet.model_validate(raw_evalset)
    assert parsed.eval_set_id == "travel_planner_golden_suite"
    assert len(parsed.eval_cases) >= 4

    eval_ids = {case.eval_id for case in parsed.eval_cases}
    assert {
        "beach_holiday_within_caps",
        "mountain_holiday_within_caps",
        "city_holiday_and_feedback_reassignment",
        "unsupported_category_guardrail",
    }.issubset(eval_ids)

    raw_config = json.loads(EVAL_CONFIG.read_text(encoding="utf-8"))
    assert "criteria" in raw_config
    assert raw_config["criteria"]["tool_trajectory_avg_score"] >= 0.7


@pytest.mark.asyncio
async def test_offline_end_to_end_tool_trajectory_regression() -> None:
    """Run an offline ADK InMemoryRunner turn with scripted tool calls to verify full wiring."""
    fake_llm = _ScriptedFakeLlm(
        responses=[
            types.Content(
                role="model",
                parts=[
                    types.Part(
                        function_call=types.FunctionCall(
                            name="suggest_holiday_destinations_by_category",
                            args={
                                "category": "beach",
                                "total_budget_usd": 1600,
                                "flight_cap_usd": 500,
                                "hotel_cap_usd": 700,
                                "num_nights": 4,
                            },
                        )
                    )
                ],
            ),
            types.Content(
                role="model",
                parts=[
                    types.Part(
                        function_call=types.FunctionCall(
                            name="fetch_destination_weather_forecast",
                            args={"destination": "Cancun", "travel_month": "July"},
                        )
                    ),
                    types.Part(
                        function_call=types.FunctionCall(
                            name="search_flights_within_budget_cap",
                            args={"destination": "Cancun", "flight_cap_usd": 500},
                        )
                    ),
                    types.Part(
                        function_call=types.FunctionCall(
                            name="search_hotels_within_budget_cap",
                            args={"destination": "Cancun", "hotel_cap_usd": 700, "num_nights": 4},
                        )
                    ),
                ],
            ),
            types.Content(
                role="model",
                parts=[
                    types.Part.from_text(
                        text=(
                            "Your 4-night Cancun beach holiday fits all caps! "
                            "Would you like to confirm and book or share feedback to reassign?"
                        )
                    )
                ],
            ),
        ]
    )

    test_agent = LlmAgent(
        name="offline_eval_agent",
        model=fake_llm,
        instruction="Plan a holiday using the tools.",
        tools=[
            suggest_holiday_destinations_by_category,
            fetch_destination_weather_forecast,
            search_flights_within_budget_cap,
            search_hotels_within_budget_cap,
        ],
    )
    test_app = App(
        name="offline_regression_app",
        root_agent=test_agent,
        plugins=[TravelGuardrailsPlugin()],
    )
    runner = InMemoryRunner(app=test_app)
    session = await runner.session_service.create_session(
        app_name="offline_regression_app", user_id="eval_u1"
    )
    msg = types.Content(
        role="user",
        parts=[types.Part.from_text(text="Plan a 4-night beach trip, budget $1600.")],
    )

    called_tools: list[str] = []
    final_text = ""
    async for event in runner.run_async(
        user_id="eval_u1", session_id=session.id, new_message=msg
    ):
        for fc in event.get_function_calls() or []:
            called_tools.append(fc.name)
        if event.is_final_response() and event.content and event.content.parts:
            final_text = event.content.parts[0].text or ""

    assert called_tools == [
        "suggest_holiday_destinations_by_category",
        "fetch_destination_weather_forecast",
        "search_flights_within_budget_cap",
        "search_hotels_within_budget_cap",
    ]
    assert "Cancun" in final_text
    assert "reassign" in final_text.lower()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_adk_agent_evaluator_golden_dataset() -> None:
    """Live ADK AgentEvaluator run against golden_dataset.evalset.json (requires Gemini credentials)."""
    if not (os.getenv("GOOGLE_API_KEY") or os.getenv("GOOGLE_CLOUD_PROJECT")):
        pytest.skip("Set GOOGLE_API_KEY or GOOGLE_CLOUD_PROJECT to run live ADK evaluation.")

    await AgentEvaluator.evaluate(
        agent_module="travel_planner",
        eval_dataset_file_path_or_dir=str(GOLDEN_EVALSET),
        num_runs=1,
    )
