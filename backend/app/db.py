"""PostgreSQL access. Every query runs inside a transaction that carries either a
tenant id (RLS limits rows to it) or the explicit system flag."""
import atexit
from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import settings

_pool: ConnectionPool | None = None


def pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(settings.database_url, min_size=1, max_size=10,
                               kwargs={"row_factory": dict_row}, open=True)
        atexit.register(_pool.close)
    return _pool


@contextmanager
def tx(org_id=None, system: bool = False):
    """Yield a connection in one transaction. With neither argument, RLS hides all tenant rows."""
    with pool().connection() as conn, conn.transaction():
        conn.execute("SELECT set_config('app.org_id', %s, true), set_config('app.system', %s, true)",
                     (str(org_id) if org_id else "", "on" if system else ""))
        yield conn


def one(conn, sql: str, params=()):
    return conn.execute(sql, params).fetchone()


def many(conn, sql: str, params=()):
    return conn.execute(sql, params).fetchall()
