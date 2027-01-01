/** Words for times, lengths and figures, shared by the device screens. */

export function plural(count: number, unit: string): string {
  return `${count} ${unit}${count === 1 ? "" : "s"}`;
}

/** 14 minutes; 3 h 12 min; 2 days 4 h. */
export function duration(minutes: number): string {
  const total = Math.max(0, Math.round(minutes));
  if (total < 60) return plural(total, "minute");
  const hours = Math.floor(total / 60);
  if (hours < 24) {
    const rest = total % 60;
    return rest === 0 ? `${hours} h` : `${hours} h ${rest} min`;
  }
  const days = Math.floor(hours / 24);
  const rest = hours % 24;
  return rest === 0 ? plural(days, "day") : `${plural(days, "day")} ${rest} h`;
}

/** 41 s; 3 min 20 s; 2 h 5 min. */
export function seconds(value: number): string {
  const total = Math.max(0, Math.round(value));
  if (total < 60) return `${total} s`;
  if (total < 3600) {
    const rest = total % 60;
    const minutes = Math.floor(total / 60);
    return rest === 0 ? `${minutes} min` : `${minutes} min ${rest} s`;
  }
  return duration(total / 60);
}

export function minutesSince(iso: string, now: number = Date.now()): number {
  return (now - Date.parse(iso)) / 60_000;
}

function sameDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
}

export function clock(iso: string): string {
  return new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

/** Today, 6:49 PM; Yesterday, 9:15 PM; Sun Dec 20, 2:10 AM. */
export function when(iso: string, now: Date = new Date()): string {
  const at = new Date(iso);
  if (sameDay(at, now)) return `Today, ${clock(iso)}`;
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  if (sameDay(at, yesterday)) return `Yesterday, ${clock(iso)}`;
  const day = at.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
  return `${day}, ${clock(iso)}`;
}

/** After "since": 6:49 PM; yesterday, 9:15 PM; Sun Dec 20, 2:10 AM. */
export function sinceWhen(iso: string, now: Date = new Date()): string {
  return when(iso, now).replace(/^Today, /, "").replace(/^Yesterday/, "yesterday");
}

export function shortDate(iso: string): string {
  return new Date(iso).toLocaleDateString([], { month: "short", day: "numeric" });
}

export function percent(value: number | null): string {
  if (value === null) return "No data";
  return value === 100 ? "100%" : `${value.toFixed(1)}%`;
}

export function unknown(value: string | null): string {
  return value ?? "Unknown";
}

export function deviceName(name: string | null): string {
  return name ?? "Unnamed device";
}

const short = (value: number) => (value >= 100 ? String(Math.round(value)) : String(Number(value.toFixed(1))));

/** Bits a second, as network speed. */
export function bitRate(bits: number): string {
  if (bits >= 1_000_000_000) return `${Number((bits / 1_000_000_000).toFixed(2))} Gb/s`;
  if (bits >= 1_000_000) return `${short(bits / 1_000_000)} Mb/s`;
  if (bits >= 1_000) return `${short(bits / 1_000)} kb/s`;
  return `${Math.round(bits)} b/s`;
}
