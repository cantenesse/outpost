import { type ReactNode, useState } from "react";
import {
  ApiError,
  type Integration,
  type IntegrationBody,
  type IntegrationKey,
  type Integrations,
  messageOf,
  removeIntegration,
  saveIntegration,
  testIntegration,
} from "../api";
import { sinceWhen } from "../format";

type Props = {
  id: IntegrationKey;
  title: string;
  about: string;
  integration: Integration<unknown>;
  /** The values on screen, as they are sent. */
  body: () => IntegrationBody;
  onSaved: (all: Integrations) => void;
  children: ReactNode;
  /** A part of another integration's card, shown under it. */
  part?: ReactNode;
  nested?: boolean;
};

type Result =
  | { kind: "idle" }
  | { kind: "busy"; what: string }
  | { kind: "said"; ok: boolean; messages: string[] };

function Status({ integration }: { integration: Integration<unknown> }) {
  switch (integration.status) {
    case "off":
      return null;
    case "waiting":
      return <p className="small muted">Waiting for the next check.</p>;
    case "working":
      return (
        <p className="small tone-ok">
          ✓ Working.{integration.lastOkAt !== null && ` Last read ${sinceWhen(integration.lastOkAt)}.`}
        </p>
      );
    case "failing": {
      const note = (integration.note ?? "").replace(/\.$/, "");
      return (
        <p className="small tone-warn">
          ! Not working{integration.failingSince !== null && ` since ${sinceWhen(integration.failingSince)}`}
          {note && `: ${note}`}.
        </p>
      );
    }
  }
}

/** What every integration's card shares: the switch, its status, Test, Save and Remove (R1 to R8). */
export function IntegrationCard({ id, title, about, integration, body, onSaved, children, part, nested }: Props) {
  const Heading = nested ? "h4" : "h3";
  const [on, setOn] = useState(integration.enabled);
  const [result, setResult] = useState<Result>({ kind: "idle" });
  const saved = integration.config !== null;
  const busy = result.kind === "busy";

  async function run(what: string, action: () => Promise<{ ok: boolean; text: string }>) {
    setResult({ kind: "busy", what });
    try {
      const { ok, text } = await action();
      setResult({ kind: "said", ok, messages: [text] });
    } catch (cause: unknown) {
      const messages = cause instanceof ApiError && cause.messages.length > 0 ? cause.messages : [messageOf(cause)];
      setResult({ kind: "said", ok: false, messages: messages.map((m) => m.replace(/^config\./, "")) });
    }
  }

  const save = () =>
    run("Saving…", async () => {
      onSaved(await saveIntegration(id, on, body()));
      return { ok: true, text: on ? "Saved." : "Saved. It is off." };
    });

  /** Off takes effect at once, with the settings as they were saved, not as typed since. */
  const turnOff = () =>
    run("Turning off…", async () => {
      try {
        onSaved(await saveIntegration(id, false, { config: integration.config as Record<string, unknown> }));
      } catch (cause: unknown) {
        setOn(true);
        throw cause;
      }
      return { ok: true, text: "It is off." };
    });

  return (
    <section className={nested ? "part" : "card"} aria-labelledby={`i-${id}`}>
      <div className="title-row">
        <Heading id={`i-${id}`}>{title}</Heading>
        <label className="toggle push">
          <input
            type="checkbox"
            role="switch"
            checked={on}
            disabled={busy}
            onChange={(event) => {
              setOn(event.target.checked);
              setResult({ kind: "idle" });
              // On waits for Save, since the settings may be blank.
              if (!event.target.checked && integration.enabled) void turnOff();
            }}
          />
          {on ? "On" : "Off"}
          <span className="visually-hidden">, {title}</span>
        </label>
      </div>
      <p className="small muted">{about}</p>
      <Status integration={integration} />
      {(on || saved) && (
        <form
          aria-label={title}
          className="integration"
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            void save();
          }}
        >
          {children}
          {integration.fromEnvironment && (
            <p className="small muted">
              These values come from Outpost’s environment variables. Once you save here, those are no longer used.
            </p>
          )}
          <div className="actions">
            <button type="button" disabled={busy} onClick={() => void run("Testing…", () => testIntegration(id, body()))}>
              Test
            </button>
            <button type="submit" className="primary" disabled={busy}>
              Save
            </button>
            {saved && (
              <button
                type="button"
                className="link"
                disabled={busy}
                onClick={() => {
                  if (!window.confirm(`Remove ${title}? This deletes its settings and any saved password.`)) return;
                  void run("Removing…", async () => {
                    onSaved(await removeIntegration(id));
                    setOn(false);
                    return { ok: true, text: "Removed." };
                  });
                }}
              >
                Remove
              </button>
            )}
          </div>
        </form>
      )}
      <div aria-live="polite">
        {result.kind === "busy" && <p className="small muted">{result.what}</p>}
        {result.kind === "said" &&
          result.messages.map((message) => (
            <p key={message} className={`small ${result.ok ? "tone-ok" : "tone-error"}`}>
              {result.ok ? "✓" : "✕"} {message}
            </p>
          ))}
      </div>
      {part}
    </section>
  );
}
