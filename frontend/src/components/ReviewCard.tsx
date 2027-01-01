import { type FormEvent, useState } from "react";
import {
  ApiError,
  type ReviewDevice,
  type ReviewList,
  keepDevices,
  markNotRecognized,
  mergeDevice,
  messageOf,
} from "../api";
import { clock, deviceName, shortDate, unknown, when } from "../format";
import { PrivateAddressNote } from "./PrivateAddressNote";
import { StateBadge } from "./StateBadge";
import { TypeSelect } from "./TypeSelect";

type Props = {
  device: ReviewDevice;
  keptDevices: ReviewList["keptDevices"];
  types: ReviewList["types"];
  onDone: (review: ReviewList) => void;
};

type Mode = "choose" | "keep" | "merge";

function timesOnNetwork(device: ReviewDevice): string {
  const times = device.timesOnNetwork.map((t) =>
    t.endedAt === null
      ? `${shortDate(t.startedAt)} from ${clock(t.startedAt)}, still on`
      : `${shortDate(t.startedAt)} from ${clock(t.startedAt)} to ${clock(t.endedAt)}`,
  );
  return `${times.length}: ${times.join("; ")}`;
}

/** One device in Review: what the monitor saw, and keep, merge or mark Not recognized (R24–R27, R30). */
export function ReviewCard({ device, keptDevices, types, onDone }: Props) {
  const [mode, setMode] = useState<Mode>("choose");
  const [name, setName] = useState("");
  const [watched, setWatched] = useState(true);
  const [typeId, setTypeId] = useState(device.typeId ?? "");
  const [target, setTarget] = useState("");
  const [busy, setBusy] = useState(false);
  const [problems, setProblems] = useState<string[]>([]);
  const address = device.addresses[0];
  const isPrivate = device.addresses.some((a) => a.isPrivate);
  const flagged = device.reviewState === "not_recognized";

  async function run(action: () => Promise<ReviewList>) {
    setBusy(true);
    setProblems([]);
    try {
      onDone(await action());
    } catch (cause: unknown) {
      setProblems(cause instanceof ApiError && cause.messages.length > 0 ? cause.messages : [messageOf(cause)]);
      setBusy(false);
    }
  }

  function keep(event: FormEvent) {
    event.preventDefault();
    if (name.trim() === "") {
      setProblems(["Give the device a name to keep it."]);
      return;
    }
    void run(() => keepDevices([{ id: device.id, name: name.trim(), watched, typeId: typeId || null }]));
  }

  function merge(event: FormEvent) {
    event.preventDefault();
    if (target === "") {
      setProblems(["Pick the device it is the same as."]);
      return;
    }
    void run(() => mergeDevice(device.id, target));
  }

  const title = deviceName(device.name);
  return (
    <article className={`card review${flagged ? " flag" : ""}`} aria-label={`${title} ${address?.ipAddress ?? ""}`}>
      <header className="title-row">
        <h2>{title}</h2>
        <StateBadge state={device.reviewState} />
        {device.onNetworkNow ? (
          <span className="badge online">
            <span aria-hidden="true">●</span> On the network now
          </span>
        ) : (
          <span className="badge away">
            <span aria-hidden="true">□</span> Away since {clock(device.lastSeenAt)}
          </span>
        )}
        {isPrivate && <span className="tag">Private address</span>}
      </header>
      <div className="row">
        <dl className="facts">
          <dt>Maker</dt>
          <dd>{unknown(address?.maker ?? null)}</dd>
          <dt>Reports itself as</dt>
          <dd>{unknown(address?.reportedName ?? null)}</dd>
          <dt>IP address</dt>
          <dd className="mono">{address?.ipAddress ?? ""}</dd>
          {address?.ssid && (
            <>
              <dt>WiFi network</dt>
              <dd>{address.ssid}</dd>
            </>
          )}
          <dt>Hardware address</dt>
          <dd className="mono">{device.addresses.map((a) => a.hardwareAddress).join(", ")}</dd>
          <dt>First seen</dt>
          <dd>{when(device.firstSeenAt)}</dd>
          {flagged && (
            <>
              <dt>Times on the network</dt>
              <dd>{timesOnNetwork(device)}</dd>
            </>
          )}
        </dl>
        <div className="decide">
          {isPrivate && <PrivateAddressNote />}
          {flagged && device.markedNotRecognizedAt && (
            <p className="small">
              You marked this Not recognized on {shortDate(device.markedNotRecognizedAt)}. It stays here until you
              keep it, say what it is, or remove it.
            </p>
          )}
          {mode === "choose" && (
            <div className="actions">
              <button type="button" className="primary" onClick={() => setMode("keep")}>
                Name it and keep it
              </button>
              <button type="button" onClick={() => setMode("merge")} disabled={keptDevices.length === 0}>
                Same as a device I already have
              </button>
              {!flagged && (
                <button type="button" onClick={() => void run(() => markNotRecognized(device.id))} disabled={busy}>
                  I do not recognize it
                </button>
              )}
            </div>
          )}
          {mode === "keep" && (
            <form aria-label={`Keep ${address?.ipAddress ?? title}`} onSubmit={keep}>
              <div className="field">
                <label htmlFor={`name-${device.id}`}>Name</label>
                <input id={`name-${device.id}`} type="text" value={name} onChange={(e) => setName(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor={`type-${device.id}`}>Type</label>
                <TypeSelect id={`type-${device.id}`} types={types} value={typeId} onChange={setTypeId} />
              </div>
              <label className="toggle">
                <input type="checkbox" checked={watched} onChange={(e) => setWatched(e.target.checked)} />
                Watch it: tell me when it goes down.
              </label>
              <div className="actions">
                <button type="submit" className="primary" disabled={busy}>
                  Keep device
                </button>
                <button type="button" onClick={() => setMode("choose")}>
                  Cancel
                </button>
              </div>
            </form>
          )}
          {mode === "merge" && (
            <form aria-label={`Merge ${address?.ipAddress ?? title}`} onSubmit={merge}>
              <div className="field">
                <label htmlFor={`same-${device.id}`}>Same as</label>
                <select id={`same-${device.id}`} value={target} onChange={(e) => setTarget(e.target.value)}>
                  <option value="">Pick a device</option>
                  {keptDevices.map((kept) => (
                    <option key={kept.id} value={kept.id}>
                      {deviceName(kept.name)}
                    </option>
                  ))}
                </select>
                <span className="muted small">
                  Its hardware address is added to that device, which keeps its name, settings and history.
                </span>
              </div>
              <div className="actions">
                <button type="submit" className="primary" disabled={busy}>
                  Add to that device
                </button>
                <button type="button" onClick={() => setMode("choose")}>
                  Cancel
                </button>
              </div>
            </form>
          )}
          {problems.length > 0 && (
            <div role="alert">
              <ul>
                {problems.map((problem) => (
                  <li key={problem}>{problem}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>
    </article>
  );
}
