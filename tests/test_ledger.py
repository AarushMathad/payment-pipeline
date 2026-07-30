from app.db import get_connection


def _create_account(client, name: str) -> int:
    response = client.post("/ledger/accounts", json={"name": name})
    assert response.status_code == 201
    return response.json()["id"]


def test_post_balanced_entry_succeeds(client):
    cash_id = _create_account(client, "cash")
    revenue_id = _create_account(client, "revenue")

    response = client.post(
        "/ledger/entries",
        json={
            "description": "Capture payment",
            "lines": [
                {"account_id": cash_id, "amount_cents": 5000, "side": "debit"},
                {"account_id": revenue_id, "amount_cents": 5000, "side": "credit"},
            ],
        },
    )

    assert response.status_code == 201
    assert response.json()["journal_entry_id"] == 1


def test_post_unbalanced_entry_rejected(client):
    cash_id = _create_account(client, "cash")
    revenue_id = _create_account(client, "revenue")

    response = client.post(
        "/ledger/entries",
        json={
            "description": "Bad entry",
            "lines": [
                {"account_id": cash_id, "amount_cents": 5000, "side": "debit"},
                {"account_id": revenue_id, "amount_cents": 4000, "side": "credit"},
            ],
        },
    )

    assert response.status_code == 422
    assert "debits must equal credits" in response.json()["detail"].lower()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM journal_entries")
            row = cur.fetchone()
            assert row is not None
            assert row[0] == 0
            cur.execute("SELECT COUNT(*) FROM ledger_entries")
            row = cur.fetchone()
            assert row is not None
            assert row[0] == 0


def test_get_account_balance(client):
    cash_id = _create_account(client, "cash")
    revenue_id = _create_account(client, "revenue")

    client.post(
        "/ledger/entries",
        json={
            "description": "Capture payment",
            "lines": [
                {"account_id": cash_id, "amount_cents": 5000, "side": "debit"},
                {"account_id": revenue_id, "amount_cents": 5000, "side": "credit"},
            ],
        },
    )

    cash_balance = client.get(f"/ledger/accounts/{cash_id}/balance")
    revenue_balance = client.get(f"/ledger/accounts/{revenue_id}/balance")

    assert cash_balance.status_code == 200
    assert cash_balance.json() == {"account_id": cash_id, "balance_cents": 5000}

    assert revenue_balance.status_code == 200
    assert revenue_balance.json() == {"account_id": revenue_id, "balance_cents": -5000}
