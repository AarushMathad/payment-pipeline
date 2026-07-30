from psycopg.types.json import Json
from app.ledger.service import get_account_id_by_name
from app.payments.service import capture_payment
from app.payments.service import IllegalTransitionError

def enqueue(conn, event_type: str, payload: dict) -> int:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO outbox (event_type, payload, status)
            VALUES (%s, %s, 'pending')
            RETURNING id
            """,
            (event_type, Json(payload)),
        )
        row = cur.fetchone()
        assert row is not None
        return row[0]

def process_next_job(conn) -> bool:
    """
    claim a pending outbox row and process it.
    True: job was processed, False: job queue was empty
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, event_type, payload
            FROM outbox
            WHERE status = 'pending'
            ORDER BY id
            FOR UPDATE SKIP LOCKED
            LIMIT 1
            """,
        )
        row = cur.fetchone()
        if row is None:
            return False

        job_id, event_type, payload = row[0], row[1], row[2]

        if event_type == "payment.succeeded":
            payment_id = payload["payment_id"]
            cash_id = get_account_id_by_name(conn, "cash")
            revenue_id = get_account_id_by_name(conn, "revenue")
            try:
                capture_payment(conn, payment_id, cash_id, revenue_id)
            except IllegalTransitionError:
                pass

        cur.execute(
            """
            UPDATE outbox
            SET status = 'done', processed_at = NOW()
            WHERE id = %s
            """,
            (job_id,),
        )
        return True
