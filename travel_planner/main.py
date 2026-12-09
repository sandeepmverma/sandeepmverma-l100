"""Interactive CLI entrypoint demonstrating persistent sessions, reassignment, and HITL approval."""

from __future__ import annotations

import asyncio
import logging
import sys
import uuid

from google.adk.runners import Runner
from google.genai import types

from .agent import app, memory_consolidation_plugin
from .config import get_config
from .services import create_memory_service, create_session_service

logger = logging.getLogger("travel_planner.cli")


def _write_line(text: str = "") -> None:
    """Write user-facing CLI text directly to stdout (diagnostics remain in structured JSON logs)."""
    sys.stdout.write(f"{text}\n")
    sys.stdout.flush()


async def _handle_turn(
    runner: Runner,
    *,
    user_id: str,
    session_id: str,
    message: types.Content,
) -> None:
    """Stream events for a single turn and interactively handle ADK HITL confirmation pauses."""
    pending_confirmations: list[types.FunctionCall] = []

    async for event in runner.run_async(
        user_id=user_id,
        session_id=session_id,
        new_message=message,
    ):
        for fc in event.get_function_calls() or []:
            if fc.name == "adk_request_confirmation":
                pending_confirmations.append(fc)

        if event.is_final_response() and event.content and event.content.parts:
            text_chunks = [p.text for p in event.content.parts if getattr(p, "text", None)]
            if text_chunks:
                _write_line(f"\n[{event.author}]\n" + "\n".join(text_chunks))

    # Human-in-the-Loop confirmation resume flow.
    for fc in pending_confirmations:
        hint = ""
        if isinstance(fc.args, dict):
            tool_conf = fc.args.get("toolConfirmation") or fc.args.get("tool_confirmation") or {}
            if isinstance(tool_conf, dict):
                hint = str(tool_conf.get("hint", ""))
        _write_line("\n--- HUMAN-IN-THE-LOOP CONFIRMATION REQUIRED ---")
        if hint:
            _write_line(hint)
        decision = input("Approve trip booking? [y/N]: ").strip().lower()
        approved = decision in {"y", "yes"}
        confirmation_response = types.Content(
            role="user",
            parts=[
                types.Part(
                    function_response=types.FunctionResponse(
                        id=fc.id,
                        name=fc.name,
                        response={"confirmed": approved},
                    )
                )
            ],
        )
        await _handle_turn(
            runner,
            user_id=user_id,
            session_id=session_id,
            message=confirmation_response,
        )


async def run_interactive_cli(user_id: str = "traveler_1", session_id: str | None = None) -> None:
    """Run an interactive multi-turn Travel Planner session backed by persistent storage."""
    cfg = get_config()
    session_service = create_session_service(cfg)
    memory_service = create_memory_service(cfg)

    runner = Runner(
        app=app,
        session_service=session_service,
        memory_service=memory_service,
    )

    active_session_id = session_id or f"trip-{uuid.uuid4().hex[:8]}"
    existing = await session_service.get_session(
        app_name=cfg.app_name,
        user_id=user_id,
        session_id=active_session_id,
    )
    if existing is None:
        await session_service.create_session(
            app_name=cfg.app_name,
            user_id=user_id,
            session_id=active_session_id,
        )

    logger.info(
        "Interactive Travel Planner CLI started.",
        extra={
            "event_type": "cli_start",
            "session_id": active_session_id,
            "metadata": {"user_id": user_id},
        },
    )

    _write_line("=== Travel Planner Concierge (Google ADK) ===")
    _write_line("Supported categories: beach | mountain | city")
    _write_line("Include your flight cap, hotel cap, and total budget. Type 'quit' to exit.")
    _write_line(f"Persistent Session ID: {active_session_id}\n")

    try:
        while True:
            try:
                user_text = input("You: ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not user_text:
                continue
            if user_text.lower() in {"quit", "exit"}:
                break

            msg = types.Content(
                role="user",
                parts=[types.Part.from_text(text=user_text)],
            )
            await _handle_turn(
                runner,
                user_id=user_id,
                session_id=active_session_id,
                message=msg,
            )
    finally:
        await memory_consolidation_plugin.drain_background_tasks()
        _write_line("\nSession saved. Safe travels!")


def cli() -> None:
    """Console script entrypoint."""
    asyncio.run(run_interactive_cli())


if __name__ == "__main__":
    cli()
