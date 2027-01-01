import { useState } from "react";
import { ApiError, type ReviewDevice, type ReviewList, keepDevices, messageOf } from "../api";
import { plural, unknown } from "../format";
import { PrivateAddressNote } from "./PrivateAddressNote";
import { TypeSelect } from "./TypeSelect";

type Row = { name: string; watched: boolean; typeId: string };
type Props = { devices: ReviewDevice[]; types: ReviewList["types"]; onDone: (review: ReviewList) => void };

/** After the first scan: name several devices, choose which to watch, keep them in one step (R3). */
export function FirstScanTable({ devices, types, onDone }: Props) {
  const [rows, setRows] = useState<Record<string, Row>>({});
  const [busy, setBusy] = useState(false);
  const [problems, setProblems] = useState<string[]>([]);

  const row = (id: string): Row => rows[id] ?? {
    name: "",
    watched: false,
    typeId: devices.find((d) => d.id === id)?.typeId ?? "",
  };
  const set = (id: string, change: Partial<Row>) => setRows({ ...rows, [id]: { ...row(id), ...change } });
  const named = devices.filter((d) => row(d.id).name.trim() !== "");

  async function keep() {
    setBusy(true);
    setProblems([]);
    try {
      onDone(
        await keepDevices(
          named.map((d) => {
            const { name, watched, typeId } = row(d.id);
            return { id: d.id, name: name.trim(), watched, typeId: typeId || null };
          }),
        ),
      );
      setRows({});
    } catch (cause: unknown) {
      setProblems(cause instanceof ApiError && cause.messages.length > 0 ? cause.messages : [messageOf(cause)]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" aria-label="Name the devices you know">
      <p>
        <b>The first scan found {plural(devices.length, "device")}.</b> None of them raised an alert.
      </p>
      <p className="muted">
        Name the devices you know and choose which to watch. The rest stay here until you decide.
      </p>
      <table>
        <thead>
          <tr>
            <th>Maker</th>
            <th>Reports itself as</th>
            <th>IP address</th>
            <th>Name</th>
            <th>Type</th>
            <th>Watch</th>
          </tr>
        </thead>
        <tbody>
          {devices.map((device) => {
            const address = device.addresses[0];
            const ip = address?.ipAddress ?? device.id;
            return (
              <tr key={device.id}>
                <td>{unknown(address?.maker ?? null)}</td>
                <td>
                  {unknown(address?.reportedName ?? null)}
                  {address?.isPrivate && (
                    <>
                      {" "}
                      <span className="tag">Private address</span>
                    </>
                  )}
                </td>
                <td className="mono">{address?.ipAddress ?? ""}</td>
                <td>
                  <input
                    type="text"
                    aria-label={`Name for ${ip}`}
                    placeholder="Type a name"
                    value={row(device.id).name}
                    onChange={(e) => set(device.id, { name: e.target.value })}
                  />
                </td>
                <td>
                  <TypeSelect
                    label={`Type for ${ip}`}
                    types={types}
                    value={row(device.id).typeId}
                    onChange={(typeId) => set(device.id, { typeId })}
                  />
                </td>
                <td>
                  <input
                    type="checkbox"
                    aria-label={`Watch ${ip}`}
                    checked={row(device.id).watched}
                    onChange={(e) => set(device.id, { watched: e.target.checked })}
                  />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {devices.some((d) => d.addresses.some((a) => a.isPrivate)) && <PrivateAddressNote />}
      {problems.length > 0 && (
        <div role="alert">
          The devices were not kept:
          <ul>
            {problems.map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
          </ul>
        </div>
      )}
      <button type="button" className="primary" onClick={() => void keep()} disabled={busy || named.length === 0}>
        Keep {plural(named.length, "named device")}
      </button>
    </section>
  );
}
