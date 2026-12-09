"""Unit tests for Tool & Interface Design: naming, docstrings, strict JSON schemas, guided errors."""

from __future__ import annotations

import inspect

from travel_planner.schemas import ALLOWED_CATEGORIES, export_tool_json_schemas
from travel_planner.tools import (
    confirm_and_lock_trip_booking,
    fetch_destination_weather_forecast,
    record_user_feedback_and_reassign_trip,
    search_flights_within_budget_cap,
    search_hotels_within_budget_cap,
    suggest_holiday_destinations_by_category,
    validate_trip_budget_constraints,
)

ALL_TOOLS = (
    suggest_holiday_destinations_by_category,
    fetch_destination_weather_forecast,
    search_flights_within_budget_cap,
    search_hotels_within_budget_cap,
    validate_trip_budget_constraints,
    record_user_feedback_and_reassign_trip,
    confirm_and_lock_trip_booking,
)


def test_all_tools_have_comprehensive_docstrings_and_schemas() -> None:
    """Every tool must expose rich docstrings and strict input/output JSON schemas."""
    schemas = export_tool_json_schemas()
    for fn in ALL_TOOLS:
        doc = inspect.getdoc(fn)
        assert doc is not None and len(doc) > 120, f"Tool {fn.__name__} docstring too short"
        assert "Args:" in doc and "Returns:" in doc, f"Tool {fn.__name__} missing Args/Returns"
        assert fn.__name__ in schemas
        assert schemas[fn.__name__]["input_schema"]["additionalProperties"] is False
        assert schemas[fn.__name__]["output_schema"]["additionalProperties"] is False


def test_suggest_destinations_supports_exactly_three_categories() -> None:
    """Beach, mountain, and city return valid recommendations; unsupported categories return guided error."""
    assert set(ALLOWED_CATEGORIES) == {"beach", "mountain", "city"}

    for category in ALLOWED_CATEGORIES:
        result = suggest_holiday_destinations_by_category(
            category=category,  # type: ignore[arg-type]
            total_budget_usd=2500.0,
            flight_cap_usd=800.0,
            hotel_cap_usd=1000.0,
            num_nights=4,
        )
        assert result["status"] == "success"
        assert result["category"] == category
        assert result["recommended_destination"]
        assert len(result["candidates"]) >= 1

    # Unsupported category triggers structured guided recovery instead of crashing.
    error = suggest_holiday_destinations_by_category(
        category="desert",  # type: ignore[arg-type]
        total_budget_usd=2000.0,
        flight_cap_usd=600.0,
        hotel_cap_usd=800.0,
    )
    assert error["status"] == "error"
    assert error["error_code"] == "SCHEMA_VALIDATION_ERROR"
    assert "beach" in error["recovery_instructions"]
    assert "mountain" in error["recovery_instructions"]
    assert "city" in error["recovery_instructions"]


def test_weather_flight_hotel_and_budget_happy_path() -> None:
    """End-to-end tool chain checks weather, flight cap, hotel cap, and total trip budget."""
    weather = fetch_destination_weather_forecast(destination="Cancun", travel_month="July")
    assert weather["status"] == "success"
    assert weather["destination"] == "Cancun"
    assert len(weather["packing_tips"]) >= 1

    flights = search_flights_within_budget_cap(
        destination="Cancun",
        flight_cap_usd=500.0,
        origin_city="San Francisco",
    )
    assert flights["status"] == "success"
    flight_price = flights["recommended_flight"]["round_trip_price_usd"]
    assert flight_price <= 500.0

    hotels = search_hotels_within_budget_cap(
        destination="Cancun",
        hotel_cap_usd=700.0,
        num_nights=4,
    )
    assert hotels["status"] == "success"
    hotel_total = hotels["recommended_hotel"]["total_stay_price_usd"]
    assert hotel_total <= 700.0

    budget = validate_trip_budget_constraints(
        flight_cost_usd=flight_price,
        hotel_cost_usd=hotel_total,
        activities_and_food_usd=260.0,
        flight_cap_usd=500.0,
        hotel_cap_usd=700.0,
        total_budget_usd=1600.0,
    )
    assert budget["status"] == "success"
    assert budget["is_compliant"] is True
    assert budget["remaining_budget_usd"] >= 0


def test_over_cap_tools_return_guided_recovery_options() -> None:
    """Flight and hotel searches over cap return structured recovery instructions and fallbacks."""
    flight_err = search_flights_within_budget_cap(destination="Maui", flight_cap_usd=150.0)
    assert flight_err["status"] == "error"
    assert flight_err["error_code"] == "NO_FLIGHTS_WITHIN_CAP"
    assert flight_err["recovery_instructions"]
    assert flight_err["fallback_options"][0]["round_trip_price_usd"] > 150.0

    hotel_err = search_hotels_within_budget_cap(
        destination="Zermatt", hotel_cap_usd=200.0, num_nights=4
    )
    assert hotel_err["status"] == "error"
    assert hotel_err["error_code"] == "NO_HOTELS_WITHIN_CAP"
    assert hotel_err["fallback_options"][0]["total_stay_price_usd"] > 200.0


def test_budget_validation_flags_cap_violations() -> None:
    """Deterministic budget check catches flight cap, hotel cap, and total budget violations."""
    result = validate_trip_budget_constraints(
        flight_cost_usd=650.0,
        hotel_cost_usd=900.0,
        activities_and_food_usd=300.0,
        flight_cap_usd=500.0,
        hotel_cap_usd=800.0,
        total_budget_usd=1500.0,
    )
    assert result["status"] == "success"
    assert result["is_compliant"] is False
    assert len(result["violations"]) == 3


def test_feedback_and_reassignment_excludes_rejected_destination() -> None:
    """Reassignment records rejected destinations so the next suggestion selects a new place."""

    class _FakeToolContext:
        def __init__(self) -> None:
            self.state: dict = {
                "budget_constraints": {
                    "category": "beach",
                    "flight_cap_usd": 900.0,
                    "hotel_cap_usd": 800.0,
                    "total_budget_usd": 2000.0,
                    "num_nights": 4,
                }
            }

    ctx = _FakeToolContext()
    fb = record_user_feedback_and_reassign_trip(
        feedback_reason="Already visited Cancun, prefer somewhere new.",
        rejected_destination="Cancun",
        tool_context=ctx,  # type: ignore[arg-type]
    )
    assert fb["status"] == "success"
    assert "Cancun" in fb["excluded_destinations"]

    reassigned = suggest_holiday_destinations_by_category(
        category="beach",
        total_budget_usd=2000.0,
        flight_cap_usd=900.0,
        hotel_cap_usd=800.0,
        num_nights=4,
        tool_context=ctx,  # type: ignore[arg-type]
    )
    assert reassigned["status"] == "success"
    assert reassigned["recommended_destination"] != "Cancun"
