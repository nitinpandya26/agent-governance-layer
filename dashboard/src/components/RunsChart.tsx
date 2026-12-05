import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Run } from "../api";

// Replaces the plain runs table with an interactive scatter: one point per
// run, x = submitted time, y = amount, color = status (the policy outcome -
// the fact that actually matters to a reviewer), a ring marks the subset
// where the agent's own proposal got overridden. Per dataviz skill: status
// is a fixed, non-themed palette (never color-alone - every status also
// carries a legend label and a tooltip/icon), and every value shown here
// stays reachable without hovering via the "View as table" toggle in
// RunsPage, so the tooltip enhances rather than gates.

type Filter = "all" | "flagged" | "clean";

interface Props {
  runs: Run[];
  filter: Filter;
}

interface Point {
  run: Run;
  status: "allow" | "escalate" | "deny" | "pending";
  tMs: number;
  amount: number;
}

const STATUS_LABEL: Record<Point["status"], string> = {
  allow: "Allowed",
  escalate: "Escalated",
  deny: "Denied",
  pending: "Pending",
};

// Fixed status palette (dataviz skill references/palette.md) - never
// themed, never reused for anything but state.
const STATUS_COLOR: Record<Point["status"], string> = {
  allow: "var(--status-good)",
  escalate: "var(--status-warning)",
  deny: "var(--status-critical)",
  pending: "var(--muted)",
};

function niceTicks(max: number, count = 4): number[] {
  if (max <= 0) return [0];
  const rawStep = max / count;
  const magnitude = Math.pow(10, Math.floor(Math.log10(rawStep)));
  const normalized = rawStep / magnitude;
  const niceNormalized = normalized < 1.5 ? 1 : normalized < 3 ? 2 : normalized < 7 ? 5 : 10;
  const step = niceNormalized * magnitude;
  const ticks: number[] = [];
  for (let v = 0; v <= max + step; v += step) ticks.push(Math.round(v));
  return ticks;
}

