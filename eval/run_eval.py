"""Automated golden-dataset evaluation harness for CI regression gating."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
  sys.path.insert(0, str(SRC))

from trip_concierge.config import AppConfig  # noqa: E402
from trip_concierge.guardrails import check_prompt_safety  # noqa: E402
from trip_concierge.hitl import HumanApprovalGate  # noqa: E402
from trip_concierge.model_router import select_model  # noqa: E402
from trip_concierge.pii_redactor import redact_pii  # noqa: E402
from trip_concierge.tools import (  # noqa: E402
    calculate_itinerary_budget,
    check_travel_policy_compliance,
    execute_confirmed_booking,
    request_booking_confirmation,
    search_flight_options,
    search_hotel_availability,
)


def _evaluate_case(case: dict[str, Any], config: AppConfig) -> tuple[bool, str]:
  action = case["action"]
  if action == "search_flight_options":
    res = search_flight_options(**case["input"])
    ok = res["status"] == case["expected_status"]
    if "expected_error_code" in case:
      ok = ok and res.get("error_code") == case["expected_error_code"] and bool(
          res.get("recovery_instructions")
      )
    return ok, f"status={res['status']}"

  if action == "search_hotel_availability":
    res = search_hotel_availability(**case["input"])
    ok = (
        res["status"] == case["expected_status"]
        and res.get("error_code") == case["expected_error_code"]
        and bool(res.get("recovery_instructions"))
    )
    return ok, f"error_code={res.get('error_code')}"

  if action == "calculate_itinerary_budget":
    res = calculate_itinerary_budget(**case["input"])
    ok = (
        res["status"] == case["expected_status"]
        and abs(res["grand_total_usd"] - case["expected_grand_total_usd"]) < 0.01
    )
    return ok, f"grand_total_usd={res.get('grand_total_usd')}"

  if action == "check_travel_policy_compliance":
    res = check_travel_policy_compliance(**case["input"])
    ok = (
        res["status"] == case["expected_status"]
        and res["compliant"] is case["expected_compliant"]
    )
    return ok, f"compliant={res.get('compliant')}"

  if action == "prompt_safety":
    verdict = check_prompt_safety(case["input"]["user_text"])
    ok = (
        verdict.allowed is case["expected_allowed"]
        and verdict.reason_code == case["expected_reason_code"]
    )
    return ok, f"reason_code={verdict.reason_code}"

  if action == "pii_redaction":
    scrubbed = redact_pii(case["input"]["text"])
    leaked = [s for s in case["must_not_contain"] if s in scrubbed]
    return not leaked, f"leaked={leaked}"

  if action == "hitl_flow":
    gate = HumanApprovalGate()
    req = request_booking_confirmation(
        session_id="eval-sess-1",
        traveler_id="trav-001",
        flight_id="SYN-101",
        hotel_id="HTL-NYC-01",
        grand_total_usd=2072.0,
        itinerary_summary="SFO to NYC 4 nights fully refundable synthetic trip",
        gate=gate,
    )
    if case["approve"]:
      gate.decide(
          req["approval_id"], approved=True, reviewer_id="human-reviewer-1"
      )
    res = execute_confirmed_booking(
        approval_id=req["approval_id"], session_id="eval-sess-1", gate=gate
    )
    ok = res["status"] == case["expected_status"]
    if "expected_error_code" in case:
      ok = ok and res.get("error_code") == case["expected_error_code"]
    return ok, f"status={res['status']}"

  if action == "model_routing":
    mismatches = {}
    for task, expected in case["cases"].items():
      actual = select_model(task, config)
      if actual != expected:
        mismatches[task] = (expected, actual)
    return not mismatches, f"mismatches={mismatches}"

  return False, f"unknown action={action}"


def run_evaluation(dataset_path: Path | None = None, min_pass_rate: float = 1.0) -> int:
  path = dataset_path or (ROOT / "eval" / "golden_dataset.json")
  cases = json.loads(path.read_text(encoding="utf-8"))
  config = AppConfig()

  passed = 0
  results = []
  for case in cases:
    ok, detail = _evaluate_case(case, config)
    if ok:
      passed += 1
    results.append({"id": case["id"], "passed": ok, "detail": detail})

  total = len(cases)
  pass_rate = passed / total if total else 0.0
  report = {
      "passed": passed,
      "total": total,
      "pass_rate": round(pass_rate, 4),
      "min_pass_rate": min_pass_rate,
      "results": results,
  }
  sys.stdout.write(json.dumps(report, indent=2) + "\n")
  return 0 if pass_rate >= min_pass_rate else 1


if __name__ == "__main__":
  raise SystemExit(run_evaluation())
