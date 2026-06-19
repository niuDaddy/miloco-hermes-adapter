"""
Miloco 2.0 ↔ Hermes Agent Webhook Protocol Adapter

This adapter implements the exact webhook contract that Miloco 2.0 backend
expects from an agent runtime. It runs as a standalone HTTP server, receives
events from Miloco, dispatches them to Hermes Agent, and returns results in
the format Miloco understands.

Protocol Reference (from miloco/utils/agent_client.py):
  POST body: {"action": str, "payload": dict}
  Response: {"code": int, "message": str, "data": dict}
  code == 0 means success

Actions:
  1. "agent" - Run an agent turn synchronously
     Payload: {
       "message": str,           # The prompt text
       "sessionKey": str,        # Session identifier
       "lane": str,              # Execution lane
       "traceId": str,           # Trace ID for observability
       "idempotencyKey": str,    # Duplicate prevention key
       "timeoutMs": int          # Max wait time
     }
     Response data: {
       "runId": str | None,      # Turn identifier
       "status": "ok" | "error" | "timeout"
     }

  2. "get_trace" - Poll for turn metadata (observability)
     Payload: {"runId": str}
     Response data: {
       "status": "done" | "in_progress" | "unknown",
       # ...meta fields for observability
     }

Usage:
  python miloco_hermes_adapter.py
"""

import asyncio
import json
import logging
import time
import uuid
from typing import Any, Dict, Optional

try:
    from aiohttp import web
except ImportError:
    print("Installing aiohttp...")
    import subprocess
    subprocess.run(["pip", "install", "aiohttp"], check=True)
    from aiohttp import web

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("miloco-hermes-adapter")

# ---------------------------------------------------------------------------
# In-memory state for idempotency and trace tracking
# ---------------------------------------------------------------------------

# idempotencyKey -> result cache (prevent duplicate turns)
_idempotency_cache: Dict[str, Dict[str, Any]] = {}

# runId -> trace metadata
_trace_metadata: Dict[str, Dict[str, Any]] = {}

# TTL for cached entries
_CACHE_TTL_SECONDS = 120.0

# ---------------------------------------------------------------------------
# Protocol handlers
# ---------------------------------------------------------------------------


def _gc_old_entries(now: float) -> None:
    """Clean up expired cache entries."""
    cutoff = now - _CACHE_TTL_SECONDS
    expired_keys = [
        k for k, v in _idempotency_cache.items()
        if v.get("_timestamp", 0) < cutoff
    ]
    for k in expired_keys:
        del _idempotency_cache[k]
    
    expired_traces = [
        k for k, v in _trace_metadata.items()
        if v.get("_timestamp", 0) < cutoff
    ]
    for k in expired_traces:
        del _trace_metadata[k]


