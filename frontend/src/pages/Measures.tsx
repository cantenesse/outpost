import { useEffect, useState } from "react";
import { type AlertTiming, type DiscordFigures, getMeasures, type Measures as Figures, messageOf } from "../api";
import { MeasureTile } from "../components/MeasureTile";
import { clock, plural, seconds, shortDate, when } from "../format";
import { usePoll } from "../usePoll";

function timingValue(timing: AlertTiming): string {
  return timing.medianSeconds === null ? "None" : seconds(timing.medianSeconds);
}

function timingReason(timing: AlertTiming, what: string, from: string): string {
  if (timing.medianSeconds === null) return `No ${what} alerts were sent.`;
  return `Middle value across ${plural(timing.alerts, `${what} alert`)}, counted from ${from}.`;
}

function noDataReason(periods: number): string {
  if (periods === 0) return "The monitor was never off or cut off from the router.";
  return `Across ${plural(periods, "period")} off or cut off from the router.`;
}

function postedReason(posted: AlertTiming): string {
  if (posted.medianSeconds === null) return "No alert was posted to Discord yet.";
  return `Middle time from the alert being sent to the post: ${seconds(posted.medianSeconds)}.`;
}

function heldReason(catchUps: number): string {
  if (catchUps === 0) return "Discord could be reached whenever an alert was sent.";
  return `Posted late in ${plural(catchUps, "catch-up message")}.`;
}

function longestValue(figures: DiscordFigures): string {
  const longest = figures.longestUnreachable;
  return longest === null ? "None" : seconds(longest.seconds);
}

function longestReason(figures: DiscordFigures): string {
  const longest = figures.longestUnreachable;
  if (longest === null) return "Discord could always be reached.";
  if (longest.endedAt === null) return `Since ${when(longest.startedAt)}, and still going.`;
  return `${when(longest.startedAt)} to ${clock(longest.endedAt)}.`;
}

/** The four Discord figures (PRD-0002 R56), from the window's start. */
function DiscordTiles({ figures }: { figures: DiscordFigures }) {
  return (
    <>
      <h3 style={{ marginTop: 16 }}>Discord, since {shortDate(figures.since)}</h3>
      <div className="tiles">
        <MeasureTile
          title="Alerts posted"
          value={String(figures.alertsPosted.alerts)}
          reason={postedReason(figures.alertsPosted)}
        />
        <MeasureTile title="Held" value={String(figures.alertsHeld)} reason={heldReason(figures.catchUps)} />
        <MeasureTile title="Longest time unreachable" value={longestValue(figures)} reason={longestReason(figures)} />
        <MeasureTile
          title="Handled in Discord"
          value={`${figures.alertsHandled} of ${figures.alertsPosted.alerts}`}
          reason="Alerts followed by a button or a chat change in Discord."
        />
      </div>
    </>
  );
}

type View ={ kind: "loading" } | { kind: "failed"; message: string } | { kind: "ready"; figures: Figures };

/** How well Outpost itself has done: R60's figures, at the foot of Activity. Devices shows how
 *  many wait for review (PRD-0007 R20), so that one is not repeated here. */
export function Measures() {
  const [view, setView] = useState<View>({ kind: "loading" });

  useEffect(() => {
    let live = true;
    getMeasures()
      .then((figures) => live && setView({ kind: "ready", figures }))
      .catch((cause: unknown) => live && setView({ kind: "failed", message: messageOf(cause) }));
    return () => {
      live = false;
    };
  }, []);
  usePoll(() => {
    // A failed read leaves the figures as they were; the next one may work.
    getMeasures()
      .then((figures) => setView({ kind: "ready", figures }))
      .catch(() => {});
  });

  return (
    <section className="card" aria-labelledby="s-measures" aria-busy={view.kind === "loading"}>
      <h2 id="s-measures">Outpost performance, last 30 days</h2>
      {view.kind === "loading" && <p className="muted">Loading the figures…</p>}
      {view.kind === "failed" && <p role="alert">The figures could not be loaded: {view.message}</p>}
      {view.kind === "ready" && (
        <>
          <div className="tiles">
            <MeasureTile
              title="Time to a Down alert"
              value={timingValue(view.figures.downAlert)}
              reason={timingReason(view.figures.downAlert, "Down", "when the outage started")}
            />
            <MeasureTile
              title="Time to a new-device alert"
              value={timingValue(view.figures.newDeviceAlert)}
              reason={timingReason(view.figures.newDeviceAlert, "new-device", "when the device was first seen")}
            />
            <MeasureTile
              title="False alarms"
              value={`${view.figures.falseAlarms} of ${view.figures.alertsSent}`}
              reason="Alerts you marked as false alarms, out of alerts sent."
            />
            <MeasureTile
              title="Monitor had no data"
              value={`${view.figures.noDataMinutes} min`}
              reason={noDataReason(view.figures.noDataPeriods)}
            />
          </div>
          {view.figures.discord !== null && <DiscordTiles figures={view.figures.discord} />}
        </>
      )}
    </section>
  );
}
