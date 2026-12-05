"""
MySQL access. One short-lived connection per unit of work:

    with get_db() as cur:
        cur.execute("SELECT ...", params)

The transaction is committed when the block exits normally and rolled back
if it raises.
"""

from contextlib import contextmanager
from typing import Iterator

import pymysql
from pymysql.cursors import DictCursor

from app.config import settings


def connect() -> pymysql.connections.Connection:
    return pymysql.connect(
        host=settings.db_host,
        port=settings.db_port,
        user=settings.db_user,
        password=settings.db_password,
        database=settings.db_name,
        charset="utf8mb4",
        cursorclass=DictCursor,
        connect_timeout=settings.db_connect_timeout,
        autocommit=False,
    )


@contextmanager
def get_db() -> Iterator[DictCursor]:
    conn = connect()
    try:
        with conn.cursor() as cur:
            yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
