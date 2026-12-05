"""Full-stack integration tests: real FastAPI app, real Postgres, real OPA -
only the OpenAI call is mocked (agent.graph.structured_llm.invoke), so these
exercise create_run -> gather_context -> reason -> policy_gate -> finalize_run
end to end without hitting the network or spending API credits."""
import pytest
from fastapi.testclient import TestClient

import agent.graph as graph_module
from agent.schemas import AgentDecision
from app.main import app

client = TestClient(app)


class _FakeStructuredLLM:
    def __init__(self, decision, confidence, reasoning):
        self._decision, self._confidence, self._reasoning = decision, confidence, reasoning

    def invoke(self, prompt):
        return AgentDecision(
            decision=self._decision, reasoning=self._reasoning, confidence=self._confidence,
            tools_called=[], facts_relied_on=[],
        )


def _mock_llm(monkeypatch, decision="approve", confidence=0.95, reasoning="looks fine"):
    monkeypatch.setattr(graph_module, "structured_llm", _FakeStructuredLLM(decision, confidence, reasoning))


def _submit(amount=5000, country="Canada", category="vendor_payment", requester="cust_001", memo=""):
    return client.post(
        "/requests",
        data={
            "requester": requester, "amount": amount, "currency": "USD",
            "destination_country": country, "category": category, "memo": memo,
        },
        follow_redirects=False,
    )


def _run_id_from_redirect(resp) -> str:
    location = resp.headers["location"]
    return location.rsplit("/", 1)[-1]


def test_clean_approval_flow_end_to_end(monkeypatch, cleanup_runs):
    _mock_llm(monkeypatch, decision="approve", confidence=0.95)

    resp = _submit(amount=5000, country="Canada")
    assert resp.status_code == 303
    run_id = _run_id_from_redirect(resp)
    cleanup_runs.append(run_id)

    detail = client.get(f"/runs/{run_id}")
    assert detail.status_code == 200

    api_detail = client.get(f"/api/runs/{run_id}")
    assert api_detail.status_code == 200
    trace = api_detail.json()["trace"]
    event_types = [e["event_type"] for e in trace]
    assert event_types == ["intake", "tool_call", "tool_call", "tool_call", "tool_call", "agent_decision", "policy_check"]

    policy_event = next(e for e in trace if e["event_type"] == "policy_check")
    assert policy_event["payload"]["result"]["outcome"] == "allow"


def test_amount_above_limit_escalates_and_appears_in_queue(monkeypatch, cleanup_runs):
    _mock_llm(monkeypatch, decision="approve", confidence=0.95)

    resp = _submit(amount=50000, country="Canada")
    run_id = _run_id_from_redirect(resp)
    cleanup_runs.append(run_id)

    escalations = client.get("/escalations")
    assert run_id in escalations.text

    resolve_resp = client.post(f"/escalations/{run_id}/resolve", follow_redirects=False)
    assert resolve_resp.status_code == 303

    escalations_after = client.get("/escalations")
    assert run_id not in escalations_after.text


def test_restricted_country_denies_even_if_agent_approves(monkeypatch, cleanup_runs):
    """The point of the whole policy layer: agent says approve, policy overrides it."""
    _mock_llm(monkeypatch, decision="approve", confidence=0.95)

    resp = _submit(amount=1000, country="Iran")
    run_id = _run_id_from_redirect(resp)
    cleanup_runs.append(run_id)

    api_detail = client.get(f"/api/runs/{run_id}").json()
    policy_event = next(e for e in api_detail["trace"] if e["event_type"] == "policy_check")
    assert policy_event["payload"]["result"]["outcome"] == "deny"

    runs = {r["id"]: r for r in client.get("/api/runs").json()}
    assert runs[run_id]["overridden"] is True


