"""Application configuration, strategic model routing, and secure secret management."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache
from typing import Any

from dotenv import load_dotenv

logger = logging.getLogger(__name__)

# Load local .env file if present (never overrides already-injected env vars).
load_dotenv(override=False)

APP_NAME = "travel_planner"


class TaskComplexityTier(StrEnum):
    """Task complexity tiers used by the strategic model router."""

    FAST_ROUTING = "fast_routing"
    TOOL_LOOKUP = "tool_lookup"
    COMPLEX_PLANNING = "complex_planning"
    SELF_EVAL_CRITIC = "self_eval_critic"
    HISTORY_COMPACTION = "history_compaction"


def _parse_bool(value: str | None, default: bool = False) -> bool:
    """Safely parse boolean environment flags."""
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class SecretProvider:
    """Secure secret loader backed by Google Cloud Secret Manager with env fallback.

    Secrets are never hardcoded in source code and are redacted from `__repr__`
    to prevent accidental leakage in logs or tracebacks.
    """

    def __init__(
        self,
        *,
        project_id: str | None = None,
        use_secret_manager: bool = False,
    ) -> None:
        self._project_id = project_id or os.getenv("GOOGLE_CLOUD_PROJECT")
        self._use_secret_manager = use_secret_manager
        self._cache: dict[str, str] = {}
        self._client: Any | None = None

    def __repr__(self) -> str:
        return (
            f"SecretProvider(project_id={self._project_id!r}, "
            f"use_secret_manager={self._use_secret_manager}, "
            f"cached_keys={len(self._cache)})"
        )

    def _get_sm_client(self) -> Any:
        if self._client is None:
            from google.cloud import secretmanager  # type: ignore[import-untyped]

            self._client = secretmanager.SecretManagerServiceClient()
        return self._client

    def get_secret(
        self,
        secret_id: str,
        *,
        env_var: str | None = None,
        version: str = "latest",
        required: bool = False,
    ) -> str | None:
        """Retrieve a secret from Google Cloud Secret Manager or environment variables.

        Args:
            secret_id: Secret name in Google Cloud Secret Manager (e.g., ``google-api-key``).
            env_var: Local environment variable fallback name (e.g., ``GOOGLE_API_KEY``).
            version: Secret version to access in Secret Manager. Defaults to ``latest``.
            required: If True, raises ``RuntimeError`` when the secret cannot be resolved.

        Returns:
            The resolved secret string, or ``None`` if unavailable and not required.
        """
        cache_key = f"{secret_id}:{version}"
        if cache_key in self._cache:
            return self._cache[cache_key]

        if self._use_secret_manager and self._project_id:
            resource_name = (
                f"projects/{self._project_id}/secrets/{secret_id}/versions/{version}"
            )
            try:
                client = self._get_sm_client()
                response = client.access_secret_version(request={"name": resource_name})
                value = response.payload.data.decode("utf-8").strip()
                if value:
                    self._cache[cache_key] = value
                    return value
            except Exception as exc:  # pragma: no cover - requires live GCP project
                logger.warning(
                    "Secret Manager lookup failed; falling back to environment variable.",
                    extra={
                        "event_type": "secret_manager_fallback",
                        "metadata": {"secret_id": secret_id, "error_type": type(exc).__name__},
                    },
                )

        env_name = env_var or secret_id.upper().replace("-", "_")
        env_value = os.getenv(env_name)
        if env_value:
            self._cache[cache_key] = env_value
            return env_value

        if required:
            raise RuntimeError(
                f"Required secret '{secret_id}' (env '{env_name}') is not configured. "
                "Store it in Google Cloud Secret Manager or set the environment variable."
            )
        return None

    def bootstrap_runtime_secrets(self) -> None:
        """Inject Google Cloud Secret Manager values into runtime environment when enabled."""
        if not self._use_secret_manager:
            return
        secret_bindings = (
            ("google-api-key", "GOOGLE_API_KEY"),
            ("session-db-url", "SESSION_DB_URL"),
            ("weather-api-key", "WEATHER_API_KEY"),
            ("flight-api-key", "FLIGHT_API_KEY"),
            ("hotel-api-key", "HOTEL_API_KEY"),
        )
        for secret_id, env_var in secret_bindings:
            if not os.getenv(env_var):
                resolved = self.get_secret(secret_id, env_var=env_var, required=False)
                if resolved:
                    os.environ[env_var] = resolved


@dataclass(frozen=True)
class ModelRoutingConfig:
    """Strategic model routing table pairing task complexity with the optimal Gemini model.

    - Fast tier (Flash): Low-latency coordinator routing, parallel tool lookups, feedback parsing,
      self-evaluation critique, and event history compaction.
    - Reasoning tier (Pro): High-accuracy multi-constraint itinerary synthesis and trade-off analysis.
    """

    fast_model: str = field(
        default_factory=lambda: os.getenv("FAST_MODEL", "gemini-3.5-flash")
    )
    planning_model: str = field(
        default_factory=lambda: os.getenv("PLANNING_MODEL", "gemini-3.1-pro-preview")
    )
    critic_model: str = field(
        default_factory=lambda: os.getenv("CRITIC_MODEL", "gemini-3.5-flash")
    )
    compaction_model: str = field(
        default_factory=lambda: os.getenv("COMPACTION_MODEL", "gemini-3.5-flash")
    )

    def select_model(self, tier: TaskComplexityTier) -> str:
        """Return the configured Gemini model identifier for a given task complexity tier."""
        routing_table: dict[TaskComplexityTier, str] = {
            TaskComplexityTier.FAST_ROUTING: self.fast_model,
            TaskComplexityTier.TOOL_LOOKUP: self.fast_model,
            TaskComplexityTier.COMPLEX_PLANNING: self.planning_model,
            TaskComplexityTier.SELF_EVAL_CRITIC: self.critic_model,
            TaskComplexityTier.HISTORY_COMPACTION: self.compaction_model,
        }
        return routing_table[tier]


@dataclass(frozen=True)
class CompactionSettings:
    """Context window bloat management settings for ADK EventsCompactionConfig."""

    compaction_interval: int = field(
        default_factory=lambda: int(os.getenv("COMPACTION_INTERVAL", "4"))
    )
    overlap_size: int = field(
        default_factory=lambda: int(os.getenv("COMPACTION_OVERLAP_SIZE", "1"))
    )
    token_threshold: int = field(
        default_factory=lambda: int(os.getenv("COMPACTION_TOKEN_THRESHOLD", "8000"))
    )
    event_retention_size: int = field(
        default_factory=lambda: int(os.getenv("COMPACTION_EVENT_RETENTION_SIZE", "4"))
    )


@dataclass(frozen=True)
class PersistenceSettings:
    """Persistent session state and long-term memory backend configuration."""

    session_db_url: str = field(
        default_factory=lambda: os.getenv(
            "SESSION_DB_URL",
            "sqlite+aiosqlite:///./data/travel_planner_sessions.db",
        )
    )
    use_vertex_ai_sessions: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("USE_VERTEX_AI_SESSIONS"), False)
    )
    vertex_agent_engine_id: str | None = field(
        default_factory=lambda: os.getenv("VERTEX_AGENT_ENGINE_ID") or None
    )
    gcp_project_id: str | None = field(
        default_factory=lambda: os.getenv("GOOGLE_CLOUD_PROJECT") or None
    )
    gcp_location: str = field(
        default_factory=lambda: os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1")
    )


@dataclass(frozen=True)
class SecurityAndObservabilitySettings:
    """Security guardrails, PII redaction, and OpenTelemetry configuration."""

    use_secret_manager: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("USE_SECRET_MANAGER"), False)
    )
    enable_cloud_dlp: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("ENABLE_CLOUD_DLP"), False)
    )
    enable_model_armor: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("ENABLE_MODEL_ARMOR"), False)
    )
    model_armor_template_id: str | None = field(
        default_factory=lambda: os.getenv("MODEL_ARMOR_TEMPLATE_ID") or None
    )
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    otel_service_name: str = field(
        default_factory=lambda: os.getenv("OTEL_SERVICE_NAME", "travel-planner-agent")
    )
    otel_otlp_endpoint: str | None = field(
        default_factory=lambda: os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") or None
    )
    enable_cloud_trace: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("ENABLE_CLOUD_TRACE"), False)
    )


@dataclass(frozen=True)
class AppConfig:
    """Top-level immutable configuration container for the Travel Planner agent."""

    app_name: str = APP_NAME
    models: ModelRoutingConfig = field(default_factory=ModelRoutingConfig)
    compaction: CompactionSettings = field(default_factory=CompactionSettings)
    persistence: PersistenceSettings = field(default_factory=PersistenceSettings)
    security: SecurityAndObservabilitySettings = field(
        default_factory=SecurityAndObservabilitySettings
    )

    def create_secret_provider(self) -> SecretProvider:
        """Build a configured SecretProvider instance."""
        return SecretProvider(
            project_id=self.persistence.gcp_project_id,
            use_secret_manager=self.security.use_secret_manager,
        )


@lru_cache(maxsize=1)
def get_config() -> AppConfig:
    """Load and cache the application configuration."""
    cfg = AppConfig()
    cfg.create_secret_provider().bootstrap_runtime_secrets()
    return cfg
