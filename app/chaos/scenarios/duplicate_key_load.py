"""Concurrent duplicate idempotency-key load proof."""

from __future__ import annotations

import argparse
import threading
import uuid
from pathlib import Path

from app.chaos.metrics import Metrics
from app.db import get_connection
from app.payments.service import create_charge


def run_duplicate_key_load(
    *,
    n_requests: int = 100,
    amount_cents: int = 5000,
    idempotency_key: str | None = None,
) -> dict:
    key = idempotency_key or f"load-dup-{uuid.uuid4()}"
    payment_ids: list[int] = []
    errors: list[str] = []
    lock = threading.Lock()

    def one() -> None:
        try:
            with get_connection() as conn:
                result = create_charge(conn, key, amount_cents)
                conn.commit()
            with lock:
                payment_ids.append(result["id"])
        except Exception as exc:  # noqa: BLE001 — collect for report
            with lock:
                errors.append(f"{type(exc).__name__}: {exc}")

    threads = [threading.Thread(target=one) for _ in range(n_requests)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT COUNT(*) FROM payments
                WHERE idempotency_key = %s AND operation = 'charge'
                """,
                (key,),
            )
            row = cur.fetchone()
            assert row is not None
            payment_count = row[0]

    unique_ids = sorted(set(payment_ids))
    return {
        "idempotency_key": key,
        "n_requests": n_requests,
        "success_responses": len(payment_ids),
        "errors": len(errors),
        "error_samples": errors[:5],
        "unique_payment_ids": unique_ids,
        "payment_count": payment_count,
        "exactly_one_payment": payment_count == 1 and len(unique_ids) == 1,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Duplicate idempotency-key load test")
    parser.add_argument("--n", type=int, default=100, help="concurrent charge attempts")
    parser.add_argument("--amount", type=int, default=5000)
    args = parser.parse_args()

    metrics = Metrics(scenario="duplicate_key_load", mode="load")
    metrics.begin("load")
    result = run_duplicate_key_load(n_requests=args.n, amount_cents=args.amount)
    metrics.step()
    metrics.end("load")

    metrics.invariants["exactly_one_payment"] = result["exactly_one_payment"]
    metrics.invariants["no_errors"] = result["errors"] == 0
    metrics.invariants["all_same_id"] = len(result["unique_payment_ids"]) == 1
    metrics.success = all(metrics.invariants.values())

    out = Path("experiments/results.jsonl")
    metrics.write(out)
    print(result)
    print(metrics.report())


if __name__ == "__main__":
    main()
