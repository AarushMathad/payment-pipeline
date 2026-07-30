
from psycopg.errors import UniqueViolation
from psycopg.types.json import Json
from app.ledger.service import post_journal_entry

class IllegalTransitionError(Exception):
    pass

ALLOWED_TRANSITIONS = {
    "pending": {"authorized", "failed"},
    "authorized": {"captured", "failed"},
    "captured": {"settled", "refunded"},
    "settled": set(),
    "failed": set(),
    "refunded": set()
}

def transition_payment(conn, payment_id: int, new_state: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT state FROM payments WHERE id = %s
            """,
            (payment_id,),
        )
        row = cur.fetchone()
        if row is None:
            raise ValueError(f"Payment {payment_id} not found")
        current_state = row[0]
        allowed = ALLOWED_TRANSITIONS.get(current_state, set())
        if new_state not in allowed:
            raise IllegalTransitionError(f"Invalid transition from {current_state} to {new_state}")
        
        cur.execute(
            """
            UPDATE payments
            SET state = %s, updated_at = NOW()
            WHERE id = %s
            """,
            (new_state, payment_id),
        )

def _cached_charge(conn, idempotency_key: str) -> dict | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT response_body FROM idempotency_records
            WHERE idempotency_key = %s AND operation = 'charge'
            """,
            (idempotency_key,),
        )
        row = cur.fetchone()
        if row is not None:
            return row[0]

        cur.execute(
            """
            SELECT id, amount_cents, state
            FROM payments
            WHERE idempotency_key = %s AND operation = 'charge'
            """,
            (idempotency_key,),
        )
        row = cur.fetchone()
        if row is not None:
            return {"id": row[0], "amount_cents": row[1], "state": row[2]}
    return None


def create_charge(conn, idempotency_key: str, amount_cents: int) -> dict:
    cached = _cached_charge(conn, idempotency_key)
    if cached is not None:
        return cached

    try:
        with conn.cursor() as cur:
            # Step B: create payment pending → authorized
            cur.execute(
                """
                INSERT INTO payments (amount_cents, idempotency_key, state)
                VALUES (%s, %s, 'pending')
                RETURNING id
                """,
                (amount_cents, idempotency_key),
            )
            row = cur.fetchone()
            assert row is not None
            payment_id = row[0]

            cur.execute(
                """
                UPDATE payments
                SET state = 'authorized', updated_at = NOW()
                WHERE id = %s
                """,
                (payment_id,),
            )

            result = {
                "id": payment_id,
                "amount_cents": amount_cents,
                "state": "authorized",
            }

            # Step C: cache response so retries return the same body
            cur.execute(
                """
                INSERT INTO idempotency_records
                    (idempotency_key, operation, response_status, response_body)
                VALUES (%s, 'charge', %s, %s)
                """,
                (idempotency_key, 201, Json(result)),
            )
        return result
    except UniqueViolation:
        # Concurrent duplicate key — winner committed; return their payment.
        conn.rollback()
        cached = _cached_charge(conn, idempotency_key)
        if cached is not None:
            return cached
        raise

def capture_payment(conn, payment_id: int, cash_id: int, revenue_account_id: int):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT amount_cents FROM payments WHERE id = %s
            """,
            (payment_id,),
        )
        row = cur.fetchone()
        assert row is not None
        amount_cents = row[0]

        transition_payment(conn, payment_id, "captured")
        cur.execute(
            """
            SELECT id FROM accounts WHERE id IN (%s, %s) FOR UPDATE
            """,
            (cash_id, revenue_account_id),
        )
        rows = cur.fetchall()
        assert len(rows) == 2

        lines = []
        lines.append({
            "account_id": cash_id,
            "amount_cents": amount_cents,
            "side": "debit",
        })
        lines.append({
            "account_id": revenue_account_id,
            "amount_cents": amount_cents,
            "side": "credit",
        })
        post_journal_entry(conn, f"Capture payment {payment_id}", lines)
