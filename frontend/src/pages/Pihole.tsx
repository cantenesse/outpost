import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getPihole, messageOf, type Pihole as Read, type PiholeDomain, type PiholeFigures } from "../api";
import { LineChart } from "../components/LineChart";
import { sinceWhen } from "../format";

const REFRESH_MS = 60_000;

/** Pi-hole's last 24 hours, with devices by their Outpost names (PRD-0005). */
export function Pihole() {
  const [read, setRead] = useState<Read | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    const load = () =>
      getPihole()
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
  }, []);

  return (
    <main className="pihole">
      <div className="title-row">
        <h1>Pi-hole</h1>
        <div className="buttons push">
          {read?.deviceHealth === true && (
            <Link className="button" to="/pihole/health">
              Device Health
            </Link>
          )}
          {read?.adminUrl != null && (
            <a className="button" href={read.adminUrl} target="_blank" rel="noreferrer">
              Open Pi-hole admin
            </a>
          )}
        </div>
      </div>
      {error !== null && <p role="alert">The figures could not be loaded: {error}</p>}
      {read === null ? (
        error === null && (
          <p className="muted" role="status">
            Loading…
          </p>
        )
      ) : !read.enabled ? (
        <p>
          Pi-hole is off. Turn it on in <Link to="/settings">Settings &gt; Integrations</Link>.
        </p>
      ) : (
        <>
          {read.failingSince !== null ? (
            <p className="tone-warn" role="status">
              ! Pi-hole has not been read since {sinceWhen(read.failingSince)}
              {read.note !== null && `: ${read.note}`}.
              {read.readAt !== null && ` These figures are old, from ${sinceWhen(read.readAt)}.`}
            </p>
          ) : (
            <p className="small muted">
              {read.readAt !== null ? `Last 24 hours. Read ${sinceWhen(read.readAt)}.` : "Waiting for the first read."}
            </p>
          )}
          {read.figures !== null && <Figures figures={read.figures} />}
        </>
      )}
    </main>
  );
}

function Figures({ figures }: { figures: PiholeFigures }) {
  const t = figures.totals;
  const tiles: [string, string][] = [
    ["Lookups", t.lookups.toLocaleString()],
    ["Blocked", t.blocked.toLocaleString()],
    ["Percent blocked", `${t.percentBlocked.toFixed(1)}%`],
    ["Failed lookups", t.failed.toLocaleString()],
    ["Active clients", t.activeClients.toLocaleString()],
    ["Unique domains", t.uniqueDomains.toLocaleString()],
    ["Domains on blocklist", t.blocklist.toLocaleString()],
  ];
  const times = figures.history.map((s) => s.at);
  return (
    <>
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
          title="Lookups over time"
          times={times}
          series={[
            { name: "Lookups", colour: "var(--accent)", values: figures.history.map((s) => s.lookups) },
            { name: "Blocked", colour: "var(--error)", values: figures.history.map((s) => s.blocked) },
          ]}
        />
        <LineChart
          title="Cached and forwarded"
          times={times}
          series={[
            { name: "Cached", colour: "var(--ok)", values: figures.history.map((s) => s.cached) },
            { name: "Forwarded", colour: "var(--warn)", values: figures.history.map((s) => s.forwarded) },
          ]}
        />
      </div>
      <div className="pair three">
        <Top
          title="Busiest devices"
          head="Device"
          rows={figures.clients.map((c) => ({
            key: c.ip,
            label: c.deviceId !== null ? <Link to={`/devices/${c.deviceId}`}>{c.name}</Link> : <span className="mono">{c.ip}</span>,
            count: c.lookups,
          }))}
        />
        <Top title="Most looked up" head="Domain" rows={domains(figures.lookedUp)} />
        <Top title="Most blocked" head="Domain" rows={domains(figures.blocked)} />
      </div>
    </>
  );
}

const domains = (rows: PiholeDomain[]) =>
  rows.map((r) => ({ key: r.domain, label: <span className="mono">{r.domain}</span>, count: r.count }));

type Row = { key: string; label: React.ReactNode; count: number };

function Top({ title, head, rows }: { title: string; head: string; rows: Row[] }) {
  return (
    <section className="card" aria-label={title}>
      <h2>{title}</h2>
      {rows.length === 0 ? (
        <p className="muted small">None.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>{head}</th>
              <th className="num">Lookups</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.key}>
                <td>{row.label}</td>
                <td className="num">{row.count.toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
