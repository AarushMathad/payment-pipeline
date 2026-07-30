import pytest

from app.db import get_connection
from app.ledger.service import create_account
from app.payments.service import create_charge
from app.outbox.service import process_next_job
from app.ledger.service import get_account_balance
from app.payments.service import capture_payment

def test_webhook_enqueues_outbox_instead_of_capturing_immediately(client):
    with get_connection() as conn:
        cash_id = create_account(conn, "cash")
        revenue_id = create_account(conn, "revenue")
        payment = create_charge(conn, "outbox-key-1", 5000)
        conn.commit()
        response = client.post("/webhooks/processor", json={
            "payment_id": payment["id"],
            "event_type": "payment.succeeded",
            "amount_cents": 5000,
        })
        with conn.cursor() as cur:
            cur.execute("SELECT state FROM payments WHERE id = %s", (payment["id"],))
            row = cur.fetchone()
            assert row is not None
            assert row[0] == "authorized"
            cur.execute(
            """
            SELECT status, event_type, payload
            FROM outbox
            WHERE payload->>'payment_id' = %s
            """,
            (str(payment["id"]),),
            )
            row = cur.fetchone()
            assert row is not None
            assert row [0] == "pending"
            assert row [1] == "payment.succeeded"



def test_worker_processes_outbox_and_captures(client):
    with get_connection() as conn:
        cash_id = create_account(conn, "cash")
        revenue_id = create_account(conn, "revenue")
        payment = create_charge(conn, "outbox-worker-1", 5000)
        conn.commit()
    client.post(
        "/webhooks/processor",
        json={
            "payment_id": payment["id"],
            "event_type": "payment.succeeded",
            "amount_cents": 5000,
        },
    )
    with get_connection() as conn:
        assert process_next_job(conn) is True
        conn.commit()
        with conn.cursor() as cur:
            cur.execute("SELECT state FROM payments WHERE id = %s", (payment["id"],))
            row = cur.fetchone()
            assert row is not None
            assert row[0] == "captured"
            cur.execute("SELECT status FROM outbox WHERE payload->>'payment_id' = %s", (str(payment["id"]),))
            row = cur.fetchone()
            assert row is not None
            assert row[0] == "done"
        assert get_account_balance(conn, cash_id) == 5000
        assert get_account_balance(conn, revenue_id) == -5000

def test_outbox_retry_after_crash_does_not_double_capture(client):
    with get_connection() as conn:
        cash_id = create_account(conn, "cash")
        revenue_id = create_account(conn, "revenue")
        payment = create_charge(conn, "crash-retry-1", 5000)
        conn.commit()
        payment_id = payment["id"]
    # Webhook only enqueues
    client.post(
        "/webhooks/processor",
        json={
            "payment_id": payment_id,
            "event_type": "payment.succeeded",
            "amount_cents": 5000,
        },
    )
    # Simulate: worker captured, then crashed before marking outbox done
    with get_connection() as conn:
        capture_payment(conn, payment_id, cash_id, revenue_id)
        conn.commit()
        # outbox row still pending — do NOT mark done
    # Restart: worker runs again
    with get_connection() as conn:
        assert process_next_job(conn) is True
        conn.commit()
        with conn.cursor() as cur:
            cur.execute("SELECT state FROM payments WHERE id = %s", (payment_id,))
            row = cur.fetchone()
            assert row is not None
            assert row[0] == "captured"
            cur.execute(
                "SELECT status FROM outbox WHERE payload->>'payment_id' = %s",
                (str(payment_id),),
            )
            row = cur.fetchone()
            assert row is not None
            assert row[0] == "done"
            # Only one journal entry for this capture (not two)
            cur.execute("SELECT COUNT(*) FROM journal_entries")
            row = cur.fetchone()
            assert row is not None
            assert row[0] == 1
        assert get_account_balance(conn, cash_id) == 5000
        assert get_account_balance(conn, revenue_id) == -5000
