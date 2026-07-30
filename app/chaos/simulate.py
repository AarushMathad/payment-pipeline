"""
Batch traffic simulator for agent demos.

Creates healthy (captured) payments plus two fault types:
  - stuck: webhook enqueued, worker never ran (pending outbox)
  - dropped: charge authorized, webhook never delivered (no outbox)

Prints a one-shot prompt you can paste to the agent.
"""

from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from app.db import get_connection
from app.ledger.service import create_account, get_account_id_by_name
from app.main import app
from app.outbox.service import process_next_job
from app.payments.service import create_charge


def _get_or_create_account(conn, name: str) -> int:
    try:
        return get_account_id_by_name(conn, name)
    except ValueError:
        return create_account(conn, name)


def reset_db() -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "TRUNCATE reconciliation_diffs, reconciliation_runs, outbox, "
                "idempotency_records, payments, ledger_entries, journal_entries, accounts "
                "RESTART IDENTITY CASCADE"
            )
        conn.commit()


def _create_charge(amount_cents: int, tag: str) -> int:
    with get_connection() as conn:
        _get_or_create_account(conn, "cash")
        _get_or_create_account(conn, "revenue")
        payment = create_charge(conn, f"sim-{tag}-{uuid.uuid4()}", amount_cents)
        conn.commit()
        return payment["id"]


def _post_webhook(client: TestClient, payment_id: int, amount_cents: int) -> None:
    client.post(
        "/webhooks/processor",
        json={
            "payment_id": payment_id,
            "event_type": "payment.succeeded",
            "amount_cents": amount_cents,
        },
    )


def run_simulation(
    *,
    ok: int = 5,
    stuck: int = 2,
    dropped: int = 2,
    amount_cents: int = 5000,
    do_reset: bool = True,
) -> dict:
    if do_reset:
        reset_db()

    client = TestClient(app)
    ok_ids: list[int] = []
    stuck_ids: list[int] = []
    dropped_ids: list[int] = []

    # Healthy: webhook + worker
    for _ in range(ok):
        payment_id = _create_charge(amount_cents, "ok")
        _post_webhook(client, payment_id, amount_cents)
        with get_connection() as conn:
            assert process_next_job(conn) is True
            conn.commit()
        ok_ids.append(payment_id)

    # Stuck worker: webhook enqueued, no worker
    for _ in range(stuck):
        payment_id = _create_charge(amount_cents, "stuck")
        _post_webhook(client, payment_id, amount_cents)
        stuck_ids.append(payment_id)

    # Dropped webhook: authorized only, no outbox
    for _ in range(dropped):
        dropped_ids.append(_create_charge(amount_cents, "dropped"))

    return {
        "ok_count": len(ok_ids),
        "stuck_count": len(stuck_ids),
        "dropped_count": len(dropped_ids),
        "ok_payment_ids": ok_ids,
        "stuck_payment_ids": stuck_ids,
        "dropped_payment_ids": dropped_ids,
        "amount_cents": amount_cents,
    }


def agent_prompt(summary: dict) -> str:
    return (
        "You are the payment-pipeline SRE. Use only the payment-pipeline MCP tools.\n"
        f"A batch simulation just ran: {summary['ok_count']} ok, "
        f"{summary['stuck_count']} stuck (pending outbox), "
        f"{summary['dropped_count']} dropped webhook (no outbox).\n\n"
        "1. Diagnose: health, stuck payments (note the fault field), recon diffs.\n"
        "2. For each fault, explain root cause (state + outbox + ledger).\n"
        "3. Remediate by fault type:\n"
        "   - pending_outbox → process_outbox_job\n"
        "   - missing_webhook → replay_webhook(payment_id), then process_outbox_job\n"
        "4. Verify: health ok, no authorized faults, no open diffs; "
        "spot-check one of each fault type if both occurred.\n"
        "5. End with an owner report: faults found, fixes applied, outcome."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Simulate mixed payment traffic")
    parser.add_argument("--ok", type=int, default=5, help="healthy captured payments")
    parser.add_argument(
        "--stuck", type=int, default=2, help="authorized + pending outbox"
    )
    parser.add_argument(
        "--dropped", type=int, default=2, help="authorized, no webhook/outbox"
    )
    parser.add_argument("--amount", type=int, default=5000, help="amount_cents per charge")
    parser.add_argument("--no-reset", action="store_true", help="do not truncate tables first")
    args = parser.parse_args()

    summary = run_simulation(
        ok=args.ok,
        stuck=args.stuck,
        dropped=args.dropped,
        amount_cents=args.amount,
        do_reset=not args.no_reset,
    )

    out = Path("experiments/simulation.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2) + "\n")

    print(json.dumps(summary, indent=2))
    print("\n--- paste this to the agent ---\n")
    print(agent_prompt(summary))


if __name__ == "__main__":
    main()
