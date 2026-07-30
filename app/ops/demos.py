"""Interactive dashboard demos — each returns a step trace for the UI."""

from __future__ import annotations

import uuid

from app.chaos.scenarios.duplicate_key_load import run_duplicate_key_load
from app.db import get_connection
from app.ledger.service import (
    create_account,
    get_account_balance,
    get_account_id_by_name,
)
from app.mcp_server import (
    get_reconciliation_diffs,
    get_stuck_payments,
)
from app.outbox.service import enqueue, process_next_job
from app.payments.service import create_charge


def _get_or_create_account(conn, name: str) -> int:
    try:
        return get_account_id_by_name(conn, name)
    except ValueError:
        return create_account(conn, name)


def reset_db() -> dict:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "TRUNCATE reconciliation_diffs, reconciliation_runs, outbox, "
                "idempotency_records, payments, ledger_entries, journal_entries, accounts "
                "RESTART IDENTITY CASCADE"
            )
        conn.commit()
    return {
        "demo": "reset",
        "title": "Database reset",
        "summary": "All payments, outbox, ledger, and recon tables cleared.",
        "steps": [
            {
                "phase": "reset",
                "title": "Truncate pipeline tables",
                "detail": "Clean slate for the next demo.",
            }
        ],
    }


def _ensure_accounts(conn) -> tuple[int, int]:
    return _get_or_create_account(conn, "cash"), _get_or_create_account(conn, "revenue")


