"""Jotcake: a single-user local notebook."""

from __future__ import annotations

import os
import secrets
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, abort, request, session

from . import db
from .notes import KIND_DESCRIPTIONS, KIND_LABELS

__all__ = ["create_app"]

_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)

_CSP = (
    "default-src 'self'; "
    "img-src 'self' data:; "
    "style-src 'self'; "
    "script-src 'none'; "
    "form-action 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'"
)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _localtime(value: str) -> str:
    if not value:
        return ""
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone().strftime("%Y-%m-%d %H:%M")


def _humandate(value: str) -> str:
    if not value:
        return ""
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    local = parsed.astimezone()
    return f"{_MONTHS[local.month - 1]} {local.day}, {local.year}"


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    configured_secret = os.environ.get("JOTCAKE_SECRET", "").strip()
    app.config.from_mapping(
        SECRET_KEY=configured_secret or None,
        DATABASE=str(db.default_db_path()),
        MAX_CONTENT_LENGTH=16 * 1024 * 1024,
        MAX_SOURCE_CHARS=_env_int("JOTCAKE_MAX_SOURCE_CHARS", 1_000_000),
        MAX_NOTES_CHARS=_env_int("JOTCAKE_MAX_NOTES_CHARS", 1_000_000),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_NAME=None,
    )
    if test_config:
        app.config.update(test_config)
    app.config["DATABASE"] = str(app.config["DATABASE"])
    if not app.config.get("SESSION_COOKIE_NAME"):
        # Browsers scope cookies by host, not port, so separate libraries on
        # 127.0.0.1 need distinct cookie names to avoid clobbering each other.
        database = Path(app.config["DATABASE"]).expanduser().resolve()
        digest = sha256(str(database).encode("utf-8")).hexdigest()[:12]
        app.config["SESSION_COOKIE_NAME"] = f"jotcake_session_{digest}"

    db.init_app(app)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = db.get_or_create_secret(app.config["DATABASE"])

    from .views import bp

    app.register_blueprint(bp)

    app.add_template_filter(_localtime, "localtime")
    app.add_template_filter(_humandate, "humandate")

    def csrf_token() -> str:
        token = session.get("csrf_token")
        if not token:
            token = secrets.token_urlsafe(32)
            session["csrf_token"] = token
        return token

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.context_processor
    def inject_globals():
        return {
            "kind_labels": KIND_LABELS,
            "kind_descriptions": KIND_DESCRIPTIONS,
        }

    @app.before_request
    def protect_requests():
        try:
            parsed_host = urlsplit(f"//{request.host}")
            port = parsed_host.port
        except ValueError:
            abort(400, description="Jotcake only accepts local requests.")

        if (
            parsed_host.hostname not in {"127.0.0.1", "localhost"}
            or parsed_host.username is not None
            or parsed_host.password is not None
            or request.host.endswith(":")
            or (port is not None and not 1 <= port <= 65535)
        ):
            abort(400, description="Jotcake only accepts local requests.")

        if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
            return None

        origin = request.headers.get("Origin")
        if origin is not None:
            try:
                parsed_origin = urlsplit(origin)
            except ValueError:
                abort(400, description="Cross-origin request blocked.")
            if (
                parsed_origin.scheme not in {"http", "https"}
                or parsed_origin.netloc != request.host
            ):
                abort(400, description="Cross-origin request blocked.")

        fetch_site = request.headers.get("Sec-Fetch-Site")
        if fetch_site and fetch_site not in {"same-origin", "none"}:
            abort(400, description="Cross-origin request blocked.")

        expected = session.get("csrf_token")
        supplied = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
        try:
            token_ok = bool(expected) and bool(supplied) and secrets.compare_digest(
                expected.encode("utf-8"), supplied.encode("utf-8")
            )
        except (AttributeError, UnicodeError):
            token_ok = False
        if not token_ok:
            abort(400, description="Your form session expired. Reload the page and try again.")
        return None

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        # Keep local form origins intact without sending referrers off-site.
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Content-Security-Policy", _CSP)
        if response.mimetype in {"text/html", "text/markdown"}:
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    return app
