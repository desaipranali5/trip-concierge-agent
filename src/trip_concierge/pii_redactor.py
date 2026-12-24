"""Active PII redaction pipeline for logs, session history, and long-term memory.

Deterministic regex + Luhn scrubbing always runs locally so sensitive data is
never written to logs or SQLite stores. When ``ENABLE_CLOUD_DLP=true`` and a GCP
project is configured, Google Cloud Sensitive Data Protection (DLP) runs as an
additional defense-in-depth layer.
"""

from __future__ import annotations

import re
from typing import Any

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)"
)
_SSN_RE = re.compile(r"\b(?!000|666|9\d{2})\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b")
_PASSPORT_RE = re.compile(
    r"\b(?:passport(?:\s*(?:no|number|#))?[:\s]+)([A-Z0-9]{6,9})\b",
    re.IGNORECASE,
)
_CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_API_KEY_RE = re.compile(r"\b(?:AIza[0-9A-Za-z\-_]{20,}|sk-[0-9A-Za-z]{20,}|ghp_[0-9A-Za-z]{20,})\b")

_SENSITIVE_FIELD_NAMES = frozenset({
    "api_key",
    "authorization",
    "card_number",
    "credit_card",
    "email",
    "password",
    "passport",
    "passport_number",
    "phone",
    "phone_number",
    "secret",
    "ssn",
    "token",
})


def _passes_luhn(number: str) -> bool:
  digits = [int(ch) for ch in number if ch.isdigit()]
  if len(digits) < 13 or len(digits) > 19:
    return False
  checksum = 0
  parity = len(digits) % 2
  for idx, digit in enumerate(digits):
    if idx % 2 == parity:
      digit *= 2
      if digit > 9:
        digit -= 9
    checksum += digit
  return checksum % 10 == 0


def _scrub_cards(text: str) -> str:
  def _replace(match: re.Match[str]) -> str:
    raw = match.group(0)
    if _passes_luhn(raw):
      return "[REDACTED_CARD]"
    return raw

  return _CARD_CANDIDATE_RE.sub(_replace, text)


def _redact_with_cloud_dlp(text: str, project_id: str) -> str:
  """De-identifies text via Google Cloud DLP when explicitly enabled."""
  from google.cloud import dlp_v2  # pylint: disable=g-import-not-at-top

  client = dlp_v2.DlpServiceClient()
  parent = f"projects/{project_id}"
  info_types = [
      {"name": "EMAIL_ADDRESS"},
      {"name": "PHONE_NUMBER"},
      {"name": "CREDIT_CARD_NUMBER"},
      {"name": "US_SOCIAL_SECURITY_NUMBER"},
      {"name": "PASSPORT"},
  ]
  response = client.deidentify_content(
      request={
          "parent": parent,
          "inspect_config": {"info_types": info_types},
          "deidentify_config": {
              "info_type_transformations": {
                  "transformations": [{
                      "primitive_transformation": {
                          "replace_with_info_type_config": {}
                      }
                  }]
              }
          },
          "item": {"value": text},
      }
  )
  return response.item.value


def redact_pii(
    text: str,
    *,
    enable_cloud_dlp: bool = False,
    project_id: str = "",
) -> str:
  """Scrubs sensitive PII and credential patterns from free-form text.

  Args:
    text: Raw text that may contain emails, phone numbers, SSNs, card numbers,
      passport numbers, or API keys.
    enable_cloud_dlp: If True and ``project_id`` is set, also runs Cloud DLP.
    project_id: GCP project ID hosting the DLP API.

  Returns:
    Sanitized text safe for logging and long-term memory persistence.
  """
  if not text:
    return text

  cleaned = _API_KEY_RE.sub("[REDACTED_SECRET]", text)
  cleaned = _EMAIL_RE.sub("[REDACTED_EMAIL]", cleaned)
  cleaned = _SSN_RE.sub("[REDACTED_SSN]", cleaned)
  cleaned = _PASSPORT_RE.sub(
      lambda m: m.group(0).replace(m.group(1), "[REDACTED_PASSPORT]"), cleaned
  )
  cleaned = _PHONE_RE.sub("[REDACTED_PHONE]", cleaned)
  cleaned = _scrub_cards(cleaned)

  if enable_cloud_dlp and project_id:
    try:
      cleaned = _redact_with_cloud_dlp(cleaned, project_id)
    except Exception:  # noqa: BLE001
      # Fail-safe: local deterministic redaction has already been applied.
      pass
  return cleaned


def redact_structure(
    value: Any,
    *,
    enable_cloud_dlp: bool = False,
    project_id: str = "",
) -> Any:
  """Recursively redacts sensitive dictionary keys and string payloads."""
  if isinstance(value, str):
    return redact_pii(
        value, enable_cloud_dlp=enable_cloud_dlp, project_id=project_id
    )
  if isinstance(value, dict):
    sanitized: dict[str, Any] = {}
    for key, item in value.items():
      if str(key).lower() in _SENSITIVE_FIELD_NAMES:
        sanitized[key] = "[REDACTED_FIELD]"
      else:
        sanitized[key] = redact_structure(
            item, enable_cloud_dlp=enable_cloud_dlp, project_id=project_id
        )
    return sanitized
  if isinstance(value, list):
    return [
        redact_structure(
            item, enable_cloud_dlp=enable_cloud_dlp, project_id=project_id
        )
        for item in value
    ]
  if isinstance(value, tuple):
    return [
        redact_structure(
            item, enable_cloud_dlp=enable_cloud_dlp, project_id=project_id
        )
        for item in value
    ]
  return value
