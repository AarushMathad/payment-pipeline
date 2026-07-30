import argparse
from pathlib import Path

from app.chaos.metrics import Metrics
from app.chaos.playbooks.mcp_scripted import run_mcp_scripted
from app.chaos.playbooks.runbook import run_runbook
from app.chaos.scenarios.webhook_stuck import inject_webhook_stuck
from app.db import get_connection


def reset_db() -> None:
    """Clean slate so ledger balances match this run only."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "TRUNCATE reconciliation_diffs, reconciliation_runs, outbox, "
                "idempotency_records, payments, ledger_entries, journal_entries, accounts "
                "RESTART IDENTITY CASCADE"
            )
        conn.commit()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mode",
        choices=("runbook", "mcp_scripted"),
        default="runbook",
    )
    args = parser.parse_args()

    reset_db()

    metrics = Metrics(scenario="webhook_stuck", mode=args.mode)

    metrics.begin("inject")
    ctx = inject_webhook_stuck()
    metrics.step()
    metrics.end("inject")

    if args.mode == "runbook":
        run_runbook(ctx, metrics)
    else:
        run_mcp_scripted(ctx, metrics)

    out = Path("experiments/results.jsonl")
    metrics.write(out)
    print(metrics.report())


if __name__ == "__main__":
    main()
