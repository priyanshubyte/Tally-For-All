"""Shared helpers: tokens, audit trail, rate limiting, authentication dependencies."""
import hashlib
import json
import secrets
import time
from dataclasses import dataclass

import jwt
import redis
from fastapi import Depends, Header, HTTPException, Request

from . import db
from .config import settings

_valkey = redis.Redis.from_url(settings.valkey_url, socket_timeout=2)


def new_token(prefix: str) -> str:
    return f"{prefix}_{secrets.token_urlsafe(32)}"


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def audit(conn, org_id, actor_type: str, actor_id, action: str, target=None, **detail):
    conn.execute(
        "INSERT INTO audit_logs (org_id, actor_type, actor_id, action, target, detail) "
        "VALUES (%s,%s,%s,%s,%s,%s)",
        (org_id, actor_type, str(actor_id), action, None if target is None else str(target),
         json.dumps(detail, default=str)))


def rate_limit(bucket: str, limit: int | None = None):
    """Fixed one-minute window. Fails closed if Valkey is unavailable."""
    limit = limit or settings.rate_limit_per_minute
    key = f"rl:{bucket}:{int(time.time() // 60)}"
    try:
        pipe = _valkey.pipeline()
        pipe.incr(key)
        pipe.expire(key, 90)
        count = pipe.execute()[0]
    except redis.RedisError:
        raise HTTPException(503, "Rate limiter unavailable, please retry shortly")
    if count > limit:
        raise HTTPException(429, "Too many requests, please slow down")


def client_ip(request: Request) -> str:
    # nginx is the only ingress and overwrites X-Real-IP.
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "?")


def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Sign in required")
    return authorization[7:].strip()


# --- Dashboard users (Supabase Auth JWT) --------------------------------------
@dataclass
class User:
    id: str
    email: str


def current_user(authorization: str | None = Header(None)) -> User:
    try:
        claims = jwt.decode(_bearer(authorization), settings.jwt_secret, algorithms=["HS256"],
                            audience="authenticated", options={"require": ["exp", "sub"]})
    except jwt.PyJWTError:
        raise HTTPException(401, "Your session has expired, please sign in again")
    rate_limit(f"user:{claims['sub']}")
    return User(claims["sub"], (claims.get("email") or "").lower())


@dataclass
class Member:
    org_id: str
    user: User
    role: str


# Permissions per role.
PERMISSIONS = {
    "owner": {"read", "manage", "accounting", "develop", "team", "billing"},
    "admin": {"read", "manage", "accounting", "develop", "team"},
    "accountant": {"read", "accounting"},
    "developer": {"read", "develop"},
    "viewer": {"read"},
}


def require(permission: str):
    def dependency(x_org_id: str = Header(...), user: User = Depends(current_user)) -> Member:
        with db.tx(system=True) as conn:
            row = db.one(conn,
                         "SELECT m.role, o.status FROM memberships m JOIN organisations o ON o.id = m.org_id "
                         "WHERE m.org_id::text = %s AND m.user_id::text = %s", (x_org_id, user.id))
        if not row:
            raise HTTPException(404, "Organisation not found")
        if row["status"] != "active" and permission != "read":
            raise HTTPException(403, "This organisation is suspended")
        if permission not in PERMISSIONS[row["role"]]:
            raise HTTPException(403, f"Your role ({row['role']}) does not allow this action")
        return Member(x_org_id, user, row["role"])
    return dependency


def platform_admin(request: Request, user: User = Depends(current_user)) -> User:
    with db.tx(system=True) as conn:
        if not db.one(conn, "SELECT 1 FROM platform_admins WHERE user_id::text = %s", (user.id,)):
            audit(conn, None, "user", user.id, "admin.denied", request.url.path)
            allowed = False
        else:
            # Every admin request is recorded, reads included.
            audit(conn, None, "platform_admin", user.id, "admin.access",
                  f"{request.method} {request.url.path}", ip=client_ip(request))
            allowed = True
    if not allowed:
        raise HTTPException(404, "Not found")
    return user


# --- API keys -----------------------------------------------------------------
@dataclass
class ApiClient:
    org_id: str
    key_id: str
    scopes: list


def api_client(scope: str):
    def dependency(request: Request, authorization: str | None = Header(None)) -> ApiClient:
        token = _bearer(authorization)
        rate_limit(f"ip:{client_ip(request)}", settings.rate_limit_per_minute * 3)
        with db.tx(system=True) as conn:
            row = db.one(conn,
                         "SELECT k.id, k.org_id, k.scopes FROM api_keys k JOIN organisations o ON o.id = k.org_id "
                         "WHERE k.key_hash = %s AND k.revoked_at IS NULL AND o.status = 'active' "
                         "AND (k.expires_at IS NULL OR k.expires_at > now())", (sha256(token),))
            if row:
                conn.execute("UPDATE api_keys SET last_used_at = now() WHERE id = %s", (row["id"],))
                conn.execute("INSERT INTO api_usage VALUES (%s, current_date, 1) "
                             "ON CONFLICT (org_id, day) DO UPDATE SET calls = api_usage.calls + 1",
                             (row["org_id"],))
        if not row:
            raise HTTPException(401, "Invalid or revoked API key")
        rate_limit(f"key:{row['id']}")
        if scope not in row["scopes"]:
            raise HTTPException(403, f"This API key lacks the '{scope}' scope")
        return ApiClient(str(row["org_id"]), str(row["id"]), row["scopes"])
    return dependency


# --- Connectors ---------------------------------------------------------------
@dataclass
class Connector:
    id: str
    org_id: str


def connector_auth(authorization: str | None = Header(None)) -> Connector:
    token = _bearer(authorization)
    with db.tx(system=True) as conn:
        row = db.one(conn, "SELECT id, org_id FROM connectors WHERE token_hash = %s AND revoked_at IS NULL",
                     (sha256(token),))
    if not row:
        raise HTTPException(401, "This connector has been disconnected")
    rate_limit(f"connector:{row['id']}", 240)
    return Connector(str(row["id"]), str(row["org_id"]))
