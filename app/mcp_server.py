"""Payment Pipeline MCP — Tier A/B tools for pipeline SRE."""

from mcp.server.fastmcp import FastMCP

from app.db import get_connection
from app.outbox.service import enqueue, process_next_job
from app.reconciliation.service import run_reconciliation

mcp = FastMCP("payment-pipeline")


def _iso(value):
    return value.isoformat() if hasattr(value, "isoformat") else value


@mcp.tool()
def process_outbox_job() -> dict:
    """Process one pending outbox job (e.g. capture after payment.succeeded)."""
    with get_connection() as conn:
        processed = process_next_job(conn)
        conn.commit()
    return {
        "processed": processed,
        "message": "processed one job" if processed else "no pending outbox jobs",
    }


@mcp.tool()
def replay_webhook(payment_id: int) -> dict:
    """
    Enqueue payment.succeeded for an authorized payment missing its webhook/outbox.
    Idempotent if a success outbox row already exists. Does not capture — call
    process_outbox_job afterward.
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT state, amount_cents FROM payments WHERE id = %s
                """,
                (payment_id,),
            )
            row = cur.fetchone()
            if row is None:
                return {"enqueued": False, "message": "payment not found"}
            state, amount_cents = row[0], row[1]
            if state != "authorized":
                return {
                    "enqueued": False,
                    "message": f"payment state is {state}, expected authorized",
                }

            cur.execute(
                """
                SELECT id, status FROM outbox
                WHERE event_type = 'payment.succeeded'
                  AND payload->>'payment_id' = %s
                ORDER BY id
                LIMIT 1
                """,
                (str(payment_id),),
            )
            existing = cur.fetchone()
            if existing is not None:
                return {
                    "enqueued": False,
                    "message": f"success outbox already exists (id={existing[0]}, status={existing[1]})",
                    "outbox_id": existing[0],
                }

        outbox_id = enqueue(
            conn,
            "payment.succeeded",
            {"payment_id": payment_id, "amount_cents": amount_cents},
        )
        conn.commit()
    return {
        "enqueued": True,
        "outbox_id": outbox_id,
        "message": "enqueued payment.succeeded; call process_outbox_job next",
    }


