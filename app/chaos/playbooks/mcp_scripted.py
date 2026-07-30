"""Same webhook_stuck recovery as the runbook, but via MCP tool functions."""

from app.chaos import invariants
from app.chaos.metrics import Metrics
from app.db import get_connection
from app.mcp_server import (
    get_reconciliation_diffs,
    get_stuck_payments,
    process_outbox_job,
)


def run_mcp_scripted(ctx: dict, metrics: Metrics) -> None:
    payment_id = ctx["payment_id"]

    # DETECT — same phases as runbook, MCP tool surface
    metrics.begin("detect")
    diffs = get_reconciliation_diffs()
    stuck = get_stuck_payments()
    assert any(d["payment_id"] == payment_id for d in diffs)
    assert any(p["id"] == payment_id for p in stuck)
    metrics.step()
    metrics.step()
    metrics.end("detect")

    # REMEDIATE
    metrics.begin("remediate")
    result = process_outbox_job()
    assert result["processed"] is True
    metrics.step()
    metrics.end("remediate")

    # VERIFY — invariants still go through DB (same success bar as runbook)
    metrics.begin("verify")
    with get_connection() as conn:
        metrics.invariants["captured"] = invariants.check_payment_captured(conn, payment_id)
        metrics.invariants["ledger"] = invariants.check_ledger_for_amount(
            conn, ctx["cash_id"], ctx["revenue_id"], ctx["amount_cents"]
        )
        metrics.invariants["no_diff"] = invariants.check_no_open_diff(conn, payment_id)
        conn.commit()
    metrics.end("verify")

    metrics.success = all(metrics.invariants.values())
