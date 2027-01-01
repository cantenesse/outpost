import { type FormEvent, useState } from "react";
import { ApiError, type DeviceDetail, type DeviceUpdate, messageOf, updateDevice } from "../api";
import { when } from "../format";
import { TypeSelect } from "./TypeSelect";

type Props = { device: DeviceDetail; onSaved: (device: DeviceDetail) => void; onUnmute: () => void };

/** Chris's settings for one device: name, notes, watched and down-after (R36). */
export function DeviceSettingsForm({ device, onSaved, onUnmute }: Props) {
  const [name, setName] = useState(device.name ?? "");
  const [notes, setNotes] = useState(device.notes ?? "");
  const [watched, setWatched] = useState(device.watched);
  const [downAfter, setDownAfter] = useState(device.downAfterMinutes?.toString() ?? "");
  const [typeId, setTypeId] = useState(device.typeId ?? "");
  const [saving, setSaving] = useState(false);
  const [problems, setProblems] = useState<string[]>([]);
  const [saved, setSaved] = useState(false);

  function changes(): DeviceUpdate | string {
    const update: DeviceUpdate = {};
    const nextName = name.trim() === "" ? null : name.trim();
    if (nextName !== device.name) update.name = nextName;
    const nextNotes = notes.trim() === "" ? null : notes.trim();
    if (nextNotes !== device.notes) update.notes = nextNotes;
    if (watched !== device.watched) update.watched = watched;
    if ((typeId || null) !== device.typeId) update.typeId = typeId || null;
    const text = downAfter.trim();
    const minutes = text === "" ? null : Number(text);
    if (minutes !== null && !Number.isInteger(minutes)) return "Down after must be a whole number of minutes.";
    if (minutes !== device.downAfterMinutes) update.downAfterMinutes = minutes;
    return update;
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setSaved(false);
    const update = changes();
    if (typeof update === "string") {
      setProblems([update]);
      return;
    }
    setSaving(true);
    setProblems([]);
    try {
      onSaved(await updateDevice(device.id, update));
      setSaved(true);
    } catch (cause: unknown) {
      setProblems(cause instanceof ApiError && cause.messages.length > 0 ? cause.messages : [messageOf(cause)]);
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="card" aria-label="Your settings for this device" onSubmit={handleSubmit}>
      <h2>Your settings for this device</h2>
      <div className="row">
        <div>
          <div className="field">
            <label htmlFor="device-name">Name</label>
            <input id="device-name" type="text" value={name} onChange={(e) => setName(e.target.value)} />
            <span className="muted small">Your name is kept even if the device starts reporting a different one.</span>
          </div>
          <div className="field">
            <label htmlFor="device-type">Type</label>
            <TypeSelect id="device-type" types={device.types} value={typeId} onChange={setTypeId} />
          </div>
          <div className="field">
            <label htmlFor="device-notes">Notes</label>
            <textarea id="device-notes" rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </div>
        </div>
        <div>
          <div className="field">
            <span className="label">Alerts</span>
            <label className="toggle">
              <input type="checkbox" checked={watched} onChange={(e) => setWatched(e.target.checked)} />
              Watch this device: tell me when it goes down and when it comes back.
            </label>
          </div>
          <div className="field">
            <label htmlFor="device-down-after">Down after (minutes)</label>
            <input
              id="device-down-after"
              type="number"
              min={1}
              max={1440}
              value={downAfter}
              placeholder={`${device.downAfterDefault} (the default)`}
              onChange={(e) => setDownAfter(e.target.value)}
            />
            <span className="muted small">
              How long it must miss checks before it counts as down. Leave empty for the setting,{" "}
              {device.downAfterDefault} minutes.
            </span>
          </div>
          <div className="field">
            <span className="label">Mute</span>
            {device.mutedUntil ? (
              <span className="small">
                Alerts muted until {when(device.mutedUntil)}.{" "}
                <button type="button" onClick={onUnmute}>
                  Unmute
                </button>
              </span>
            ) : (
              <span className="muted small">Not muted. Muted devices still record history.</span>
            )}
          </div>
        </div>
      </div>
      {problems.length > 0 && (
        <div role="alert">
          The changes were not saved:
          <ul>
            {problems.map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
          </ul>
        </div>
      )}
      {saved && <p role="status">Saved.</p>}
      <button type="submit" className="primary" disabled={saving}>
        Save changes
      </button>
    </form>
  );
}
