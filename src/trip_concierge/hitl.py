"""Human-in-the-loop (HITL) approval gate for high-stakes booking actions.

No simulated booking may execute until a human reviewer explicitly marks the
corresponding confirmation ticket as ``APPROVED``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Literal

ApprovalStatus = Literal["PENDING", "APPROVED", "REJECTED"]


@dataclass
class ApprovalTicket:
  approval_id: str
  session_id: str
  traveler_id: str
  flight_id: str
  hotel_id: str
  grand_total_usd: float
  itinerary_summary: str
  status: ApprovalStatus
  created_at: str
  expires_at: str
  reviewer_id: str = ""
  reviewer_note: str = ""


class HumanApprovalGate:
  """In-memory approval ledger enforcing explicit human sign-off before execution."""

  def __init__(self, ttl_minutes: int = 30) -> None:
    self._ttl_minutes = ttl_minutes
    self._tickets: dict[str, ApprovalTicket] = {}

  def create_ticket(
      self,
      *,
      session_id: str,
      traveler_id: str,
      flight_id: str,
      hotel_id: str,
      grand_total_usd: float,
      itinerary_summary: str,
  ) -> ApprovalTicket:
    now = dt.datetime.now(dt.timezone.utc)
    expires = now + dt.timedelta(minutes=self._ttl_minutes)
    approval_id = f"apr-{uuid.uuid4().hex[:12]}"
    ticket = ApprovalTicket(
        approval_id=approval_id,
        session_id=session_id,
        traveler_id=traveler_id,
        flight_id=flight_id,
        hotel_id=hotel_id,
        grand_total_usd=round(grand_total_usd, 2),
        itinerary_summary=itinerary_summary,
        status="PENDING",
        created_at=now.isoformat(),
        expires_at=expires.isoformat(),
    )
    self._tickets[approval_id] = ticket
    return ticket

  def decide(
      self,
      approval_id: str,
      *,
      approved: bool,
      reviewer_id: str,
      note: str = "",
  ) -> ApprovalTicket:
    ticket = self._tickets.get(approval_id)
    if ticket is None:
      raise KeyError(f"Unknown approval_id '{approval_id}'")
    ticket.status = "APPROVED" if approved else "REJECTED"
    ticket.reviewer_id = reviewer_id
    ticket.reviewer_note = note
    return ticket

  def get_ticket(self, approval_id: str) -> ApprovalTicket | None:
    return self._tickets.get(approval_id)

  def verify_approved(
      self, approval_id: str, *, session_id: str
  ) -> tuple[bool, str, ApprovalTicket | None]:
    """Verifies whether a ticket is valid, unexpired, session-matched, and APPROVED."""
    ticket = self._tickets.get(approval_id)
    if ticket is None:
      return False, "APPROVAL_NOT_FOUND", None
    if ticket.session_id != session_id:
      return False, "SESSION_MISMATCH", None
    expires_at = dt.datetime.fromisoformat(ticket.expires_at)
    if dt.datetime.now(dt.timezone.utc) > expires_at:
      return False, "APPROVAL_EXPIRED", ticket
    if ticket.status == "PENDING":
      return False, "APPROVAL_PENDING", ticket
    if ticket.status == "REJECTED":
      return False, "APPROVAL_REJECTED", ticket
    return True, "OK", ticket
