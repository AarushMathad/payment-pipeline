from app.db import get_connection
from app.ledger.service import create_account
from app.payments.service import create_charge
from app.reconciliation.service import run_reconciliation  # you'll add this


def test_reconciliation_flags_authorized_with_pending_outbox(client):
    with get_connection() as conn:
        create_account(conn, "cash")
        create_account(conn, "revenue")
        payment = create_charge(conn, "recon-1", 5000)
        conn.commit()
        payment_id = payment["id"]

    # Webhook enqueues; do NOT run worker
    client.post(
        "/webhooks/processor",
        json={
            "payment_id": payment_id,
            "event_type": "payment.succeeded",
            "amount_cents": 5000,
        },
    )

    with get_connection() as conn:
        run_id = run_reconciliation(conn)  # does not exist yet
        conn.commit()

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT diff_type FROM reconciliation_diffs
                WHERE payment_id = %s
                """,
                (payment_id,),
            )
            row = cur.fetchone()
            assert row is not None
            assert row[0] == "authorized_with_success_outbox"


def test_reconciliation_flags_authorized_without_outbox():
    with get_connection() as conn:
        create_account(conn, "cash")
        create_account(conn, "revenue")
        payment = create_charge(conn, "recon-dropped-1", 5000)
        conn.commit()
        payment_id = payment["id"]

        run_reconciliation(conn)
        conn.commit()

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT diff_type FROM reconciliation_diffs
                WHERE payment_id = %s
                """,
                (payment_id,),
            )
            row = cur.fetchone()
            assert row is not None
            assert row[0] == "authorized_without_success_outbox"