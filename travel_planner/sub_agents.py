"""Specialist ADK sub-agents implementing Sequential, Parallel, Critic, and Reassignment patterns."""

from __future__ import annotations

from google.adk.agents import LlmAgent, ParallelAgent, SequentialAgent

from .config import AppConfig, TaskComplexityTier, get_config
from .prompts import (
    DESTINATION_ADVISOR_INSTRUCTION,
    FEEDBACK_REASSIGNMENT_INSTRUCTION,
    FLIGHT_SEARCH_INSTRUCTION,
    HOTEL_SEARCH_INSTRUCTION,
    ITINERARY_CRITIC_INSTRUCTION,
    ITINERARY_PLANNER_INSTRUCTION,
    ITINERARY_PRESENTER_INSTRUCTION,
    WEATHER_ANALYST_INSTRUCTION,
)
from .schemas import ItineraryCriticVerdict
from .tools import (
    fetch_destination_weather_forecast,
    record_user_feedback_and_reassign_trip,
    search_flights_within_budget_cap,
    search_hotels_within_budget_cap,
    suggest_holiday_destinations_by_category,
    validate_trip_budget_constraints,
)


def build_trip_planning_pipeline(config: AppConfig | None = None) -> SequentialAgent:
    """Construct the 5-stage Sequential + Parallel holiday planning pipeline.

    Stages:
        1. ``destination_advisor_agent`` (Flash): Picks best fitting beach/mountain/city destination.
        2. ``parallel_trip_researcher`` (ParallelAgent / Flash): Concurrently checks weather,
           flights under flight_cap, and hotels under hotel_cap.
        3. ``itinerary_planner_agent`` (Pro): Synthesizes multi-day itinerary & verifies budget caps.
        4. ``itinerary_critic_agent`` (Flash + structured output_schema): Self-evaluation guardrail.
        5. ``itinerary_presenter_agent`` (Flash): Presents polished itinerary & asks for feedback.
    """
    cfg = config or get_config()
    fast_model = cfg.models.select_model(TaskComplexityTier.TOOL_LOOKUP)
    pro_model = cfg.models.select_model(TaskComplexityTier.COMPLEX_PLANNING)
    critic_model = cfg.models.select_model(TaskComplexityTier.SELF_EVAL_CRITIC)

    destination_advisor_agent = LlmAgent(
        name="destination_advisor_agent",
        model=fast_model,
        description=(
            "Selects the best holiday destination within beach, mountain, or city while "
            "respecting user budget caps and excluding previously rejected destinations."
        ),
        instruction=DESTINATION_ADVISOR_INSTRUCTION,
        tools=[suggest_holiday_destinations_by_category],
        output_key="selected_destination",
    )

    weather_analyst_agent = LlmAgent(
        name="weather_analyst_agent",
        model=fast_model,
        description="Checks seasonal weather forecast, rain probability, and packing tips.",
        instruction=WEATHER_ANALYST_INSTRUCTION,
        tools=[fetch_destination_weather_forecast],
        output_key="weather_report",
    )

    flight_search_agent = LlmAgent(
        name="flight_search_agent",
        model=fast_model,
        description="Finds round-trip flights strictly within the user's flight_cap_usd.",
        instruction=FLIGHT_SEARCH_INSTRUCTION,
        tools=[search_flights_within_budget_cap],
        output_key="flight_options",
    )

    hotel_search_agent = LlmAgent(
        name="hotel_search_agent",
        model=fast_model,
        description="Finds hotels whose total stay cost fits strictly within hotel_cap_usd.",
        instruction=HOTEL_SEARCH_INSTRUCTION,
        tools=[search_hotels_within_budget_cap],
        output_key="hotel_options",
    )

    parallel_trip_researcher = ParallelAgent(
        name="parallel_trip_researcher",
        description="Runs weather, flight, and hotel research concurrently across isolated state keys.",
        sub_agents=[
            weather_analyst_agent,
            flight_search_agent,
            hotel_search_agent,
        ],
    )

    # Strategic Model Routing: Pro tier reserved for complex multi-constraint itinerary synthesis.
    itinerary_planner_agent = LlmAgent(
        name="itinerary_planner_agent",
        model=pro_model,
        description=(
            "Synthesizes a complete day-by-day holiday itinerary and deterministically validates "
            "flight, hotel, and total budget constraints."
        ),
        instruction=ITINERARY_PLANNER_INSTRUCTION,
        tools=[validate_trip_budget_constraints],
        output_key="draft_itinerary",
    )

    # Self-Evaluation Guardrail Agent constrained by explicit Pydantic output_schema.
    itinerary_critic_agent = LlmAgent(
        name="itinerary_critic_agent",
        model=critic_model,
        description="Self-evaluation critic verifying budget caps, weather accuracy, and policy scope.",
        instruction=ITINERARY_CRITIC_INSTRUCTION,
        output_schema=ItineraryCriticVerdict,
        output_key="critic_review",
    )

    itinerary_presenter_agent = LlmAgent(
        name="itinerary_presenter_agent",
        model=fast_model,
        description="Formats the audited itinerary and asks the user for approval or feedback.",
        instruction=ITINERARY_PRESENTER_INSTRUCTION,
        output_key="final_itinerary",
    )

    return SequentialAgent(
        name="trip_planning_pipeline",
        description=(
            "End-to-end sequential travel planning workflow: selects destination, checks weather, "
            "flights, and hotels in parallel, synthesizes a budget-verified itinerary, runs a "
            "self-evaluation critic, and requests user feedback."
        ),
        sub_agents=[
            destination_advisor_agent,
            parallel_trip_researcher,
            itinerary_planner_agent,
            itinerary_critic_agent,
            itinerary_presenter_agent,
        ],
    )


def build_feedback_reassignment_agent(config: AppConfig | None = None) -> LlmAgent:
    """Construct the specialist agent that records feedback and prepares trip reassignment."""
    cfg = config or get_config()
    return LlmAgent(
        name="feedback_reassignment_agent",
        model=cfg.models.select_model(TaskComplexityTier.FAST_ROUTING),
        description=(
            "Handles user feedback when they want to reject a destination, switch between "
            "beach/mountain/city, or modify flight, hotel, or overall budget caps."
        ),
        instruction=FEEDBACK_REASSIGNMENT_INSTRUCTION,
        tools=[record_user_feedback_and_reassign_trip],
    )
