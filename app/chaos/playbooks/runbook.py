from app.db import get_connection
from app.outbox.service import process_next_job
from app.reconciliation.service import run_reconciliation
from app.chaos.metrics import Metrics
from app.chaos import invariants

def run_runbook(ctx: dict, metrics: Metrics) -> None:
    payment_id = ctx["payment_id"]

    with get_connection() as conn:
        # DETECT
        metrics.begin("detect")
        run_reconciliation(conn)
        conn.commit()
        metrics.step()
        metrics.end("detect")

        # REMEDIATE
        metrics.begin("remediate")
        assert process_next_job(conn) is True
        conn.commit()
        metrics.step()
        metrics.end("remediate")

        # VERIFY
        metrics.begin("verify")
        metrics.invariants["captured"] = invariants.check_payment_captured(conn, payment_id)
        metrics.invariants["ledger"] = invariants.check_ledger_for_amount(
            conn, ctx["cash_id"], ctx["revenue_id"], ctx["amount_cents"]
        )
        metrics.invariants["no_diff"] = invariants.check_no_open_diff(conn, payment_id)
        conn.commit()
        metrics.end("verify")

        metrics.success = all(metrics.invariants.values())
