"""Apply SQL migrations once each, and keep the application role's password in step with the environment."""
import os
import pathlib

import psycopg
from psycopg import sql

DIR = pathlib.Path(__file__).resolve().parent.parent / "migrations"


def main():
    with psycopg.connect(os.environ["MIGRATE_DATABASE_URL"], autocommit=True) as conn:
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(727274)")
            exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = 'tally_app'").fetchone()
            verb = "ALTER" if exists else "CREATE"
            conn.execute(sql.SQL(verb + " ROLE tally_app LOGIN PASSWORD {}").format(
                sql.Literal(os.environ["APP_DB_PASSWORD"])))
            conn.execute("ALTER ROLE tally_app SET search_path = tally")
            conn.execute("CREATE TABLE IF NOT EXISTS public.tally_migrations "
                         "(name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())")
            conn.execute("ALTER TABLE public.tally_migrations ENABLE ROW LEVEL SECURITY")
            done = {r[0] for r in conn.execute("SELECT name FROM public.tally_migrations")}
            for path in sorted(DIR.glob("*.sql")):
                if path.name not in done:
                    conn.execute(path.read_text(encoding="utf-8"))
                    conn.execute("INSERT INTO public.tally_migrations (name) VALUES (%s)", (path.name,))
                    print("applied", path.name)


if __name__ == "__main__":
    main()
