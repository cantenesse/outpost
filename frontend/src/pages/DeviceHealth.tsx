import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  getDeviceHealth,
  messageOf,
  type DeviceHealth as Read,
  type HealthSpan,
  type HealthStatus,
} from "../api";
import { LineChart } from "../components/LineChart";
import { SpanSelect } from "../components/SpanSelect";
import { bitRate, clock, duration, shortDate, sinceWhen } from "../format";

const REFRESH_MS = 60_000;

/** How one machine is doing: its use, its network and what feeds the page (PRD-0006). */
export function DeviceHealth() {
  const [span, setSpan] = useState<HealthSpan>("6h");
  const [read, setRead] = useState<Read | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    const load = () =>
      getDeviceHealth(span)
        .then((next) => {
          if (!live) return;
          setRead(next);
          setError(null);
        })
        .catch((cause: unknown) => live && setError(messageOf(cause)));
    void load();
    const timer = window.setInterval(() => void load(), REFRESH_MS);
    return () => {
      live = false;
      window.clearInterval(timer);
    };
  }, [span]);

  return (
    <main className="health">
      <div className="title-row">
        <h1>Device Health</h1>
        <div className="buttons push">
          <SpanSelect span={span} onChange={setSpan} />
          <Link className="button" to="/pihole">
            Back to Pi-hole
          </Link>
        </div>
      </div>
      {error !== null && <p role="alert">The readings could not be loaded: {error}</p>}
      {read === null ? (
        error === null && (
          <p className="muted" role="status">
            Loading…
          </p>
        )
      ) : !read.enabled ? (
        <p>
          Device Health is off. Turn it on in <Link to="/settings">Settings &gt; Integrations</Link>.
        </p>
      ) : (
        <Body read={read} span={span} />
      )}
    </main>
  );
}

const share = (value: number) => `${value.toFixed(1)}%`;
const axisShare = (value: number) => `${Number(value.toFixed(1))}%`;

function Body({ read, span }: { read: Read; span: HealthSpan }) {
  const c = read.current;
  const tiles: [string, string][] = [
    ["CPU", c?.cpu != null ? share(c.cpu) : "No data"],
    ["Memory", c?.memory != null ? share(c.memory) : "No data"],
    ["Disk", c?.disk != null ? share(c.disk) : "No data"],
    ["Uptime", c?.uptime != null ? duration(c.uptime / 60) : "No data"],
  ];
  const timeLabel = span === "7d" ? shortDate : clock;
  return (
    <>
      {read.failingSince !== null ? (
        <p className="tone-warn" role="status">
          ! InfluxDB has not been read since {sinceWhen(read.failingSince)}
          {read.note !== null && `: ${read.note.replace(/\.$/, "")}`}.
          {read.readAt !== null && ` These figures are old, from ${sinceWhen(read.readAt)}.`}
        </p>
      ) : (
        <p className="small muted">
          {read.readAt === null
            ? "Waiting for the first read."
            : `${read.machine}. Read ${sinceWhen(read.readAt)}.`}
          {read.lastReadingAt !== null && ` Last reading ${sinceWhen(read.lastReadingAt)}.`}
        </p>
      )}
      <ul className="statuses" aria-label="Status">
        {read.status.map((s) => (
          <Status key={s.name} status={s} />
        ))}
      </ul>
      <div className="tiles">
        {tiles.map(([label, value]) => (
          <div className="tile" key={label}>
            <b>{value}</b>
            <span>{label}</span>
          </div>
        ))}
      </div>
      <div className="pair">
        <LineChart
          title="CPU and memory"
          times={read.use.map((s) => s.at)}
          top={100}
          format={axisShare}
          timeLabel={timeLabel}
          series={[
            { name: "CPU", colour: "var(--accent)", values: read.use.map((s) => s.cpu) },
            { name: "Memory", colour: "var(--ok)", values: read.use.map((s) => s.memory) },
          ]}
        />
        <LineChart
          title={`Network on ${read.interface}`}
          times={read.net.map((s) => s.at)}
          format={bitRate}
          timeLabel={timeLabel}
          series={[
            { name: "In", colour: "var(--accent)", values: read.net.map((s) => s.received * 8) },
            { name: "Out", colour: "var(--ok)", values: read.net.map((s) => s.sent * 8) },
          ]}
        />
      </div>
    </>
  );
}

const WORDS = { working: "Working", failing: "Failing", waiting: "Waiting", off: "Off" };
const BADGES = { working: "up", failing: "down", waiting: "no_data", off: "no_data" };

function Status({ status }: { status: HealthStatus }) {
  return (
    <li>
      {status.name} <span className={`badge ${BADGES[status.state]}`}>{WORDS[status.state]}</span>
    </li>
  );
}
