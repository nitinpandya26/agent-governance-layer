import { useEffect, useMemo, useState } from "react";
import { api, Run } from "../api";
import RunsChart from "./RunsChart";
import RunsTable from "./RunsTable";

type Filter = "all" | "flagged" | "clean";
type View = "chart" | "table";

export default function RunsPage() {
  const [runs, setRuns] = useState<Run[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [view, setView] = useState<View>("chart");

  useEffect(() => {
    api
      .listRuns()
      .then(setRuns)
      .catch((err) => setError(String(err)));
  }, []);

  const flaggedCount = useMemo(() => runs?.filter((r) => r.flagged).length ?? 0, [runs]);

  if (error) {
    return <div className="panel error">Couldn't load runs: {error}</div>;
  }
  if (!runs) {
    return <div className="panel">Loading…</div>;
  }

  return (
    <div className="panel">
      <div className="panel-toolbar">
        <div className="filter-group" role="tablist" aria-label="Filter runs">
          <button className={filter === "all" ? "active" : ""} onClick={() => setFilter("all")}>
            All <span className="count">{runs.length}</span>
          </button>
          <button className={filter === "flagged" ? "active" : ""} onClick={() => setFilter("flagged")}>
            Flagged <span className="count count-flagged">{flaggedCount}</span>
          </button>
          <button className={filter === "clean" ? "active" : ""} onClick={() => setFilter("clean")}>
            Clean <span className="count">{runs.length - flaggedCount}</span>
          </button>
        </div>

        <div className="filter-group">
          <button className={view === "chart" ? "active" : ""} onClick={() => setView("chart")}>
            Chart
          </button>
          <button className={view === "table" ? "active" : ""} onClick={() => setView("table")}>
            View as table
          </button>
        </div>
      </div>

      {view === "chart" ? <RunsChart runs={runs} filter={filter} /> : <RunsTable runs={runs} filter={filter} />}
    </div>
  );
}
