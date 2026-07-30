import psycopg
from app.ledger.service import get_account_balance

def check_payment_captured(conn, payment_id: int) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT state FROM payments WHERE id = %s
            """,
            (payment_id,),
        )
        row = cur.fetchone()
        assert row is not None
        return row[0] == "captured"

def check_ledger_for_amount(conn, cash_id: int, revenue_id: int, amount_cents: int) -> bool:
    with conn.cursor() as cur:
        cash_balance = get_account_balance(conn, cash_id)
        revenue_balance = get_account_balance(conn, revenue_id)
        return cash_balance == amount_cents and revenue_balance == -amount_cents

def check_no_open_diff(conn, payment_id: int) -> bool:
    from app.reconciliation.service import run_reconciliation

    run_id = run_reconciliation(conn)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT COUNT(*) FROM reconciliation_diffs
            WHERE run_id = %s AND payment_id = %s
            """,
            (run_id, payment_id),
        )
        row = cur.fetchone()
        assert row is not None
        return row[0] == 0

