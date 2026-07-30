import pytest
from app.db import get_connection
from app.payments.service import IllegalTransitionError, create_charge, transition_payment
from app.ledger.service import create_account, get_account_balance
from app.payments.service import capture_payment
import threading

def test_charge_creates_authorized_payment(client):
    response = client.post("/payments/charge", headers={"Idempotency-Key": "test-key-1"}, json={"amount_cents": 5000})
    assert response.status_code == 201
    data = response.json()
    assert data["id"] is not None
    assert data["amount_cents"] == 5000
    assert data["state"] == "authorized"

def test_duplicate_idempotency_key_returns_same_payment_id(client):
    response = client.post("/payments/charge", headers={"Idempotency-Key" : "dup-key"}, json={"amount_cents": 5000})
    assert response.status_code == 201
    first = response.json()
    response= client.post("/payments/charge", headers={"Idempotency-Key" : "dup-key"}, json={"amount_cents": 5000})
    assert response.status_code == 201 or response.status_code == 200
    assert response.json() == first

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM payments")
            row = cur.fetchone()
            assert row is not None
            assert row[0] == 1

def test_illegal_transition_rejected():
    with get_connection() as conn:
        result = create_charge(conn, "test-key-1", 5000)
        payment_id = result["id"]
        with pytest.raises(IllegalTransitionError):
            transition_payment(conn, payment_id, "pending")
        
        #prove that it stayed authorized
        with conn.cursor() as cur:
            cur.execute("SELECT state FROM payments WHERE id = %s", (payment_id,))
            row = cur.fetchone()
            assert row is not None
            assert row[0] == "authorized"

def test_capture_writes_to_ledger():
    with get_connection() as conn:
        cash_id = create_account(conn, "cash")
        revenue_id = create_account(conn, "revenue")

        payment = create_charge(conn, "capture-key-1", 5000)
        payment_id = payment["id"]
        capture_payment(conn, payment_id, cash_id, revenue_id)

        with conn.cursor() as cur:
            cur.execute("SELECT state FROM payments WHERE id = %s", (payment_id,))
            row = cur.fetchone()
            assert row is not None
            assert row[0] == "captured"

            assert get_account_balance(conn, cash_id) == 5000
            assert get_account_balance(conn, revenue_id) == -5000

def test_concurrent_captures_sum_correctly():
    with get_connection() as conn:
        cash_id = create_account(conn, "cash")
        revenue_id = create_account(conn, "revenue")

        p1 = create_charge(conn, "concurrent-key-1", 5000)
        p2 = create_charge(conn, "concurrent-key-2", 3000)
        conn.commit()

        errors = []

        def capture_one(payment_id):
            try:
                with get_connection() as conn:
                    capture_payment(conn, payment_id, cash_id, revenue_id)
                    conn.commit()
            except Exception as e:
                errors.append(e)

        t1 = threading.Thread(target=capture_one, args=(p1["id"],))
        t2 = threading.Thread(target=capture_one, args=(p2["id"],))
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        assert len(errors) == 0
        with get_connection() as conn:
            assert get_account_balance(conn, cash_id) == 8000
            assert get_account_balance(conn, revenue_id) == -8000


def test_concurrent_duplicate_idempotency_key_one_payment():
    from app.chaos.scenarios.duplicate_key_load import run_duplicate_key_load

    result = run_duplicate_key_load(n_requests=50, idempotency_key="pytest-dup-load")
    assert result["errors"] == 0
    assert result["exactly_one_payment"] is True
    assert result["success_responses"] == 50
