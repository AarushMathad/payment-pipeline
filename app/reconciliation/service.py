from psycopg.types.json import Json


def run_reconciliation(conn) -> int:
    with conn.cursor() as cur:
        # 1. Start a run
        cur.execute(
            """
            INSERT INTO reconciliation_runs (started_at)
            VALUES (NOW())
            RETURNING id
            """
        )
        row = cur.fetchone()
        assert row is not None
        run_id = row[0]

        diffs: list[tuple[int, str, str, int]] = []

        # 2a. Stuck worker: authorized + success outbox exists
        cur.execute(
            """
            SELECT p.id, p.state, p.amount_cents
            FROM payments p
            WHERE p.state = 'authorized'
              AND EXISTS (
                  SELECT 1
                  FROM outbox o
                  WHERE o.event_type = 'payment.succeeded'
                    AND o.payload->>'payment_id' = p.id::text
              )
            """
        )
        for payment_id, state, amount_cents in cur.fetchall():
            diffs.append(
                (payment_id, "authorized_with_success_outbox", state, amount_cents)
            )

        # 2b. Dropped webhook: authorized + no success outbox
        cur.execute(
            """
            SELECT p.id, p.state, p.amount_cents
            FROM payments p
            WHERE p.state = 'authorized'
              AND NOT EXISTS (
                  SELECT 1
                  FROM outbox o
                  WHERE o.event_type = 'payment.succeeded'
                    AND o.payload->>'payment_id' = p.id::text
              )
            """
        )
        for payment_id, state, amount_cents in cur.fetchall():
            diffs.append(
                (payment_id, "authorized_without_success_outbox", state, amount_cents)
            )

        # 3. Write one diff per finding
        for payment_id, diff_type, state, amount_cents in diffs:
            cur.execute(
                """
                INSERT INTO reconciliation_diffs
                    (run_id, payment_id, diff_type, details)
                VALUES (%s, %s, %s, %s)
                """,
                (
                    run_id,
                    payment_id,
                    diff_type,
                    Json({"state": state, "amount_cents": amount_cents}),
                ),
            )

        # 4. Finish the run
        cur.execute(
            """
            UPDATE reconciliation_runs
            SET finished_at = NOW(), diffs_found = %s
            WHERE id = %s
            """,
            (len(diffs), run_id),
        )

    return run_id
