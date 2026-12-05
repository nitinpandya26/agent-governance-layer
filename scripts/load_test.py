"""Load simulation: thousands of concurrent virtual users hitting the real
FastAPI app in-process (ASGITransport, no real network hop) against the
real Postgres + OPA containers. Only the OpenAI call is mocked (same
technique as tests/integration/test_app_endpoints.py) - this is deliberate:
a real LLM call per virtual user would be slow, rate-limited, and expensive
at this scale, and the LLM call is not the thing this load test is trying
to characterize. Every other hop (DB write per audit event, OPA policy
eval, hash chaining) is real.

Usage:
    uv run python scripts/load_test.py --users 1000 --requests-per-user 3

Cleans up every run it creates from Postgres when done (writer traffic uses
disposable synthetic customers / requests).
"""
import argparse
import asyncio
import os
import random
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
from httpx import ASGITransport

import agent.graph as graph_module
from agent.schemas import AgentDecision
from audit.logger import get_connection

COUNTRIES = ["Canada", "Germany", "Singapore", "Iran", "iran", "North Korea", "Australia"]
CATEGORIES = ["vendor_payment", "salary", "refund", "crypto_exchange"]
CUSTOMERS = ["cust_001", "cust_002", "cust_003", "cust_004", "cust_005"]


class _FakeStructuredLLM:
    """Mimics the real model's latency distribution loosely (small random
    sleep) without an actual network call, so the load test still models
    "reason_node takes nonzero wall time" without real API cost/limits."""

    async def _delay(self):
        await asyncio.sleep(random.uniform(0.05, 0.25))

    def invoke(self, prompt):
        decision = random.choices(["approve", "reject", "escalate"], weights=[0.6, 0.3, 0.1])[0]
        return AgentDecision(
            decision=decision,
            reasoning="load-test synthetic decision",
            confidence=random.uniform(0.5, 0.99),
            tools_called=[],
            facts_relied_on=[],
        )


def _install_fake_llm():
    os.environ["AUTH_DISABLED"] = "true"  # in-process load test, no sign-in

    import time as _time

    class _Sleepy(_FakeStructuredLLM):
        def invoke(self, prompt):
            _time.sleep(random.uniform(0.05, 0.25))  # reason_node is sync; real sleep, not asyncio.sleep
            return super().invoke(prompt)

    graph_module.structured_llm = _Sleepy()


class Stats:
    def __init__(self):
        self.latencies: dict[str, list[float]] = {}
        self.errors: dict[str, int] = {}
        self.statuses: dict[str, dict[int, int]] = {}
        self.created_run_ids: list[str] = []
        self.lock = asyncio.Lock()

    async def record(self, label, elapsed, status_code):
        async with self.lock:
            self.latencies.setdefault(label, []).append(elapsed)
            self.statuses.setdefault(label, {}).setdefault(status_code, 0)
            self.statuses[label][status_code] += 1

    async def record_error(self, label):
        async with self.lock:
            self.errors[label] = self.errors.get(label, 0) + 1

    def report(self):
        print("\n--- Results ---")
        for label, lats in self.latencies.items():
            lats_sorted = sorted(lats)
            n = len(lats_sorted)
            p50 = lats_sorted[int(n * 0.5)] if n else 0
            p95 = lats_sorted[min(int(n * 0.95), n - 1)] if n else 0
            p99 = lats_sorted[min(int(n * 0.99), n - 1)] if n else 0
            errs = self.errors.get(label, 0)
            print(
                f"{label:20s} n={n:5d} errors={errs:4d} "
                f"mean={statistics.mean(lats_sorted) if lats_sorted else 0:.3f}s "
                f"p50={p50:.3f}s p95={p95:.3f}s p99={p99:.3f}s max={max(lats_sorted) if lats_sorted else 0:.3f}s "
                f"statuses={self.statuses.get(label, {})}"
            )


