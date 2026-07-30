class UnbalancedEntryError(Exception):
    pass


def create_account(conn, name: str) -> int:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO accounts (name) VALUES (%s) RETURNING id",
            (name,),
        )
        row = cur.fetchone()
        assert row is not None
        return row[0]


def post_journal_entry(conn, description: str, lines: list[dict]) -> int:
    debits = sum(line["amount_cents"] for line in lines if line["side"] == "debit")
    credits = sum(line["amount_cents"] for line in lines if line["side"] == "credit")

    if debits != credits:
        raise UnbalancedEntryError("debits must equal credits")

    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO journal_entries (description) VALUES (%s) RETURNING id",
            (description,),
        )
        row = cur.fetchone()
        assert row is not None
        journal_entry_id = row[0]

        for line in lines:
            cur.execute(
                """
                INSERT INTO ledger_entries
                    (journal_entry_id, account_id, amount_cents, side)
                VALUES (%s, %s, %s, %s)
                """,
                (
                    journal_entry_id,
                    line["account_id"],
                    line["amount_cents"],
                    line["side"],
                ),
            )

    return journal_entry_id


def get_account_balance(conn, account_id: int) -> int:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT COALESCE(
                SUM(
                    CASE WHEN side = 'debit' THEN amount_cents ELSE -amount_cents END
                ),
                0
            )
            FROM ledger_entries
            WHERE account_id = %s
            """,
            (account_id,),
        )
        row = cur.fetchone()
        assert row is not None
        return row[0]

def get_account_id_by_name(conn, name: str):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM accounts WHERE name = %s",
            (name,),
        )
        row = cur.fetchone()
        if row is None:
            raise ValueError(f"Account {name} not found")
        return row[0]