async def handle_action_agent(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Handle "agent" action - run an isolated agent turn.
    
    This is the core integration point:
    1. Extract prompt and metadata from Miloco payload
    2. Run Hermes agent in isolated mode
    3. Return result in Miloco expected format
    """
    now = time.time()
    _gc_old_entries(now)
    
    message = payload.get("message", "")
    session_key = payload.get("sessionKey", "")
    lane = payload.get("lane", "")
    trace_id = payload.get("traceId", "")
    idempotency_key = payload.get("idempotencyKey", "")
    timeout_ms = payload.get("timeoutMs", 30000)
    
    logger.info(
        "Received agent turn request: traceId=%s session=%s lane=%s len=%d",
        trace_id, session_key, lane, len(message)
    )
    
    # Idempotency check - return cached result if we've seen this key
    if idempotency_key and idempotency_key in _idempotency_cache:
        logger.info("Idempotency cache hit for key: %s", idempotency_key)
        return _idempotency_cache[idempotency_key]["result"]
    
    # Generate runId - this will be used in get_trace calls
    run_id = str(uuid.uuid4())
    
    # Store initial trace state
    _trace_metadata[run_id] = {
        "_timestamp": now,
        "status": "in_progress",
        "traceId": trace_id,
        "runId": run_id,
        "query": message[:80] + ("..." if len(message) > 80 else ""),
        "startedAt": now,
    }
    
    # ---------------------------------------------------------------------
    # TODO: Actual Hermes agent invocation goes here
    # Replace with real Hermes call:
    #   hermes chat -z message --isolated
    #   or use Hermes gateway API
    # ---------------------------------------------------------------------
    
    # Simulate work (replace with real Hermes call)
    simulated_duration = min(2.0, timeout_ms / 1000 / 2)
    await asyncio.sleep(simulated_duration)
    
    result = {
        "runId": run_id,
        "status": "ok",
    }
    
    # Cache for idempotency
    if idempotency_key:
        _idempotency_cache[idempotency_key] = {
            "_timestamp": now,
            "result": result,
        }
    
    # Update trace metadata
    _trace_metadata[run_id].update({
        "status": "done",
        "durationMs": int((time.time() - now) * 1000),
        "success": True,
        "llmCallCount": 1,
        "toolCallCount": 0,
        "llmTotalMs": int((time.time() - now) * 800),  # Simulated
        "toolTotalMs": 0,
        "toolMaxMs": 0,
        "slowestToolName": None,
        "errorCount": 0,
        "error": None,
    })
    
    logger.info("Agent turn completed: runId=%s status=ok", run_id)
    return result


async def handle_action_get_trace(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Handle "get_trace" action - poll for turn metadata.
    
    Miloco observability polls this endpoint repeatedly after an agent turn
    to get execution statistics (LLM calls, tool calls, duration, errors).
    """
    now = time.time()
    _gc_old_entries(now)
    
    run_id = payload.get("runId", "")
    logger.debug("Get trace request for runId: %s", run_id)
    
    if not run_id or run_id not in _trace_metadata:
        return {"status": "unknown"}
    
    meta = _trace_metadata[run_id]
    status = meta.get("status", "unknown")
    
    if status == "done":
        # Pop on read - Miloco only gets the data once
        # Copy first, then pop
        result = {k: v for k, v in meta.items() if not k.startswith("_")}
        del _trace_metadata[run_id]
        return result
    
    return {"status": status}


# Action routing table
_ACTIONS = {
    "agent": handle_action_agent,
    "get_trace": handle_action_get_trace,
}

# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------


async def handle_webhook(request: web.Request) -> web.Response:
    """
    Main webhook endpoint - implements Miloco agent runtime contract.
    """
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return web.json_response(
            {"code": 400, "message": "Invalid JSON", "data": None},
            status=400
        )
    
    action = body.get("action")
    payload = body.get("payload", {})
    
    if not action:
        return web.json_response(
            {"code": 400, "message": "Missing 'action' field", "data": None},
            status=400
        )
    
    if action not in _ACTIONS:
        logger.warning("Unknown action: %s", action)
        return web.json_response(
            {"code": 404, "message": f"Unknown action: {action}", "data": None},
            status=404
        )
    
    try:
        result_data = await _ACTIONS[action](payload)
        return web.json_response({
            "code": 0,
            "message": "ok",
            "data": result_data,
        })
    except Exception as e:
        logger.exception("Action handler failed: %s", action)
        return web.json_response({
            "code": 500,
            "message": str(e),
            "data": None,
        }, status=500)


async def handle_health(request: web.Request) -> web.Response:
    """Simple health check endpoint."""
    return web.json_response({
        "status": "ok",
        "service": "miloco-hermes-adapter",
        "cached_actions": len(_idempotency_cache),
        "pending_traces": len(_trace_metadata),
    })

# ---------------------------------------------------------------------------
# Server entry point
# ---------------------------------------------------------------------------


def create_app() -> web.Application:
    app = web.Application()
    app.router.add_post("/webhook", handle_webhook)
    app.router.add_get("/health", handle_health)
    return app


async def main():
    app = create_app()
    runner = web.AppRunner(app)
    await runner.setup()
    
    # Run on port 18101 - one above Miloco backend default port
    site = web.TCPSite(runner, "127.0.0.1", 18101)
    await site.start()
    
    logger.info("=" * 60)
    logger.info("Miloco 2.0 ↔ Hermes Agent Adapter running")
    logger.info("  Webhook endpoint: http://127.0.0.1:18101/webhook")
    logger.info("  Health endpoint:  http://127.0.0.1:18101/health")
    logger.info("")
    logger.info("Configure Miloco agent webhook URL:")
    logger.info('  export MILOCO_AGENT__WEBHOOK_URL="http://127.0.0.1:18101/webhook"')
    logger.info("=" * 60)
    
    # Run forever
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
