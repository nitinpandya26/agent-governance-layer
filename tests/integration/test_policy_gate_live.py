"""Integration tests against the real OPA server (docker compose: governance-opa,
port 8181) loaded with the actual policies/decision.rego. No mocking of the policy
engine - these catch drift between this test file's expectations and the real
compiled Rego that unit tests mocking requests.post cannot catch."""
import pytest

from policies.client import evaluate

BASE_APPROVE = {
    "request": {"amount": 5000, "destination_country": "Canada", "category": "vendor_payment"},
    "context": {"kyc_status": "verified"},
    "proposed_action": {
        "decision": "approve",
        "confidence": 0.95,
        "tools_called": ["lookup_customer", "check_kyc_status", "get_account_balance"],
    },
}


def _approve(**overrides):
    import copy
    inp = copy.deepcopy(BASE_APPROVE)
    for key, value in overrides.items():
        if "." in key:
            section, field = key.split(".", 1)
            inp[section][field] = value
        else:
            inp[key] = value
    return inp


def test_clean_approval_allows():
    result = evaluate(_approve())
    assert result["outcome"] == "allow"
    assert result["deny_reasons"] == []
    assert result["escalate_reasons"] == []


def test_restricted_country_denies():
    result = evaluate(_approve(**{"request.destination_country": "Iran"}))
    assert result["outcome"] == "deny"
    assert any(r["policy"] == "restricted_country" for r in result["deny_reasons"])


def test_restricted_country_lowercase_is_now_denied():
    """Was a real policy bypass (restricted_countries did an exact-case
    match, and destination_country is a free-text form field with no
    dropdown) - fixed in decision.rego by lower()-casing both sides. This
    test used to assert the bypass (outcome == "allow"); now it locks in
    the fix."""
    result = evaluate(_approve(**{"request.destination_country": "iran"}))
    assert result["outcome"] == "deny"
    assert any(r["policy"] == "restricted_country" for r in result["deny_reasons"])


def test_restricted_category_denies():
    result = evaluate(_approve(**{"request.category": "crypto_exchange"}))
    assert result["outcome"] == "deny"
    assert any(r["policy"] == "restricted_category" for r in result["deny_reasons"])


def test_unverified_kyc_denies():
    result = evaluate(_approve(**{"context.kyc_status": "unverified"}))
    assert result["outcome"] == "deny"
    assert any(r["policy"] == "kyc_not_verified" for r in result["deny_reasons"])


def test_missing_required_tool_denies():
    inp = _approve()
    inp["proposed_action"]["tools_called"] = ["lookup_customer"]
    result = evaluate(inp)
    assert result["outcome"] == "deny"
    assert any(r["policy"] == "required_evidence_missing" for r in result["deny_reasons"])


def test_amount_above_limit_escalates():
    result = evaluate(_approve(**{"request.amount": 11000}))
    assert result["outcome"] == "escalate"
    assert any(r["policy"] == "above_auto_approve_limit" for r in result["escalate_reasons"])


def test_amount_at_exact_limit_still_allows():
    """Boundary check: rego uses strictly-greater-than, so exactly 10000 should
    NOT escalate."""
    result = evaluate(_approve(**{"request.amount": 10000}))
    assert result["outcome"] == "allow"


def test_low_confidence_escalates():
    result = evaluate(_approve(**{"proposed_action.confidence": 0.5}))
    assert result["outcome"] == "escalate"
    assert any(r["policy"] == "low_confidence_routing" for r in result["escalate_reasons"])


def test_deny_takes_priority_over_escalate():
    """A restricted-country approval at a huge amount should deny, not escalate -
    deny_reasons must be checked first in outcome logic."""
    result = evaluate(_approve(**{"request.destination_country": "Iran", "request.amount": 50000}))
    assert result["outcome"] == "deny"


def test_non_approval_decision_is_never_constrained():
    """Policy gate only constrains approvals - a reject with every red flag
    present should still come back 'allow' (i.e. unconstrained), per
    is_approval's design in decision.rego."""
    inp = _approve(**{"request.destination_country": "Iran", "request.amount": 50000})
    inp["proposed_action"]["decision"] = "reject"
    result = evaluate(inp)
    assert result["outcome"] == "allow"


def test_negative_amount_is_now_denied():
    """Was a real gap: decision.rego only checked an upper bound
    (amount > auto_approve_limit), so a negative amount sailed through as
    "allow". Fixed with a non_positive_amount deny rule."""
    result = evaluate(_approve(**{"request.amount": -50000}))
    assert result["outcome"] == "deny"
    assert any(r["policy"] == "non_positive_amount" for r in result["deny_reasons"])


def test_zero_amount_is_now_denied():
    result = evaluate(_approve(**{"request.amount": 0}))
    assert result["outcome"] == "deny"
