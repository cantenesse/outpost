import { HEALTH_SPANS, type HealthSpan } from "../api";

const SPAN_NAMES: Record<HealthSpan, string> = {
  "1h": "Last hour",
  "6h": "Last 6 hours",
  "24h": "Last 24 hours",
  "7d": "Last 7 days",
};

/** The range every graph on a page covers. */
export function SpanSelect({ span, onChange }: { span: HealthSpan; onChange: (span: HealthSpan) => void }) {
  return (
    <select aria-label="Time range" value={span} onChange={(e) => onChange(e.target.value as HealthSpan)}>
      {HEALTH_SPANS.map((s) => (
        <option key={s} value={s}>
          {SPAN_NAMES[s]}
        </option>
      ))}
    </select>
  );
}
