from app.api import _flag


def test_flag_true_when_escalated():
    run = {"id": "1", "decision": {"decision": "approve"}, "policy": {"result": {"outcome": "escalate"}}}
    out = _flag(run)
    assert out["flagged"] is True
    assert out["overridden"] is True


def test_flag_false_when_allowed():
    run = {"id": "1", "decision": {"decision": "approve"}, "policy": {"result": {"outcome": "allow"}}}
    out = _flag(run)
    assert out["flagged"] is False
    assert out["overridden"] is False


def test_flag_true_but_not_overridden_when_agent_rejected_and_policy_denied():
    """Both the agent and the policy said no - flagged (non-clean outcome)
    but not an override, since the agent never proposed approve."""
    run = {"id": "1", "decision": {"decision": "reject"}, "policy": {"result": {"outcome": "deny"}}}
    out = _flag(run)
    assert out["flagged"] is True
    assert out["overridden"] is False


def test_flag_false_when_policy_not_yet_run():
    run = {"id": "1", "decision": None, "policy": None}
    out = _flag(run)
    assert out["flagged"] is False
    assert out["overridden"] is False
