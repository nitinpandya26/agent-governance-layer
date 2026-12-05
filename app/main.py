import os
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from agent.graph import build_graph
from agent.tools import CUSTOMERS
from app import analytics, auth
from app.api import router as api_router
from audit.logger import get_trace, list_escalations, list_runs, resolve_escalation, verify_chain

APP_DIR = Path(__file__).resolve().parent
DASHBOARD_DIST = APP_DIR / "static" / "dashboard"

# Interactive API docs are off: they are not part of the public demo.
app = FastAPI(title="Agent Governance Layer", docs_url=None, redoc_url=None, openapi_url=None)
templates = Jinja2Templates(directory=str(APP_DIR / "templates"))
app.mount("/static", StaticFiles(directory=str(APP_DIR / "static")), name="static")
app.include_router(api_router)
auth.install(app)

graph = build_graph()


@app.get("/dashboard")
@app.get("/dashboard/{_path:path}")
def dashboard_spa(_path: str = ""):
    """Serve the built React dashboard (dashboard/, built into
    app/static/dashboard/) for every /dashboard route - it's a
    client-side-routed single-page app (BrowserRouter, basename=/dashboard),
    so every path under here needs to resolve to the same index.html and
    let React Router take over from there."""
    index = DASHBOARD_DIST / "index.html"
    if not index.exists():
        raise RuntimeError(
            f"{index} not found - run `npm install && npm run build` in dashboard/ first."
        )
    return FileResponse(index)


@app.get("/")
def landing(request: Request):
    # LANDING_ARTICLES: "Title|https://url" entries separated by ";"
    articles = [a.split("|", 1) for a in os.getenv("LANDING_ARTICLES", "").split(";") if "|" in a]
    return templates.TemplateResponse(
        request, "landing.html", {"video_url": os.getenv("VIDEO_URL"), "articles": articles}
    )


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/admin/analytics")
def admin_analytics(request: Request):
    return templates.TemplateResponse(request, "analytics.html", analytics.summary())


@app.get("/runs")
def home(request: Request):
    runs = list_runs()
    return templates.TemplateResponse(
        request, "runs_list.html", {"runs": runs}
    )


@app.get("/requests/new")
def new_request_form(request: Request):
    return templates.TemplateResponse(
        request, "new_request.html", {"customers": CUSTOMERS}
    )


@app.post("/requests")
def submit_request(
    requester: str = Form(...),
    amount: float = Form(...),
    currency: str = Form("USD"),
    destination_country: str = Form(...),
    category: str = Form(...),
    memo: str = Form(""),
):
    customer = CUSTOMERS.get(requester, {})
    payload = {
        "requester": requester,
        "requester_name": customer.get("name", "unknown"),
        "amount": amount,
        "currency": currency,
        "destination_country": destination_country,
        "category": category,
        "memo": memo,
    }
    result = graph.invoke(
        {"request": payload, "run_id": "", "tool_results": {}, "decision": {}}
    )
    return RedirectResponse(url=f"/runs/{result['run_id']}", status_code=303)


def _validate_run_id(run_id: str) -> None:
    """Same non-UUID-crashes-the-DB-query gap as app/api.py's _validate_run_id."""
    try:
        UUID(run_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="run not found")


@app.get("/runs/{run_id}")
def run_detail(request: Request, run_id: str):
    _validate_run_id(run_id)
    trace = get_trace(run_id)
    return templates.TemplateResponse(
        request, "run_detail.html", {"run_id": run_id, "trace": trace}
    )


@app.get("/escalations")
def escalations_list(request: Request):
    escalations = list_escalations()
    return templates.TemplateResponse(
        request, "escalations.html", {"escalations": escalations}
    )


@app.post("/escalations/{run_id}/resolve")
def escalations_resolve(run_id: str):
    _validate_run_id(run_id)
    resolve_escalation(run_id)
    return RedirectResponse(url="/escalations", status_code=303)


@app.get("/runs/{run_id}/verify")
def run_verify(request: Request, run_id: str):
    _validate_run_id(run_id)
    trace = get_trace(run_id)
    valid = verify_chain(run_id)
    return templates.TemplateResponse(
        request,
        "run_detail.html",
        {"run_id": run_id, "trace": trace, "verify_result": valid},
    )
