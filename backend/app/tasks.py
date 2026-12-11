"""Background jobs. Run by `rq worker`; `python -m app.tasks` is the scheduler that enqueues them."""
import time

import redis
from rq import Queue

from . import db, webhooks
from .config import settings


def deliver_webhooks():
    webhooks.deliver_due()


def apply_retention():
    """Erase financial payloads of finished transactions older than each organisation's setting."""
    with db.tx(system=True) as conn:
        conn.execute("UPDATE transactions t SET payload = NULL FROM organisations o WHERE o.id = t.org_id "
                     "AND t.payload IS NOT NULL AND t.status IN ('succeeded','cancelled','failed') "
                     "AND t.updated_at < now() - make_interval(days => o.retention_days)")
        conn.execute("UPDATE connector_jobs j SET data = '{}' FROM organisations o WHERE o.id = j.org_id "
                     "AND j.status IN ('done','failed') "
                     "AND j.created_at < now() - make_interval(days => o.retention_days)")
        conn.execute("DELETE FROM webhook_deliveries WHERE status <> 'pending' "
                     "AND created_at < now() - interval '30 days'")
        conn.execute("DELETE FROM pairing_codes WHERE expires_at < now() - interval '1 day'")


def schedule_forever():
    queue = Queue(connection=redis.Redis.from_url(settings.valkey_url))
    last_retention = 0.0
    while True:
        # Do not pile up work while the worker is down. Functions are named by path because
        # this module runs as __main__ here.
        if len(queue) < 5:
            queue.enqueue("app.tasks.deliver_webhooks", result_ttl=0, failure_ttl=3600)
            if time.time() - last_retention > 3600:
                queue.enqueue("app.tasks.apply_retention", result_ttl=0, failure_ttl=3600)
                last_retention = time.time()
        time.sleep(10)


if __name__ == "__main__":
    schedule_forever()
