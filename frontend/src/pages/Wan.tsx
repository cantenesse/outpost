import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getWan, type HealthSpan, messageOf, startSpeedTest, type Wan as Read, type WanLine, type WanRouter, type WanState } from "../api";
import { LineChart } from "../components/LineChart";
import { SpanSelect } from "../components/SpanSelect";
import { ViewChips } from "../components/ViewChips";
import { bitRate, clock, duration, shortDate, sinceWhen } from "../format";

const REFRESH_MS = 30_000;
/** While a speed test runs, look for its result more often. */
const RUNNING_MS = 3_000;

const COLOURS = ["var(--muted)", "var(--accent)", "var(--ok)", "var(--warn)"];

/** The internet connection: whether it works, how fast it is and how the router is (PRD-0007). */
export function Wan() {
  const [span, setSpan] = useState<HealthSpan>("24h");
  const [read, setRead] = useState<Read | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [asked, setAsked] = useState<string | null>(null);

  const load = useCallback(
    (live: () => boolean) =>
      getWan(span)
        .then((next) => {
          if (!live()) return;
          setRead(next);
          setError(null);
        })
        .catch((cause: unknown) => live() && setError(messageOf(cause))),
    [span],
  );

  const running = read?.speedRunning === true;
  useEffect(() => {
    let on = true;
    const live = () => on;
    void load(live);
    const timer = window.setInterval(() => void load(live), running ? RUNNING_MS : REFRESH_MS);
    return () => {
      on = false;
      window.clearInterval(timer);
    };
  }, [load, running]);

  async function runSpeedTest() {
    setAsked(null);
    try {
      await startSpeedTest();
      await load(() => true);
    } catch (cause: unknown) {
      setAsked(messageOf(cause));
    }
  }

  return (
    <main className="health">
      <div className="title-row">
        <h1>WAN</h1>
        <div className="buttons push">
          <SpanSelect span={span} onChange={setSpan} />
        </div>
      </div>
      {error !== null && <p role="alert">The WAN page could not be loaded: {error}</p>}
      {read === null ? (
        error === null && (
          <p className="muted" role="status">
            Loading…
          </p>
        )
      ) : !read.enabled ? (
        <p>
          The WAN module is off. Turn it on in <Link to="/settings">Settings &gt; Integrations</Link>.
        </p>
      ) : (
        <Body read={read} span={span} onSpeedTest={() => void runSpeedTest()} problem={asked} />
      )}
    </main>
  );
}

const ms = (value: number) => `${value < 10 ? Number(value.toFixed(1)) : Math.round(value)} ms`;
const lost = (value: number) => `${value < 10 ? Number(value.toFixed(1)) : Math.round(value)}%`;
const mbps = (value: number) => `${Math.round(value).toLocaleString()} Mb/s`;

const STATES: Record<WanState, { badge: string; words: string }> = {
  waiting: { badge: "no_data", words: "Waiting for the first check" },
  working: { badge: "up", words: "Internet: working" },
  silent: { badge: "no_data", words: "Internet: no answer to the last pings" },
  poor: { badge: "down", words: "Internet: poor connection" },
  internet_down: { badge: "down", words: "Internet: down" },
  router_unreachable: { badge: "down", words: "Router: not answering" },
  no_data: { badge: "no_data", words: "Not being checked" },
};

const EVENTS: Partial<Record<WanState, string>> = {
  internet_down: "Internet down",
  router_unreachable: "Router not answering",
  poor: "Poor connection",
};

type BodyProps = { read: Read; span: HealthSpan; onSpeedTest: () => void; problem: string | null };

