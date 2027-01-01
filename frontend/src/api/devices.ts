import { type Dns, parseDns } from "./integrations";
import { request } from "./client";
import { type Json, bool, list, num, numOrNull, oneOf, rec, str, strOrNull } from "./parse";

export const DEVICE_STATES = ["up", "down", "online", "away"] as const;
export const REVIEW_STATES = ["new", "kept", "not_recognized"] as const;
export const TIMELINE_STATES = ["up", "down", "online", "away", "no_data"] as const;
export const FILTERS = ["all", "watched", "down", "away", "new", "not_recognized"] as const;

export type DeviceState = (typeof DEVICE_STATES)[number];
export type ReviewState = (typeof REVIEW_STATES)[number];
export type TimelineState = (typeof TIMELINE_STATES)[number];
export type DeviceFilter = (typeof FILTERS)[number];

export type AddressBrief = {
  hardwareAddress: string;
  isPrivate: boolean;
  maker: string | null;
  reportedName: string | null;
  ipAddress: string;
  /** The WiFi network it was on when it last answered; null when not known to be on WiFi. */
  ssid: string | null;
};

export type TypeBrief = { id: string; name: string };

export type DeviceRow = {
  id: string;
  name: string | null;
  state: DeviceState;
  reviewState: ReviewState;
  watched: boolean;
  downAfterMinutes: number | null;
  /** Null shows as Other. */
  typeId: string | null;
  ipAddress: string | null;
  hardwareAddress: string | null;
  maker: string | null;
  reportedName: string | null;
  ssid: string | null;
  isPrivate: boolean;
  lastSeenAt: string;
  answeredLastCheck: boolean;
  uptime7d: number | null;
};

export type DeviceList = {
  devices: DeviceRow[];
  counts: Record<DeviceFilter, number>;
  /** When the UniFi controller was last read; null when it never was. */
  wifiReadAt: string | null;
  /** In the order set in Settings; Other is not among them. */
  types: TypeBrief[];
  /** Whether any device has a type. */
  typed: boolean;
};

export type DownDevice = {
  id: string;
  name: string | null;
  ipAddress: string | null;
  downSince: string | null;
  outages7d: number;
  uptime7d: number | null;
};

export type Overview = {
  watched: number;
  watchedUp: number;
  watchedDown: number;
  new: number;
  notRecognized: number;
  notRecognizedToday: number;
  downNow: DownDevice[];
  /** Null while the DNS check is off (PRD-0003 R2). */
  dns: Dns | null;
};

export type UptimeWindow = {
  window: "24h" | "7d" | "30d";
  percent: number | null;
  minutesDown: number;
  outages: number;
  minutesNoData: number;
};

export type Segment = { state: TimelineState; start: string; end: string };
export type Outage = { startedAt: string; endedAt: string | null; minutes: number };
export type IpHistory = { ipAddress: string; firstSeenAt: string; lastSeenAt: string };
export type AddressDetail = AddressBrief & {
  firstSeenAt: string;
  lastSeenAt: string;
  ipHistory: IpHistory[];
};

export type DeviceDetail = {
  id: string;
  name: string | null;
  notes: string | null;
  reviewState: ReviewState;
  watched: boolean;
  state: DeviceState;
  stateSince: string | null;
  downAfterMinutes: number | null;
  downAfterDefault: number;
  typeId: string | null;
  types: TypeBrief[];
  mutedUntil: string | null;
  firstSeenAt: string;
  lastSeenAt: string;
  addresses: AddressDetail[];
  uptime: UptimeWindow[] | null;
  timelineStart: string;
  timelineEnd: string;
  timeline: Segment[];
  outages: Outage[];
};

export type TimeOnNetwork = { startedAt: string; endedAt: string | null };

export type ReviewDevice = {
  id: string;
  reviewState: ReviewState;
  name: string | null;
  state: DeviceState;
  onNetworkNow: boolean;
  firstSeenAt: string;
  lastSeenAt: string;
  addresses: AddressBrief[];
  typeId: string | null;
  markedNotRecognizedAt: string | null;
  timesOnNetwork: TimeOnNetwork[];
};

export type ReviewList = {
  devices: ReviewDevice[];
  new: number;
  notRecognized: number;
  firstScan: boolean;
  keptDevices: { id: string; name: string | null }[];
  /** What the Type list can pick from; no type shows as Other. */
  types: TypeBrief[];
};

