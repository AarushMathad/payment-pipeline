# Payment Pipeline

Local payments system with a double-entry ledger, transactional outbox, reconciliation, and an MCP-based pipeline SRE agent.

Built to show how an agent can **diagnose mixed faults** (stuck outbox vs dropped webhook), **remediate through bounded tools**, and **stream an auditable incident trail** — alongside deterministic chaos playbooks for correctness proofs.

## Architecture (short)

```
Charge → (mock) processor webhook → outbox job → worker capture → ledger
                                      ↑
                         recon / agent diagnose & fix
```

| Piece | Role |
|-------|------|
| **Payments** | Idempotent charges + state machine (`authorized` → `captured`) |
| **Outbox** | Durable “finish this later” queue so webhooks don’t capture inline |
| **Ledger** | Balanced journal entries (debit cash / credit revenue) |
| **Reconciliation** | Flags authorized payments missing capture progress |
| **MCP tools** | Health, stuck list, explain, replay webhook, process outbox |
| **Dashboard** | Ops UI + live agent SSE stream at `/dashboard` |

## Stack

- Python 3.12+, FastAPI, Uvicorn
- PostgreSQL 16 (Docker Compose)
- MCP (`mcp` Python SDK) for Cursor Agent tools
- pytest

## Quick start

### 1. Clone & install

```bash
git clone <your-repo-url> payment-pipeline
cd payment-pipeline
python3 -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Start Postgres

```bash
docker compose up -d
```

Local defaults (dev only): user / password / db = `payment`, port `5432`.  
Override with `DATABASE_URL` if needed.

### 3. Run tests

```bash
pytest -v
```

### 4. Run the API + dashboard

```bash
uvicorn app.main:app --reload
```

| URL | Purpose |
|-----|---------|
| http://127.0.0.1:8000/dashboard | Ops UI (demos, diagnose, live agent) |
| http://127.0.0.1:8000/health | Liveness |
| http://127.0.0.1:8000/docs | OpenAPI |

**Suggested UI path:** Stuck outbox + Dropped webhook → **Diagnose** → **Live agent fix**.

### 5. Cursor MCP (optional)

```bash
cp .cursor/mcp.json.example .cursor/mcp.json
```

Point `command` at your venv Python if needed, reload the Cursor window, and enable the server. Tools: `get_system_health`, `get_stuck_payments`, `get_reconciliation_diffs`, `explain_payment`, `replay_webhook`, `process_outbox_job`.

## Chaos / metrics

```bash
# Deterministic runbook vs MCP tool playbook (same webhook_stuck scenario)
python -m app.chaos.runner --mode runbook
python -m app.chaos.runner --mode mcp_scripted

# Concurrent duplicate idempotency key → exactly one payment
python -m app.chaos.scenarios.duplicate_key_load --n 100

# Batch sim (ok + stuck + dropped) for agent demos
python -m app.chaos.simulate --ok 3 --stuck 2 --dropped 2
```

Results append to `experiments/results.jsonl` (gitignored).

## Project layout

```
app/
  payments/          # charge, capture, idempotency
  ledger/            # accounts, journals, balances
  outbox/            # enqueue + process_next_job
  webhooks/          # processor callback → outbox
  reconciliation/    # diff detection
  mcp_server.py      # MCP tool surface
  ops/               # dashboard, demos, live agent SSE
  chaos/             # inject, playbooks, load tests
mock_processor/      # optional webhook simulator
tests/
run_mcp.py           # Cursor MCP entrypoint
```

## Design note: agent vs runbook

Deterministic playbooks prove recovery is **correct and measurable**.  
The agent layer is for **mixed faults**: read health + traces + recon, choose replay vs process-outbox, and expose a transparent owner trail — without free-form SQL against the ledger.

## License

MIT (or your choice) — add a `LICENSE` file when you publish.
