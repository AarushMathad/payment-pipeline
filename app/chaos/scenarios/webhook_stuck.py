import uuid

from fastapi.testclient import TestClient

from app.db import get_connection
from app.ledger.service import create_account, get_account_id_by_name
from app.main import app
from app.payments.service import create_charge


def _get_or_create_account(conn, name: str) -> int:
    try:
        return get_account_id_by_name(conn, name)
    except ValueError:
        return create_account(conn, name)


def inject_webhook_stuck(amount_cents: int = 5000) -> dict:
    """
    Create authorized payment + enqueue outbox; do NOT run worker.
    Returns ids for the playbook.
    """
    client = TestClient(app)
    with get_connection() as conn:
        cash_id = _get_or_create_account(conn, "cash")
        revenue_id = _get_or_create_account(conn, "revenue")
        # Unique key so re-runs don't hit idempotency cache
        payment = create_charge(conn, f"chaos-stuck-{uuid.uuid4()}", amount_cents)
        conn.commit()
        payment_id = payment["id"]

    client.post(
        "/webhooks/processor",
        json={
            "payment_id": payment_id,
            "event_type": "payment.succeeded",
            "amount_cents": amount_cents,
        },
    )
    return {
        "payment_id": payment_id,
        "cash_id": cash_id,
        "revenue_id": revenue_id,
        "amount_cents": amount_cents,
    }