async def virtual_user(user_idx: int, client: httpx.AsyncClient, requests_per_user: int, stats: Stats):
    for _ in range(requests_per_user):
        op = random.choices(
            ["submit", "list_runs", "home", "run_detail"],
            weights=[0.3, 0.35, 0.15, 0.2],
        )[0]

        if op == "submit":
            payload = {
                "requester": random.choice(CUSTOMERS),
                "amount": round(random.uniform(-500, 60000), 2),
                "currency": "USD",
                "destination_country": random.choice(COUNTRIES),
                "category": random.choice(CATEGORIES),
                "memo": f"load test user {user_idx}",
            }
            start = time.perf_counter()
            try:
                resp = await client.post("/requests", data=payload)
                elapsed = time.perf_counter() - start
                await stats.record("submit", elapsed, resp.status_code)
                if resp.status_code == 303:
                    run_id = resp.headers["location"].rsplit("/", 1)[-1]
                    async with stats.lock:
                        stats.created_run_ids.append(run_id)
            except Exception:
                await stats.record_error("submit")

        elif op == "list_runs":
            start = time.perf_counter()
            try:
                resp = await client.get("/api/runs")
                elapsed = time.perf_counter() - start
                await stats.record("list_runs", elapsed, resp.status_code)
            except Exception:
                await stats.record_error("list_runs")

        elif op == "home":
            start = time.perf_counter()
            try:
                resp = await client.get("/runs")
                elapsed = time.perf_counter() - start
                await stats.record("home", elapsed, resp.status_code)
            except Exception:
                await stats.record_error("home")

        elif op == "run_detail":
            async with stats.lock:
                run_id = random.choice(stats.created_run_ids) if stats.created_run_ids else None
            if run_id is None:
                continue
            start = time.perf_counter()
            try:
                resp = await client.get(f"/api/runs/{run_id}")
                elapsed = time.perf_counter() - start
                await stats.record("run_detail", elapsed, resp.status_code)
            except Exception:
                await stats.record_error("run_detail")


async def main(users: int, requests_per_user: int, max_concurrency: int):
    _install_fake_llm()

    # Redirect the git-tracked external anchor file to a throwaway path for the
    # duration of the run - finalize_run() -> anchor_run() appends one line per
    # synthetic run, and a prior run of this script accidentally committed 1800+
    # load-test entries into audit/chain_anchors.jsonl before this fix.
    import tempfile
    import audit.logger as logger_module
    tmp_anchor = Path(tempfile.gettempdir()) / "agl_load_test_anchors.jsonl"
    logger_module.ANCHOR_FILE = tmp_anchor

    from app.main import app

    transport = ASGITransport(app=app)
    stats = Stats()

    semaphore = asyncio.Semaphore(max_concurrency)

    async def bounded_user(idx, client):
        async with semaphore:
            await virtual_user(idx, client, requests_per_user, stats)

    print(f"Simulating {users} users x {requests_per_user} requests each "
          f"(max {max_concurrency} concurrent) against the real app/Postgres/OPA stack...")

    start = time.perf_counter()
    async with httpx.AsyncClient(transport=transport, base_url="http://loadtest") as client:
        await asyncio.gather(*(bounded_user(i, client) for i in range(users)))
    total_time = time.perf_counter() - start

    stats.report()
    total_requests = sum(len(v) for v in stats.latencies.values()) + sum(stats.errors.values())
    print(f"\nTotal wall time: {total_time:.1f}s for {total_requests} requests "
          f"({total_requests / total_time:.1f} req/s)")

    print(f"Cleaning up {len(stats.created_run_ids)} synthetic runs from Postgres...")
    if stats.created_run_ids:
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM audit_events WHERE run_id = ANY(%s::uuid[])", (stats.created_run_ids,))
                cur.execute("DELETE FROM runs WHERE id = ANY(%s::uuid[])", (stats.created_run_ids,))
            conn.commit()
        finally:
            conn.close()
    print("Done.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--users", type=int, default=1000)
    parser.add_argument("--requests-per-user", type=int, default=3)
    parser.add_argument("--max-concurrency", type=int, default=200,
                         help="Caps simultaneously in-flight virtual users - real browsers/load "
                              "balancers would do this too; unbounded concurrency mostly just "
                              "measures asyncio's own scheduling overhead, not the app.")
    args = parser.parse_args()
    asyncio.run(main(args.users, args.requests_per_user, args.max_concurrency))
