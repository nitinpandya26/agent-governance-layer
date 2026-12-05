"""Who visited the hosted demo. Recording is best-effort: an analytics
failure is logged and never breaks the page being served."""
import logging
from pathlib import Path

from audit.logger import get_connection

log = logging.getLogger(__name__)
SCHEMA = Path(__file__).resolve().parent.parent / "audit" / "analytics.sql"
_schema_ready = False


def _run(sql: str, params: tuple = ()) -> list[tuple]:
    global _schema_ready
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            if not _schema_ready:
                cur.execute(SCHEMA.read_text(encoding="utf-8"))
            cur.execute(sql, params)
            rows = cur.fetchall() if cur.description else []
        conn.commit()
        _schema_ready = True
        return rows
    finally:
        conn.close()


def record_sign_in(email: str, name: str) -> None:
    try:
        _run(
            "INSERT INTO app_visitors (email, name) VALUES (%s, %s) "
            "ON CONFLICT (email) DO UPDATE SET name = EXCLUDED.name, last_seen = now(), "
            "sign_ins = app_visitors.sign_ins + 1",
            (email, name),
        )
    except Exception:
        log.exception("could not record sign-in")


def record_view(email: str | None) -> None:
    try:
        _run(
            "INSERT INTO app_page_views (email) VALUES (%s) "
            "ON CONFLICT (day, email) DO UPDATE SET views = app_page_views.views + 1",
            (email or "",),
        )
    except Exception:
        log.exception("could not record page view")


def summary() -> dict:
    visitors = _run(
        "SELECT v.email, v.name, v.first_seen, v.last_seen, v.sign_ins, "
        "COALESCE((SELECT sum(views) FROM app_page_views p WHERE p.email = v.email), 0) "
        "FROM app_visitors v ORDER BY v.last_seen DESC"
    )
    days = _run(
        "SELECT day, count(*) FILTER (WHERE email <> ''), "
        "COALESCE(sum(views) FILTER (WHERE email <> ''), 0), "
        "COALESCE(sum(views) FILTER (WHERE email = ''), 0) "
        "FROM app_page_views GROUP BY day ORDER BY day DESC LIMIT 60"
    )
    return {
        "visitors": [
            dict(zip(("email", "name", "first_seen", "last_seen", "sign_ins", "views"), row))
            for row in visitors
        ],
        "days": [dict(zip(("day", "users", "user_views", "anonymous_views"), row)) for row in days],
    }
