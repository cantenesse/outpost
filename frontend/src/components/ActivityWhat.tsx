import type { ActivityEntry, DeviceState } from "../api";
import { StateBadge } from "./StateBadge";

const STATES: readonly string[] = ["up", "down", "online", "away"];

function isState(value: string | null): value is DeviceState {
  return value !== null && STATES.includes(value);
}

/** What an Activity entry is, as a word with a mark (D11), or a tag for a change. */
export function ActivityWhat({ entry }: { entry: ActivityEntry }) {
  if (entry.source === "web") return <span className="tag plain">Changed in web</span>;
  if (entry.source === "chat") return <span className="tag plain">Changed from chat</span>;
  if (entry.source === "discord") return <span className="tag plain">Changed from Discord</span>;
  if (entry.kind === "device_new") return <StateBadge state="new" />;
  if (entry.kind === "device_rejoined") return <StateBadge state="not_recognized" />;
  if (entry.kind === "state_changed" && isState(entry.state)) return <StateBadge state={entry.state} />;
  if (entry.kind === "dns_changed") {
    return entry.state === "working" ? (
      <span className="badge up">DNS works</span>
    ) : (
      <span className="badge down">DNS failing</span>
    );
  }
  if (entry.kind === "health_changed") {
    return entry.state === "returned" ? (
      <span className="badge up">Readings back</span>
    ) : (
      <span className="badge down">No readings</span>
    );
  }
  if (entry.kind === "wan_changed") {
    const words: Record<string, string> = {
      working: "Internet works",
      router_unreachable: "Router silent",
      poor: "Poor internet",
    };
    return (
      <span className={`badge ${entry.state === "working" ? "up" : "down"}`}>
        {words[entry.state ?? ""] ?? "Internet down"}
      </span>
    );
  }
  if (entry.kind === "no_data") return <span className="badge no_data">No data</span>;
  if (entry.kind === "ip_changed") return <span className="tag plain">IP changed</span>;
  if (entry.kind === "daily_summary") return <span className="tag plain">Daily summary</span>;
  if (entry.kind === "discord_unreachable") return <span className="badge no_data">Discord</span>;
  return <span className="tag plain">{entry.kind.replace(/_/g, " ")}</span>;
}
