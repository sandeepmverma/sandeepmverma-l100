"""Descriptively named, schema-validated Travel Planner tools with guided error recovery and HITL."""

from __future__ import annotations

import hashlib
from typing import Any, Literal

from google.adk.tools import FunctionTool, ToolContext
from pydantic import ValidationError

from .catalog import TRAVEL_CATALOG, resolve_destination, resolve_season
from .schemas import (
    ALLOWED_CATEGORIES,
    BookingConfirmationInput,
    BookingConfirmationOutput,
    BudgetValidationInput,
    BudgetValidationOutput,
    DestinationCandidate,
    DestinationCategory,
    DestinationSearchInput,
    DestinationSuggestionsOutput,
    FeedbackReassignInput,
    FeedbackReassignOutput,
    FlightOption,
    FlightSearchInput,
    FlightSearchOutput,
    HotelOption,
    HotelSearchInput,
    HotelSearchOutput,
    ToolErrorResponse,
    WeatherForecastInput,
    WeatherForecastOutput,
)


def _validation_error_payload(
    exc: ValidationError,
    *,
    recovery_instructions: str,
    suggested_next_tool: str | None = None,
) -> dict[str, Any]:
    """Convert Pydantic ValidationError into an LLM-actionable guided error dictionary."""
    details = "; ".join(
        f"{'.'.join(str(p) for p in err['loc']) or 'input'}: {err['msg']}"
        for err in exc.errors()
    )
    return ToolErrorResponse(
        error_code="SCHEMA_VALIDATION_ERROR",
        message=f"Invalid tool arguments: {details}",
        recovery_instructions=recovery_instructions,
        suggested_next_tool=suggested_next_tool,
    ).model_dump(mode="json")


