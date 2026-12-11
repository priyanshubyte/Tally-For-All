"""Outbound webhook delivery with SSRF protection and HMAC signatures."""
import hashlib
import hmac
import http.client
import ipaddress
import json
import socket
import ssl
import time
from urllib.parse import urlsplit

from . import db
from .config import settings


def resolve_public(url: str) -> tuple[str, str, int, str, str]:
    """Validate a webhook URL and return (scheme, host, port, ip, path). Raises ValueError."""
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname or parts.username:
        raise ValueError("Webhook URL must be a plain https:// address")
    if parts.scheme != "https" and not settings.allow_private_webhooks:
        raise ValueError("Webhook URL must use https")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        addresses = {a[4][0] for a in socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)}
    except OSError:
        raise ValueError("Webhook host cannot be resolved")
    if not settings.allow_private_webhooks:
        if any(not ipaddress.ip_address(a).is_global for a in addresses):
            raise ValueError("Webhook URL must point to a public internet address")
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return parts.scheme, parts.hostname, port, sorted(addresses)[0], path


def sign(secret: str, timestamp: str, body: bytes) -> str:
    return hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()


def post(url: str, secret: str, body: bytes) -> int:
    scheme, host, port, ip, path = resolve_public(url)
    # Connect to the address that was just checked, so DNS cannot be switched underneath us.
    raw = socket.create_connection((ip, port), timeout=10)
    if scheme == "https":
        raw = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
    conn = http.client.HTTPConnection(host, port, timeout=10)
    conn.sock = raw
    try:
        ts = str(int(time.time()))
        conn.request("POST", path, body, {"Content-Type": "application/json", "X-UniMisk-Timestamp": ts,
                                          "X-UniMisk-Signature": sign(secret, ts, body)})
        return conn.getresponse().status  # redirects are not followed
    finally:
        conn.close()


def deliver_due(limit: int = 50) -> int:
    with db.tx(system=True) as conn:
        due = db.many(conn, "SELECT d.id, d.event, d.body, d.attempts, w.url, w.secret "
                            "FROM webhook_deliveries d JOIN webhooks w ON w.id = d.webhook_id "
                            "WHERE d.status = 'pending' AND d.next_at <= now() AND w.active "
                            "ORDER BY d.next_at LIMIT %s FOR UPDATE OF d SKIP LOCKED", (limit,))
        # Push next_at forward so a slow endpoint is not picked up twice.
        for d in due:
            conn.execute("UPDATE webhook_deliveries SET next_at = now() + interval '2 minutes' WHERE id = %s",
                         (d["id"],))
    for d in due:
        body = json.dumps({"id": str(d["id"]), "event": d["event"], "data": d["body"]}).encode()
        try:
            status = post(d["url"], d["secret"], body)
            error = None if 200 <= status < 300 else f"HTTP {status}"
        except (OSError, ValueError, http.client.HTTPException) as e:
            error = str(e)[:300]
        attempts = d["attempts"] + 1
        state = "delivered" if error is None else ("failed" if attempts >= 8 else "pending")
        with db.tx(system=True) as conn:
            conn.execute("UPDATE webhook_deliveries SET status = %s, attempts = %s, last_error = %s, "
                         "next_at = now() + make_interval(secs => %s) WHERE id = %s",
                         (state, attempts, error, min(3600, 30 * 2 ** attempts), d["id"]))
    return len(due)
