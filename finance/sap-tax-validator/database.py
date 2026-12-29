"""PostgreSQL connection, small query helper and schema setup."""
import os
import time
from pathlib import Path
from typing import List

import psycopg2
from psycopg2.extras import RealDictCursor


def get_db_connection():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5432")),
        dbname=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
    )


def query(sql: str, params=(), conn=None) -> List[dict]:
    """Run a SELECT and return dicts, on the given connection or on a new one."""
    own = conn is None
    conn = conn or get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, params)
            return [dict(row) for row in cur.fetchall()]
    finally:
        if own:
            conn.close()


def create_schema(attempts: int = 10) -> None:
    """Create missing tables and views. Safe to run at every start, also on an existing database."""
    from sap_tables import ddl

    for attempt in range(attempts):
        try:
            conn = get_db_connection()
            break
        except psycopg2.OperationalError:
            if attempt == attempts - 1:
                raise
            time.sleep(2)
    try:
        with conn, conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(815001)")
            cur.execute(ddl())
            cur.execute((Path(__file__).parent / "db" / "invoice_schema.sql").read_text())
    finally:
        conn.close()