/** Values a device edit may change (R36); only the keys present are sent. */
export type DeviceUpdate = Partial<{
  name: string | null;
  notes: string | null;
  watched: boolean;
  downAfterMinutes: number | null;
  typeId: string | null;
}>;

export type KeepItem = { id: string; name: string; watched: boolean; typeId: string | null };

// --- Parsing ---------------------------------------------------------------------------------

function addressBrief(o: Json): AddressBrief {
  return {
    hardwareAddress: str(o, "hardware_address"),
    isPrivate: bool(o, "is_private"),
    maker: strOrNull(o, "maker"),
    reportedName: strOrNull(o, "reported_name"),
    ipAddress: str(o, "ip_address"),
    ssid: strOrNull(o, "ssid"),
  };
}

function typeBrief(o: Json): TypeBrief {
  return { id: str(o, "id"), name: str(o, "name") };
}

function deviceRow(o: Json): DeviceRow {
  return {
    id: str(o, "id"),
    name: strOrNull(o, "name"),
    state: oneOf(o, "state", DEVICE_STATES),
    reviewState: oneOf(o, "review_state", REVIEW_STATES),
    watched: bool(o, "watched"),
    downAfterMinutes: numOrNull(o, "down_after_minutes"),
    typeId: strOrNull(o, "type_id"),
    ipAddress: strOrNull(o, "ip_address"),
    hardwareAddress: strOrNull(o, "hardware_address"),
    maker: strOrNull(o, "maker"),
    reportedName: strOrNull(o, "reported_name"),
    ssid: strOrNull(o, "ssid"),
    isPrivate: bool(o, "is_private"),
    lastSeenAt: str(o, "last_seen_at"),
    answeredLastCheck: bool(o, "answered_last_check"),
    uptime7d: numOrNull(o, "uptime_7d"),
  };
}

export function parseDeviceList(body: unknown): DeviceList {
  const o = rec(body, "device list");
  const counts = rec(o.counts, "counts");
  const parsed = {} as Record<DeviceFilter, number>;
  for (const key of FILTERS) parsed[key] = num(counts, key);
  return {
    devices: list(o, "devices", deviceRow),
    counts: parsed,
    wifiReadAt: strOrNull(o, "wifi_read_at"),
    types: list(o, "types", typeBrief),
    typed: bool(o, "typed"),
  };
}

export function parseOverview(body: unknown): Overview {
  const o = rec(body, "overview");
  return {
    watched: num(o, "watched"),
    watchedUp: num(o, "watched_up"),
    watchedDown: num(o, "watched_down"),
    new: num(o, "new"),
    notRecognized: num(o, "not_recognized"),
    notRecognizedToday: num(o, "not_recognized_today"),
    downNow: list(o, "down_now", (d) => ({
      id: str(d, "id"),
      name: strOrNull(d, "name"),
      ipAddress: strOrNull(d, "ip_address"),
      downSince: strOrNull(d, "down_since"),
      outages7d: num(d, "outages_7d"),
      uptime7d: numOrNull(d, "uptime_7d"),
    })),
    dns: parseDns(o.dns),
  };
}

export function parseDevice(body: unknown): DeviceDetail {
  const o = rec(body, "device");
  return {
    id: str(o, "id"),
    name: strOrNull(o, "name"),
    notes: strOrNull(o, "notes"),
    reviewState: oneOf(o, "review_state", REVIEW_STATES),
    watched: bool(o, "watched"),
    state: oneOf(o, "state", DEVICE_STATES),
    stateSince: strOrNull(o, "state_since"),
    downAfterMinutes: numOrNull(o, "down_after_minutes"),
    downAfterDefault: num(o, "down_after_default"),
    typeId: strOrNull(o, "type_id"),
    types: list(o, "types", typeBrief),
    mutedUntil: strOrNull(o, "muted_until"),
    firstSeenAt: str(o, "first_seen_at"),
    lastSeenAt: str(o, "last_seen_at"),
    addresses: list(o, "addresses", (a) => ({
      ...addressBrief(a),
      firstSeenAt: str(a, "first_seen_at"),
      lastSeenAt: str(a, "last_seen_at"),
      ipHistory: list(a, "ip_history", (h) => ({
        ipAddress: str(h, "ip_address"),
        firstSeenAt: str(h, "first_seen_at"),
        lastSeenAt: str(h, "last_seen_at"),
      })),
    })),
    uptime:
      o.uptime === null
        ? null
        : list(o, "uptime", (w) => ({
            window: oneOf(w, "window", ["24h", "7d", "30d"] as const),
            percent: numOrNull(w, "percent"),
            minutesDown: num(w, "minutes_down"),
            outages: num(w, "outages"),
            minutesNoData: num(w, "minutes_no_data"),
          })),
    timelineStart: str(o, "timeline_start"),
    timelineEnd: str(o, "timeline_end"),
    timeline: list(o, "timeline", (s) => ({
      state: oneOf(s, "state", TIMELINE_STATES),
      start: str(s, "start"),
      end: str(s, "end"),
    })),
    outages: list(o, "outages", (x) => ({
      startedAt: str(x, "started_at"),
      endedAt: strOrNull(x, "ended_at"),
      minutes: num(x, "minutes"),
    })),
  };
}

