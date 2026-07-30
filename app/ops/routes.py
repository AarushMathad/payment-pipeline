from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse, StreamingResponse
from pathlib import Path

from app.mcp_server import (
    get_reconciliation_diffs,
    get_stuck_payments,
    get_system_health,
)
from app.ops import demos
from app.ops.agent_stream import iter_fix_stream

router = APIRouter(tags=["ops"])

_DASHBOARD_PATH = Path(__file__).parent / "dashboard.html"


@router.get("/ops/snapshot")
def ops_snapshot() -> dict:
    """Live ops view shared with the dashboard (same data MCP tools use)."""
    diffs = get_reconciliation_diffs()
    return {
        "health": get_system_health(),
        "faults": get_stuck_payments(),
        "diffs": diffs,
    }


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard() -> str:
    return _DASHBOARD_PATH.read_text()


@router.get("/ops/agent/fix-stream")
def ops_agent_fix_stream() -> StreamingResponse:
    """Live thought + tool stream while diagnosing and fixing faults."""
    return StreamingResponse(
        iter_fix_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/ops/demo/reset")
def ops_demo_reset() -> dict:
    return demos.reset_db()


@router.post("/ops/demo/happy-path")
def ops_demo_happy_path() -> dict:
    return demos.demo_happy_path()


@router.post("/ops/demo/stuck")
def ops_demo_stuck() -> dict:
    return demos.demo_stuck()


@router.post("/ops/demo/dropped")
def ops_demo_dropped() -> dict:
    return demos.demo_dropped()


@router.post("/ops/demo/duplicate-key")
def ops_demo_duplicate_key(n: int = Query(40, ge=2, le=200)) -> dict:
    return demos.demo_duplicate_key(n_requests=n)


@router.post("/ops/demo/reconcile")
def ops_demo_reconcile() -> dict:
    return demos.demo_reconcile()
