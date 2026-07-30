import pytest
from fastapi.testclient import TestClient

from app.db import get_connection, init_schema
from app.main import app


@pytest.fixture(scope="session", autouse=True)
def setup_database():
    init_schema()
    yield


@pytest.fixture(autouse=True)
def clean_tables():
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
            "TRUNCATE reconciliation_diffs, reconciliation_runs, outbox, "
            "idempotency_records, payments, ledger_entries, journal_entries, accounts "
            "RESTART IDENTITY CASCADE"
            )
        conn.commit()
    yield

@pytest.fixture(autouse=True)
def quiet_processor(monkeypatch):
    monkeypatch.setattr(
        "app.payments.routes.notify_processor",
        lambda payment_id, amount_cents: None,
    )

@pytest.fixture
def client():
    return TestClient(app)