def _inspect_payment(payment_id: int) -> dict:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, state, amount_cents, idempotency_key
                FROM payments WHERE id = %s
                """,
                (payment_id,),
            )
            prow = cur.fetchone()
            payment = None
            if prow is not None:
                payment = {
                    "id": prow[0],
                    "state": prow[1],
                    "amount_cents": prow[2],
                    "idempotency_key": prow[3],
                }

            cur.execute(
                """
                SELECT id, event_type, status
                FROM outbox
                WHERE payload->>'payment_id' = %s
                ORDER BY id
                """,
                (str(payment_id),),
            )
            outbox = [
                {"id": r[0], "event_type": r[1], "status": r[2]} for r in cur.fetchall()
            ]

            cur.execute(
                """
                SELECT je.id, je.description, le.account_id, a.name, le.amount_cents, le.side
                FROM journal_entries je
                JOIN ledger_entries le ON le.journal_entry_id = je.id
                JOIN accounts a ON a.id = le.account_id
                WHERE je.description = %s
                ORDER BY le.id
                """,
                (f"Capture payment {payment_id}",),
            )
            journal_lines = [
                {
                    "journal_id": r[0],
                    "description": r[1],
                    "account_id": r[2],
                    "account": r[3],
                    "amount_cents": r[4],
                    "side": r[5],
                }
                for r in cur.fetchall()
            ]

            balances = {}
            for name in ("cash", "revenue"):
                try:
                    aid = get_account_id_by_name(conn, name)
                    balances[name] = get_account_balance(conn, aid)
                except ValueError:
                    balances[name] = None

    return {
        "payment": payment,
        "outbox": outbox,
        "journal_lines": journal_lines,
        "balances": balances,
    }


def demo_happy_path(amount_cents: int = 5000) -> dict:
    steps: list[dict] = []
    with get_connection() as conn:
        _ensure_accounts(conn)
        payment = create_charge(conn, f"demo-ok-{uuid.uuid4()}", amount_cents)
        conn.commit()
        payment_id = payment["id"]

    steps.append(
        {
            "phase": "charge",
            "title": "Charge created",
            "detail": f"Payment #{payment_id} authorized for {amount_cents}¢ "
            f"(idempotency key unique).",
            "data": {"payment_id": payment_id, "state": "authorized"},
        }
    )

    with get_connection() as conn:
        outbox_id = enqueue(
            conn,
            "payment.succeeded",
            {"payment_id": payment_id, "amount_cents": amount_cents},
        )
        conn.commit()
    steps.append(
        {
            "phase": "webhook",
            "title": "Webhook → outbox",
            "detail": f"Enqueued payment.succeeded as outbox #{outbox_id} (pending).",
            "data": {"outbox_id": outbox_id, "status": "pending"},
        }
    )

    with get_connection() as conn:
        assert process_next_job(conn) is True
        conn.commit()
    steps.append(
        {
            "phase": "worker",
            "title": "Outbox worker ran",
            "detail": "process_next_job captured the payment and posted the journal.",
        }
    )

    snap = _inspect_payment(payment_id)
    steps.append(
        {
            "phase": "ledger",
            "title": "Journal + ledger",
            "detail": "Double-entry: debit cash, credit revenue (balanced).",
            "data": {
                "journal_lines": snap["journal_lines"],
                "balances": snap["balances"],
            },
        }
    )

    diffs = get_reconciliation_diffs()
    related = [d for d in diffs if d["payment_id"] == payment_id]
    steps.append(
        {
            "phase": "reconciliation",
            "title": "Reconciliation",
            "detail": (
                "No diff for this payment — captured with matching outbox/ledger."
                if not related
                else f"Unexpected diffs: {related}"
            ),
            "data": {"diffs_for_payment": related, "diffs_this_run": len(diffs)},
        }
    )

    return {
        "demo": "happy_path",
        "title": "Happy path (charge → capture → ledger)",
        "summary": f"Payment #{payment_id} captured; ledger balanced; recon clean for it.",
        "payment_id": payment_id,
        "steps": steps,
        "snapshot": snap,
    }


def demo_stuck(amount_cents: int = 5000) -> dict:
    with get_connection() as conn:
        _ensure_accounts(conn)
        payment = create_charge(conn, f"demo-stuck-{uuid.uuid4()}", amount_cents)
        conn.commit()
        payment_id = payment["id"]

    with get_connection() as conn:
        outbox_id = enqueue(
            conn,
            "payment.succeeded",
            {"payment_id": payment_id, "amount_cents": amount_cents},
        )
        conn.commit()

    diffs = get_reconciliation_diffs()
    related = [d for d in diffs if d["payment_id"] == payment_id]
    snap = _inspect_payment(payment_id)

    return {
        "demo": "stuck",
        "title": "Stuck outbox (worker never ran)",
        "summary": f"Payment #{payment_id} authorized with pending outbox — recon should flag it.",
        "payment_id": payment_id,
        "steps": [
            {
                "phase": "charge",
                "title": "Charge authorized",
                "detail": f"Payment #{payment_id} created.",
            },
            {
                "phase": "webhook",
                "title": "Webhook enqueued",
                "detail": f"Outbox #{outbox_id} pending — worker intentionally skipped.",
            },
            {
                "phase": "fault",
                "title": "Fault: pending_outbox",
                "detail": "Authorized + success outbox exists, but not captured / no ledger.",
                "data": snap,
            },
            {
                "phase": "reconciliation",
                "title": "Reconciliation",
                "detail": related[0]["diff_type"] if related else "no diff (unexpected)",
                "data": {"diffs_for_payment": related},
            },
        ],
        "snapshot": snap,
    }


def demo_dropped(amount_cents: int = 5000) -> dict:
    with get_connection() as conn:
        _ensure_accounts(conn)
        payment = create_charge(conn, f"demo-dropped-{uuid.uuid4()}", amount_cents)
        conn.commit()
        payment_id = payment["id"]

    diffs = get_reconciliation_diffs()
    related = [d for d in diffs if d["payment_id"] == payment_id]
    snap = _inspect_payment(payment_id)

    return {
        "demo": "dropped",
        "title": "Dropped webhook (no outbox)",
        "summary": f"Payment #{payment_id} authorized with empty outbox — needs replay_webhook.",
        "payment_id": payment_id,
        "steps": [
            {
                "phase": "charge",
                "title": "Charge authorized",
                "detail": f"Payment #{payment_id} created.",
            },
            {
                "phase": "fault",
                "title": "Fault: missing_webhook",
                "detail": "Processor never delivered payment.succeeded — outbox empty, no ledger.",
                "data": snap,
            },
            {
                "phase": "reconciliation",
                "title": "Reconciliation",
                "detail": related[0]["diff_type"] if related else "no diff (unexpected)",
                "data": {"diffs_for_payment": related},
            },
        ],
        "snapshot": snap,
    }


def demo_duplicate_key(n_requests: int = 40, amount_cents: int = 5000) -> dict:
    steps: list[dict] = []
    key = f"demo-dup-{uuid.uuid4()}"

    with get_connection() as conn:
        _ensure_accounts(conn)
        conn.commit()

    steps.append(
        {
            "phase": "load",
            "title": f"{n_requests} concurrent charges",
            "detail": f"Same Idempotency-Key: {key}",
        }
    )

    load = run_duplicate_key_load(
        n_requests=n_requests,
        amount_cents=amount_cents,
        idempotency_key=key,
    )
    payment_id = load["unique_payment_ids"][0] if load["unique_payment_ids"] else None

    steps.append(
        {
            "phase": "idempotency",
            "title": "Exactly one payment",
            "detail": (
                f"{load['success_responses']} successes → payment_count={load['payment_count']} "
                f"(unique ids={load['unique_payment_ids']})."
            ),
            "data": load,
        }
    )

    if payment_id is None:
        return {
            "demo": "duplicate_key",
            "title": "Duplicate idempotency key",
            "summary": "Load failed — no payment id.",
            "steps": steps,
        }

    with get_connection() as conn:
        outbox_id = enqueue(
            conn,
            "payment.succeeded",
            {"payment_id": payment_id, "amount_cents": amount_cents},
        )
        assert process_next_job(conn) is True
        conn.commit()

    steps.append(
        {
            "phase": "capture",
            "title": "Single capture path",
            "detail": f"Webhook/outbox #{outbox_id} processed once for the one payment.",
        }
    )

    snap = _inspect_payment(payment_id)
    steps.append(
        {
            "phase": "ledger",
            "title": "Journal + ledger",
            "detail": "One journal for one payment despite N charge attempts.",
            "data": {
                "journal_lines": snap["journal_lines"],
                "balances": snap["balances"],
            },
        }
    )

    diffs = get_reconciliation_diffs()
    related = [d for d in diffs if d["payment_id"] == payment_id]
    steps.append(
        {
            "phase": "reconciliation",
            "title": "Reconciliation",
            "detail": (
                "Clean for this payment — idempotency held under concurrency."
                if not related
                else f"Diffs: {related}"
            ),
            "data": {"diffs_for_payment": related},
        }
    )

    return {
        "demo": "duplicate_key",
        "title": "Duplicate idempotency key (load + ledger)",
        "summary": (
            f"{n_requests} concurrent charges → 1 payment #{payment_id} → "
            "captured with one balanced journal."
        ),
        "payment_id": payment_id,
        "steps": steps,
        "snapshot": snap,
        "load": load,
    }


def demo_reconcile() -> dict:
    diffs = get_reconciliation_diffs()
    faults = get_stuck_payments()
    return {
        "demo": "reconcile",
        "title": "Diagnose",
        "summary": f"Found {len(diffs)} diff(s); {len(faults)} authorized fault(s).",
        "steps": [
            {
                "phase": "reconciliation",
                "title": "Diagnosis complete",
                "detail": "Compared authorized payments vs outbox presence (no changes made).",
                "data": {"diffs": diffs, "faults": faults},
            }
        ],
    }
