import { type KeyboardEvent, type PointerEvent, type ReactNode, useRef, useState } from "react";
import { clock, when } from "../format";

export type Series = {
  name: string;
  colour: string;
  values: (number | null)[];
  /** Figures for the table under the chart, when the points do not hold every value. */
  average?: number | null;
  highest?: number | null;
};

const W = 1000;
const H = 220;
const MAX_LABELS = 6;

type Props = {
  title: string;
  times: string[];
  series: Series[];
  /** How a value reads. Without it the values are counts, and the summary adds them up. */
  format?: (value: number) => string;
  /** The top of the chart, when it should not follow the largest value. */
  top?: number;
  timeLabel?: (iso: string) => string;
  /** What a screen reader calls the graph, when the title does not say which one is shown. */
  label?: string;
  /** Goes beside the title, such as a choice of what to show. */
  controls?: ReactNode;
};

/** Round steps up to at least `max`: 0, 250, 500, 750, 1000. */
export function ticksTo(max: number): number[] {
  const rough = max / 4;
  const size = 10 ** Math.floor(Math.log10(rough));
  const step = ([1, 2, 2.5, 5, 10].find((m) => m * size >= rough * 0.999) ?? 10) * size;
  const count = Math.ceil(max / step - 0.001);
  return Array.from({ length: count + 1 }, (_, i) => Number((i * step).toPrecision(12)));
}

const last = (values: (number | null)[]) => values[values.length - 1] ?? null;

/** The runs of values with nothing missing, so that a gap is drawn as one. */
function stretches(values: (number | null)[]): [number, number][][] {
  const runs: [number, number][][] = [];
  let run: [number, number][] = [];
  values.forEach((v, i) => {
    if (v === null) {
      if (run.length > 0) runs.push(run);
      run = [];
    } else run.push([i, v]);
  });
  if (run.length > 0) runs.push(run);
  return runs;
}

/** A line chart of values over time (PRD-0005 R11, R12; PRD-0007 R23). Null leaves a gap. Point
 *  at it, or focus it and use the arrow keys, to read the values at one time. */
export function LineChart({ title, times, series, format, top, timeLabel = clock, label = title, controls }: Props) {
  const [at, setAt] = useState<number | null>(null);
  const plot = useRef<SVGSVGElement>(null);
  const say = format ?? ((value: number) => Math.round(value).toLocaleString());

  const all = series.flatMap((s) => s.values.filter((v) => v !== null));
  const ticks = ticksTo(top ?? (Math.max(...all, format ? 0 : 1) || 1));
  const max = ticks[ticks.length - 1] ?? 1;
  const moments = times.map((t) => Date.parse(t));
  const from = moments[0] ?? 0;
  const span = (moments[moments.length - 1] ?? 0) - from;
  const x = (i: number) => (span === 0 ? W / 2 : (((moments[i] ?? 0) - from) / span) * W);
  const y = (value: number) => H - (Math.min(value, max) / max) * H;
  const path = (run: [number, number][]) => {
    // One value alone has no length; a short flat line shows it.
    if (run.length === 1 && run[0]) return `${x(run[0][0]) - 2},${y(run[0][1])} ${x(run[0][0]) + 2},${y(run[0][1])}`;
    return run.map(([i, v]) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  };
  const nearest = (wanted: number) => {
    let best = 0;
    moments.forEach((m, i) => {
      if (Math.abs(m - wanted) < Math.abs((moments[best] ?? 0) - wanted)) best = i;
    });
    return best;
  };

  function point(event: PointerEvent) {
    const box = plot.current?.getBoundingClientRect();
    if (!box || box.width === 0) return;
    setAt(nearest(from + ((event.clientX - box.left) / box.width) * span));
  }

  function step(event: KeyboardEvent) {
    const by = event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0;
    if (by === 0) return;
    event.preventDefault();
    setAt((i) => Math.max(0, Math.min(times.length - 1, (i ?? times.length) + by)));
  }

  const summary = series
    .map((s) => {
      if (!format) return `${s.name}: ${s.values.reduce<number>((sum, v) => sum + (v ?? 0), 0).toLocaleString()}`;
      const now = last(s.values);
      return `${s.name}: latest ${now === null ? "none" : format(now)}`;
    })
    .join(", ");
  const shown = at !== null && at < times.length ? at : null;
  const labels = span === 0 ? times.slice(0, 1) : Array.from({ length: MAX_LABELS }, (_, k) =>
    new Date(from + (span * k) / (MAX_LABELS - 1)).toISOString(),
  );

  return (
    <figure className="card chart">
      <figcaption className="title-row">
        <h3>{title}</h3>
        {controls}
        <span className="small muted push">{shown !== null && when(times[shown] ?? "")}</span>
      </figcaption>
      {times.length === 0 ? (
        <p className="muted small">No history yet.</p>
      ) : (
        <>
          <div className="plot">
            <div className="ticks small muted" aria-hidden="true">
              {ticks.map((tick) => (
                <span key={tick} style={{ bottom: `${(tick / max) * 100}%` }}>
                  {say(tick)}
                </span>
              ))}
            </div>
            <svg
              ref={plot}
              viewBox={`0 0 ${W} ${H}`}
              preserveAspectRatio="none"
              role="img"
              aria-label={`${label}. ${summary}.`}
              tabIndex={0}
              onPointerMove={point}
              onPointerDown={point}
              onPointerLeave={() => setAt(null)}
              onKeyDown={step}
              onBlur={() => setAt(null)}
            >
              {ticks.map((tick) => (
                <line key={tick} x1="0" x2={W} y1={y(tick)} y2={y(tick)} className="axis" />
              ))}
              {series.length <= 2 &&
                series.slice(0, 1).flatMap((s) =>
                  stretches(s.values)
                    .filter((run) => run.length > 1)
                    .map((run) => (
                      <polygon
                        key={run[0]?.[0]}
                        points={`${x(run[0]?.[0] ?? 0)},${H} ${path(run)} ${x(run[run.length - 1]?.[0] ?? 0)},${H}`}
                        fill={s.colour}
                        className="area"
                      />
                    )),
                )}
              {series.flatMap((s) =>
                stretches(s.values).map((run) => (
                  <polyline key={`${s.name} ${run[0]?.[0]}`} points={path(run)} fill="none" stroke={s.colour} />
                )),
              )}
              {shown !== null && <line x1={x(shown)} x2={x(shown)} y1="0" y2={H} className="cursor" />}
            </svg>
            <div className="times small muted">
              {labels.map((label) => (
                <span key={label}>{timeLabel(label)}</span>
              ))}
            </div>
          </div>
          <table className="figures small">
            <thead>
              <tr>
                <th>
                  <span className="visually-hidden">Line</span>
                </th>
                <th className="num">{shown === null ? "Now" : "Then"}</th>
                <th className="num">Average</th>
                <th className="num">Highest</th>
              </tr>
            </thead>
            <tbody>
              {series.map((s) => {
                const known = s.values.filter((v) => v !== null);
                const value = shown === null ? last(s.values) : (s.values[shown] ?? null);
                const average =
                  s.average !== undefined ? s.average : known.length ? known.reduce((a, b) => a + b, 0) / known.length : null;
                const highest = s.highest !== undefined ? s.highest : known.length ? Math.max(...known) : null;
                return (
                  <tr key={s.name}>
                    <td>
                      <span className="swatch" style={{ background: s.colour }} /> {s.name}
                    </td>
                    {[value, average, highest].map((v, i) => (
                      <td className="num" key={i}>
                        {v === null ? "None" : say(v)}
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </>
      )}
    </figure>
  );
}
