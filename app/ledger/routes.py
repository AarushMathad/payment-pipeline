from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db import get_connection
from app.ledger.service import (
    UnbalancedEntryError,
    create_account,
    get_account_balance,
    post_journal_entry,
)

router = APIRouter(prefix="/ledger", tags=["ledger"])


class CreateAccountRequest(BaseModel):
    name: str = Field(min_length=1)


class CreateAccountResponse(BaseModel):
    id: int
    name: str


class LedgerLine(BaseModel):
    account_id: int
    amount_cents: int = Field(gt=0)
    side: Literal["debit", "credit"]


class PostEntryRequest(BaseModel):
    description: str = Field(min_length=1)
    lines: list[LedgerLine] = Field(min_length=2)


class PostEntryResponse(BaseModel):
    journal_entry_id: int


class BalanceResponse(BaseModel):
    account_id: int
    balance_cents: int


@router.post("/accounts", status_code=201, response_model=CreateAccountResponse)
def create_account_endpoint(body: CreateAccountRequest):
    with get_connection() as conn:
        account_id = create_account(conn, body.name)
        conn.commit()

    return CreateAccountResponse(id=account_id, name=body.name)


@router.post("/entries", status_code=201, response_model=PostEntryResponse)
def post_entry_endpoint(body: PostEntryRequest):
    lines = [line.model_dump() for line in body.lines]

    with get_connection() as conn:
        try:
            journal_entry_id = post_journal_entry(conn, body.description, lines)
            conn.commit()
        except UnbalancedEntryError as exc:
            conn.rollback()
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return PostEntryResponse(journal_entry_id=journal_entry_id)


@router.get("/accounts/{account_id}/balance", response_model=BalanceResponse)
def get_balance_endpoint(account_id: int):
    with get_connection() as conn:
        balance_cents = get_account_balance(conn, account_id)

    return BalanceResponse(account_id=account_id, balance_cents=balance_cents)
