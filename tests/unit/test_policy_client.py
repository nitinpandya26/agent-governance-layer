"""Unit tests for policies/client.py using a mocked requests.post - no live OPA
needed for these. See tests/integration/test_policy_gate_live.py for the
real-OPA versions of the allow/deny/escalate scenarios."""
import pytest
import requests

import policies.client as client


class _FakeResponse:
    def __init__(self, json_body, status=200):
        self._json = json_body
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"status {self.status_code}")

    def json(self):
        return self._json


def test_evaluate_posts_input_and_returns_result(monkeypatch):
    captured = {}

    def fake_post(url, json, timeout):
        captured["url"] = url
        captured["json"] = json
        captured["timeout"] = timeout
        return _FakeResponse({"result": {"outcome": "allow", "deny_reasons": [], "escalate_reasons": []}})

    monkeypatch.setattr(client.requests, "post", fake_post)

    result = client.evaluate({"request": {"amount": 100}})

    assert result == {"outcome": "allow", "deny_reasons": [], "escalate_reasons": []}
    assert captured["json"] == {"input": {"request": {"amount": 100}}}
    assert captured["timeout"] == 5
    assert captured["url"].endswith("/v1/data/governance/decision/result")


def test_evaluate_raises_on_http_error(monkeypatch):
    monkeypatch.setattr(client.requests, "post", lambda *a, **k: _FakeResponse({}, status=500))

    with pytest.raises(requests.HTTPError):
        client.evaluate({"request": {}})


def test_evaluate_raises_when_opa_unreachable(monkeypatch):
    def fake_post(*a, **k):
        raise requests.ConnectionError("connection refused")

    monkeypatch.setattr(client.requests, "post", fake_post)

    with pytest.raises(requests.ConnectionError):
        client.evaluate({"request": {}})
