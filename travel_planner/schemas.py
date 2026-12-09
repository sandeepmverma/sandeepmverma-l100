"""Strict Pydantic v2 input and output JSON schemas for Travel Planner tools and agents."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DestinationCategory(StrEnum):
    """The three supported holiday destination categories."""

    BEACH = "beach"
    MOUNTAIN = "mountain"
    CITY = "city"


ALLOWED_CATEGORIES: tuple[str, ...] = tuple(c.value for c in DestinationCategory)


class StrictSchema(BaseModel):
    """Base schema enforcing strict field validation with no unexpected keys."""

    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# Guided Error Schema
# ---------------------------------------------------------------------------


class ToolErrorResponse(StrictSchema):
    """Structured error payload providing actionable recovery guidance to the LLM."""

    status: Literal["error"] = "error"
    error_code: str = Field(description="Machine-readable error identifier.")
    message: str = Field(description="Clear explanation of why the tool call could not complete.")
    recovery_instructions: str = Field(
        description="Concrete step-by-step recovery guidance for the agent to follow next."
    )
    suggested_next_tool: str | None = Field(
        default=None,
        description="Recommended follow-up tool to resolve the issue, if applicable.",
    )
    fallback_options: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Structured alternatives (e.g., cheaper destinations or options) to guide recovery.",
    )


# ---------------------------------------------------------------------------
# Tool 1: suggest_holiday_destinations_by_category
# ---------------------------------------------------------------------------


class DestinationSearchInput(StrictSchema):
    """Validated input schema for suggesting holiday destinations."""

    category: Literal["beach", "mountain", "city"] = Field(
        description="Holiday style: strictly one of 'beach', 'mountain', or 'city'."
    )
    total_budget_usd: float = Field(
        gt=0,
        le=100_000,
        description="Total overall trip budget in USD covering flights, hotel, and daily activities.",
    )
    flight_cap_usd: float = Field(
        gt=0,
        le=50_000,
        description="Maximum round-trip flight spend in USD.",
    )
    hotel_cap_usd: float = Field(
        gt=0,
        le=50_000,
        description="Maximum total hotel spend in USD for the entire stay.",
    )
    num_nights: int = Field(
        default=4,
        ge=1,
        le=30,
        description="Number of nights for the holiday (1 to 30).",
    )
    exclude_destinations: list[str] = Field(
        default_factory=list,
        description="Previously rejected destination names to exclude during reassignment.",
    )


class DestinationCandidate(StrictSchema):
    """A single recommended holiday destination summary."""

    destination: str
    country: str
    category: DestinationCategory
    highlights: list[str]
    best_months: list[str]
    estimated_min_flight_usd: float
    estimated_min_hotel_total_usd: float
    estimated_daily_activity_usd: float
    estimated_total_usd: float
    fits_all_caps: bool


class DestinationSuggestionsOutput(StrictSchema):
    """Validated output schema for destination suggestions."""

    status: Literal["success"] = "success"
    category: DestinationCategory
    recommended_destination: str
    candidates: list[DestinationCandidate]
    excluded_destinations: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Tool 2: fetch_destination_weather_forecast
# ---------------------------------------------------------------------------


class WeatherForecastInput(StrictSchema):
    """Validated input schema for fetching weather forecast."""

    destination: str = Field(min_length=2, max_length=80, description="Destination city or region name.")
    travel_month: str = Field(
        default="July",
        min_length=3,
        max_length=20,
        description="Target travel month name (e.g., 'July', 'December').",
    )


class WeatherForecastOutput(StrictSchema):
    """Validated output schema for destination weather forecast."""

    status: Literal["success"] = "success"
    destination: str
    travel_month: str
    avg_high_c: float
    avg_low_c: float
    condition_summary: str
    rain_probability_pct: int = Field(ge=0, le=100)
    weather_advisory: str
    packing_tips: list[str]


# ---------------------------------------------------------------------------
# Tool 3: search_flights_within_budget_cap
# ---------------------------------------------------------------------------


class FlightSearchInput(StrictSchema):
    """Validated input schema for flight search under a budget cap."""

    origin_city: str = Field(
        default="San Francisco",
        min_length=2,
        max_length=80,
        description="Departure city or airport name.",
    )
    destination: str = Field(min_length=2, max_length=80, description="Target destination name.")
    flight_cap_usd: float = Field(
        gt=0,
        le=50_000,
        description="Strict upper limit for round-trip flight cost in USD.",
    )


class FlightOption(StrictSchema):
    """A single round-trip flight option."""

    flight_id: str
    airline: str
    route: str
    stops: int = Field(ge=0)
    duration_hours: float = Field(gt=0)
    round_trip_price_usd: float = Field(gt=0)
    cabin_class: str


class FlightSearchOutput(StrictSchema):
    """Validated output schema for flight search results."""

    status: Literal["success"] = "success"
    origin_city: str
    destination: str
    flight_cap_usd: float
    matching_flights: list[FlightOption]
    recommended_flight: FlightOption


# ---------------------------------------------------------------------------
# Tool 4: search_hotels_within_budget_cap
# ---------------------------------------------------------------------------


class HotelSearchInput(StrictSchema):
    """Validated input schema for hotel search under a total hotel budget cap."""

    destination: str = Field(min_length=2, max_length=80, description="Target destination name.")
    num_nights: int = Field(default=4, ge=1, le=30, description="Number of hotel nights.")
    hotel_cap_usd: float = Field(
        gt=0,
        le=50_000,
        description="Strict upper limit for total hotel stay cost in USD.",
    )


class HotelOption(StrictSchema):
    """A single hotel stay option."""

    hotel_id: str
    hotel_name: str
    star_rating: float = Field(ge=1.0, le=5.0)
    neighborhood: str
    nightly_rate_usd: float = Field(gt=0)
    total_stay_price_usd: float = Field(gt=0)
    amenities: list[str]


class HotelSearchOutput(StrictSchema):
    """Validated output schema for hotel search results."""

    status: Literal["success"] = "success"
    destination: str
    num_nights: int
    hotel_cap_usd: float
    matching_hotels: list[HotelOption]
    recommended_hotel: HotelOption


# ---------------------------------------------------------------------------
# Tool 5: validate_trip_budget_constraints
# ---------------------------------------------------------------------------


class BudgetValidationInput(StrictSchema):
    """Validated input schema for checking flight, hotel, and total trip budgets."""

    flight_cost_usd: float = Field(ge=0)
    hotel_cost_usd: float = Field(ge=0)
    activities_and_food_usd: float = Field(ge=0)
    flight_cap_usd: float = Field(gt=0)
    hotel_cap_usd: float = Field(gt=0)
    total_budget_usd: float = Field(gt=0)


class BudgetValidationOutput(StrictSchema):
    """Validated output schema summarizing trip budget compliance."""

    status: Literal["success"] = "success"
    is_compliant: bool
    flight_cost_usd: float
    hotel_cost_usd: float
    activities_and_food_usd: float
    computed_total_usd: float
    remaining_budget_usd: float
    violations: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Tool 6: record_user_feedback_and_reassign_trip
# ---------------------------------------------------------------------------


class FeedbackReassignInput(StrictSchema):
    """Validated input schema for capturing user feedback and updating trip constraints."""

    rejected_destination: str | None = Field(
        default=None,
        description="Destination the user rejected and wants avoided on reassignment.",
    )
    feedback_reason: str = Field(
        min_length=3,
        max_length=500,
        description="Concise summary of the user's feedback (e.g., too expensive, prefer warmer weather).",
    )
    new_category: Literal["beach", "mountain", "city"] | None = Field(
        default=None,
        description="Optional replacement category if the user switches holiday type.",
    )
    new_flight_cap_usd: float | None = Field(default=None, gt=0, le=50_000)
    new_hotel_cap_usd: float | None = Field(default=None, gt=0, le=50_000)
    new_total_budget_usd: float | None = Field(default=None, gt=0, le=100_000)


class FeedbackReassignOutput(StrictSchema):
    """Validated output schema confirming reassignment state updates."""

    status: Literal["success"] = "success"
    excluded_destinations: list[str]
    active_category: str | None
    active_flight_cap_usd: float | None
    active_hotel_cap_usd: float | None
    active_total_budget_usd: float | None
    next_action: str


# ---------------------------------------------------------------------------
# Tool 7: confirm_and_lock_trip_booking (Human-in-the-Loop)
# ---------------------------------------------------------------------------


class BookingConfirmationInput(StrictSchema):
    """Validated input schema for the high-stakes HITL trip booking confirmation tool."""

    destination: str = Field(min_length=2, max_length=80)
    flight_id: str = Field(min_length=2, max_length=40)
    hotel_id: str = Field(min_length=2, max_length=40)
    travel_month: str = Field(min_length=3, max_length=20)
    num_nights: int = Field(ge=1, le=30)
    total_estimated_cost_usd: float = Field(gt=0)
    traveler_notes: str = Field(
        default="",
        max_length=300,
        description="Non-sensitive trip notes (no raw passport/payment credentials).",
    )

    @model_validator(mode="after")
    def _reject_empty_ids(self) -> BookingConfirmationInput:
        if not self.flight_id.strip() or not self.hotel_id.strip():
            raise ValueError("flight_id and hotel_id must be non-empty identifiers.")
        return self


class BookingConfirmationOutput(StrictSchema):
    """Validated output schema for booking confirmation state."""

    status: Literal["confirmed", "awaiting_human_confirmation", "rejected_by_user"]
    booking_reference: str | None = None
    destination: str
    flight_id: str
    hotel_id: str
    total_estimated_cost_usd: float
    message: str


# ---------------------------------------------------------------------------
# Self-Evaluation Critic Output Schema (used via LlmAgent.output_schema)
# ---------------------------------------------------------------------------


class ItineraryCriticVerdict(StrictSchema):
    """Structured self-evaluation verdict emitted by the itinerary critic agent."""

    approved: bool = Field(
        description="True only if all budget caps, weather checks, and category rules are satisfied."
    )
    budget_compliant: bool = Field(
        description="True if flight <= flight_cap, hotel <= hotel_cap, and total <= total_budget."
    )
    weather_checked: bool = Field(
        description="True if weather forecast and packing guidance are reflected in the itinerary."
    )
    issues_found: list[str] = Field(
        default_factory=list,
        description="Specific policy or budget violations detected in the draft itinerary.",
    )
    revision_notes: str = Field(
        description="Concise summary for the presenter agent on what to confirm or highlight."
    )


def export_tool_json_schemas() -> dict[str, dict[str, Any]]:
    """Export explicit JSON schemas for every tool's input and output contract."""
    pairs: dict[str, tuple[type[BaseModel], type[BaseModel]]] = {
        "suggest_holiday_destinations_by_category": (
            DestinationSearchInput,
            DestinationSuggestionsOutput,
        ),
        "fetch_destination_weather_forecast": (
            WeatherForecastInput,
            WeatherForecastOutput,
        ),
        "search_flights_within_budget_cap": (
            FlightSearchInput,
            FlightSearchOutput,
        ),
        "search_hotels_within_budget_cap": (
            HotelSearchInput,
            HotelSearchOutput,
        ),
        "validate_trip_budget_constraints": (
            BudgetValidationInput,
            BudgetValidationOutput,
        ),
        "record_user_feedback_and_reassign_trip": (
            FeedbackReassignInput,
            FeedbackReassignOutput,
        ),
        "confirm_and_lock_trip_booking": (
            BookingConfirmationInput,
            BookingConfirmationOutput,
        ),
    }
    return {
        tool_name: {
            "input_schema": input_cls.model_json_schema(),
            "output_schema": output_cls.model_json_schema(),
        }
        for tool_name, (input_cls, output_cls) in pairs.items()
    }