def test_restricted_country_lowercase_is_caught_end_to_end(monkeypatch, cleanup_runs):
    """Confirms the case-insensitivity fix (decision.rego + agent/tools.py)
    holds all the way through the real HTTP endpoint: lowercase 'iran'
    submitted via the actual form is denied, not allowed."""
    _mock_llm(monkeypatch, decision="approve", confidence=0.95)

    resp = _submit(amount=1000, country="iran")
    run_id = _run_id_from_redirect(resp)
    cleanup_runs.append(run_id)

    api_detail = client.get(f"/api/runs/{run_id}").json()
    policy_event = next(e for e in api_detail["trace"] if e["event_type"] == "policy_check")
    assert policy_event["payload"]["result"]["outcome"] == "deny"


def test_run_verify_endpoint_reports_valid_chain(monkeypatch, cleanup_runs):
    _mock_llm(monkeypatch, decision="reject", confidence=0.9)

    resp = _submit(amount=100, country="Canada")
    run_id = _run_id_from_redirect(resp)
    cleanup_runs.append(run_id)

    verify = client.get(f"/runs/{run_id}/verify")
    assert verify.status_code == 200
    assert "True" in verify.text or "true" in verify.text.lower()

    api_verify = client.get(f"/api/runs/{run_id}/verify").json()
    assert api_verify["anchor"]["chain_valid"] is True


def test_unknown_run_id_returns_404_on_api():
    """TDD note: this was red when first written - a non-UUID run_id crashed
    with an unhandled 500 (psycopg2.errors.InvalidTextRepresentation) because
    get_trace() fed it straight into a UUID-typed WHERE clause. Fixed by
    validating the run_id shape before touching the DB (see
    app/api.py::_validate_run_id, app/main.py::_validate_run_id)."""
    resp = client.get("/api/runs/does-not-exist")
    assert resp.status_code == 404


def test_malformed_run_id_returns_404_not_500_on_jinja_routes(monkeypatch, cleanup_runs):
    """Same gap, same fix, on the server-rendered routes."""
    assert client.get("/runs/not-a-uuid").status_code == 404
    assert client.get("/runs/not-a-uuid/verify").status_code == 404
    assert client.post("/escalations/not-a-uuid/resolve").status_code == 404


def test_override_rate_endpoint_shape():
    resp = client.get("/api/override-rate")
    assert resp.status_code == 200
    body = resp.json()
    assert "by_day" in body and "totals" in body
    assert "override_rate" in body["totals"]


def test_memo_with_html_is_escaped_in_run_detail(monkeypatch, cleanup_runs):
    """XSS check: memo is attacker-controlled free text rendered into
    run_detail.html. Jinja2Templates autoescapes by default for .html -
    confirm that actually holds for this field specifically."""
    _mock_llm(monkeypatch, decision="reject", confidence=0.9)

    payload = "<script>alert(1)</script>"
    resp = _submit(amount=100, country="Canada", memo=payload)
    run_id = _run_id_from_redirect(resp)
    cleanup_runs.append(run_id)

    detail = client.get(f"/runs/{run_id}")
    assert "<script>alert(1)</script>" not in detail.text
    assert "&lt;script&gt;" in detail.text


def test_unauthenticated_access_exposes_full_pii_and_balances(cleanup_runs, monkeypatch):
    """Security finding, confirmed live: there is no authentication anywhere
    in app/main.py or app/api.py. Any caller who can reach this port can read
    every customer's name and account balance embedded in every run's trace,
    and can resolve escalations, with zero credentials."""
    _mock_llm(monkeypatch, decision="approve", confidence=0.95)
    resp = _submit(amount=100, country="Canada", requester="cust_004")  # high balance customer
    run_id = _run_id_from_redirect(resp)
    cleanup_runs.append(run_id)

    trace = client.get(f"/api/runs/{run_id}").json()["trace"]
    tool_call_payloads = [e["payload"] for e in trace if e["event_type"] == "tool_call"]
    balances_exposed = any(
        p.get("result", {}).get("balance") == 250000 for p in tool_call_payloads
    )
    assert balances_exposed  # no auth header, no API key - this just works
