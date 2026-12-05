import { Link } from "react-router-dom";
import { Run } from "../api";
import StatusPill from "./StatusPill";

type Filter = "all" | "flagged" | "clean";

interface Props {
  runs: Run[];
  filter: Filter;
}

// The table view (dataviz skill accessibility check: every value shown in
// a chart must also be reachable without hovering - this is that
// fallback, reachable via the "View as table" toggle in RunsPage).
export default function RunsTable({ runs, filter }: Props) {
  const visible = runs
    .filter((r) => (filter === "flagged" ? r.flagged : filter === "clean" ? !r.flagged : true))
    .sort((a, b) => (a.created_at < b.created_at ? 1 : -1));

  if (visible.length === 0) {
    return <p className="muted">No runs match this filter.</p>;
  }

  return (
    <table className="data-table">
      <thead>
        <tr>
          <th>Submitted</th>
          <th>Requester</th>
          <th>Amount</th>
          <th>Destination</th>
          <th>Category</th>
          <th>Agent decision</th>
          <th>Policy outcome</th>
          <th>Flag</th>
        </tr>
      </thead>
      <tbody>
        {visible.map((run) => {
          const req = run.request_payload;
          const outcome = run.policy?.result.outcome;
          return (
            <tr key={run.id} className={run.flagged ? "row-flagged" : ""}>
              <td className="mono muted">{run.created_at.slice(0, 19).replace("T", " ")}</td>
              <td>
                <Link to={`/runs/${run.id}`}>{req.requester_name || req.requester}</Link>
              </td>
              <td className="mono">
                {req.amount.toFixed(2)} {req.currency}
              </td>
              <td>{req.destination_country}</td>
              <td>{req.category}</td>
              <td>
                {run.decision ? (
                  <StatusPill label={run.decision.decision} kind={run.decision.decision} />
                ) : (
                  <span className="muted">pending</span>
                )}
              </td>
              <td>
                {outcome ? <StatusPill label={outcome} kind={outcome} /> : <span className="muted">pending</span>}
              </td>
              <td>
                {run.overridden ? (
                  <span className="flag-badge flag-override" title="Agent approved; policy overrode it">
                    override
                  </span>
                ) : run.flagged ? (
                  <span className="flag-badge flag-generic">flagged</span>
                ) : (
                  <span className="muted">—</span>
                )}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
