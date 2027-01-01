import { type ChangeEvent, type FormEvent, useEffect, useState } from "react";
import {
  addDeviceType,
  applyImport,
  deleteDeviceType,
  type DeviceType,
  getDeviceTypes,
  type ImportProblem,
  type ImportResult,
  messageOf,
  moveDeviceType,
  previewImport,
  renameDeviceType,
} from "../api";
import { deviceName, plural } from "../format";

function Row(props: {
  type: DeviceType;
  first: boolean;
  last: boolean;
  run: (change: () => Promise<DeviceType[]>) => Promise<boolean>;
}) {
  const { type, run } = props;
  const [name, setName] = useState(type.name);
  const changed = name.trim() !== type.name;

  function remove() {
    const after = type.devices === 0 ? "No device has it." : `${plural(type.devices, "device")} will become Other.`;
    if (window.confirm(`Delete the type ${type.name}? ${after}`)) void run(() => deleteDeviceType(type.id));
  }

  return (
    <li>
      <form
        className="actions"
        onSubmit={(event) => {
          event.preventDefault();
          if (changed) void run(() => renameDeviceType(type.id, name));
        }}
      >
        <input type="text" aria-label={`Name of ${type.name}`} value={name} onChange={(e) => setName(e.target.value)} />
        {changed && <button type="submit">Rename</button>}
        <span className="small muted">{plural(type.devices, "device")}</span>
        <span className="actions push">
          <button type="button" aria-label={`Move ${type.name} up`} disabled={props.first} onClick={() => void run(() => moveDeviceType(type.id, "up"))}>
            ↑
          </button>
          <button type="button" aria-label={`Move ${type.name} down`} disabled={props.last} onClick={() => void run(() => moveDeviceType(type.id, "down"))}>
            ↓
          </button>
          <button type="button" aria-label={`Delete ${type.name}`} onClick={remove}>
            Delete
          </button>
        </span>
      </form>
    </li>
  );
}

function Problems({ title, lines }: { title: string; lines: ImportProblem[] }) {
  if (lines.length === 0) return null;
  return (
    <details>
      <summary>
        {title}: {lines.length}
      </summary>
      <ul className="small">
        {lines.map((p) => (
          <li key={p.line}>
            Line {p.line}: {p.reason}. <span className="mono">{p.text}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}

function Import({ onApplied }: { onApplied: () => void }) {
  const [text, setText] = useState("");
  const [result, setResult] = useState<ImportResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function send(call: (text: string) => Promise<ImportResult>, body: string) {
    setBusy(true);
    setError(null);
    try {
      const next = await call(body);
      setResult(next);
      if (next.applied) onApplied();
    } catch (cause: unknown) {
      setError(messageOf(cause));
    } finally {
      setBusy(false);
    }
  }

  async function choose(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    // So that choosing the same file again reads it again.
    event.target.value = "";
    if (!file) return;
    setResult(null);
    const body = await file.text();
    setText(body);
    await send(previewImport, body);
  }

  return (
    <div className="field">
      <label htmlFor="type-import">Fill in from a file</label>
      <span className="small muted">
        One device per line: <span className="mono">MAC|name|type</span>. Nothing changes until you apply it. A name is
        only filled in for a device that has none.
      </span>
      <input id="type-import" type="file" accept=".txt,text/plain" disabled={busy} onChange={(e) => void choose(e)} />
      {error && <p role="alert">The file was not imported: {error}</p>}
      {result && (
        <>
          <p role="status">
            {result.applied ? "Changed" : "Will change"} {plural(result.changes.length, "device")}. Already right:{" "}
            {result.unchanged}.{result.newTypes.length > 0 && ` New types: ${result.newTypes.join(", ")}.`}
          </p>
          {!result.applied && result.changes.length > 0 && (
            <>
              <ul className="small import-changes">
                {result.changes.map((c) => (
                  <li key={c.deviceId}>
                    {deviceName(c.name)} <span className="mono muted">{c.hardwareAddress}</span>: {c.typeFrom} → {c.typeTo}
                    {c.newName !== null && " (name filled in)"}
                  </li>
                ))}
              </ul>
              <button type="button" className="primary" disabled={busy} onClick={() => void send(applyImport, text)}>
                Apply
              </button>
            </>
          )}
          <Problems title="Lines that match no device" lines={result.unmatched} />
          <Problems title="Lines that cannot be used" lines={result.unreadable} />
        </>
      )}
    </div>
  );
}

/** The device types, and filling them in from a file (PRD-0004 R1 to R3, R9 to R11). */
export function DeviceTypesSection() {
  const [types, setTypes] = useState<DeviceType[] | null>(null);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);

  function load() {
    getDeviceTypes()
      .then(setTypes)
      .catch((cause: unknown) => setError(messageOf(cause)));
  }

  useEffect(load, []);

  async function run(change: () => Promise<DeviceType[]>): Promise<boolean> {
    setError(null);
    try {
      setTypes(await change());
      return true;
    } catch (cause: unknown) {
      setError(messageOf(cause));
      return false;
    }
  }

  async function add(event: FormEvent) {
    event.preventDefault();
    if (await run(() => addDeviceType(name))) setName("");
  }

  return (
    <section className="card" aria-labelledby="s-types">
      <h2 id="s-types">Device types</h2>
      <p className="small muted">
        The Devices page is grouped in this order. A device without one of these types is Other.
      </p>
      {error && <p role="alert">Device types: {error}</p>}
      {types && (
        <ul className="type-list">
          {types.map((type, index) => (
            <Row
              key={`${type.id}:${type.name}`}
              type={type}
              first={index === 0}
              last={index === types.length - 1}
              run={run}
            />
          ))}
        </ul>
      )}
      <form className="field" onSubmit={add}>
        <label htmlFor="new-type">New type</label>
        <span className="unit">
          <input id="new-type" type="text" value={name} onChange={(e) => setName(e.target.value)} />
          <button type="submit" disabled={name.trim() === ""}>
            Add
          </button>
        </span>
      </form>
      <Import onApplied={load} />
    </section>
  );
}
