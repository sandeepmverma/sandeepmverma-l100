"""Structured JSON logging, OpenTelemetry distributed tracing, and PII redaction."""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor

from .config import AppConfig, get_config

# ---------------------------------------------------------------------------
# PII Redaction Pipeline (Google Cloud DLP + Deterministic Regex Fallback)
# ---------------------------------------------------------------------------

_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "[REDACTED_API_KEY]",
        re.compile(
            r"(?:AIza[0-9A-Za-z\-_]{20,}|sk-[0-9A-Za-z]{20,}|Bearer\s+[0-9A-Za-z\-._~+/]+=*)"
        ),
    ),
    (
        "[REDACTED_EMAIL]",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    ),
    (
        "[REDACTED_SSN]",
        re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    ),
    (
        "[REDACTED_CREDIT_CARD]",
        re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
    ),
    (
        "[REDACTED_PHONE]",
        re.compile(
            r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]?\d{3}[\s.-]?\d{4}(?!\w)"
        ),
    ),
    (
        "[REDACTED_PASSPORT]",
        re.compile(r"\b(?:passport(?:\s*(?:no|num|number|#))?\s*[:=]?\s*)[A-Z0-9]{6,10}\b", re.IGNORECASE),
    ),
)

_SENSITIVE_KEY_SUBSTRINGS: tuple[str, ...] = (
    "api_key",
    "apikey",
    "secret",
    "password",
    "token",
    "credit_card",
    "card_number",
    "passport",
    "ssn",
)


class PiiRedactor:
    """Scrubs PII and credentials before logs or memory records are persisted.

    Supports Google Cloud Sensitive Data Protection (Cloud DLP) when enabled via
    ``ENABLE_CLOUD_DLP=TRUE`` and ``GOOGLE_CLOUD_PROJECT``, with an always-on
    deterministic regex layer so redaction works identically offline and in CI.
    """

    def __init__(
        self,
        *,
        project_id: str | None = None,
        enable_cloud_dlp: bool = False,
    ) -> None:
        self._project_id = project_id
        self._enable_cloud_dlp = enable_cloud_dlp
        self._dlp_client: Any | None = None

    def _get_dlp_client(self) -> Any:
        if self._dlp_client is None:
            from google.cloud import dlp_v2  # type: ignore[import-untyped]

            self._dlp_client = dlp_v2.DlpServiceClient()
        return self._dlp_client

    def _redact_with_cloud_dlp(self, text: str) -> str:
        """De-identify PII via Google Cloud Sensitive Data Protection (Cloud DLP)."""
        if not (self._enable_cloud_dlp and self._project_id and text):
            return text
        try:  # pragma: no cover - requires live GCP DLP API
            client = self._get_dlp_client()
            parent = f"projects/{self._project_id}/locations/global"
            inspect_config = {
                "info_types": [
                    {"name": "EMAIL_ADDRESS"},
                    {"name": "PHONE_NUMBER"},
                    {"name": "CREDIT_CARD_NUMBER"},
                    {"name": "US_SOCIAL_SECURITY_NUMBER"},
                    {"name": "PASSPORT"},
                    {"name": "STREET_ADDRESS"},
                ]
            }
            deidentify_config = {
                "info_type_transformations": {
                    "transformations": [
                        {
                            "primitive_transformation": {
                                "replace_with_info_type_config": {}
                            }
                        }
                    ]
                }
            }
            response = client.deidentify_content(
                request={
                    "parent": parent,
                    "deidentify_config": deidentify_config,
                    "inspect_config": inspect_config,
                    "item": {"value": text},
                }
            )
            return str(response.item.value)
        except Exception:
            return text

    def redact_text(self, text: str) -> str:
        """Redact sensitive patterns from a plain string."""
        if not text:
            return text
        scrubbed = self._redact_with_cloud_dlp(text)
        for replacement, pattern in _PII_PATTERNS:
            scrubbed = pattern.sub(replacement, scrubbed)
        return scrubbed

    def redact_value(self, value: Any, *, key_name: str = "") -> Any:
        """Recursively redact sensitive keys and PII strings across nested JSON structures."""
        lower_key = key_name.lower()
        if lower_key and any(token in lower_key for token in _SENSITIVE_KEY_SUBSTRINGS):
            return "[REDACTED_SECRET]"
        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, dict):
            return {
                str(k): self.redact_value(v, key_name=str(k))
                for k, v in value.items()
            }
        if isinstance(value, list):
            return [self.redact_value(item) for item in value]
        if isinstance(value, tuple):
            return [self.redact_value(item) for item in value]
        return value


# ---------------------------------------------------------------------------
# Structured JSON Logging (Google Cloud Logging + OTel Trace Correlation)
# ---------------------------------------------------------------------------


