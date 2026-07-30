CREATE TABLE IF NOT EXISTS reconciliation_runs (
    id SERIAL PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    diffs_found INT NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS reconciliation_diffs (
    id SERIAL PRIMARY KEY,
    run_id INT NOT NULL REFERENCES reconciliation_runs(id),
    payment_id BIGINT NOT NULL REFERENCES payments(id),
    diff_type TEXT NOT NULL,
    details JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);