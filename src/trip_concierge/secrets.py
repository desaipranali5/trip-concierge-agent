"""Secure secret retrieval via Google Cloud Secret Manager with TTL caching.

No credentials or API keys are ever hardcoded in source control. Production
deployments fetch secret versions from Secret Manager using Workload Identity /
attached service account permissions; local tests fall back cleanly to an
explicitly injected environment variable.
"""

from __future__ import annotations

import os
import time
from typing import Callable


class SecretResolutionError(RuntimeError):
  """Raised when a required secret cannot be loaded from any approved provider."""


class SecretManagerProvider:
  """Fetches and caches secret payloads from Google Cloud Secret Manager."""

  def __init__(
      self,
      project_id: str,
      ttl_seconds: int = 300,
      client_factory: Callable[[], object] | None = None,
      clock: Callable[[], float] = time.monotonic,
  ) -> None:
    self._project_id = project_id
    self._ttl_seconds = ttl_seconds
    self._client_factory = client_factory
    self._clock = clock
    self._cache: dict[str, tuple[str, float]] = {}

  def _get_client(self) -> object:
    if self._client_factory is not None:
      return self._client_factory()
    from google.cloud import secretmanager  # pylint: disable=g-import-not-at-top

    return secretmanager.SecretManagerServiceClient()

  def get_secret(
      self,
      secret_id: str,
      version: str = "latest",
      env_fallback: str | None = None,
  ) -> str:
    """Retrieves a secret value from Secret Manager or an optional env var fallback.

    Args:
      secret_id: Secret Manager secret name (not the full resource path).
      version: Secret version identifier; defaults to ``"latest"``.
      env_fallback: Optional environment variable name for isolated local development.

    Returns:
      The UTF-8 decoded secret payload.

    Raises:
      SecretResolutionError: If neither Secret Manager nor the fallback provides a value.
    """
    cache_key = f"{secret_id}:{version}"
    now = self._clock()
    cached = self._cache.get(cache_key)
    if cached is not None and cached[1] > now:
      return cached[0]

    if self._project_id:
      try:
        client = self._get_client()
        resource_name = (
            f"projects/{self._project_id}/secrets/{secret_id}/versions/{version}"
        )
        response = client.access_secret_version(request={"name": resource_name})
        value = response.payload.data.decode("utf-8").strip()
        if value:
          self._cache[cache_key] = (value, now + self._ttl_seconds)
          return value
      except Exception as exc:  # noqa: BLE001
        if env_fallback and os.getenv(env_fallback):
          fallback_value = os.environ[env_fallback].strip()
          self._cache[cache_key] = (fallback_value, now + self._ttl_seconds)
          return fallback_value
        raise SecretResolutionError(
            f"Unable to load secret '{secret_id}' from Secret Manager."
        ) from exc

    if env_fallback and os.getenv(env_fallback):
      fallback_value = os.environ[env_fallback].strip()
      self._cache[cache_key] = (fallback_value, now + self._ttl_seconds)
      return fallback_value

    raise SecretResolutionError(
        f"Secret '{secret_id}' is unavailable: configure GOOGLE_CLOUD_PROJECT "
        f"with Secret Manager access"
        + (f" or set '{env_fallback}' locally." if env_fallback else ".")
    )

  def invalidate(self, secret_id: str | None = None) -> None:
    """Clears cached secret values for a specific secret or the entire cache."""
    if secret_id is None:
      self._cache.clear()
      return
    keys_to_drop = [k for k in self._cache if k.startswith(f"{secret_id}:")]
    for key in keys_to_drop:
      self._cache.pop(key, None)
