import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { type DeviceFilter, type DeviceList, type DeviceRow, FILTERS, listDevices, messageOf } from "../api";
import { clock, deviceName, percent, unknown } from "../format";
import { StateBadge } from "./StateBadge";

const FILTER_WORDS: Record<DeviceFilter, string> = {
  all: "All",
  watched: "Watched",
  down: "Down",
  away: "Away",
  new: "New",
  not_recognized: "Not recognized",
};

type Props = { /** Change it to fetch again, e.g. after a device was muted elsewhere on the page. */ refresh?: number };

function subLine(device: DeviceRow): string | null {
  if (device.name === null) {
    if (device.reportedName !== null) return `Reports itself as ${device.reportedName}`;
    return device.isPrivate ? "Private address" : "No hostname reported";
  }
  if (device.downAfterMinutes !== null) return `Down after ${device.downAfterMinutes} minutes`;
  return null;
}

function stateOf(device: DeviceRow) {
  if (device.state !== "down" && device.reviewState !== "kept") return device.reviewState;
  return device.state;
}

/** A watched device stays Up until its down-after time passes, so its state alone cannot say "Now". */
function lastSeen(device: DeviceRow): string {
  const answering = device.state === "up" || device.state === "online";
  return answering && device.answeredLastCheck ? "Now" : clock(device.lastSeenAt);
}

/** The device list with its filters and search (R34, R35). Devices needing attention come first. */
export function DeviceTable({ refresh = 0 }: Props) {
  const [filter, setFilter] = useState<DeviceFilter>("all");
  const [query, setQuery] = useState("");
  const [data, setData] = useState<DeviceList | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    listDevices(filter, query)
      .then((next) => {
        if (!live) return;
        setData(next);
        setError(null);
      })
      .catch((cause: unknown) => {
        if (live) setError(messageOf(cause));
      });
    return () => {
      live = false;
    };
  }, [filter, query, refresh]);

  return (
    <section className="card" aria-label="Devices">
      <div className="list-tools">
        <div className="chips" role="group" aria-label="Filter devices">
          {FILTERS.map((key) => (
            <button
              key={key}
              type="button"
              className="chip"
              aria-pressed={filter === key}
              onClick={() => setFilter(key)}
            >
              {FILTER_WORDS[key]}
              {data ? ` ${data.counts[key]}` : ""}
            </button>
          ))}
        </div>
        <input
          type="search"
          className="search"
          aria-label="Search name, IP or hardware address"
          placeholder="Search name, IP or hardware address"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </div>
      {error ? (
        <p role="alert">The devices could not be loaded: {error}</p>
      ) : !data ? (
        <p className="muted" role="status">
          Loading…
        </p>
      ) : data.devices.length === 0 ? (
        <p className="muted">
          {data.counts.all === 0
            ? "No devices yet. The monitor lists each device after the first check."
            : "No device matches."}
        </p>
      ) : (
        <>
          <table className="devices">
            <thead>
              <tr>
                <th>Device</th>
                <th>State</th>
                <th>IP address</th>
                <th>Maker</th>
                <th>Alerts</th>
                <th>Last seen</th>
                <th className="num">7-day uptime</th>
              </tr>
            </thead>
            <tbody>
              {data.devices.map((device) => {
                const sub = subLine(device);
                return (
                  <tr key={device.id}>
                    <td>
                      <Link to={`/devices/${device.id}`} className="device-link">
                        {deviceName(device.name)}
                      </Link>
                      {sub && <div className="muted small">{sub}</div>}
                    </td>
                    <td>
                      <StateBadge state={stateOf(device)} />
                    </td>
                    <td className="mono">{device.ipAddress ?? ""}</td>
                    <td>{unknown(device.maker)}</td>
                    <td>{device.watched ? "Watched" : "Not watched"}</td>
                    <td>{lastSeen(device)}</td>
                    <td className="num">{device.watched ? percent(device.uptime7d) : ""}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="muted small">
            Showing {data.devices.length} of {data.counts.all}. Devices that need attention are listed first. Uptime
            is shown for watched devices only.
          </p>
        </>
      )}
    </section>
  );
}
