from fastapi import APIRouter, Header
from pydantic import BaseModel, Field
import os
import httpx
from fastapi import HTTPException
from app.db import get_connection
from app.payments.processor_client import notify_processor
from app.payments.service import (
    create_charge
)

router = APIRouter( prefix="/payments", tags=["payments"])

class ChargeRequest(BaseModel):
    amount_cents: int = Field(gt=0)

class ChargeResponse(BaseModel):
    id: int
    amount_cents: int
    state: str

@router.post("/charge", status_code=201, response_model=ChargeResponse)
def charge_endpoint(body: ChargeRequest,
    idempotency_key: str = Header(..., alias='Idempotency-Key'),
):
    with get_connection() as conn:
        result =create_charge(conn, idempotency_key, body.amount_cents)
        conn.commit()

        notify_processor(result["id"], body.amount_cents)
        return ChargeResponse(**result)
    
    