import httpx

from app.db import get_connection
from app.ledger.service import create_account, get_account_balance
from app.outbox.service import process_next_job


def test_charge_through_processor_captures(client, monkeypatch):
    with get_connection() as conn:
        cash_id = create_account(conn, "cash")
        revenue_id = create_account(conn, "revenue")
        conn.commit()

    def notify_via_mock(payment_id, amount_cents):
        from fastapi.testclient import TestClient as TC

        from mock_processor.main import app as processor_app

        def post_to_app(url, json=None, timeout=None):
            r = client.post("/webhooks/processor", json=json)
            return httpx.Response(r.status_code, json=r.json())

        monkeypatch.setattr(httpx, "post", post_to_app)
        monkeypatch.setattr("mock_processor.main.DROP_WEBHOOKS", False)

        proc = TC(processor_app)
        r = proc.post(
            "/charge",
            json={
                "payment_id": payment_id,
                "amount_cents": amount_cents,
            },
        )
        assert r.status_code == 200

    monkeypatch.setattr("app.payments.routes.notify_processor", notify_via_mock)

    response = client.post(
        "/payments/charge",
        headers={"Idempotency-Key": "e2e-1"},
        json={"amount_cents": 5000},
    )
    assert response.status_code == 201
    payment_id = response.json()["id"]

    # Webhook only enqueued; worker performs capture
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
