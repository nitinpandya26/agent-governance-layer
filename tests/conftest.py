import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from audit.logger import get_connection


@pytest.fixture(autouse=True)
def disable_auth(monkeypatch):
    """Most tests exercise app behaviour, not sign-in; test_auth.py turns it back on."""
    monkeypatch.setenv("AUTH_DISABLED", "true")
    monkeypatch.delenv("RENDER", raising=False)


@pytest.fixture(autouse=True)
def redirect_anchor_file(tmp_path, monkeypatch):
    """Every test in this suite that reaches finalize_run() (directly, or via
    the full /requests HTTP flow in tests/integration/test_app_endpoints.py)
    triggers anchor_run(), which appends a line to the git-tracked
    audit/chain_anchors.jsonl. Autouse + redirect to a throwaway path so no
    test run ever pollutes that file with synthetic test-run entries - this
    bit us once already (see scripts/load_test.py's equivalent fix)."""
    import audit.logger as logger_module
    monkeypatch.setattr(logger_module, "ANCHOR_FILE", tmp_path / "test_chain_anchors.jsonl")


@pytest.fixture
def db_conn():
    """Real Postgres connection (governance-db must be running via docker compose).
    Rolls back nothing automatically - tests that write rows are responsible for
    using unique run_ids (uuid4) so they don't collide across runs."""
    conn = get_connection()
    yield conn
    conn.close()


@pytest.fixture
def cleanup_runs(db_conn):
    """Collects run_ids created during a test and deletes them (+ their audit_events)
    afterward, so integration tests don't leave permanent rows in the dev database."""
    created: list[str] = []
    yield created
    if not created:
        return
    with db_conn.cursor() as cur:
        cur.execute("DELETE FROM audit_events WHERE run_id = ANY(%s::uuid[])", (created,))
        cur.execute("DELETE FROM runs WHERE id = ANY(%s::uuid[])", (created,))
    db_conn.commit()
