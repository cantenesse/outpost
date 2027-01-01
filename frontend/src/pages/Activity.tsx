import { useEffect, useState } from "react";
import {
  ACTIVITY_FILTERS,
  type ActivityEntry,
  type ActivityFilter,
  type AlertInfo,
  type DeviceRow,
  listActivity,
  listDevices,
  messageOf,
} from "../api";
import { useSearchParams } from "react-router-dom";
import { ActivityDevice } from "../components/ActivityDevice";
import { ActivityUndo } from "../components/ActivityUndo";
import { ActivityWhat } from "../components/ActivityWhat";
import { AlertCell } from "../components/AlertCell";
import { deviceName, when } from "../format";
import { Measures } from "./Measures";

const FILTER_WORDS: Record<ActivityFilter, string> = {
  all: "All",
  state: "Down and up",
  new: "New devices",
  changes: "Your changes",
  monitor: "Monitor",
  discord: "Discord",
  dns: "DNS",
};

function filterFrom(value: string | null): ActivityFilter {
  return ACTIVITY_FILTERS.find((key) => key === value) ?? "all";
}

type Loaded = { entries: ActivityEntry[]; total: number; hasMore: boolean };

/** Everything the monitor recorded and every change Chris made, newest first (R56–R59). */
export function Activity() {
  // Chat's "From:" links open Activity filtered, e.g. /activity?kind=new.
  const [params] = useSearchParams();
  const [filter, setFilter] = useState<ActivityFilter>(() => filterFrom(params.get("kind")));
  const [deviceId, setDeviceId] = useState<string | null>(() => params.get("device"));
  const [reload, setReload] = useState(0);
  const [devices, setDevices] = useState<DeviceRow[]>([]);
  const [data, setData] = useState<Loaded | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dnsOn, setDnsOn] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);

  useEffect(() => {
    listDevices()
      .then((list) => setDevices(list.devices))
      .catch(() => setDevices([]));
  }, []);

  useEffect(() => {
    let live = true;
    setData(null);
    listActivity(filter, deviceId)
      .then((page) => {
        if (!live) return;
        setData(page);
        setDnsOn(page.dns);
        setError(null);
      })
      .catch((cause: unknown) => {
        if (live) setError(messageOf(cause));
      });
    return () => {
      live = false;
    };
  }, [filter, deviceId, reload]);

  async function loadOlder() {
    if (data === null) return;
    setLoadingMore(true);
    try {
      const page = await listActivity(filter, deviceId, data.entries.length);
      setData({ entries: [...data.entries, ...page.entries], total: page.total, hasMore: page.hasMore });
    } catch (cause: unknown) {
      setError(messageOf(cause));
    } finally {
      setLoadingMore(false);
    }
  }

  function marked(alert: AlertInfo) {
    setData((current) =>
      current === null
        ? current
        : {
            ...current,
            entries: current.entries.map((entry) =>
              entry.alert?.id === alert.id ? { ...entry, alert } : entry,
            ),
          },
    );
  }

  return (
    <main className="narrow">
      <h1>
        Activity <span className="muted small">Everything the monitor recorded, newest first</span>
      </h1>
      <section className="card" aria-label="Activity">
        <div className="list-tools">
          <div className="chips" role="group" aria-label="Filter activity">
            {ACTIVITY_FILTERS.filter((key) => key !== "dns" || dnsOn || filter === "dns").map((key) => (
              <button
                key={key}
                type="button"
                className="chip"
                aria-pressed={filter === key}
                onClick={() => setFilter(key)}
              >
                {FILTER_WORDS[key]}
              </button>
            ))}
          </div>
          <select
            aria-label="Device"
            value={deviceId ?? ""}
            onChange={(event) => setDeviceId(event.target.value === "" ? null : event.target.value)}
          >
            <option value="">Any device</option>
            {devices.map((device) => (
              <option key={device.id} value={device.id}>
                {deviceName(device.name)}
                {device.ipAddress ? `, ${device.ipAddress}` : ""}
              </option>
            ))}
          </select>
        </div>
        {error ? (
          <p role="alert">Activity could not be loaded: {error}</p>
        ) : !data ? (
          <p className="muted" role="status">
            Loading…
          </p>
        ) : data.entries.length === 0 ? (
          <p className="muted">Nothing recorded here yet.</p>
        ) : (
          <>
            <table className="activity">
              <thead>
                <tr>
                  <th>When</th>
                  <th>What</th>
                  <th>Device</th>
                  <th>Detail</th>
                  <th>Alert</th>
                </tr>
              </thead>
              <tbody>
                {data.entries.map((entry) => (
                  <tr key={entry.id}>
                    <td className="nowrap">{when(entry.at)}</td>
                    <td>
                      <ActivityWhat entry={entry} />
                    </td>
                    <td>
                      <ActivityDevice entry={entry} />
                    </td>
                    <td>
                      {entry.detail}
                      <ActivityUndo entry={entry} onUndone={() => setReload((n) => n + 1)} />
                    </td>
                    <td className="small">
                      <AlertCell entry={entry} onMarked={marked} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="muted small">
              Showing {data.entries.length} of {data.total}.{" "}
              {data.hasMore && (
                <button type="button" className="link" disabled={loadingMore} onClick={loadOlder}>
                  Older
                </button>
              )}
            </p>
          </>
        )}
      </section>
      <Measures />
    </main>
  );
}