export default function RunsChart({ runs, filter }: Props) {
  const navigate = useNavigate();
  const [hoverId, setHoverId] = useState<string | null>(null);

  const points: Point[] = useMemo(
    () =>
      runs
        .filter((r) => (filter === "flagged" ? r.flagged : filter === "clean" ? !r.flagged : true))
        .map((run) => {
          const outcome = run.policy?.result.outcome;
          const status: Point["status"] = outcome === "allow" || outcome === "deny" || outcome === "escalate" ? outcome : "pending";
          return { run, status, tMs: new Date(run.created_at).getTime(), amount: run.request_payload.amount };
        }),
    [runs, filter]
  );

  // One tick per distinct calendar day present, so sparse demo data (often
  // clustered on a couple of days) doesn't produce illegible overlapping
  // date labels.
  const dayTicks = useMemo(() => {
    const seen = new Map<string, number>();
    for (const p of points) {
      const day = new Date(p.tMs);
      day.setHours(0, 0, 0, 0);
      const key = day.toISOString().slice(0, 10);
      if (!seen.has(key)) seen.set(key, day.getTime());
    }
    return [...seen.entries()].sort((a, b) => a[1] - b[1]);
  }, [points]);

  if (points.length === 0) {
    return <p className="muted">No runs match this filter.</p>;
  }

  const width = 860;
  const height = 420;
  const padding = { top: 16, right: 20, bottom: 40, left: 64 };
  const plotW = width - padding.left - padding.right;
  const plotH = height - padding.top - padding.bottom;

  const tMin = Math.min(...points.map((p) => p.tMs));
  const tMax = Math.max(...points.map((p) => p.tMs));
  const amountMax = Math.max(...points.map((p) => p.amount));
  const yTicks = niceTicks(amountMax, 4);
  // niceTicks rounds UP to a clean step past the real max (so the top
  // gridline reads e.g. "200k" instead of the data's actual "154.3k") -
  // the scale's domain has to end at that top TICK, not at amountMax
  // itself, or a tick beyond amountMax maps to a y position above the
  // chart's own top edge (and bleeds into the toolbar above it, since the
  // SVG allows overflow for hover rings near the edges).
  const yDomainMax = yTicks[yTicks.length - 1];

  // Amounts in this dataset span orders of magnitude (a handful of large
  // outliers alongside many small ones), so a linear y-scale squeezes
  // almost everything into a thin band near zero. A square-root scale
  // (zero-safe, unlike log) spreads the small values out while still
  // compressing the outliers - tick gridlines are still placed at their
  // real, round amount values, just non-uniformly spaced, which is the
  // correct way to draw a non-linear axis (not a distortion).
  const yScale = (amount: number) => Math.sqrt(Math.max(0, amount));
  const yMaxScaled = Math.max(yScale(yDomainMax), 1);

  const x = (t: number) => padding.left + (tMax === tMin ? plotW / 2 : ((t - tMin) / (tMax - tMin)) * plotW);
  const y = (amount: number) => padding.top + plotH - (yScale(amount) / yMaxScaled) * plotH;

  const hovered = points.find((p) => p.run.id === hoverId) ?? null;

  function openRun(runId: string) {
    navigate(`/runs/${runId}`);
  }

  return (
    <div className="chart-wrap">
      <svg viewBox={`0 0 ${width} ${height}`} className="runs-scatter" role="img" aria-label="Runs by submitted time and amount, colored by policy outcome">
        {yTicks.map((tick) => (
          <g key={tick}>
            <line x1={padding.left} x2={width - padding.right} y1={y(tick)} y2={y(tick)} className="grid-line" />
            <text x={padding.left - 10} y={y(tick) + 4} className="axis-label" textAnchor="end">
              {tick >= 1000 ? `${(tick / 1000).toFixed(tick % 1000 === 0 ? 0 : 1)}k` : tick}
            </text>
          </g>
        ))}
        <text
          x={16}
          y={padding.top + plotH / 2}
          className="axis-title"
          textAnchor="middle"
          transform={`rotate(-90 16 ${padding.top + plotH / 2})`}
        >
          Amount
        </text>

        {dayTicks.map(([key, t]) => (
          <text key={key} x={x(t)} y={height - 14} className="axis-label" textAnchor="middle">
            {key.slice(5)}
          </text>
        ))}
        <text x={width - padding.right} y={height - 2} className="axis-title" textAnchor="end">
          Submitted (by day)
        </text>

        {points.map((p) => {
          const isHovered = p.run.id === hoverId;
          return (
            <g
              key={p.run.id}
              tabIndex={0}
              role="button"
              aria-label={`${p.run.request_payload.requester_name || p.run.request_payload.requester}, ${p.amount.toFixed(0)} ${p.run.request_payload.currency}, ${STATUS_LABEL[p.status]}${p.run.overridden ? ", overridden" : ""}`}
              className="scatter-point"
              onMouseEnter={() => setHoverId(p.run.id)}
              onMouseLeave={() => setHoverId((id) => (id === p.run.id ? null : id))}
              onFocus={() => setHoverId(p.run.id)}
              onBlur={() => setHoverId((id) => (id === p.run.id ? null : id))}
              onClick={() => openRun(p.run.id)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") openRun(p.run.id);
              }}
            >
              {/* generous invisible hit target, bigger than the painted mark (interaction.md) */}
              <circle cx={x(p.tMs)} cy={y(p.amount)} r={14} className="hit-target" />
              {p.run.overridden && (
                <circle cx={x(p.tMs)} cy={y(p.amount)} r={isHovered ? 11 : 9} fill="none" stroke={STATUS_COLOR[p.status]} strokeWidth={2} opacity={0.55} />
              )}
              <circle
                cx={x(p.tMs)}
                cy={y(p.amount)}
                r={isHovered ? 7 : 6}
                fill={STATUS_COLOR[p.status]}
                stroke="var(--surface)"
                strokeWidth={2}
              />
            </g>
          );
        })}
      </svg>

      {hovered && (
        <div
          className="scatter-tooltip"
          style={{
            left: `${(x(hovered.tMs) / width) * 100}%`,
            top: `${(y(hovered.amount) / height) * 100}%`,
          }}
        >
          <div className="tooltip-value">
            {hovered.amount.toFixed(2)} {hovered.run.request_payload.currency}
          </div>
          <div className="tooltip-row">{hovered.run.request_payload.requester_name || hovered.run.request_payload.requester}</div>
          <div className="tooltip-row muted">
            {hovered.run.request_payload.destination_country} &middot; {hovered.run.request_payload.category}
          </div>
          <div className="tooltip-row">
            <span className="tooltip-key" style={{ background: STATUS_COLOR[hovered.status] }} />
            {STATUS_LABEL[hovered.status]}
            {hovered.run.overridden && " — overrode agent's approval"}
          </div>
          <div className="tooltip-row muted mono">{new Date(hovered.tMs).toISOString().slice(0, 19).replace("T", " ")}</div>
        </div>
      )}

      <div className="legend">
        {(["allow", "escalate", "deny"] as const).map((s) => (
          <span key={s} className="legend-item">
            <span className="legend-swatch" style={{ background: STATUS_COLOR[s] }} />
            {STATUS_LABEL[s]}
          </span>
        ))}
        <span className="legend-item">
          <span className="legend-swatch legend-ring" />
          ring = policy overrode the agent's approval
        </span>
      </div>
    </div>
  );
}
