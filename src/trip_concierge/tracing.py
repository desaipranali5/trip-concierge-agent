"""OpenTelemetry distributed tracing setup with Cloud Trace export option.

Gracefully degrades to a lightweight no-op span manager if OpenTelemetry is not
installed in an isolated test environment, while configuring real W3C
``TracerProvider`` + ``BatchSpanProcessor`` + ``CloudTraceSpanExporter`` when
dependencies are available.
"""

from __future__ import annotations

import contextlib
from typing import Any, Iterator

_TRACER: Any = None


def configure_tracing(
    service_name: str = "trip-concierge-agent",
    *,
    enable_cloud_trace: bool = False,
    project_id: str = "",
) -> Any:
  """Initializes OpenTelemetry tracing for request-to-tool span correlation."""
  global _TRACER
  try:
    from opentelemetry import trace  # pylint: disable=g-import-not-at-top
    from opentelemetry.sdk.resources import Resource  # pylint: disable=g-import-not-at-top
    from opentelemetry.sdk.trace import TracerProvider  # pylint: disable=g-import-not-at-top
    from opentelemetry.sdk.trace.export import BatchSpanProcessor  # pylint: disable=g-import-not-at-top
    from opentelemetry.sdk.trace.export import ConsoleSpanExporter  # pylint: disable=g-import-not-at-top

    resource = Resource.create({"service.name": service_name})
    provider = TracerProvider(resource=resource)
    if enable_cloud_trace and project_id:
      from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter  # pylint: disable=g-import-not-at-top

      exporter = CloudTraceSpanExporter(project_id=project_id)
    else:
      exporter = ConsoleSpanExporter()
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    _TRACER = trace.get_tracer(service_name)
    return _TRACER
  except ImportError:
    _TRACER = None
    return None


def get_tracer(service_name: str = "trip-concierge-agent") -> Any:
  """Returns the active OpenTelemetry tracer, or ``None`` if unavailable."""
  if _TRACER is not None:
    return _TRACER
  try:
    from opentelemetry import trace  # pylint: disable=g-import-not-at-top

    return trace.get_tracer(service_name)
  except ImportError:
    return None


def current_trace_context() -> dict[str, str]:
  """Extracts W3C trace_id and span_id hex strings for structured log correlation."""
  try:
    from opentelemetry import trace  # pylint: disable=g-import-not-at-top

    span = trace.get_current_span()
    ctx = span.get_span_context() if span else None
    if ctx and ctx.is_valid:
      return {
          "trace_id": format(ctx.trace_id, "032x"),
          "span_id": format(ctx.span_id, "016x"),
      }
  except ImportError:
    pass
  return {"trace_id": "", "span_id": ""}


@contextlib.contextmanager
def start_span(name: str, **attributes: Any) -> Iterator[Any]:
  """Starts a linked OpenTelemetry span when available."""
  tracer = get_tracer()
  if tracer is None:
    yield None
    return
  with tracer.start_as_current_span(name) as span:
    for key, value in attributes.items():
      span.set_attribute(f"trip_concierge.{key}", str(value))
    yield span
