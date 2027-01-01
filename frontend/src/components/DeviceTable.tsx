import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  type DeviceFilter,
  type DeviceList,
  type DeviceRow,
  FILTERS,
  listDevices,
  messageOf,
  type TypeBrief,
} from "../api";
import { copyText } from "../clipboard";
import { clock, deviceName, minutesSince, percent, unknown } from "../format";
import { usePoll } from "../usePoll";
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

/** Older than this, the WiFi networks shown may no longer be right. */
const WIFI_STALE_MINUTES = 15;

function wifiNote(readAt: string | null): string {
  if (readAt === null || minutesSince(readAt) < WIFI_STALE_MINUTES) return "";
  return ` WiFi networks were last read at ${clock(readAt)}.`;
}

const OTHER = "other";

type Section = { key: string; name: string; devices: DeviceRow[] };

/** Devices grouped by type, in the order set in Settings, Other last (PRD-0004 R5). The list's
 *  own order is kept within each group (R6). */
function sectionsOf(devices: DeviceRow[], types: TypeBrief[]): Section[] {
  const known = new Set(types.map((t) => t.id));
  const keyOf = (d: DeviceRow) => (d.typeId !== null && known.has(d.typeId) ? d.typeId : OTHER);
  return [...types, { id: OTHER, name: "Other" }].map((t) => ({
    key: t.id,
    name: t.name,
    devices: devices.filter((d) => keyOf(d) === t.id),
  }));
}

/** The rows as tab-separated text, which pastes into a spreadsheet (R13). */
function asText(sections: Section[], wifi: boolean): string {
  const head = ["Device", "Type", "State", "IP address", "MAC address", ...(wifi ? ["WiFi"] : []), "Maker", "Alerts", "Last seen", "7-day uptime"];
  const rows = sections.flatMap((section) =>
    section.devices.map((d) => [
      deviceName(d.name),
      section.name,
      stateOf(d).replace("_", " "),
      d.ipAddress ?? "",
      d.hardwareAddress ?? "",
      ...(wifi ? [d.ssid ?? ""] : []),
      unknown(d.maker),
      d.watched ? "Watched" : "Not watched",
      lastSeen(d),
      d.watched ? percent(d.uptime7d) : "",
    ]),
  );
  // A tab or line break inside a value would shift the columns.
  return [head, ...rows].map((row) => row.map((v) => v.replace(/[\t\r\n]+/g, " ")).join("\t")).join("\n");
}

/** The device list with its filters and search (R34, R35). Devices needing attention come first. */
export function DeviceTable({ refresh = 0 }: Props) {
  const [filter, setFilter] = useState<DeviceFilter>("all");
  const [query, setQuery] = useState("");
  const [data, setData] = useState<DeviceList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [type, setType] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);

  const [polled, setPolled] = useState(0);
  usePoll(() => setPolled((n) => n + 1));

  useEffect(() => setCopied(null), [filter, query, refresh]);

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
  }, [filter, query, refresh, polled]);

  const all = data ? sectionsOf(data.devices, data.types) : [];
  // A chosen type that was deleted since counts as no choice.
  const chosen = data?.typed && all.some((s) => s.key === type) ? type : null;
  const sections = all.filter((s) => chosen === null || s.key === chosen);
  const shown = sections.reduce((sum, s) => sum + s.devices.length, 0);
  const columns = data?.wifiReadAt != null ? 9 : 8;

  async function copy() {
    if (!data) return;
    try {
      await copyText(asText(sections, data.wifiReadAt !== null));
      setCopied(`Copied ${shown} ${shown === 1 ? "device" : "devices"}.`);
    } catch (cause: unknown) {
      setCopied(`The list was not copied: ${messageOf(cause)}`);
    }
  }

  function row(device: DeviceRow) {
    if (!data) return null;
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
        <td className="mono">{device.hardwareAddress ?? ""}</td>
        {data.wifiReadAt !== null && <td>{device.ssid ?? "—"}</td>}
        <td>{unknown(device.maker)}</td>
        <td>{device.watched ? "Watched" : "Not watched"}</td>
        <td>{lastSeen(device)}</td>
        <td className="num">{device.watched ? percent(device.uptime7d) : ""}</td>
      </tr>
    );
  }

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
          aria-label="Search name, IP, hardware address or WiFi network"
          placeholder="Search name, IP, hardware address or WiFi"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </div>
      {data?.typed && (
        <div className="chips type-chips" role="group" aria-label="Filter by type">
          <button type="button" className="chip" aria-pressed={chosen === null} onClick={() => setType(null)}>
            All types
          </button>
          {all.map((section) => (
            <button
              key={section.key}
              type="button"
              className="chip"
              aria-pressed={chosen === section.key}
              onClick={() => setType(section.key)}
            >
              {section.name} {section.devices.length}
            </button>
          ))}
        </div>
      )}
      {error ? (
        <p role="alert">The devices could not be loaded: {error}</p>
      ) : !data ? (
        <p className="muted" role="status">
          Loading…
        </p>
      ) : shown === 0 ? (
        <p className="muted">
          {data.counts.all === 0
            ? "No devices yet. The monitor lists each device after the first check."
            : "No device matches."}
        </p>
      ) : (
        <>
          <div className="table-scroll">
            <table className="devices">
              <thead>
                <tr>
                  <th>Device</th>
                  <th>State</th>
                  <th>IP address</th>
                  <th>MAC address</th>
                  {data.wifiReadAt !== null && <th>WiFi</th>}
                  <th>Maker</th>
                  <th>Alerts</th>
                  <th>Last seen</th>
                  <th className="num">7-day uptime</th>
                </tr>
              </thead>
              {data.typed ? (
                sections
                  .filter((section) => section.devices.length > 0)
                  .map((section) => (
                    <tbody key={section.key}>
                        <tr className="type-row">
                          <th colSpan={columns} scope="rowgroup">
                            {section.name} <span className="muted">{section.devices.length}</span>
                          </th>
                        </tr>
                        {section.devices.map(row)}
                    </tbody>
                  ))
              ) : (
                <tbody>{data.devices.map(row)}</tbody>
              )}
            </table>
          </div>
          <div className="actions">
            <button type="button" onClick={() => void copy()}>
              Copy list
            </button>
            {copied && (
              <span className="small" role="status">
                {copied}
              </span>
            )}
          </div>
          <p className="muted small">
            Showing {shown} of {data.counts.all}. Devices that need attention are listed first
            {data.typed ? " in each type" : ""}. Uptime is shown for watched devices only.{wifiNote(data.wifiReadAt)}
          </p>
        </>
      )}
    </section>
  );
}
