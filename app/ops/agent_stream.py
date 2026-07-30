"""Stream live agent-style thoughts while diagnosing and fixing faults."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any

from app.mcp_server import (
    explain_payment,
    get_reconciliation_diffs,
    get_stuck_payments,
    get_system_health,
    process_outbox_job,
    replay_webhook,
)


def _event(kind: str, **payload: Any) -> str:
    body = {"kind": kind, **payload}
    return f"event: {kind}\ndata: {json.dumps(body)}\n\n"


def _pause(seconds: float = 0.35) -> None:
    time.sleep(seconds)


def iter_fix_stream() -> Iterator[str]:
    """
    Tool-backed SRE loop with narrated thoughts (SSE).

    This is not Cursor chat chain-of-thought — it runs in your app and streams
    the same MCP-style tools' diagnose → remediate → verify steps to the UI.
    """
    yield _event(
        "thought",
        text="Starting pipeline SRE pass. I'll check health, list faults, "
        "then remediate by type (pending_outbox vs missing_webhook).",
    )
    _pause()

    health = get_system_health()
    yield _event(
        "action",
        tool="get_system_health",
        text="Calling get_system_health()",
    )
    yield _event("observation", tool="get_system_health", data=health)
    yield _event(
        "thought",
        text=(
            f"Status is {health['status']}: "
            f"{health['authorized_faults']} authorized fault(s), "
            f"{health['pending_outbox']} pending outbox, "
            f"{health['missing_webhook']} missing webhook(s)."
        ),
    )
    _pause()

    if health["authorized_faults"] == 0 and health["pending_outbox"] == 0:
        yield _event(
            "thought",
            text="Nothing to fix — system looks healthy. Ending run.",
        )
        yield _event(
            "done",
            summary="No faults found. Health is ok.",
            fixed=0,
        )
        return

    yield _event(
        "action",
        tool="get_stuck_payments",
        text="Calling get_stuck_payments()",
    )
    faults = get_stuck_payments()
    yield _event("observation", tool="get_stuck_payments", data=faults)
    yield _event(
        "thought",
        text="Fault inventory: "
        + (
            ", ".join(f"#{f['id']}={f['fault']}" for f in faults)
            if faults
            else "(none)"
        ),
    )
    _pause()

    yield _event(
        "action",
        tool="get_reconciliation_diffs",
        text="Running reconciliation for confirmation",
    )
    diffs = get_reconciliation_diffs()
    yield _event("observation", tool="get_reconciliation_diffs", data=diffs)
    if diffs:
        types = ", ".join(f"#{d['payment_id']}:{d['diff_type']}" for d in diffs)
        yield _event("thought", text=f"Recon diffs this run: {types}")
    else:
        yield _event(
            "thought",
            text="Recon returned no diffs (faults may still be in authorized list).",
        )
    _pause()

    # Spot-check one of each fault type
    seen: set[str] = set()
    for f in faults:
        if f["fault"] in seen:
            continue
        seen.add(f["fault"])
        pid = f["id"]
        yield _event(
            "thought",
            text=f"Inspecting example fault #{pid} ({f['fault']}) via explain_payment.",
        )
        yield _event(
            "action",
            tool="explain_payment",
            text=f"explain_payment({pid})",
        )
        trace = explain_payment(pid)
        yield _event("observation", tool="explain_payment", data=trace)
        outbox = trace.get("outbox_events") or []
        ledger = trace.get("ledger_entries") or []
        if f["fault"] == "pending_outbox":
            yield _event(
                "thought",
                text=(
                    f"#{pid} is authorized with {len(outbox)} outbox event(s) "
                    f"and {len(ledger)} ledger line(s). Root cause: worker didn't "
                    f"drain payment.succeeded — fix with process_outbox_job."
                ),
            )
        else:
            yield _event(
                "thought",
                text=(
                    f"#{pid} is authorized with empty outbox / no ledger. "
                    f"Root cause: dropped webhook — replay_webhook then process_outbox_job."
                ),
            )
        _pause()

    fixed = 0
    for f in faults:
        pid = f["id"]
        if f["fault"] == "missing_webhook":
            yield _event(
                "thought",
                text=f"Remediating #{pid}: replay webhook to enqueue payment.succeeded.",
            )
            yield _event(
                "action",
                tool="replay_webhook",
                text=f"replay_webhook({pid})",
            )
            replay = replay_webhook(pid)
            yield _event("observation", tool="replay_webhook", data=replay)
            _pause(0.25)

        yield _event(
            "thought",
            text=f"Processing outbox so #{pid} can capture and post ledger lines.",
        )
        yield _event(
            "action",
            tool="process_outbox_job",
            text="process_outbox_job()",
        )
        result = process_outbox_job()
        yield _event("observation", tool="process_outbox_job", data=result)
        if result.get("processed"):
            fixed += 1
        _pause(0.25)

    # Drain any leftovers
    while True:
        result = process_outbox_job()
        if not result.get("processed"):
            break
        fixed += 1
        yield _event(
            "action",
            tool="process_outbox_job",
            text="process_outbox_job() (drain)",
        )
        yield _event("observation", tool="process_outbox_job", data=result)

    yield _event(
        "thought",
        text="Verifying health and open diffs after remediation.",
    )
    health_after = get_system_health()
    diffs_after = get_reconciliation_diffs()
    faults_after = get_stuck_payments()
    yield _event("observation", tool="get_system_health", data=health_after)
    yield _event("observation", tool="get_stuck_payments", data=faults_after)
    yield _event("observation", tool="get_reconciliation_diffs", data=diffs_after)

    ok = (
        health_after["status"] == "ok"
        and health_after["authorized_faults"] == 0
        and len(diffs_after) == 0
    )
    summary = (
        f"Recovery {'succeeded' if ok else 'incomplete'}: "
        f"processed ~{fixed} outbox job(s); "
        f"health={health_after['status']}; "
        f"remaining faults={health_after['authorized_faults']}; "
        f"open diffs={len(diffs_after)}."
    )
    yield _event("thought", text=summary)
    yield _event(
        "done",
        summary=summary,
        fixed=fixed,
        success=ok,
        health=health_after,
    )