def suggest_holiday_destinations_by_category(
    category: Literal["beach", "mountain", "city"],
    total_budget_usd: float,
    flight_cap_usd: float,
    hotel_cap_usd: float,
    num_nights: int = 4,
    exclude_destinations: list[str] | None = None,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Recommend holiday destinations matching one of the three supported categories and budget caps.

    Call this tool first when planning or reassigning a holiday. It filters curated destinations
    within the requested category (strictly ``beach``, ``mountain``, or ``city``), excludes any
    destinations the user previously rejected, and ranks candidates by whether their minimum
    flight, hotel, and total trip estimates fit within the user's spending caps.

    Args:
        category: Holiday destination type. MUST be one of ``"beach"``, ``"mountain"``, or ``"city"``.
        total_budget_usd: Overall trip budget in USD covering flights, hotel stay, and daily food/activities.
        flight_cap_usd: Maximum allowed round-trip flight cost in USD.
        hotel_cap_usd: Maximum allowed total hotel cost in USD across all nights.
        num_nights: Planned length of stay in nights (1 to 30). Defaults to 4.
        exclude_destinations: Optional list of destination names already rejected by the user during
            earlier feedback rounds so they are not suggested again.

    Returns:
        Dictionary matching ``DestinationSuggestionsOutput`` with ``recommended_destination`` and
        ranked ``candidates``; or a guided ``ToolErrorResponse`` with concrete recovery instructions
        if the category is unsupported, caps are inconsistent, or all destinations are exhausted.
    """
    state_excluded: list[str] = []
    if tool_context is not None:
        state_excluded = list(tool_context.state.get("rejected_destinations", []))

    merged_excluded = sorted(
        {d.strip().lower() for d in (*(exclude_destinations or []), *state_excluded) if d.strip()}
    )

    try:
        req = DestinationSearchInput(
            category=category.strip().lower() if isinstance(category, str) else category,  # type: ignore[arg-type]
            total_budget_usd=total_budget_usd,
            flight_cap_usd=flight_cap_usd,
            hotel_cap_usd=hotel_cap_usd,
            num_nights=num_nights,
            exclude_destinations=merged_excluded,
        )
    except ValidationError as exc:
        return _validation_error_payload(
            exc,
            recovery_instructions=(
                f"Only categories {list(ALLOWED_CATEGORIES)} are supported, and budgets must be "
                "positive USD numbers (num_nights between 1 and 30). Ask the user to clarify "
                "their category or numeric budget caps, then retry."
            ),
            suggested_next_tool="suggest_holiday_destinations_by_category",
        )

    if req.flight_cap_usd > req.total_budget_usd or req.hotel_cap_usd > req.total_budget_usd:
        return ToolErrorResponse(
            error_code="INCONSISTENT_BUDGET_CAPS",
            message=(
                f"Individual caps (flight=${req.flight_cap_usd:.0f}, hotel=${req.hotel_cap_usd:.0f}) "
                f"cannot individually exceed total_budget_usd (${req.total_budget_usd:.0f})."
            ),
            recovery_instructions=(
                "Explain to the user that neither the flight cap nor the hotel cap can exceed the "
                "overall total budget. Ask them to confirm an updated total_budget_usd or lower caps."
            ),
            suggested_next_tool="record_user_feedback_and_reassign_trip",
        ).model_dump(mode="json")

    candidates: list[DestinationCandidate] = []
    for record in TRAVEL_CATALOG.values():
        if record.category != req.category:
            continue
        if record.name.lower() in merged_excluded:
            continue
        min_flight = min(f.round_trip_price_usd for f in record.flights)
        min_hotel_total = min(h.nightly_rate_usd for h in record.hotels) * req.num_nights
        activities_est = record.daily_activity_usd * req.num_nights
        est_total = min_flight + min_hotel_total + activities_est
        fits_all = (
            min_flight <= req.flight_cap_usd
            and min_hotel_total <= req.hotel_cap_usd
            and est_total <= req.total_budget_usd
        )
        candidates.append(
            DestinationCandidate(
                destination=record.name,
                country=record.country,
                category=DestinationCategory(record.category),
                highlights=list(record.highlights),
                best_months=list(record.best_months),
                estimated_min_flight_usd=round(min_flight, 2),
                estimated_min_hotel_total_usd=round(min_hotel_total, 2),
                estimated_daily_activity_usd=round(record.daily_activity_usd, 2),
                estimated_total_usd=round(est_total, 2),
                fits_all_caps=fits_all,
            )
        )

    if not candidates:
        other_categories = [c for c in ALLOWED_CATEGORIES if c != req.category]
        return ToolErrorResponse(
            error_code="NO_REMAINING_DESTINATIONS",
            message=(
                f"All curated '{req.category}' destinations have already been excluded "
                f"({merged_excluded})."
            ),
            recovery_instructions=(
                f"Inform the user that all '{req.category}' destinations have been tried. "
                f"Offer to switch to another category ({other_categories}) or reset their "
                "excluded list to revisit an earlier destination with different hotel/flight picks."
            ),
            suggested_next_tool="record_user_feedback_and_reassign_trip",
            fallback_options=[{"available_categories": other_categories}],
        ).model_dump(mode="json")

    # Prioritize destinations that satisfy every budget cap, then lowest estimated cost.
    candidates.sort(key=lambda c: (not c.fits_all_caps, c.estimated_total_usd))
    best = candidates[0]

    if not best.fits_all_caps:
        return ToolErrorResponse(
            error_code="BUDGET_TOO_LOW_FOR_CATEGORY",
            message=(
                f"No '{req.category}' destination fits within flight_cap=${req.flight_cap_usd:.0f}, "
                f"hotel_cap=${req.hotel_cap_usd:.0f}, total_budget=${req.total_budget_usd:.0f} "
                f"for {req.num_nights} nights."
            ),
            recovery_instructions=(
                f"Tell the user the closest affordable '{req.category}' option is {best.destination} "
                f"(min flight ${best.estimated_min_flight_usd:.0f}, min hotel "
                f"${best.estimated_min_hotel_total_usd:.0f}, est total ${best.estimated_total_usd:.0f}). "
                "Ask whether they want to raise their caps, reduce num_nights, or try another category."
            ),
            suggested_next_tool="record_user_feedback_and_reassign_trip",
            fallback_options=[c.model_dump(mode="json") for c in candidates],
        ).model_dump(mode="json")

    if tool_context is not None:
        tool_context.state["user:preferred_category"] = req.category
        tool_context.state["selected_destination_name"] = best.destination
        tool_context.state["budget_constraints"] = {
            "category": req.category,
            "flight_cap_usd": req.flight_cap_usd,
            "hotel_cap_usd": req.hotel_cap_usd,
            "total_budget_usd": req.total_budget_usd,
            "num_nights": req.num_nights,
        }

    return DestinationSuggestionsOutput(
        category=DestinationCategory(req.category),
        recommended_destination=best.destination,
        candidates=candidates,
        excluded_destinations=merged_excluded,
    ).model_dump(mode="json")


def fetch_destination_weather_forecast(
    destination: str,
    travel_month: str = "July",
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Fetch seasonal weather forecast, rain risk, and packing tips for a destination.

    Use this tool during trip research to ensure planned daily activities match the expected
    climate and seasonal conditions for the chosen travel month.

    Args:
        destination: Target destination name (e.g., ``"Cancun"``, ``"Banff"``, ``"Tokyo"``).
        travel_month: Full English month name for the trip (e.g., ``"July"``, ``"December"``).
            Defaults to ``"July"``.

    Returns:
        Dictionary matching ``WeatherForecastOutput`` containing temperatures in Celsius,
        rain probability, advisory notes, and packing tips; or a guided ``ToolErrorResponse``
        listing valid destinations if the requested destination is unknown.
    """
    try:
        req = WeatherForecastInput(destination=destination, travel_month=travel_month)
    except ValidationError as exc:
        return _validation_error_payload(
            exc,
            recovery_instructions=(
                "Provide a valid destination name (at least 2 characters) and month name "
                "(e.g., 'July'), then retry fetch_destination_weather_forecast."
            ),
            suggested_next_tool="fetch_destination_weather_forecast",
        )

    record = resolve_destination(req.destination)
    if record is None:
        supported = sorted(r.name for r in TRAVEL_CATALOG.values())
        return ToolErrorResponse(
            error_code="UNKNOWN_DESTINATION",
            message=f"Destination '{req.destination}' is not in the curated travel catalog.",
            recovery_instructions=(
                "Call suggest_holiday_destinations_by_category to pick a supported destination "
                "first, then call fetch_destination_weather_forecast with that exact destination name."
            ),
            suggested_next_tool="suggest_holiday_destinations_by_category",
            fallback_options=[{"supported_destinations": supported}],
        ).model_dump(mode="json")

    season = resolve_season(req.travel_month)
    profile = record.weather_by_season[season]

    output = WeatherForecastOutput(
        destination=record.name,
        travel_month=req.travel_month.strip().title(),
        avg_high_c=profile.avg_high_c,
        avg_low_c=profile.avg_low_c,
        condition_summary=profile.condition_summary,
        rain_probability_pct=profile.rain_probability_pct,
        weather_advisory=profile.weather_advisory,
        packing_tips=list(profile.packing_tips),
    ).model_dump(mode="json")

    if tool_context is not None:
        tool_context.state["last_weather_forecast"] = output
    return output


def search_flights_within_budget_cap(
    destination: str,
    flight_cap_usd: float,
    origin_city: str = "San Francisco",
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Search round-trip flights to a destination strictly under the user's flight spending cap.

    Call this tool to verify real fare availability and enforce the user's ``flight_cap_usd``.
    Only flights with ``round_trip_price_usd <= flight_cap_usd`` are returned.

    Args:
        destination: Target destination name (e.g., ``"Lisbon"``, ``"Bali"``, ``"Denver"``).
        flight_cap_usd: Strict maximum round-trip ticket budget in USD (must be > 0).
        origin_city: Departure city name. Defaults to ``"San Francisco"``.

    Returns:
        Dictionary matching ``FlightSearchOutput`` listing all eligible flights sorted by best
        value (fewer stops, then lower cost); or a guided ``ToolErrorResponse`` reporting the
        cheapest available fare and recovery options when no flights fit under the cap.
    """
    try:
        req = FlightSearchInput(
            origin_city=origin_city,
            destination=destination,
            flight_cap_usd=flight_cap_usd,
        )
    except ValidationError as exc:
        return _validation_error_payload(
            exc,
            recovery_instructions=(
                "Pass a valid destination name, origin_city, and a positive numeric flight_cap_usd, "
                "then retry search_flights_within_budget_cap."
            ),
            suggested_next_tool="search_flights_within_budget_cap",
        )

    record = resolve_destination(req.destination)
    if record is None:
        return ToolErrorResponse(
            error_code="UNKNOWN_DESTINATION",
            message=f"No flight routes found for unknown destination '{req.destination}'.",
            recovery_instructions=(
                "Call suggest_holiday_destinations_by_category first to obtain a valid destination."
            ),
            suggested_next_tool="suggest_holiday_destinations_by_category",
        ).model_dump(mode="json")

    matching = [
        FlightOption(
            flight_id=f.flight_id,
            airline=f.airline,
            route=f"{req.origin_city} <-> {record.name}",
            stops=f.stops,
            duration_hours=f.duration_hours,
            round_trip_price_usd=f.round_trip_price_usd,
            cabin_class=f.cabin_class,
        )
        for f in record.flights
        if f.round_trip_price_usd <= req.flight_cap_usd
    ]

    if not matching:
        cheapest = min(record.flights, key=lambda f: f.round_trip_price_usd)
        return ToolErrorResponse(
            error_code="NO_FLIGHTS_WITHIN_CAP",
            message=(
                f"No flights to {record.name} found under flight_cap_usd=${req.flight_cap_usd:.0f}. "
                f"The cheapest available fare is ${cheapest.round_trip_price_usd:.0f} "
                f"({cheapest.airline}, {cheapest.flight_id})."
            ),
            recovery_instructions=(
                f"Do NOT book {record.name} over budget. Either call "
                f"suggest_holiday_destinations_by_category excluding '{record.name}' to find a "
                f"cheaper {record.category} destination, or ask the user to increase flight_cap_usd "
                f"to at least ${cheapest.round_trip_price_usd:.0f}."
            ),
            suggested_next_tool="suggest_holiday_destinations_by_category",
            fallback_options=[
                {
                    "cheapest_flight_id": cheapest.flight_id,
                    "airline": cheapest.airline,
                    "round_trip_price_usd": cheapest.round_trip_price_usd,
                    "shortfall_usd": round(cheapest.round_trip_price_usd - req.flight_cap_usd, 2),
                }
            ],
        ).model_dump(mode="json")

    # Prefer direct/fewer-stop flights within cap, breaking ties by lower cost.
    matching.sort(key=lambda f: (f.stops, f.round_trip_price_usd))
    recommended = matching[0]

    output = FlightSearchOutput(
        origin_city=req.origin_city,
        destination=record.name,
        flight_cap_usd=req.flight_cap_usd,
        matching_flights=matching,
        recommended_flight=recommended,
    ).model_dump(mode="json")

    if tool_context is not None:
        tool_context.state["last_flight_search"] = output
    return output


def search_hotels_within_budget_cap(
    destination: str,
    hotel_cap_usd: float,
    num_nights: int = 4,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Search hotels at a destination whose total stay cost stays within the user's hotel cap.

    Call this tool to verify accommodation options where ``nightly_rate_usd * num_nights <= hotel_cap_usd``.

    Args:
        destination: Target destination name (e.g., ``"Cancun"``, ``"Banff"``, ``"Lisbon"``).
        hotel_cap_usd: Strict maximum total hotel spend in USD for all nights combined.
        num_nights: Number of nights for the stay (1 to 30). Defaults to 4.

    Returns:
        Dictionary matching ``HotelSearchOutput`` with matching hotels sorted by highest star
        rating within cap; or a guided ``ToolErrorResponse`` detailing the cheapest option and
        recovery steps when no hotel fits under ``hotel_cap_usd``.
    """
    try:
        req = HotelSearchInput(
            destination=destination,
            num_nights=num_nights,
            hotel_cap_usd=hotel_cap_usd,
        )
    except ValidationError as exc:
        return _validation_error_payload(
            exc,
            recovery_instructions=(
                "Provide a valid destination, num_nights (1-30), and positive hotel_cap_usd, "
                "then retry search_hotels_within_budget_cap."
            ),
            suggested_next_tool="search_hotels_within_budget_cap",
        )

    record = resolve_destination(req.destination)
    if record is None:
        return ToolErrorResponse(
            error_code="UNKNOWN_DESTINATION",
            message=f"No hotels found for unknown destination '{req.destination}'.",
            recovery_instructions=(
                "Call suggest_holiday_destinations_by_category first to obtain a valid destination."
            ),
            suggested_next_tool="suggest_holiday_destinations_by_category",
        ).model_dump(mode="json")

    matching = [
        HotelOption(
            hotel_id=h.hotel_id,
            hotel_name=h.hotel_name,
            star_rating=h.star_rating,
            neighborhood=h.neighborhood,
            nightly_rate_usd=h.nightly_rate_usd,
            total_stay_price_usd=round(h.nightly_rate_usd * req.num_nights, 2),
            amenities=list(h.amenities),
        )
        for h in record.hotels
        if (h.nightly_rate_usd * req.num_nights) <= req.hotel_cap_usd
    ]

    if not matching:
        cheapest = min(record.hotels, key=lambda h: h.nightly_rate_usd)
        min_total = round(cheapest.nightly_rate_usd * req.num_nights, 2)
        return ToolErrorResponse(
            error_code="NO_HOTELS_WITHIN_CAP",
            message=(
                f"No hotels in {record.name} fit under hotel_cap_usd=${req.hotel_cap_usd:.0f} for "
                f"{req.num_nights} nights. Cheapest stay is {cheapest.hotel_name} at "
                f"${cheapest.nightly_rate_usd:.0f}/night (${min_total:.0f} total)."
            ),
            recovery_instructions=(
                f"Either suggest a cheaper {record.category} destination by calling "
                f"suggest_holiday_destinations_by_category(exclude_destinations=['{record.name}']), "
                f"or ask the user to shorten the trip or raise hotel_cap_usd to at least ${min_total:.0f}."
            ),
            suggested_next_tool="suggest_holiday_destinations_by_category",
            fallback_options=[
                {
                    "cheapest_hotel_id": cheapest.hotel_id,
                    "hotel_name": cheapest.hotel_name,
                    "nightly_rate_usd": cheapest.nightly_rate_usd,
                    "total_stay_price_usd": min_total,
                    "shortfall_usd": round(min_total - req.hotel_cap_usd, 2),
                }
            ],
        ).model_dump(mode="json")

    # Best quality (highest star rating) that still strictly respects hotel_cap_usd.
    matching.sort(key=lambda h: (-h.star_rating, h.total_stay_price_usd))
    recommended = matching[0]

    output = HotelSearchOutput(
        destination=record.name,
        num_nights=req.num_nights,
        hotel_cap_usd=req.hotel_cap_usd,
        matching_hotels=matching,
        recommended_hotel=recommended,
    ).model_dump(mode="json")

    if tool_context is not None:
        tool_context.state["last_hotel_search"] = output
    return output


def validate_trip_budget_constraints(
    flight_cost_usd: float,
    hotel_cost_usd: float,
    activities_and_food_usd: float,
    flight_cap_usd: float,
    hotel_cap_usd: float,
    total_budget_usd: float,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Deterministically verify that a planned trip satisfies flight, hotel, and overall budgets.

    Always call this tool before presenting a final itinerary so arithmetic and cap compliance
    are checked deterministically rather than by LLM estimation.

    Args:
        flight_cost_usd: Selected round-trip flight cost in USD.
        hotel_cost_usd: Selected total hotel cost for all nights in USD.
        activities_and_food_usd: Estimated food, local transit, and activities cost in USD.
        flight_cap_usd: User's maximum flight cap in USD.
        hotel_cap_usd: User's maximum total hotel cap in USD.
        total_budget_usd: User's overall trip budget in USD.

    Returns:
        Dictionary matching ``BudgetValidationOutput`` with ``is_compliant``, exact totals,
        remaining buffer, and any violated caps; or a guided ``ToolErrorResponse`` on bad inputs.
    """
    try:
        req = BudgetValidationInput(
            flight_cost_usd=flight_cost_usd,
            hotel_cost_usd=hotel_cost_usd,
            activities_and_food_usd=activities_and_food_usd,
            flight_cap_usd=flight_cap_usd,
            hotel_cap_usd=hotel_cap_usd,
            total_budget_usd=total_budget_usd,
        )
    except ValidationError as exc:
        return _validation_error_payload(
            exc,
            recovery_instructions=(
                "Ensure all costs are non-negative numbers and all caps/budgets are > 0, "
                "then retry validate_trip_budget_constraints."
            ),
            suggested_next_tool="validate_trip_budget_constraints",
        )

    violations: list[str] = []
    if req.flight_cost_usd > req.flight_cap_usd:
        violations.append(
            f"Flight cost (${req.flight_cost_usd:.2f}) exceeds flight cap (${req.flight_cap_usd:.2f})."
        )
    if req.hotel_cost_usd > req.hotel_cap_usd:
        violations.append(
            f"Hotel cost (${req.hotel_cost_usd:.2f}) exceeds hotel cap (${req.hotel_cap_usd:.2f})."
        )

    computed_total = round(
        req.flight_cost_usd + req.hotel_cost_usd + req.activities_and_food_usd, 2
    )
    remaining = round(req.total_budget_usd - computed_total, 2)
    if computed_total > req.total_budget_usd:
        violations.append(
            f"Total trip cost (${computed_total:.2f}) exceeds total budget (${req.total_budget_usd:.2f}) "
            f"by ${abs(remaining):.2f}."
        )

    output = BudgetValidationOutput(
        is_compliant=len(violations) == 0,
        flight_cost_usd=req.flight_cost_usd,
        hotel_cost_usd=req.hotel_cost_usd,
        activities_and_food_usd=req.activities_and_food_usd,
        computed_total_usd=computed_total,
        remaining_budget_usd=remaining,
        violations=violations,
    ).model_dump(mode="json")

    if tool_context is not None:
        tool_context.state["last_budget_validation"] = output
    return output


def record_user_feedback_and_reassign_trip(
    feedback_reason: str,
    rejected_destination: str | None = None,
    new_category: Literal["beach", "mountain", "city"] | None = None,
    new_flight_cap_usd: float | None = None,
    new_hotel_cap_usd: float | None = None,
    new_total_budget_usd: float | None = None,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Capture user feedback on a proposed itinerary and update session state for reassignment.

    Call this tool whenever the user rejects a destination, wants a different category, or adjusts
    their flight/hotel/total budget caps. It persists rejected destinations in session state so
    subsequent planning rounds never repeat a rejected choice.

    Args:
        feedback_reason: Short summary of why the user wants changes (e.g., "too rainy", "prefer cheaper hotel").
        rejected_destination: Optional destination name to add to the session exclusion list.
        new_category: Optional updated holiday category (``"beach"``, ``"mountain"``, or ``"city"``).
        new_flight_cap_usd: Optional updated maximum flight cap in USD.
        new_hotel_cap_usd: Optional updated maximum total hotel cap in USD.
        new_total_budget_usd: Optional updated overall budget in USD.

    Returns:
        Dictionary matching ``FeedbackReassignOutput`` confirming the updated exclusion list and
        active budget constraints for the next planning pass.
    """
    try:
        req = FeedbackReassignInput(
            rejected_destination=rejected_destination,
            feedback_reason=feedback_reason,
            new_category=new_category.strip().lower() if isinstance(new_category, str) else None,  # type: ignore[arg-type]
            new_flight_cap_usd=new_flight_cap_usd,
            new_hotel_cap_usd=new_hotel_cap_usd,
            new_total_budget_usd=new_total_budget_usd,
        )
    except ValidationError as exc:
        return _validation_error_payload(
            exc,
            recovery_instructions=(
                f"Use only supported categories {list(ALLOWED_CATEGORIES)} and positive numeric caps "
                "when updating preferences via record_user_feedback_and_reassign_trip."
            ),
            suggested_next_tool="record_user_feedback_and_reassign_trip",
        )

    excluded: list[str] = []
    constraints: dict[str, Any] = {}
    if tool_context is not None:
        excluded = list(tool_context.state.get("rejected_destinations", []))
        constraints = dict(tool_context.state.get("budget_constraints", {}))

    if req.rejected_destination:
        normalized = req.rejected_destination.strip()
        if normalized and normalized.lower() not in {d.lower() for d in excluded}:
            excluded.append(normalized)

    if req.new_category:
        constraints["category"] = req.new_category
    if req.new_flight_cap_usd is not None:
        constraints["flight_cap_usd"] = req.new_flight_cap_usd
    if req.new_hotel_cap_usd is not None:
        constraints["hotel_cap_usd"] = req.new_hotel_cap_usd
    if req.new_total_budget_usd is not None:
        constraints["total_budget_usd"] = req.new_total_budget_usd

    if tool_context is not None:
        tool_context.state["rejected_destinations"] = excluded
        tool_context.state["budget_constraints"] = constraints
        history = list(tool_context.state.get("feedback_history", []))
        history.append(
            {
                "rejected_destination": req.rejected_destination,
                "reason": req.feedback_reason,
                "new_category": req.new_category,
            }
        )
        tool_context.state["feedback_history"] = history
        # Clear previous budget validation until reassigned itinerary is verified.
        tool_context.state["last_budget_validation"] = None

    return FeedbackReassignOutput(
        excluded_destinations=excluded,
        active_category=constraints.get("category"),
        active_flight_cap_usd=constraints.get("flight_cap_usd"),
        active_hotel_cap_usd=constraints.get("hotel_cap_usd"),
        active_total_budget_usd=constraints.get("total_budget_usd"),
        next_action=(
            "Re-run trip_planning_pipeline with the updated constraints and excluded destinations "
            "to propose a fresh itinerary."
        ),
    ).model_dump(mode="json")


def confirm_and_lock_trip_booking(
    destination: str,
    flight_id: str,
    hotel_id: str,
    travel_month: str,
    num_nights: int,
    total_estimated_cost_usd: float,
    traveler_notes: str = "",
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Finalize and lock a trip booking after explicit Human-in-the-Loop (HITL) approval.

    This is a high-stakes commitment tool guarded by ADK's ``ToolConfirmation`` workflow.
    It pauses execution and requires explicit human approval before issuing a booking reference.
    If the human rejects confirmation, it returns a recovery directive to gather feedback and
    reassign the trip instead.

    Args:
        destination: Verified holiday destination name.
        flight_id: Verified flight identifier returned by ``search_flights_within_budget_cap``.
        hotel_id: Verified hotel identifier returned by ``search_hotels_within_budget_cap``.
        travel_month: Month of travel (e.g., ``"July"``).
        num_nights: Confirmed number of nights (1 to 30).
        total_estimated_cost_usd: Verified total estimated trip cost in USD.
        traveler_notes: Optional non-sensitive notes (never pass raw credit card or passport numbers).

    Returns:
        Dictionary matching ``BookingConfirmationOutput`` indicating ``awaiting_human_confirmation``,
        ``rejected_by_user``, or ``confirmed`` with a deterministic ``booking_reference``.
    """
    try:
        req = BookingConfirmationInput(
            destination=destination,
            flight_id=flight_id,
            hotel_id=hotel_id,
            travel_month=travel_month,
            num_nights=num_nights,
            total_estimated_cost_usd=total_estimated_cost_usd,
            traveler_notes=traveler_notes,
        )
    except ValidationError as exc:
        return _validation_error_payload(
            exc,
            recovery_instructions=(
                "Ensure destination, flight_id, hotel_id, travel_month, num_nights, and "
                "total_estimated_cost_usd match the verified itinerary before confirming."
            ),
            suggested_next_tool="confirm_and_lock_trip_booking",
        )

    # Human-in-the-Loop confirmation gate (works both standalone and with FunctionTool(require_confirmation=True)).
    if tool_context is not None:
        confirmation = tool_context.tool_confirmation
        if confirmation is None:
            tool_context.request_confirmation(
                hint=(
                    f"Confirm locking trip to {req.destination} ({req.num_nights} nights in "
                    f"{req.travel_month}, flight {req.flight_id}, hotel {req.hotel_id}) "
                    f"for an estimated total of ${req.total_estimated_cost_usd:.2f}?"
                ),
                payload=req.model_dump(mode="json"),
            )
            return BookingConfirmationOutput(
                status="awaiting_human_confirmation",
                destination=req.destination,
                flight_id=req.flight_id,
                hotel_id=req.hotel_id,
                total_estimated_cost_usd=req.total_estimated_cost_usd,
                message=(
                    "Paused for explicit human confirmation before locking the booking. "
                    "Approve to finalize, or reject to provide feedback and reassign."
                ),
            ).model_dump(mode="json")

        if not confirmation.confirmed:
            return BookingConfirmationOutput(
                status="rejected_by_user",
                destination=req.destination,
                flight_id=req.flight_id,
                hotel_id=req.hotel_id,
                total_estimated_cost_usd=req.total_estimated_cost_usd,
                message=(
                    "Human reviewer declined booking confirmation. Ask the user for feedback "
                    "and call record_user_feedback_and_reassign_trip to generate a revised plan."
                ),
            ).model_dump(mode="json")

    digest = hashlib.sha256(
        f"{req.destination}:{req.flight_id}:{req.hotel_id}:{req.travel_month}:{req.num_nights}".encode()
    ).hexdigest()[:8].upper()
    booking_ref = f"TRV-{digest}"

    if tool_context is not None:
        tool_context.state["confirmed_booking_reference"] = booking_ref

    return BookingConfirmationOutput(
        status="confirmed",
        booking_reference=booking_ref,
        destination=req.destination,
        flight_id=req.flight_id,
        hotel_id=req.hotel_id,
        total_estimated_cost_usd=req.total_estimated_cost_usd,
        message=(
            f"Trip to {req.destination} confirmed! Booking reference: {booking_ref} "
            f"(Flight {req.flight_id}, Hotel {req.hotel_id}, Total ${req.total_estimated_cost_usd:.2f})."
        ),
    ).model_dump(mode="json")


# Explicit ADK FunctionTool wrapper enforcing Human-in-the-Loop confirmation at framework level.
confirm_and_lock_trip_booking_tool = FunctionTool(
    func=confirm_and_lock_trip_booking,
    require_confirmation=True,
)
