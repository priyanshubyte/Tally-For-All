import logging

import psycopg
from fastapi import FastAPI, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import JSONResponse

from . import db
from .config import settings
from .routers import admin, portal, public

if len(settings.jwt_secret) < 32:
    raise RuntimeError("JWT_SECRET must be set to the Supabase JWT secret (32+ characters)")

app = FastAPI(title="UniMisk Tally Integration API", version="0.1.0",
              docs_url=None, openapi_url="/api/openapi.json", redoc_url=None,
              description="Authenticate public API calls with `Authorization: Bearer <API key>`.")
for router in (public.api, public.connector, public.inbound, portal.router, admin.router):
    app.include_router(router)


@app.exception_handler(psycopg.Error)
def database_error(request: Request, exc: psycopg.Error):
    # Never leak SQL or row values to callers.
    logging.getLogger("tally").error("database error on %s: %s", request.url.path, exc.sqlstate)
    if isinstance(exc, psycopg.errors.UniqueViolation):
        return JSONResponse({"detail": "That record already exists"}, 409)
    return JSONResponse({"detail": "The request could not be completed"}, 500)


@app.get("/api/docs", include_in_schema=False)
def docs():
    # Swagger UI files are served by our own web container, not a public CDN.
    return get_swagger_ui_html(openapi_url="/api/openapi.json", title=app.title,
                               swagger_js_url="/swagger/swagger-ui-bundle.js",
                               swagger_css_url="/swagger/swagger-ui.css", swagger_favicon_url="data:,")


@app.get("/api/health")
def health():
    with db.tx() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}
