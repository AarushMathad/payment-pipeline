import os

import httpx
from fastapi.testclient import TestClient

# Import after we may patch env — reload pattern: set env before import in each test via monkeypatch
from mock_processor import main as mock_main


client = TestClient(mock_main.app)


def setup_function():
    mock_main.EVENTS.clear()


def test_charge_records_event_and_skips_webhook_when_drop_enabled(monkeypatch):
    monkeypatch.setattr(mock_main, "DROP_WEBHOOKS", True)

    response = client.post(
        "/charge",
        json={"payment_id": 42, "amount_cents": 5000},
    )

    assert response.status_code == 200
    assert response.json() == {"status": "succeeded", "payment_id": 42}
    assert len(mock_main.EVENTS) == 1
    assert mock_main.EVENTS[0]["payment_id"] == 42
    assert mock_main.EVENTS[0]["amount_cents"] == 5000


def test_charge_posts_webhook_payload(monkeypatch):
    monkeypatch.setattr(mock_main, "DROP_WEBHOOKS", False)
    monkeypatch.setattr(mock_main, "WEBHOOK_URL", "http://webhook.test/webhooks/processor")

    posted = {}

    def fake_post(url, json=None, timeout=None):
        posted["url"] = url
        posted["json"] = json
        return httpx.Response(200, json={"status": "ok"})

    monkeypatch.setattr(httpx, "post", fake_post)

    response = client.post(
        "/charge",
        json={"payment_id": 7, "amount_cents": 2500},
    )

    assert response.status_code == 200
    assert posted["url"] == "http://webhook.test/webhooks/processor"
    assert posted["json"]["payment_id"] == 7
    assert posted["json"]["amount_cents"] == 2500
    # Payment app webhook requires this field:
    assert posted["json"]["event_type"] == "payment.succeeded"


def test_list_and_clear_events(monkeypatch):
    monkeypatch.setattr(mock_main, "DROP_WEBHOOKS", True)
    client.post("/charge", json={"payment_id": 1, "amount_cents": 100})
    assert client.get("/events").json() != []

    # clear: support GET or POST depending on what you implemented
    clear = client.post("/events/clear")
    if clear.status_code == 405:
        clear = client.get("/events/clear")
    assert clear.status_code == 200
    assert client.get("/events").json() == []