class StructuredJsonFormatter(logging.Formatter):
    """Formats Python log records as single-line Cloud Logging-compatible JSON with PII redaction."""

    def __init__(self, redactor: PiiRedactor | None = None) -> None:
        super().__init__()
        self._redactor = redactor or PiiRedactor()

    def format(self, record: logging.LogRecord) -> str:
        span = trace.get_current_span()
        span_ctx = span.get_span_context() if span is not None else None
        trace_id = (
            format(span_ctx.trace_id, "032x")
            if span_ctx is not None and span_ctx.is_valid
            else None
        )
        span_id = (
            format(span_ctx.span_id, "016x")
            if span_ctx is not None and span_ctx.is_valid
            else None
        )

        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "severity": record.levelname,
            "logger": record.name,
            "message": self._redactor.redact_text(record.getMessage()),
            "event_type": getattr(record, "event_type", "application_log"),
            "trace_id": trace_id,
            "span_id": span_id,
        }

        for attr in ("phase", "agent_name", "tool_name", "session_id", "invocation_id", "latency_ms"):
            val = getattr(record, attr, None)
            if val is not None:
                payload[attr] = val

        metadata = getattr(record, "metadata", None)
        if metadata is not None:
            payload["metadata"] = self._redactor.redact_value(metadata)

        if record.exc_info:
            payload["exception"] = self._redactor.redact_text(
                self.formatException(record.exc_info)
            )

        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_structured_logging(
    *,
    level: str = "INFO",
    redactor: PiiRedactor | None = None,
) -> logging.Logger:
    """Configure structured JSON logging on the ``travel_planner`` logger hierarchy."""
    pkg_logger = logging.getLogger("travel_planner")
    pkg_logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    pkg_logger.propagate = False

    formatter = StructuredJsonFormatter(redactor=redactor)
    if not pkg_logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(formatter)
        pkg_logger.addHandler(handler)
    else:
        for handler in pkg_logger.handlers:
            handler.setFormatter(formatter)
    return pkg_logger


# ---------------------------------------------------------------------------
# OpenTelemetry Distributed Tracing
# ---------------------------------------------------------------------------


def configure_tracing(
    config: AppConfig | None = None,
    *,
    extra_span_processor: SpanProcessor | None = None,
) -> trace.Tracer:
    """Initialize OpenTelemetry distributed tracing and register ADK telemetry hooks.

    Supports:
    - Google Cloud Trace (``ENABLE_CLOUD_TRACE=TRUE``)
    - Generic OTLP HTTP collector (``OTEL_EXPORTER_OTLP_ENDPOINT``)
    - Custom in-memory/test span processors for automated verification
    """
    cfg = config or get_config()
    resource = Resource.create(
        {
            "service.name": cfg.security.otel_service_name,
            "service.version": "0.1.0",
            "deployment.environment": "gcp" if cfg.persistence.gcp_project_id else "local",
        }
    )

    processors: list[SpanProcessor] = []
    if extra_span_processor is not None:
        processors.append(extra_span_processor)

    if cfg.security.enable_cloud_trace and cfg.persistence.gcp_project_id:
        try:  # pragma: no cover - requires live GCP project
            from opentelemetry.exporter.cloud_trace import (  # type: ignore[import-untyped]
                CloudTraceSpanExporter,
            )

            processors.append(
                BatchSpanProcessor(
                    CloudTraceSpanExporter(project_id=cfg.persistence.gcp_project_id)
                )
            )
        except ImportError:
            logging.getLogger("travel_planner").warning(
                "CloudTraceSpanExporter unavailable; install travel-planner-agent[gcp]."
            )

    if cfg.security.otel_otlp_endpoint:
        try:  # pragma: no cover - requires external collector
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (  # type: ignore[import-untyped]
                OTLPSpanExporter,
            )

            processors.append(
                BatchSpanProcessor(
                    OTLPSpanExporter(endpoint=cfg.security.otel_otlp_endpoint)
                )
            )
        except ImportError:
            logging.getLogger("travel_planner").warning(
                "OTLPSpanExporter unavailable; install travel-planner-agent[gcp]."
            )

    existing_provider = trace.get_tracer_provider()
    if isinstance(existing_provider, TracerProvider):
        for proc in processors:
            existing_provider.add_span_processor(proc)
        return trace.get_tracer(cfg.security.otel_service_name)

    # Wire into ADK's OTel provider helper when available, otherwise set SDK provider directly.
    provider = TracerProvider(resource=resource)
    for proc in processors:
        provider.add_span_processor(proc)

    try:
        from google.adk.telemetry.setup import OTelHooks, maybe_set_otel_providers

        if processors:
            maybe_set_otel_providers(
                otel_hooks_to_setup=[OTelHooks(span_processors=processors)],
                otel_resource=resource,
            )
        else:
            trace.set_tracer_provider(provider)
    except Exception:
        trace.set_tracer_provider(provider)

    # Guarantee an active SDK TracerProvider when running locally without external exporters.
    if not isinstance(trace.get_tracer_provider(), TracerProvider):
        trace.set_tracer_provider(provider)

    return trace.get_tracer(cfg.security.otel_service_name)


def create_in_memory_span_processor() -> tuple[Any, SimpleSpanProcessor]:
    """Create an in-memory OpenTelemetry exporter & processor for unit tests."""
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    return exporter, SimpleSpanProcessor(exporter)
