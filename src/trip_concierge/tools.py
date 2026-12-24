"""Descriptive ADK tools with strict schemas and guided error recovery."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from pydantic import ValidationError

from trip_concierge.hitl import HumanApprovalGate
from trip_concierge.pii_redactor import redact_pii
from trip_concierge.schemas import (
    BookingExecutionInput,
    BookingRequestInput,
    BookingResultOutput,
    BudgetCalculationInput,
    BudgetCalculationOutput,
    FlightOption,
    FlightSearchInput,
    FlightSearchOutput,
    GuidedErrorPayload,
    HotelOption,
    HotelSearchInput,
    HotelSearchOutput,
    PolicyCheckInput,
    PolicyCheckOutput,
    TravelerPreferenceInput,
)
from trip_concierge.session_store import PersistentSessionStore
from trip_concierge.tracing import start_span

# 100% synthetic catalog — no real airlines, hotels, or live pricing feeds.
_SYNTHETIC_FLIGHTS: dict[tuple[str, str], list[dict[str, Any]]] = {
    ("SFO", "NYC"): [
        {
            "flight_id": "SYN-101",
            "carrier": "Apex Air (Synthetic)",
            "price_usd_per_passenger": 410.0,
            "stops": 0,
            "refundable": True,
        },
        {
            "flight_id": "SYN-204",
            "carrier": "Cloudline Express (Synthetic)",
            "price_usd_per_passenger": 315.0,
            "stops": 1,
            "refundable": False,
        },
    ],
    ("SFO", "SEA"): [
        {
            "flight_id": "SYN-305",
            "carrier": "Pacific Mock Air (Synthetic)",
            "price_usd_per_passenger": 210.0,
            "stops": 0,
            "refundable": True,
        },
    ],
}

_SYNTHETIC_HOTELS: dict[str, list[dict[str, Any]]] = {
    "new york": [
        {
            "hotel_id": "HTL-NYC-01",
            "name": "Midtown Sample Suites (Synthetic)",
            "nightly_rate_usd": 245.0,
            "rating": 4.5,
            "refundable": True,
        },
        {
            "hotel_id": "HTL-NYC-02",
            "name": "SoHo Demo Inn (Synthetic)",
            "nightly_rate_usd": 310.0,
            "rating": 4.8,
            "refundable": False,
        },
    ],
    "seattle": [
        {
            "hotel_id": "HTL-SEA-01",
            "name": "Harborview Mock Hotel (Synthetic)",
            "nightly_rate_usd": 195.0,
            "rating": 4.4,
            "refundable": True,
        },
    ],
}

_DEFAULT_APPROVAL_GATE = HumanApprovalGate()
_DEFAULT_SESSION_STORE = PersistentSessionStore(db_path=":memory:")


def _validation_error(exc: ValidationError, hint: str) -> dict[str, Any]:
  details = "; ".join(
      f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()
  )
  return GuidedErrorPayload(
      error_code="INVALID_INPUT_SCHEMA",
      message=f"Input validation failed: {details}",
      recovery_instructions=hint,
  ).model_dump()


def search_flight_options(
    origin_iata: str,
    destination_iata: str,
    departure_date: str,
    return_date: str,
    passengers: int = 1,
    cabin_class: str = "economy",
) -> dict[str, Any]:
  """Searches synthetic round-trip flight options between two airports.

  Args:
    origin_iata: Three-letter uppercase IATA origin airport code (e.g., ``SFO``).
    destination_iata: Three-letter uppercase IATA destination airport code (e.g., ``NYC``).
    departure_date: Departure date in ``YYYY-MM-DD`` format.
    return_date: Return date in ``YYYY-MM-DD`` format (strictly after departure).
    passengers: Number of travelers (1 to 9).
    cabin_class: One of ``economy``, ``premium_economy``, or ``business``.

  Returns:
    A validated ``FlightSearchOutput`` dictionary on success, or a structured
    ``GuidedErrorPayload`` with ``recovery_instructions`` on failure.
  """
  with start_span("tool.search_flight_options", origin=origin_iata, dest=destination_iata):
    try:
      req = FlightSearchInput(
          origin_iata=origin_iata,
          destination_iata=destination_iata,
          departure_date=departure_date,
          return_date=return_date,
          passengers=passengers,
          cabin_class=cabin_class,
      )
    except ValidationError as exc:
      return _validation_error(
          exc,
          "Provide 3-letter uppercase IATA codes (e.g., SFO, NYC), ISO dates "
          "YYYY-MM-DD with return_date after departure_date, passengers 1-9, "
          "and cabin_class in {economy, premium_economy, business}.",
      )

    route_key = (req.origin_iata, req.destination_iata)
    raw_options = _SYNTHETIC_FLIGHTS.get(route_key)
    if not raw_options:
      return GuidedErrorPayload(
          error_code="ROUTE_NOT_FOUND",
          message=(
              f"No synthetic flights found for route "
              f"{req.origin_iata}->{req.destination_iata}."
          ),
          recovery_instructions=(
              "Retry with one of the supported demo routes (SFO->NYC or SFO->SEA) "
              "or ask the user to pick an available origin/destination pair."
          ),
      ).model_dump()

    multiplier = {"economy": 1.0, "premium_economy": 1.45, "business": 2.6}[
        req.cabin_class
    ]
    options = [
        FlightOption(
            flight_id=item["flight_id"],
            carrier=item["carrier"],
            price_usd_per_passenger=round(
                item["price_usd_per_passenger"] * multiplier, 2
            ),
            stops=item["stops"],
            refundable=item["refundable"],
        )
        for item in raw_options
    ]
    return FlightSearchOutput(
        origin_iata=req.origin_iata,
        destination_iata=req.destination_iata,
        options=options,
    ).model_dump()


def search_hotel_availability(
    city: str,
    check_in_date: str,
    check_out_date: str,
    guests: int = 1,
    max_nightly_rate_usd: float = 400.0,
) -> dict[str, Any]:
  """Searches synthetic hotel availability within a nightly budget cap.

  Args:
    city: Destination city name (e.g., ``New York`` or ``Seattle``).
    check_in_date: Check-in date in ``YYYY-MM-DD`` format.
    check_out_date: Check-out date in ``YYYY-MM-DD`` format (after check-in).
    guests: Number of guests (1 to 6).
    max_nightly_rate_usd: Maximum allowed nightly room rate in USD.

  Returns:
    A validated ``HotelSearchOutput`` dictionary or a guided error payload.
  """
  with start_span("tool.search_hotel_availability", city=city):
    try:
      req = HotelSearchInput(
          city=city,
          check_in_date=check_in_date,
          check_out_date=check_out_date,
          guests=guests,
          max_nightly_rate_usd=max_nightly_rate_usd,
      )
    except ValidationError as exc:
      return _validation_error(
          exc,
          "Provide a valid city name, ISO dates YYYY-MM-DD with check_out_date "
          "after check_in_date, guests 1-6, and max_nightly_rate_usd > 0.",
      )

    nights = (
        dt.date.fromisoformat(req.check_out_date)
        - dt.date.fromisoformat(req.check_in_date)
    ).days
    raw_hotels = _SYNTHETIC_HOTELS.get(req.city.lower())
    if not raw_hotels:
      return GuidedErrorPayload(
          error_code="CITY_NOT_FOUND",
          message=f"No synthetic hotels found for city '{req.city}'.",
          recovery_instructions=(
              "Retry with a supported demo city ('New York' or 'Seattle') "
              "or ask the user to confirm their destination city."
          ),
      ).model_dump()

    filtered = [
        HotelOption(**h)
        for h in raw_hotels
        if h["nightly_rate_usd"] <= req.max_nightly_rate_usd
    ]
    if not filtered:
      return GuidedErrorPayload(
          error_code="BUDGET_TOO_LOW",
          message=(
              f"No hotels in {req.city} are available under "
              f"${req.max_nightly_rate_usd:.2f}/night."
          ),
          recovery_instructions=(
              "Raise max_nightly_rate_usd (demo hotels start at $195-$245/night) "
              "or ask the user to adjust their lodging cap."
          ),
      ).model_dump()

    return HotelSearchOutput(
        city=req.city, nights=nights, options=filtered
    ).model_dump()


def calculate_itinerary_budget(
    flight_total_usd: float,
    hotel_nightly_rate_usd: float,
    nights: int,
    daily_meals_usd: float = 85.0,
    local_transit_usd: float = 120.0,
) -> dict[str, Any]:
  """Calculates total estimated trip cost including a 12% synthetic tax estimate.

  Args:
    flight_total_usd: Total round-trip airfare cost across all travelers in USD.
    hotel_nightly_rate_usd: Selected hotel nightly room rate in USD.
    nights: Number of hotel nights (1 to 60).
    daily_meals_usd: Estimated daily meal allowance in USD.
    local_transit_usd: Estimated ground transport budget in USD.

  Returns:
    A ``BudgetCalculationOutput`` breakdown dictionary or a guided error payload.
  """
  with start_span("tool.calculate_itinerary_budget", nights=nights):
    try:
      req = BudgetCalculationInput(
          flight_total_usd=flight_total_usd,
          hotel_nightly_rate_usd=hotel_nightly_rate_usd,
          nights=nights,
          daily_meals_usd=daily_meals_usd,
          local_transit_usd=local_transit_usd,
      )
    except ValidationError as exc:
      return _validation_error(
          exc,
          "Ensure all dollar amounts are non-negative numbers and nights is between 1 and 60.",
      )

    lodging = round(req.hotel_nightly_rate_usd * req.nights, 2)
    meals = round(req.daily_meals_usd * req.nights, 2)
    subtotal = req.flight_total_usd + lodging + meals + req.local_transit_usd
    taxes = round(subtotal * 0.12, 2)
    grand_total = round(subtotal + taxes, 2)
    return BudgetCalculationOutput(
        flight_total_usd=round(req.flight_total_usd, 2),
        lodging_total_usd=lodging,
        meals_total_usd=meals,
        local_transit_usd=round(req.local_transit_usd, 2),
        estimated_taxes_usd=taxes,
        grand_total_usd=grand_total,
    ).model_dump()


def check_travel_policy_compliance(
    destination_iata: str,
    grand_total_usd: float,
    max_budget_usd: float = 5000.0,
    includes_non_refundable: bool = False,
) -> dict[str, Any]:
  """Evaluates a proposed itinerary against travel budget and refundability rules.

  Args:
    destination_iata: Three-letter uppercase IATA destination code.
    grand_total_usd: Total estimated itinerary cost in USD.
    max_budget_usd: Maximum allowed trip budget in USD.
    includes_non_refundable: True if any flight or hotel leg is non-refundable.

  Returns:
    A ``PolicyCheckOutput`` dictionary listing compliance status, violations, and warnings.
  """
  with start_span("tool.check_travel_policy_compliance", dest=destination_iata):
    try:
      req = PolicyCheckInput(
          destination_iata=destination_iata,
          grand_total_usd=grand_total_usd,
          max_budget_usd=max_budget_usd,
          includes_non_refundable=includes_non_refundable,
      )
    except ValidationError as exc:
      return _validation_error(
          exc,
          "Pass a 3-letter uppercase IATA destination code, grand_total_usd >= 0, "
          "and max_budget_usd > 0.",
      )

    violations: list[str] = []
    warnings: list[str] = []
    if req.destination_iata in {"PRK", "SYR"}:
      violations.append(
          f"Destination {req.destination_iata} is restricted by travel compliance policy."
      )
    if req.grand_total_usd > req.max_budget_usd:
      violations.append(
          f"Grand total ${req.grand_total_usd:,.2f} exceeds budget ceiling "
          f"${req.max_budget_usd:,.2f}."
      )
    if req.includes_non_refundable:
      warnings.append(
          "Itinerary includes non-refundable reservations; human reviewer must acknowledge."
      )
    requires_manager = req.grand_total_usd > (req.max_budget_usd * 0.8)
    return PolicyCheckOutput(
        compliant=not violations,
        requires_manager_approval=requires_manager,
        violations=violations,
        warnings=warnings,
    ).model_dump()


def request_booking_confirmation(
    session_id: str,
    traveler_id: str,
    flight_id: str,
    hotel_id: str,
    grand_total_usd: float,
    itinerary_summary: str,
    gate: HumanApprovalGate | None = None,
) -> dict[str, Any]:
  """Creates a PENDING human-in-the-loop approval ticket before any booking executes.

  In ADK runtime wiring, this function is wrapped in ``LongRunningFunctionTool``
  so the agent pauses execution until a human reviewer approves or rejects it.

  Args:
    session_id: Active conversation session identifier.
    traveler_id: Pseudonymous traveler identifier (no emails or PII).
    flight_id: Selected synthetic flight ID (e.g., ``SYN-101``).
    hotel_id: Selected synthetic hotel ID (e.g., ``HTL-NYC-01``).
    grand_total_usd: Exact total USD cost presented to the reviewer.
    itinerary_summary: Concise summary of dates, route, and refundability.
    gate: Optional approval gate override (used in unit tests).

  Returns:
    Pending ticket details including ``approval_id`` and expiration timestamp.
  """
  with start_span("tool.request_booking_confirmation", session_id=session_id):
    try:
      req = BookingRequestInput(
          session_id=session_id,
          traveler_id=traveler_id,
          flight_id=flight_id,
          hotel_id=hotel_id,
          grand_total_usd=grand_total_usd,
          itinerary_summary=redact_pii(itinerary_summary),
      )
    except ValidationError as exc:
      return _validation_error(
          exc,
          "Provide non-empty session_id, traveler_id, flight_id, hotel_id, "
          "grand_total_usd > 0, and a summary of at least 10 characters.",
      )

    active_gate = gate or _DEFAULT_APPROVAL_GATE
    ticket = active_gate.create_ticket(
        session_id=req.session_id,
        traveler_id=req.traveler_id,
        flight_id=req.flight_id,
        hotel_id=req.hotel_id,
        grand_total_usd=req.grand_total_usd,
        itinerary_summary=req.itinerary_summary,
    )
    return {
        "status": "pending_human_approval",
        "approval_id": ticket.approval_id,
        "grand_total_usd": ticket.grand_total_usd,
        "expires_at": ticket.expires_at,
        "next_step": (
            "Pause and wait for a human reviewer to approve this approval_id "
            "before calling execute_confirmed_booking."
        ),
    }


def execute_confirmed_booking(
    approval_id: str,
    session_id: str,
    gate: HumanApprovalGate | None = None,
) -> dict[str, Any]:
  """Executes a simulated booking ONLY after explicit human approval is verified.

  Args:
    approval_id: Approval ticket ID previously issued by ``request_booking_confirmation``.
    session_id: Active conversation session identifier (must match the ticket).
    gate: Optional approval gate override (used in unit tests).

  Returns:
    A ``BookingResultOutput`` confirmation payload if approved, or a guided error
    payload blocking execution if pending, rejected, expired, or mismatched.
  """
  with start_span("tool.execute_confirmed_booking", approval_id=approval_id):
    try:
      req = BookingExecutionInput(approval_id=approval_id, session_id=session_id)
    except ValidationError as exc:
      return _validation_error(
          exc,
          "Pass the exact approval_id returned by request_booking_confirmation "
          "and the matching session_id.",
      )

    active_gate = gate or _DEFAULT_APPROVAL_GATE
    ok, code, ticket = active_gate.verify_approved(
        req.approval_id, session_id=req.session_id
    )
    if not ok or ticket is None:
      return GuidedErrorPayload(
          error_code=code,
          message=f"Booking blocked because approval check failed with '{code}'.",
          recovery_instructions=(
              "Do NOT retry booking automatically. Present the pending approval_id "
              "to a human reviewer and wait for explicit approval, or create a new "
              "confirmation ticket if the previous one expired or was rejected."
          ),
      ).model_dump()

    confirmation_code = f"SIM-{uuid.uuid4().hex[:8].upper()}"
    return BookingResultOutput(
        confirmation_code=confirmation_code,
        approval_id=ticket.approval_id,
        flight_id=ticket.flight_id,
        hotel_id=ticket.hotel_id,
        charged_usd=ticket.grand_total_usd,
    ).model_dump()


def save_traveler_preference(
    traveler_id: str,
    preference_key: str,
    preference_value: str,
    store: PersistentSessionStore | None = None,
) -> dict[str, Any]:
  """Persists a PII-scrubbed traveler preference in the durable session store.

  Args:
    traveler_id: Pseudonymous traveler identifier.
    preference_key: Preference category (e.g., ``seat_preference``, ``budget_cap``).
    preference_value: Desired preference value (automatically redacted for PII).
    store: Optional persistent store override (used in unit tests).

  Returns:
    Confirmation dictionary containing the sanitized value saved.
  """
  with start_span("tool.save_traveler_preference", key=preference_key):
    try:
      req = TravelerPreferenceInput(
          traveler_id=traveler_id,
          preference_key=preference_key,
          preference_value=preference_value,
      )
    except ValidationError as exc:
      return _validation_error(
          exc,
          "Provide non-empty traveler_id, preference_key, and preference_value strings.",
      )

    active_store = store or _DEFAULT_SESSION_STORE
    scrubbed_value = redact_pii(req.preference_value)
    active_store.save_preference(
        req.traveler_id, req.preference_key, scrubbed_value
    )
    return {
        "status": "ok",
        "traveler_id": req.traveler_id,
        "preference_key": req.preference_key,
        "saved_value": scrubbed_value,
    }


def retrieve_traveler_preferences(
    traveler_id: str,
    store: PersistentSessionStore | None = None,
) -> dict[str, Any]:
  """Loads saved traveler preferences from the persistent session store.

  Args:
    traveler_id: Pseudonymous traveler identifier.
    store: Optional persistent store override (used in unit tests).

  Returns:
    Dictionary of stored preferences for the traveler.
  """
  with start_span("tool.retrieve_traveler_preferences", traveler_id=traveler_id):
    if not traveler_id or not traveler_id.strip():
      return GuidedErrorPayload(
          error_code="MISSING_TRAVELER_ID",
          message="traveler_id must not be empty.",
          recovery_instructions="Ask the user for their pseudonymous traveler_id before retrying.",
      ).model_dump()
    active_store = store or _DEFAULT_SESSION_STORE
    prefs = active_store.get_preferences(traveler_id.strip())
    return {"status": "ok", "traveler_id": traveler_id.strip(), "preferences": prefs}
