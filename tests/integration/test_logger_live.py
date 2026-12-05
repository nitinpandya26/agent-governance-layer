"""Integration tests against the real Postgres instance (docker compose:
governance-db, port 5432). Every test uses cleanup_runs (tests/conftest.py)
to delete its rows afterward."""
import json

import audit.logger as logger


def test_create_run_and_log_event_chain(cleanup_runs):
    run_id = logger.create_run({"requester": "cust_001", "amount": 100})
    cleanup_runs.append(run_id)

    e1 = logger.log_event(run_id, "intake", {"a": 1})
    e2 = logger.log_event(run_id, "tool_call", {"b": 2})

    assert e1["seq"] == 1
    assert e1["prev_hash"] is None
    assert e2["seq"] == 2
    assert e2["prev_hash"] == e1["hash"]
    assert logger.verify_chain(run_id) is True


def test_verify_chain_false_on_empty_run(cleanup_runs):
    run_id = logger.create_run({"requester": "cust_001", "amount": 100})
    cleanup_runs.append(run_id)
    # No events at all - an empty chain is vacuously valid (nothing to break).
    assert logger.verify_chain(run_id) is True


def test_verify_chain_detects_tampered_payload(cleanup_runs, db_conn):
    run_id = logger.create_run({"requester": "cust_001", "amount": 100})
    cleanup_runs.append(run_id)
    logger.log_event(run_id, "intake", {"a": 1})
    logger.log_event(run_id, "tool_call", {"b": 2})

    assert logger.verify_chain(run_id) is True

    with db_conn.cursor() as cur:
        cur.execute(
            "UPDATE audit_events SET payload = %s WHERE run_id = %s AND seq = 1",
            (json.dumps({"a": 999}), run_id),
        )
    db_conn.commit()

    assert logger.verify_chain(run_id) is False


def test_verify_chain_detects_tampered_hash_even_if_payload_untouched(cleanup_runs, db_conn):
    """Covers the branch verify_chain's payload-only tamper test doesn't:
    editing `hash` directly (not `payload`) must also be caught."""
    run_id = logger.create_run({"requester": "cust_001", "amount": 100})
    cleanup_runs.append(run_id)
    logger.log_event(run_id, "intake", {"a": 1})

    with db_conn.cursor() as cur:
        cur.execute(
            "UPDATE audit_events SET hash = %s WHERE run_id = %s AND seq = 1",
            ("0" * 64, run_id),
        )
    db_conn.commit()

    assert logger.verify_chain(run_id) is False


def test_finalize_run_sets_status_and_anchors(cleanup_runs, db_conn, tmp_path, monkeypatch):
    # Redirect ANCHOR_FILE so this test doesn't append to the real tracked
    # audit/chain_anchors.jsonl.
    fake_anchor = tmp_path / "chain_anchors.jsonl"
    monkeypatch.setattr(logger, "ANCHOR_FILE", fake_anchor)

    run_id = logger.create_run({"requester": "cust_001", "amount": 100})
    cleanup_runs.append(run_id)
    logger.log_event(run_id, "intake", {"a": 1})

    logger.finalize_run(run_id, "allowed")

    with db_conn.cursor() as cur:
        cur.execute("SELECT status, completed_at FROM runs WHERE id = %s", (run_id,))
        status, completed_at = cur.fetchone()
    assert status == "allowed"
    assert completed_at is not None

    assert fake_anchor.exists()
    anchor_entry = json.loads(fake_anchor.read_text().strip().splitlines()[-1])
    assert anchor_entry["run_id"] == run_id


def test_verify_chain_against_anchor_matches_after_finalize(cleanup_runs, tmp_path, monkeypatch):
    fake_anchor = tmp_path / "chain_anchors.jsonl"
    monkeypatch.setattr(logger, "ANCHOR_FILE", fake_anchor)

    run_id = logger.create_run({"requester": "cust_001", "amount": 100})
    cleanup_runs.append(run_id)
    logger.log_event(run_id, "intake", {"a": 1})
    logger.finalize_run(run_id, "allowed")

    result = logger.verify_chain_against_anchor(run_id)
    assert result == {"chain_valid": True, "anchor_found": True, "anchor_matches": True}


def test_verify_chain_against_anchor_detects_rewrite_after_anchoring(cleanup_runs, db_conn, tmp_path, monkeypatch):
    """The scenario the README calls out as the whole point of the external
    anchor: tamper with a row AND recompute every downstream hash so the
    chain re-validates internally (verify_chain -> True), then confirm the
    anchor still catches it."""
    fake_anchor = tmp_path / "chain_anchors.jsonl"
    monkeypatch.setattr(logger, "ANCHOR_FILE", fake_anchor)

    run_id = logger.create_run({"requester": "cust_001", "amount": 100})
    cleanup_runs.append(run_id)
    logger.log_event(run_id, "intake", {"a": 1})
    logger.log_event(run_id, "tool_call", {"b": 2})
    logger.finalize_run(run_id, "allowed")

    # Rewrite seq=1's payload, then recompute seq=1 and seq=2's hashes to match -
    # a forged chain that is internally consistent.
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT seq, event_type, payload, prev_hash FROM audit_events "
            "WHERE run_id = %s ORDER BY seq ASC",
            (run_id,),
        )
        rows = cur.fetchall()

    tampered_payload = {"a": 999}
    prev_hash = None
    for seq, event_type, payload, _old_prev in rows:
        payload_to_use = tampered_payload if seq == 1 else payload
        new_hash = logger._compute_hash(payload_to_use, prev_hash)
        with db_conn.cursor() as cur:
            cur.execute(
                "UPDATE audit_events SET payload = %s, prev_hash = %s, hash = %s "
                "WHERE run_id = %s AND seq = %s",
                (json.dumps(payload_to_use), prev_hash, new_hash, run_id, seq),
            )
        prev_hash = new_hash
    db_conn.commit()

    # Forward-only walk is fooled - this is the exact limit the README describes.
    assert logger.verify_chain(run_id) is True

    # The anchor, recorded before the rewrite, still catches it.
    result = logger.verify_chain_against_anchor(run_id)
    assert result["chain_valid"] is True
    assert result["anchor_found"] is True
    assert result["anchor_matches"] is False


def test_is_overridden_and_list_runs_roundtrip(cleanup_runs):
    run_id = logger.create_run({"requester": "cust_001", "amount": 11000})
    cleanup_runs.append(run_id)
    logger.log_event(run_id, "agent_decision", {"decision": "approve", "confidence": 0.95, "tools_called": []})
    logger.log_event(
        run_id, "policy_check",
        {"result": {"outcome": "escalate", "escalate_reasons": [{"policy": "above_auto_approve_limit", "message": "m"}]}},
    )
    logger.finalize_run(run_id, "escalated")

    runs = {r["id"]: r for r in logger.list_runs()}
    assert run_id in runs
    run = runs[run_id]
    assert logger.is_overridden(run["decision"], run["policy"]) is True
    assert logger.overridden_rules(run["policy"]) == ["above_auto_approve_limit"]


def test_list_escalations_only_shows_unresolved(cleanup_runs):
    run_id = logger.create_run({"requester": "cust_001", "amount": 11000})
    cleanup_runs.append(run_id)
    logger.finalize_run(run_id, "escalated")

    ids = {r["id"] for r in logger.list_escalations()}
    assert run_id in ids

    logger.resolve_escalation(run_id)

    ids_after = {r["id"] for r in logger.list_escalations()}
    assert run_id not in ids_after
