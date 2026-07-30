from fastapi import APIRouter
from pydantic import BaseModel

from app.db import get_connection
from app.outbox.service import enqueue

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

class ProcessorWebhook(BaseModel):
    payment_id: int
    event_type: str
    amount_cents: int

@router.post("/processor")
def processor_webhook(body: ProcessorWebhook):
    if body.event_type != "payment.succeeded":
        return {"status": "ignored"}
    
    with get_connection() as conn:
        enqueue(conn, "payment.succeeded", {
            "payment_id": body.payment_id,
            "amount_cents": body.amount_cents,
        })
        conn.commit()
    return {"status": "enqueued"}
