"""Strict Pydantic v2 input/output JSON schemas for all agent tools."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _StrictModel(BaseModel):
  model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class GuidedErrorPayload(_StrictModel):
  """Structured error payload providing actionable recovery guidance to the LLM."""

  status: Literal["error"] = "error"
  error_code: str = Field(..., description="Machine-readable error identifier.")
  message: str = Field(..., description="Human-readable summary of what failed.")
  recovery_instructions: str = Field(
      ..., description="Concrete next steps the agent should take to recover."
  )


class FlightSearchInput(_StrictModel):
  """Validated request parameters for searching synthetic flight options."""

  origin_iata: str = Field(
      ...,
      pattern=r"^[A-Z]{3}$",
      description="Three-letter uppercase origin IATA airport code (e.g., SFO).",
  )
  destination_iata: str = Field(
      ...,
      pattern=r"^[A-Z]{3}$",
      description="Three-letter uppercase destination IATA airport code (e.g., NYC).",
  )
  departure_date: str = Field(
      ...,
      pattern=r"^\d{4}-\d{2}-\d{2}$",
      description="Departure date in ISO-8601 format (YYYY-MM-DD).",
  )
  return_date: str = Field(
      ...,
      pattern=r"^\d{4}-\d{2}-\d{2}$",
      description="Return date in ISO-8601 format (YYYY-MM-DD).",
  )
  passengers: int = Field(
      default=1, ge=1, le=9, description="Number of travelers (1 to 9)."
  )
  cabin_class: Literal["economy", "premium_economy", "business"] = Field(
      default="economy", description="Requested cabin class."
  )

  @field_validator("return_date")
  @classmethod
  def _validate_date_order(cls, value: str, info: object) -> str:
    data = getattr(info, "data", {})
    dep = data.get("departure_date")
    if dep and dt.date.fromisoformat(value) <= dt.date.fromisoformat(dep):
      raise ValueError("return_date must be strictly after departure_date")
    return value


class FlightOption(_StrictModel):
  flight_id: str = Field(..., description="Unique synthetic flight identifier.")
  carrier: str = Field(..., description="Airline name.")
  price_usd_per_passenger: float = Field(..., gt=0, description="Round-trip USD fare.")
  stops: int = Field(..., ge=0, description="Number of layovers.")
  refundable: bool = Field(..., description="Whether the ticket allows free cancellation.")


class FlightSearchOutput(_StrictModel):
  status: Literal["ok"] = "ok"
  origin_iata: str
  destination_iata: str
  options: list[FlightOption]


class HotelSearchInput(_StrictModel):
  """Validated request parameters for searching synthetic hotel availability."""

  city: str = Field(..., min_length=2, max_length=60, description="Destination city name.")
  check_in_date: str = Field(
      ..., pattern=r"^\d{4}-\d{2}-\d{2}$", description="Check-in date (YYYY-MM-DD)."
  )
  check_out_date: str = Field(
      ..., pattern=r"^\d{4}-\d{2}-\d{2}$", description="Check-out date (YYYY-MM-DD)."
  )
  guests: int = Field(default=1, ge=1, le=6, description="Number of guests (1 to 6).")
  max_nightly_rate_usd: float = Field(
      default=400.0, gt=0, le=5000.0, description="Maximum nightly room rate in USD."
  )

  @field_validator("check_out_date")
  @classmethod
  def _validate_stay_order(cls, value: str, info: object) -> str:
    data = getattr(info, "data", {})
    check_in = data.get("check_in_date")
    if check_in and dt.date.fromisoformat(value) <= dt.date.fromisoformat(check_in):
      raise ValueError("check_out_date must be strictly after check_in_date")
    return value


class HotelOption(_StrictModel):
  hotel_id: str
  name: str
  nightly_rate_usd: float = Field(..., gt=0)
  rating: float = Field(..., ge=1.0, le=5.0)
  refundable: bool


class HotelSearchOutput(_StrictModel):
  status: Literal["ok"] = "ok"
  city: str
  nights: int = Field(..., ge=1)
  options: list[HotelOption]


class BudgetCalculationInput(_StrictModel):
  flight_total_usd: float = Field(..., ge=0, description="Total flight cost in USD.")
  hotel_nightly_rate_usd: float = Field(..., ge=0, description="Nightly hotel cost in USD.")
  nights: int = Field(..., ge=1, le=60, description="Number of hotel nights.")
  daily_meals_usd: float = Field(
      default=85.0, ge=0, description="Estimated daily meal allowance in USD."
  )
  local_transit_usd: float = Field(
      default=120.0, ge=0, description="Estimated ground transportation cost in USD."
  )


class BudgetCalculationOutput(_StrictModel):
  status: Literal["ok"] = "ok"
  flight_total_usd: float
  lodging_total_usd: float
  meals_total_usd: float
  local_transit_usd: float
  estimated_taxes_usd: float
  grand_total_usd: float


class PolicyCheckInput(_StrictModel):
  destination_iata: str = Field(..., pattern=r"^[A-Z]{3}$")
  grand_total_usd: float = Field(..., ge=0)
  max_budget_usd: float = Field(default=5000.0, gt=0)
  includes_non_refundable: bool = Field(default=False)


class PolicyCheckOutput(_StrictModel):
  status: Literal["ok"] = "ok"
  compliant: bool
  requires_manager_approval: bool
  violations: list[str]
  warnings: list[str]


class BookingRequestInput(_StrictModel):
  session_id: str = Field(..., min_length=3, max_length=128)
  traveler_id: str = Field(..., min_length=2, max_length=64)
  flight_id: str = Field(..., min_length=3, max_length=64)
  hotel_id: str = Field(..., min_length=3, max_length=64)
  grand_total_usd: float = Field(..., gt=0)
  itinerary_summary: str = Field(..., min_length=10, max_length=1000)


class BookingExecutionInput(_StrictModel):
  approval_id: str = Field(..., min_length=8, max_length=64)
  session_id: str = Field(..., min_length=3, max_length=128)


class BookingResultOutput(_StrictModel):
  status: Literal["ok"] = "ok"
  confirmation_code: str
  approval_id: str
  flight_id: str
  hotel_id: str
  charged_usd: float
  synthetic_notice: str = "SIMULATED BOOKING — NO REAL PAYMENT PROCESSED"


class TravelerPreferenceInput(_StrictModel):
  traveler_id: str = Field(..., min_length=2, max_length=64)
  preference_key: str = Field(..., min_length=2, max_length=64)
  preference_value: str = Field(..., min_length=1, max_length=300)


def export_tool_json_schemas() -> dict[str, dict[str, object]]:
  """Exports strict JSON Schema definitions for all tool input models."""
  models = [
      FlightSearchInput,
      HotelSearchInput,
      BudgetCalculationInput,
      PolicyCheckInput,
      BookingRequestInput,
      BookingExecutionInput,
      TravelerPreferenceInput,
  ]
  return {model.__name__: model.model_json_schema() for model in models}
