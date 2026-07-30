import os
from contextlib import contextmanager
from pathlib import Path
from typing import LiteralString, cast

import psycopg

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://payment:payment@localhost:5432/payment",
)

SCHEMA_PATHS = [
    Path(__file__).parent / "ledger" / "schema.sql",
    Path(__file__).parent / "payments" / "schema.sql",
    Path(__file__).parent / "outbox" / "schema.sql",
    Path(__file__).parent / "reconciliation" / "schema.sql",
]


@contextmanager
def get_connection():
    with psycopg.connect(DATABASE_URL) as conn:
        yield conn


def init_schema() -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            for path in SCHEMA_PATHS:
                # Schema files are trusted local SQL; read_text() is typed as str,
                # but execute() expects LiteralString/Query for SQL injection safety.
                sql = cast(LiteralString, path.read_text())
                cur.execute(sql)
        conn.commit()
