"""Operator commands. Usage: python -m app.cli make-admin you@example.com"""
import os
import sys

import psycopg


def make_admin(email: str):
    with psycopg.connect(os.environ["MIGRATE_DATABASE_URL"]) as conn:
        user = conn.execute("SELECT id FROM auth.users WHERE lower(email) = lower(%s)", (email,)).fetchone()
        if not user:
            sys.exit("No such user. Register on the website first.")
        conn.execute("INSERT INTO tally.platform_admins (user_id, email) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                     (user[0], email.lower()))
        conn.execute("INSERT INTO tally.audit_logs (actor_type, actor_id, action, target) "
                     "VALUES ('operator','cli','admin.granted',%s)", (str(user[0]),))
    print("Platform admin granted.")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "make-admin":
        make_admin(sys.argv[2])
    else:
        sys.exit(__doc__)