function Body({ read, span, onSpeedTest, problem }: BodyProps) {
  const state = STATES[read.state];
  const [quality, setQuality] = useState<"ms" | "loss">("ms");
  const timeLabel = span === "7d" ? shortDate : clock;
  const name = (t: { address: string; isRouter: boolean }) => (t.isRouter ? `Router ${t.address}` : t.address);
  const lines = (of: "ms" | "loss") =>
    read.pings.map((p, i) => ({ name: name(p), colour: COLOURS[i % COLOURS.length] ?? "", values: p[of] }));
  return (
    <>
      <p role="status">
        <span className={`badge ${state.badge}`}>{state.words}</span>{" "}
        <span className="small muted">
          {read.since !== null && `Since ${sinceWhen(read.since)}. `}
          {read.checkedAt !== null && `Checked ${sinceWhen(read.checkedAt)}.`}
        </span>
      </p>
      {read.note !== null && <p className="tone-warn">! {read.note.replace(/\.$/, "")}. These figures are old.</p>}
      {read.targets.length > 0 && (
        <div className="tiles">
          {read.targets.map((t) => (
            <div className={`tile${t.ms === null ? " alarm" : ""}`} key={t.address}>
              <b>{t.ms === null ? "Silent" : ms(t.ms)}</b>
              <span>
                {name(t)}, {lost(t.loss)} lost
              </span>
            </div>
          ))}
        </div>
      )}
      <LineChart
        title="Connection quality"
        label={`Connection quality, ${quality === "ms" ? "Latency" : "Lost pings"}`}
        times={read.times}
        format={quality === "ms" ? ms : lost}
        timeLabel={timeLabel}
        series={lines(quality)}
        controls={
          <ViewChips
            label="Quality to show"
            views={[
              ["ms", "Latency"],
              ["loss", "Lost pings"],
            ]}
            shown={quality}
            onPick={setQuality}
          />
        }
      />
      <Speed read={read} onSpeedTest={onSpeedTest} problem={problem} />
      <Router router={read.router} timeLabel={timeLabel} />
      <section className="card" aria-labelledby="wan-events">
        <h2 id="wan-events">Events</h2>
        {read.events.length === 0 ? (
          <p className="muted small">No outages or poor connections yet.</p>
        ) : (
          <ul className="plain">
            {read.events.map((e) => (
              <li key={e.startedAt}>
                <b>{EVENTS[e.kind] ?? e.kind}</b>, {sinceWhen(e.startedAt)},{" "}
                {e.endedAt === null
                  ? "not over yet"
                  : `for ${duration((Date.parse(e.endedAt) - Date.parse(e.startedAt)) / 60_000)}`}
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

function Speed({ read, onSpeedTest, problem }: Omit<BodyProps, "span">) {
  const last = read.speeds[read.speeds.length - 1];
  const every = read.speedHours === null ? "Only when you ask." : `Every ${duration(read.speedHours * 60)}.`;
  const why = problem ?? read.speedNote;
  return (
    <section aria-labelledby="wan-speed">
      <div className="title-row">
        <h2 id="wan-speed">Speed</h2>
        <span className="small muted">
          {last !== undefined && `Tested ${sinceWhen(last.at)}. `}
          {every}
        </span>
        <button type="button" className="push" disabled={read.speedRunning} onClick={onSpeedTest}>
          {read.speedRunning ? "Testing…" : "Run a speed test"}
        </button>
      </div>
      {why !== null && <p className="tone-warn">! The last speed test failed: {why.replace(/\.$/, "")}.</p>}
        <div className="tiles two">
          <div className="tile">
            <b>{last ? mbps(last.down) : "No data"}</b>
            <span>Download</span>
          </div>
          <div className="tile">
            <b>{last ? mbps(last.up) : "No data"}</b>
            <span>Upload</span>
          </div>
        </div>
        <LineChart
          title="Speed, last 7 days"
          times={read.speeds.map((s) => s.at)}
          format={mbps}
          timeLabel={shortDate}
          series={[
            { name: "Download", colour: "var(--accent)", values: read.speeds.map((s) => s.down) },
            { name: "Upload", colour: "var(--ok)", values: read.speeds.map((s) => s.up) },
          ]}
        />
    </section>
  );
}

const share = (value: number) => `${Number(value.toFixed(1))}%`;
const portColour = (i: number) => `var(--line-${(i % 8) + 1})`;
const figures = ({ values, average, highest }: WanLine) => ({ values, average, highest });

/** Bytes a second as the bits that connections are sold in. */
function traffic(name: string, colour: string, line: WanLine) {
  const bits = (v: number | null) => (v === null ? null : v * 8);
  return {
    name,
    colour,
    values: line.values.map(bits),
    average: bits(line.average),
    highest: bits(line.highest),
  };
}

type TrafficView = "internet" | "in" | "out";

/** The internet port's traffic, or every port's one way at a time, in one card. */
function WanTraffic({ router, timeLabel }: { router: WanRouter; timeLabel: (iso: string) => string }) {
  const [picked, setPicked] = useState<TrafficView>("internet");
  const views: [TrafficView, string][] = [
    ["internet", `${router.port} traffic`],
    ["in", "Incoming traffic by port"],
    ["out", "Outgoing traffic by port"],
  ];
  const hasPorts = router.ports.length > 0;
  const view = hasPorts ? picked : "internet";
  const series =
    view === "internet"
      ? [traffic("Download", "var(--accent)", router.received), traffic("Upload", "var(--ok)", router.sent)]
      : router.ports.map((p, i) => traffic(p.name, portColour(i), view === "in" ? p.received : p.sent));
  return (
    <LineChart
      title="WAN traffic"
      label={`WAN traffic, ${views.find(([key]) => key === view)?.[1]}`}
      times={router.times}
      format={bitRate}
      timeLabel={timeLabel}
      series={series}
      controls={
        hasPorts && <ViewChips label="Traffic to show" views={views} shown={view} onPick={setPicked} />
      }
    />
  );
}

function Router({ router, timeLabel }: { router: WanRouter | null; timeLabel: (iso: string) => string }) {
  if (router === null) {
    return (
      <p className="small muted">
        For the router’s uptime, traffic and port errors, turn on Router under WAN in{" "}
        <Link to="/settings">Settings &gt; Integrations</Link>.
      </p>
    );
  }
  const tiles: [string, string][] = [
    ["Uptime", router.uptime === null ? "No data" : duration(router.uptime / 60)],
    [`Errors on ${router.port} since it started`, router.errors === null ? "No data" : router.errors.toLocaleString()],
    ["CPU", router.cpu === null ? "No data" : share(router.cpu)],
    ["Memory", router.memory === null ? "No data" : share(router.memory)],
  ];
  return (
    <section aria-labelledby="wan-router-title">
      <div className="title-row">
        <h2 id="wan-router-title">Router</h2>
        <span className="small muted">
          {router.readAt === null ? "Waiting for the first read." : `Read ${sinceWhen(router.readAt)}.`}
        </span>
      </div>
      {router.failingSince !== null && (
        <p className="tone-warn">
          ! Not read since {sinceWhen(router.failingSince)}
          {router.note !== null && `: ${router.note.replace(/\.$/, "")}`}. These figures are old.
        </p>
      )}
      <div className="tiles">
        {tiles.map(([label, value]) => (
          <div className="tile" key={label}>
            <b>{value}</b>
            <span>{label}</span>
          </div>
        ))}
      </div>
      <WanTraffic router={router} timeLabel={timeLabel} />
      {(router.cpuLine.now !== null || router.memoryLine.now !== null) && (
        <LineChart
          title="Router CPU and memory"
          times={router.times}
          top={100}
          format={share}
          timeLabel={timeLabel}
          series={[
            { name: "CPU", colour: "var(--accent)", ...figures(router.cpuLine) },
            { name: "Memory", colour: "var(--ok)", ...figures(router.memoryLine) },
          ]}
        />
      )}
    </section>
  );
}
