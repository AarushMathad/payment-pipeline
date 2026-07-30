import os
import httpx
from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="Mock Processor", version="0.1.0")

DROP_WEBHOOKS = os.getenv("DROP_WEBHOOKS","false").lower() in ("1", "true", "yes")
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "http://127.0.0.1:8000/webhooks/processor",)

EVENTS: list[dict] = []

class ChargeRequest(BaseModel):
    payment_id: int
    amount_cents: int

class ChargeResponse(BaseModel):
    status: str
    payment_id: int

@app.post("/charge", response_model=ChargeResponse)
def charge(body: ChargeRequest):
    event = {
        "payment_id": body.payment_id,
        "amount_cents": body.amount_cents,
        "status": "succeeded",
    }
    EVENTS.append(event)
    if not DROP_WEBHOOKS:
        try:
            httpx.post(
                WEBHOOK_URL,
                json={
                "payment_id": body.payment_id,
                "event_type": "payment.succeeded",
                "amount_cents": body.amount_cents,
            },
            timeout=5.0,
            )
        except Exception as e:
            raise RuntimeError(f"Failed to post webhook: {e}")
    return ChargeResponse(status="succeeded", payment_id=body.payment_id)

@app.get("/events")
def list_events():
    return EVENTS

@app.get("/events/clear")
def clear_events():
    EVENTS.clear()
    return {"status": "ok"}