@mcp.tool()
def get_reconciliation_diffs() -> list[dict]:
    """Run reconciliation and return diffs from this run (stuck payments, etc.)."""
    with get_connection() as conn:
        run_id = run_reconciliation(conn)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, payment_id, diff_type, details
                FROM reconciliation_diffs
                WHERE run_id = %s
                ORDER BY id
                """,
                (run_id,),
            )
            rows = cur.fetchall()
        conn.commit()

    return [
        {
            "id": r[0],
            "payment_id": r[1],
            "diff_type": r[2],
            "details": r[3],
        }
        for r in rows
    ]


@mcp.tool()
def get_stuck_payments() -> list[dict]:
    """
    List authorized payments that need ops attention.
    fault=pending_outbox: webhook arrived, worker did not run.
    fault=missing_webhook: no success outbox (dropped webhook).
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT p.id, p.state, p.amount_cents,
                       CASE
                         WHEN EXISTS (
                           SELECT 1 FROM outbox o
                           WHERE o.event_type = 'payment.succeeded'
                             AND o.payload->>'payment_id' = p.id::text
                         ) THEN 'pending_outbox'
                         ELSE 'missing_webhook'
                       END AS fault
                FROM payments p
                WHERE p.state = 'authorized'
                ORDER BY p.id
                """
            )
            rows = cur.fetchall()

    return [
        {
            "id": r[0],
            "state": r[1],
            "amount_cents": r[2],
            "fault": r[3],
        }
        for r in rows
    ]


@mcp.tool()
def explain_payment(payment_id: int) -> dict:
    """Full trace for one payment: app state, outbox, ledger lines, recent diffs."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, state, amount_cents, idempotency_key, created_at, updated_at
                FROM payments
                WHERE id = %s
                """,
                (payment_id,),
            )
            payment_row = cur.fetchone()
            if payment_row is None:
                return {"error": "payment not found", "payment_id": payment_id}

            cur.execute(
                """
                SELECT id, event_type, status, created_at, processed_at
                FROM outbox
                WHERE payload->>'payment_id' = %s
                ORDER BY id
                """,
                (str(payment_id),),
            )
            outbox_rows = cur.fetchall()

            cur.execute(
                """
                SELECT le.id, le.account_id, le.amount_cents, le.side
                FROM ledger_entries le
                JOIN journal_entries je ON je.id = le.journal_entry_id
                WHERE je.description = %s
                ORDER BY le.id
                """,
                (f"Capture payment {payment_id}",),
            )
            ledger_rows = cur.fetchall()

            cur.execute(
                """
                SELECT id, run_id, diff_type, details, created_at
                FROM reconciliation_diffs
                WHERE payment_id = %s
                ORDER BY id DESC
                LIMIT 5
                """,
                (payment_id,),
            )
            diff_rows = cur.fetchall()

    return {
        "payment": {
            "id": payment_row[0],
            "state": payment_row[1],
            "amount_cents": payment_row[2],
            "idempotency_key": payment_row[3],
            "created_at": _iso(payment_row[4]),
            "updated_at": _iso(payment_row[5]),
        },
        "outbox_events": [
            {
                "id": r[0],
                "event_type": r[1],
                "status": r[2],
                "created_at": _iso(r[3]),
                "processed_at": _iso(r[4]),
            }
            for r in outbox_rows
        ],
        "ledger_entries": [
            {
                "id": r[0],
                "account_id": r[1],
                "amount_cents": r[2],
                "side": r[3],
            }
            for r in ledger_rows
        ],
        "recent_diffs": [
            {
                "id": r[0],
                "run_id": r[1],
                "diff_type": r[2],
                "details": r[3],
                "created_at": _iso(r[4]),
            }
            for r in diff_rows
        ],
    }


@mcp.tool()
def get_system_health() -> dict:
    """Queue depth, authorized fault counts, last reconciliation summary."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM outbox WHERE status = 'pending'")
            row = cur.fetchone()
            assert row is not None
            pending_outbox = row[0]

            cur.execute(
                """
                SELECT COUNT(*) FROM payments p
                WHERE p.state = 'authorized'
                  AND EXISTS (
                      SELECT 1 FROM outbox o
                      WHERE o.event_type = 'payment.succeeded'
                        AND o.payload->>'payment_id' = p.id::text
                  )
                """
            )
            row = cur.fetchone()
            assert row is not None
            pending_outbox_faults = row[0]

            cur.execute(
                """
                SELECT COUNT(*) FROM payments p
                WHERE p.state = 'authorized'
                  AND NOT EXISTS (
                      SELECT 1 FROM outbox o
                      WHERE o.event_type = 'payment.succeeded'
                        AND o.payload->>'payment_id' = p.id::text
                  )
                """
            )
            row = cur.fetchone()
            assert row is not None
            missing_webhook = row[0]

            cur.execute(
                """
                SELECT id, diffs_found, finished_at
                FROM reconciliation_runs
                ORDER BY id DESC
                LIMIT 1
                """
            )
            last = cur.fetchone()

    authorized_faults = pending_outbox_faults + missing_webhook
    return {
        "pending_outbox": pending_outbox,
        "stuck_payments": pending_outbox_faults,
        "missing_webhook": missing_webhook,
        "authorized_faults": authorized_faults,
        "last_reconciliation": (
            None
            if last is None
            else {
                "run_id": last[0],
                "diffs_found": last[1],
                "finished_at": _iso(last[2]),
            }
        ),
        "status": "degraded" if authorized_faults or pending_outbox else "ok",
    }



if __name__ == "__main__":
    mcp.run()
