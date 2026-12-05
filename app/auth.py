"""Google sign-in and access control. Deny by default: anything not listed as
public needs a signed-in user, and anything that changes state (or is under
/admin) needs an email listed in ADMIN_EMAILS.

All settings come from the environment and are read per request:
  GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET  OAuth web client
  ADMIN_EMAILS                             comma-separated
  SESSION_SECRET                           signs the session cookie
  PUBLIC_URL                               e.g. https://example.onrender.com
  AUTH_DISABLED=true                       local development only
"""
import logging
import os
import secrets

from authlib.integrations.starlette_client import OAuth, OAuthError
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

from app import analytics

log = logging.getLogger(__name__)
router = APIRouter()

PUBLIC_PATHS = {"/", "/login", "/auth/callback", "/logout", "/healthz", "/favicon.ico"}
PUBLIC_PREFIXES = ("/static/",)
ADMIN_PATHS = {"/requests/new"}
ADMIN_PREFIXES = ("/admin",)
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def auth_disabled() -> bool:
    # RENDER is set on every Render service: never honour the dev switch there.
    return os.getenv("AUTH_DISABLED", "").lower() == "true" and not os.getenv("RENDER")


def google_configured() -> bool:
    return bool(os.getenv("GOOGLE_CLIENT_ID") and os.getenv("GOOGLE_CLIENT_SECRET"))


def admin_emails() -> set[str]:
    return {e.strip().lower() for e in os.getenv("ADMIN_EMAILS", "").split(",") if e.strip()}


def current_user(request: Request) -> dict | None:
    if auth_disabled():
        return {"email": "dev@localhost", "name": "Local developer", "is_admin": True}
    user = request.session.get("user")
    if not user:
        return None
    return {**user, "is_admin": user["email"] in admin_emails()}


def safe_next(target: str | None) -> str:
    """Only same-site relative paths, so ?next= can't be used as an open redirect."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return "/runs"


async def _guard(request: Request, call_next):
    path = request.url.path
    user = current_user(request)
    request.state.user = user
    public = path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)

    if not public:
        if user is None:
            if path.startswith("/api/") or request.method not in SAFE_METHODS:
                return JSONResponse({"detail": "sign in required"}, status_code=401)
            return RedirectResponse(f"/login?next={path}", status_code=303)
        needs_admin = (
            request.method not in SAFE_METHODS
            or path in ADMIN_PATHS
            or path.startswith(ADMIN_PREFIXES)
        )
        if needs_admin and not user["is_admin"]:
            return PlainTextResponse("This demo is view-only for your account.", status_code=403)

    response = await call_next(request)

    is_page = response.headers.get("content-type", "").startswith("text/html")
    if request.method == "GET" and response.status_code == 200 and is_page and not auth_disabled():
        analytics.record_view(user["email"] if user else None)
    return response


_oauth = None


def _google():
    global _oauth
    if _oauth is None:
        _oauth = OAuth()
        _oauth.register(
            name="google",
            client_id=os.environ["GOOGLE_CLIENT_ID"],
            client_secret=os.environ["GOOGLE_CLIENT_SECRET"],
            server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
            client_kwargs={"scope": "openid email profile"},
        )
    return _oauth.google


def _callback_url(request: Request) -> str:
    base = os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL")
    if base:
        return f"{base.rstrip('/')}/auth/callback"
    return str(request.url_for("auth_callback"))


@router.get("/login")
async def login(request: Request, next: str | None = None):
    if auth_disabled():
        return RedirectResponse(safe_next(next), status_code=303)
    if not google_configured():
        return PlainTextResponse("Sign-in is not configured on this server.", status_code=503)
    request.session["next"] = safe_next(next)
    return await _google().authorize_redirect(request, _callback_url(request))


@router.get("/auth/callback")
async def auth_callback(request: Request):
    if not google_configured():
        return PlainTextResponse("Sign-in is not configured on this server.", status_code=503)
    try:
        token = await _google().authorize_access_token(request)
    except OAuthError as exc:
        log.warning("Google sign-in failed: %s", exc.error)
        return PlainTextResponse("Sign-in failed. Go back and try again.", status_code=400)
    info = token.get("userinfo") or {}
    if not info.get("email") or not info.get("email_verified"):
        return PlainTextResponse("A verified Google email is required.", status_code=403)

    target = safe_next(request.session.get("next"))
    user = {"email": info["email"].lower(), "name": info.get("name") or info["email"]}
    request.session.clear()
    request.session["user"] = user
    analytics.record_sign_in(user["email"], user["name"])
    return RedirectResponse(target, status_code=303)


@router.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)


def install(app: FastAPI) -> None:
    secret = os.getenv("SESSION_SECRET")
    if not secret:
        if google_configured():
            raise RuntimeError("SESSION_SECRET must be set when Google sign-in is configured.")
        secret = secrets.token_urlsafe(32)
    base = os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL") or ""
    app.include_router(router)
    app.middleware("http")(_guard)
    # Added last so it wraps the guard, which needs request.session.
    app.add_middleware(
        SessionMiddleware,
        secret_key=secret,
        same_site="lax",
        https_only=base.startswith("https://"),
        max_age=7 * 24 * 3600,
    )
