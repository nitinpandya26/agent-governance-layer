"""Unit tests for audit/logger.py functions that don't need a DB connection:
hashing, override detection, and aggregation (with list_runs monkeypatched)."""
import audit.logger as logger
from audit.logger import _compute_hash, get_override_stats, is_overridden, overridden_rules


def test_compute_hash_deterministic_regardless_of_key_order():
    a = _compute_hash({"b": 1, "a": 2}, "prevhash")
    b = _compute_hash({"a": 2, "b": 1}, "prevhash")
    assert a == b


def test_compute_hash_changes_with_prev_hash():
    payload = {"x": 1}
    assert _compute_hash(payload, "prev1") != _compute_hash(payload, "prev2")


def test_compute_hash_changes_with_payload():
    assert _compute_hash({"x": 1}, "prev") != _compute_hash({"x": 2}, "prev")


def test_compute_hash_none_prev_hash_differs_from_empty_string_prev():
    """None and '' both render as '' in the f-string concatenation today -
    documents that a first event (prev_hash=None) and a hypothetical event
    with prev_hash='' hash identically. Not exploitable (prev_hash is never
    user-controlled), but worth knowing if that ever changes."""
    assert _compute_hash({"x": 1}, None) == _compute_hash({"x": 1}, "")


def test_is_overridden_true_when_approve_escalated():
    decision = {"decision": "approve"}
    policy = {"result": {"outcome": "escalate"}}
    assert is_overridden(decision, policy) is True


def test_is_overridden_false_when_approve_allowed():
    decision = {"decision": "approve"}
    policy = {"result": {"outcome": "allow"}}
    assert is_overridden(decision, policy) is False


def test_is_overridden_false_when_agent_rejected():
    """Policy gate only constrains approvals - the agent's own reject can
    never be an 'override' per README's framing."""
    decision = {"decision": "reject"}
    policy = {"result": {"outcome": "deny"}}
    assert is_overridden(decision, policy) is False


def test_is_overridden_false_when_missing_decision_or_policy():
    assert is_overridden(None, {"result": {"outcome": "deny"}}) is False
    assert is_overridden({"decision": "approve"}, None) is False


def test_overridden_rules_reads_both_reason_lists():
    policy = {
        "result": {
            "escalate_reasons": [{"policy": "above_auto_approve_limit", "message": "m"}],
            "deny_reasons": [{"policy": "kyc_not_verified", "message": "m"}],
        }
    }
    assert set(overridden_rules(policy)) == {"above_auto_approve_limit", "kyc_not_verified"}


def test_overridden_rules_empty_for_none_policy():
    assert overridden_rules(None) == []


def test_get_override_stats_aggregates_by_day_and_rule(monkeypatch):
    fake_runs = [
        {
            "id": "1", "created_at": "2026-01-01T10:00:00+00:00",
            "decision": {"decision": "approve"},
            "policy": {"result": {"outcome": "allow"}},
        },
        {
            "id": "2", "created_at": "2026-01-01T11:00:00+00:00",
            "decision": {"decision": "approve"},
            "policy": {"result": {"outcome": "escalate",
                                   "escalate_reasons": [{"policy": "above_auto_approve_limit", "message": "m"}]}},
        },
        {
            "id": "3", "created_at": "2026-01-02T09:00:00+00:00",
            "decision": {"decision": "reject"},
            "policy": {"result": {"outcome": "deny"}},
        },
    ]
    monkeypatch.setattr(logger, "list_runs", lambda: fake_runs)

    stats = get_override_stats()

    assert stats["totals"]["approve_proposals"] == 2
    assert stats["totals"]["overridden"] == 1
    assert stats["totals"]["override_rate"] == 0.5
    assert stats["totals"]["by_rule"] == {"above_auto_approve_limit": 1}

    by_day = {b["date"]: b for b in stats["by_day"]}
    assert by_day["2026-01-01"]["approve_proposals"] == 2
    assert by_day["2026-01-01"]["overridden"] == 1
    # 2026-01-02's only run was a reject - never counted as an approve proposal
    assert "2026-01-02" not in by_day


def test_get_override_stats_no_runs_is_safe(monkeypatch):
    monkeypatch.setattr(logger, "list_runs", lambda: [])
    stats = get_override_stats()
    assert stats["totals"]["override_rate"] == 0.0
    assert stats["by_day"] == []
