from app.db import get_connection
from app.ledger.service import create_account, get_account_balance
from app.outbox.service import process_next_job
from app.payments.service import create_charge


def test_processor_webhook_captures_payment(client):
    with get_connection() as conn:
        cash_id = create_account(conn, "cash")
        revenue_id = create_account(conn, "revenue")
        payment = create_charge(conn, "wh-key-1", 5000)
        conn.commit()
        payment_id = payment["id"]

    response = client.post(
        "/webhooks/processor",
        json={
            "payment_id": payment_id,
            "event_type": "payment.succeeded",
            "amount_cents": 5000,
        },
    )
    assert response.status_code == 200

    with get_connection() as conn:
        assert process_next_job(conn) is True
        conn.commit()

        with conn.cursor() as cur:
            cur.execute("SELECT state FROM payments WHERE id = %s", (payment_id,))
            row = cur.fetchone()
            assert row is not None
            assert row[0] == "captured"
        assert get_account_balance(conn, cash_id) == 5000
        assert get_account_balance(conn, revenue_id) == -5000
