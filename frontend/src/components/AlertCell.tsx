import { useState } from "react";
import {
  type ActivityEntry,
  type AlertInfo,
  type DiscordOutcome,
  type SummaryOutcome,
  markFalseAlarm,
  messageOf,
} from "../api";
import { clock, duration, plural } from "../format";

const AFTER: Record<string, string> = {
  down: "it counted as down",
  repeated: "it counted as down",
  up: "it came back",
  new_device: "it joined",
  rejoin: "it rejoined",
  dns_failing: "it counted as failing",
  dns_working: "it worked again",
  health_stopped: "it counted as stopped",
  health_returned: "they returned",
  wan_down: "it counted as down",
  wan_router: "it counted as down",
  wan_poor: "it counted as poor",
  wan_over: "it was over",
};

function delay(seconds: number): string {
  return seconds < 60 ? plural(seconds, "second") : duration(seconds / 60);
}

function sentLine(alert: AlertInfo, sentAt: string): string {
  const after = AFTER[alert.kind] ?? "the change";
  const lag = alert.delaySeconds === null ? "" : `, ${delay(alert.delaySeconds)} after ${after}`;
  return `Sent ${clock(sentAt)}${lag}.`;
}

/** What happened to the alert in Discord (PRD-0002 R53). */
export function discordLine(d: DiscordOutcome): string {
  switch (d.status) {
    case "pending":
      return "Waiting to be posted to Discord.";
    case "held":
      return "Held for Discord, which cannot be reached. It will be in the catch-up message.";
    case "caught_up":
      return d.postedAt === null
        ? "Held for Discord. It is listed in the catch-up message."
        : `Held for Discord. Listed in the catch-up message posted ${clock(d.postedAt)}.`;
    case "not_posted":
      return `Not posted to Discord: ${(d.note ?? "no reason recorded.").replace(/^Not posted: /, "")}`;
    case "posted": {
      const at = d.postedAt === null ? "" : ` ${clock(d.postedAt)}`;
      const parts = [
        d.silent
          ? `Posted to Discord${at} without a notification: quiet hours.`
          : d.reply
            ? `Posted to Discord${at} as a reply to the Down message.`
            : `Posted to Discord${at}.`,
      ];
      if (d.mentioned) parts.push("Mentioned you.");
      if (d.editedAt !== null) parts.push(`Its message was edited at ${clock(d.editedAt)} when it came back.`);
      else if (d.note !== null) parts.push(d.note);
      return parts.join(" ");
    }
  }
}

/** What became of a daily summary in Discord (PRD-0002 R54, R58). */
export function summaryLine(s: SummaryOutcome): string {
  const notify = s.silent ? " without a notification: quiet hours." : ".";
  const mention = s.mentioned ? " Mentioned you." : s.silent ? "" : " No mention.";
  switch (s.status) {
    case "pending":
      return "Waiting to be posted to Discord.";
    case "held":
      return `Held for Discord, which cannot be reached. Due at ${clock(s.dueAt)}; it will be posted after the catch-up message.`;
    case "posted":
      return `Posted to Discord ${s.postedAt === null ? "" : clock(s.postedAt)}${notify}${mention}`;
    case "posted_late":
      return `Posted late to Discord${s.postedAt === null ? "" : `, at ${clock(s.postedAt)}`}, after Discord could not be reached at ${clock(s.dueAt)}.`;
    case "not_posted":
      return `Not posted to Discord: ${(s.note ?? "no reason recorded.").replace(/^Not posted: /, "")}`;
  }
}

type Props = { entry: ActivityEntry; onMarked: (alert: AlertInfo) => void };

/** What happened to an entry's alert: when it was sent and how long after the change, or why
 * none was sent (R58), with the False alarm action (R59). */
export function AlertCell({ entry, onMarked }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const alert = entry.alert;

  if (alert === null) {
    if (entry.dailySummary !== null) return <>{summaryLine(entry.dailySummary)}</>;
    if (entry.summaryAt !== null) return <>One summary in chat at {clock(entry.summaryAt)}.</>;
    return <span className="muted">{entry.noAlert ?? "No alert"}</span>;
  }
  if (alert.sentAt === null) return <span className="muted">{alert.reasonNotSent}</span>;

  async function mark() {
    if (alert === null) return;
    setBusy(true);
    setError(null);
    try {
      onMarked(await markFalseAlarm(alert.id));
    } catch (cause: unknown) {
      setError(messageOf(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {sentLine(alert, alert.sentAt)}{" "}
      {alert.discord !== null && <>{discordLine(alert.discord)} </>}
      {alert.falseAlarmAt !== null ? (
        <b>Marked a false alarm.</b>
      ) : (
        <button type="button" className="link" disabled={busy} onClick={mark}>
          False alarm
        </button>
      )}
      {alert.channelNote !== null && <div className="muted small">{alert.channelNote}</div>}
      {error !== null && <p role="alert">Not marked: {error}</p>}
    </>
  );
}
