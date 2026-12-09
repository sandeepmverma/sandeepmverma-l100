"""Persistent ADK SessionService and MemoryService factories (SQLite, Cloud SQL, Vertex AI)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from google.adk.memory import BaseMemoryService, InMemoryMemoryService
from google.adk.sessions import BaseSessionService, DatabaseSessionService, InMemorySessionService

from .config import AppConfig, get_config

logger = logging.getLogger("travel_planner.services")


def _ensure_sqlite_parent_dir(db_url: str) -> None:
    """Create parent directory for local SQLite URLs like sqlite+aiosqlite:///./data/db.sqlite."""
    for prefix in ("sqlite+aiosqlite:///", "sqlite:///"):
        if db_url.startswith(prefix):
            raw_path = db_url[len(prefix) :]
            if raw_path and raw_path != ":memory:":
                Path(raw_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
            return


def _derive_memory_db_path(session_db_url: str) -> str:
    """Place the local persistent SQLite memory database beside the session database."""
    for prefix in ("sqlite+aiosqlite:///", "sqlite:///"):
        if session_db_url.startswith(prefix):
            raw_path = session_db_url[len(prefix) :]
            if raw_path and raw_path != ":memory:":
                p = Path(raw_path).expanduser()
                p.parent.mkdir(parents=True, exist_ok=True)
                return str(p.with_name("travel_planner_memory.db"))
    default_path = Path("./data/travel_planner_memory.db")
    default_path.parent.mkdir(parents=True, exist_ok=True)
    return str(default_path)


def create_session_service(config: AppConfig | None = None) -> BaseSessionService:
    """Create a persistent ADK SessionService for multi-turn state and history recovery.

    Selection order:
    1. ``VertexAiSessionService`` when ``USE_VERTEX_AI_SESSIONS=TRUE`` and
       ``VERTEX_AGENT_ENGINE_ID`` is set (Google Cloud Vertex AI Agent Engine).
    2. ``DatabaseSessionService`` backed by SQLite locally or Cloud SQL PostgreSQL in GCP.
    3. Graceful fallback to ``SqliteSessionService`` or ``InMemorySessionService`` if optional
       database extras are missing in a minimal test environment.
    """
    cfg = config or get_config()
    p = cfg.persistence

    if p.use_vertex_ai_sessions and p.vertex_agent_engine_id:
        from google.adk.sessions import VertexAiSessionService

        logger.info(
            "Initializing persistent VertexAiSessionService.",
            extra={
                "event_type": "service_init",
                "metadata": {"backend": "vertex_ai", "location": p.gcp_location},
            },
        )
        return VertexAiSessionService(
            project=p.gcp_project_id,
            location=p.gcp_location,
            agent_engine_id=p.vertex_agent_engine_id,
        )

    _ensure_sqlite_parent_dir(p.session_db_url)
    try:
        service = DatabaseSessionService(db_url=p.session_db_url)
        logger.info(
            "Initializing persistent DatabaseSessionService.",
            extra={
                "event_type": "service_init",
                "metadata": {"backend": "database_session_service"},
            },
        )
        return service
    except ImportError:
        try:
            from google.adk.sessions.sqlite_session_service import SqliteSessionService

            logger.info(
                "Initializing persistent SqliteSessionService fallback.",
                extra={"event_type": "service_init", "metadata": {"backend": "sqlite"}},
            )
            return SqliteSessionService(db_path=p.session_db_url)
        except Exception:
            logger.warning(
                "Falling back to InMemorySessionService because DB driver is unavailable.",
                extra={"event_type": "service_init", "metadata": {"backend": "in_memory"}},
            )
            return InMemorySessionService()


def create_memory_service(config: AppConfig | None = None) -> BaseMemoryService:
    """Create a persistent cross-session ADK MemoryService.

    Selection order:
    1. ``VertexAiMemoryBankService`` when ``USE_VERTEX_AI_SESSIONS=TRUE`` and
       ``VERTEX_AGENT_ENGINE_ID`` is configured (Vertex AI Memory Bank).
    2. ``SqliteMemoryService`` (persistent FTS5-indexed SQLite store) when available in ADK.
    3. ``InMemoryMemoryService`` fallback for minimal environments.
    """
    cfg = config or get_config()
    p = cfg.persistence

    if p.use_vertex_ai_sessions and p.vertex_agent_engine_id:
        from google.adk.memory import VertexAiMemoryBankService

        logger.info(
            "Initializing VertexAiMemoryBankService.",
            extra={
                "event_type": "service_init",
                "metadata": {"backend": "vertex_ai_memory_bank", "location": p.gcp_location},
            },
        )
        return VertexAiMemoryBankService(
            project=p.gcp_project_id,
            location=p.gcp_location,
            agent_engine_id=p.vertex_agent_engine_id,
        )

    try:
        from google.adk.memory import SqliteMemoryService

        memory_db_path = _derive_memory_db_path(p.session_db_url)
        logger.info(
            "Initializing persistent SqliteMemoryService.",
            extra={
                "event_type": "service_init",
                "metadata": {"backend": "sqlite_memory_service"},
            },
        )
        return SqliteMemoryService(db_path=memory_db_path)
    except Exception:
        logger.info(
            "Initializing InMemoryMemoryService fallback.",
            extra={"event_type": "service_init", "metadata": {"backend": "in_memory"}},
        )
        return InMemoryMemoryService()


def create_runner_services(config: AppConfig | None = None) -> dict[str, Any]:
    """Convenience helper returning both configured persistent session and memory services."""
    cfg = config or get_config()
    return {
        "session_service": create_session_service(cfg),
        "memory_service": create_memory_service(cfg),
    }