export function parseReview(body: unknown): ReviewList {
  const o = rec(body, "review");
  return {
    devices: list(o, "devices", (d) => ({
      id: str(d, "id"),
      reviewState: oneOf(d, "review_state", REVIEW_STATES),
      name: strOrNull(d, "name"),
      state: oneOf(d, "state", DEVICE_STATES),
      onNetworkNow: bool(d, "on_network_now"),
      firstSeenAt: str(d, "first_seen_at"),
      lastSeenAt: str(d, "last_seen_at"),
      addresses: list(d, "addresses", addressBrief),
      typeId: strOrNull(d, "type_id"),
      markedNotRecognizedAt: strOrNull(d, "marked_not_recognized_at"),
      timesOnNetwork: list(d, "times_on_network", (t) => ({
        startedAt: str(t, "started_at"),
        endedAt: strOrNull(t, "ended_at"),
      })),
    })),
    new: num(o, "new"),
    notRecognized: num(o, "not_recognized"),
    firstScan: bool(o, "first_scan"),
    keptDevices: list(o, "kept_devices", (k) => ({ id: str(k, "id"), name: strOrNull(k, "name") })),
    types: list(o, "types", typeBrief),
  };
}

// --- Calls -----------------------------------------------------------------------------------

const BASE = "/api/v1/network";

function browserTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
}

export async function getOverview(): Promise<Overview> {
  const tz = encodeURIComponent(browserTimeZone());
  return parseOverview(await request("GET", `${BASE}/overview?tz=${tz}`));
}

export async function listDevices(filter: DeviceFilter = "all", query = ""): Promise<DeviceList> {
  const params = new URLSearchParams();
  if (filter !== "all") params.set("filter", filter);
  if (query.trim() !== "") params.set("q", query.trim());
  const suffix = params.size > 0 ? `?${params.toString()}` : "";
  return parseDeviceList(await request("GET", `${BASE}/devices${suffix}`));
}

function devicePath(id: string): string {
  return `${BASE}/devices/${encodeURIComponent(id)}`;
}

export async function getDevice(id: string): Promise<DeviceDetail> {
  return parseDevice(await request("GET", devicePath(id)));
}

export async function updateDevice(id: string, update: DeviceUpdate): Promise<DeviceDetail> {
  const body: Record<string, unknown> = {};
  if ("name" in update) body.name = update.name;
  if ("notes" in update) body.notes = update.notes;
  if ("watched" in update) body.watched = update.watched;
  if ("downAfterMinutes" in update) body.down_after_minutes = update.downAfterMinutes;
  if ("typeId" in update) body.type_id = update.typeId;
  return parseDevice(await request("PATCH", devicePath(id), body));
}

/** Mute alerts for `minutes`; 0 ends the mute. */
export async function muteDevice(id: string, minutes: number): Promise<DeviceDetail> {
  return parseDevice(await request("POST", `${devicePath(id)}/mute`, { minutes }));
}

export async function removeDevice(id: string): Promise<void> {
  await request("DELETE", devicePath(id));
}

export async function getReview(): Promise<ReviewList> {
  return parseReview(await request("GET", `${BASE}/review`));
}

export async function keepDevices(items: KeepItem[]): Promise<ReviewList> {
  return parseReview(
    await request("POST", `${BASE}/review/keep`, {
      devices: items.map(({ typeId, ...item }) => ({ ...item, type_id: typeId })),
    }),
  );
}

export async function mergeDevice(id: string, intoDeviceId: string): Promise<ReviewList> {
  return parseReview(await request("POST", `${devicePath(id)}/merge`, { into_device_id: intoDeviceId }));
}

export async function markNotRecognized(id: string): Promise<ReviewList> {
  return parseReview(await request("POST", `${devicePath(id)}/not-recognized`));
}
