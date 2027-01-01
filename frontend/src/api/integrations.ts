import { request } from "./client";
import { type Json, bool, num, numOrNull, oneOf, rec, str, strings, strOrNull } from "./parse";

/** Integrations set up in Settings (PRD-0003), and the DNS check's card on Overview. */

export const INTEGRATION_STATUSES = ["off", "waiting", "working", "failing"] as const;

export type DnsConfig = {
  server: string;
  internet_name: string;
  failed_checks: number;
  page_url: string | null;
  backup_server: string | null;
};

export type UnifiConfig = { url: string; username: string; site: string; verify_tls: boolean };

export type PiholeConfig = { url: string; verify_tls: boolean };

export type InfluxConfig = {
  url: string;
  org: string;
  bucket: string;
  host: string;
  interface: string;
  alert_minutes: number;
  verify_tls: boolean;
};

export type WanConfig = {
  /** Null: the router the monitor finds. */
  router: string | null;
  targets: string[];
  latency_ms: number;
  loss_percent: number;
  poor_minutes: number;
  /** Null: only when asked. */
  speed_hours: number | null;
};

export type RouterConfig = { url: string; port: string };

export type Integration<C> = {
  enabled: boolean;
  /** Null until it is set up, and after Remove. */
  config: C | null;
  /** When its password was saved. The password itself never comes back (R4). */
  secretSavedAt: string | null;
  fromEnvironment: boolean;
  status: (typeof INTEGRATION_STATUSES)[number];
  lastOkAt: string | null;
  failingSince: string | null;
  note: string | null;
};

export type Integrations = {
  dns: Integration<DnsConfig>;
  unifi: Integration<UnifiConfig>;
  pihole: Integration<PiholeConfig>;
  influxdb: Integration<InfluxConfig>;
  wan: Integration<WanConfig>;
  router: Integration<RouterConfig>;
};
export type IntegrationTest = { id: string; finished: boolean; ok: boolean | null; text: string | null };

function parseIntegration<C>(value: unknown, config: (o: Json) => C): Integration<C> {
  const o = rec(value, "integration");
  return {
    enabled: bool(o, "enabled"),
    config: o.config === null ? null : config(rec(o.config, "config")),
    secretSavedAt: strOrNull(o, "secret_saved_at"),
    fromEnvironment: bool(o, "from_environment"),
    status: oneOf(o, "status", INTEGRATION_STATUSES),
    lastOkAt: strOrNull(o, "last_ok_at"),
    failingSince: strOrNull(o, "failing_since"),
    note: strOrNull(o, "note"),
  };
}

export function parseIntegrations(body: unknown): Integrations {
  const o = rec(body, "integrations");
  return {
    dns: parseIntegration(o.dns, (c) => ({
      server: str(c, "server"),
      internet_name: str(c, "internet_name"),
      failed_checks: num(c, "failed_checks"),
      page_url: strOrNull(c, "page_url"),
      backup_server: strOrNull(c, "backup_server"),
    })),
    unifi: parseIntegration(o.unifi, (c) => ({
      url: str(c, "url"),
      username: str(c, "username"),
      site: str(c, "site"),
      verify_tls: bool(c, "verify_tls"),
    })),
    pihole: parseIntegration(o.pihole, (c) => ({ url: str(c, "url"), verify_tls: bool(c, "verify_tls") })),
    influxdb: parseIntegration(o.influxdb, (c) => ({
      url: str(c, "url"),
      org: str(c, "org"),
      bucket: str(c, "bucket"),
      host: str(c, "host"),
      interface: str(c, "interface"),
      alert_minutes: num(c, "alert_minutes"),
      verify_tls: bool(c, "verify_tls"),
    })),
    wan: parseIntegration(o.wan, (c) => ({
      router: strOrNull(c, "router"),
      targets: strings(c, "targets"),
      latency_ms: num(c, "latency_ms"),
      loss_percent: num(c, "loss_percent"),
      poor_minutes: num(c, "poor_minutes"),
      speed_hours: numOrNull(c, "speed_hours"),
    })),
    router: parseIntegration(o.router, (c) => ({ url: str(c, "url"), port: str(c, "port") })),
  };
}

function parseTest(body: unknown): IntegrationTest {
  const o = rec(body, "test");
  return {
    id: str(o, "id"),
    finished: bool(o, "finished"),
    ok: o.ok === null ? null : bool(o, "ok"),
    text: strOrNull(o, "text"),
  };
}

const NETWORK = "/api/v1/network";
const BASE = `${NETWORK}/integrations`;

export type IntegrationKey = keyof Integrations;
/** What a card sends: its settings as typed, since the API validates them, and a new password. */
export type IntegrationBody = { config: Record<string, unknown>; password?: string };

export async function getIntegrations(): Promise<Integrations> {
  return parseIntegrations(await request("GET", BASE));
}

export async function saveIntegration(
  key: IntegrationKey,
  enabled: boolean,
  body: IntegrationBody,
): Promise<Integrations> {
  return parseIntegrations(await request("PUT", `${BASE}/${key}`, { enabled, ...body }));
}

export async function removeIntegration(key: IntegrationKey): Promise<Integrations> {
  return parseIntegrations(await request("DELETE", `${BASE}/${key}`));
}

const POLL_MS = 1000;
const GIVE_UP_AFTER = 60;

/** Try the values without saving them (R5). The monitor runs it, so wait for its answer. */
export async function testIntegration(
  key: IntegrationKey,
  body: IntegrationBody,
  wait: (ms: number) => Promise<void> = (ms) => new Promise((done) => setTimeout(done, ms)),
): Promise<{ ok: boolean; text: string }> {
  let test = parseTest(await request("POST", `${BASE}/${key}/test`, body));
  for (let tries = 0; !test.finished && tries < GIVE_UP_AFTER; tries += 1) {
    await wait(POLL_MS);
    test = parseTest(await request("GET", `${BASE}/tests/${encodeURIComponent(test.id)}`));
  }
  if (!test.finished) return { ok: false, text: "The monitor did not run the test. Is it running?" };
  return { ok: test.ok === true, text: test.text ?? "" };
}

export const DNS_STATES = ["waiting", "working", "internet_failing", "not_answering", "no_data"] as const;

export type DnsQuestion = { milliseconds: number | null; failingSince: string | null };

export type Dns = {
  state: (typeof DNS_STATES)[number];
  failingSince: string | null;
  checkedAt: string | null;
  server: DnsQuestion;
  internet: DnsQuestion;
  /** The device at the server's address, when Outpost knows it (R21). */
  device: { id: string; name: string; answers: boolean } | null;
  pageUrl: string | null;
  mutedUntil: string | null;
};

function question(value: unknown): DnsQuestion {
  const o = rec(value, "question");
  return { milliseconds: numOrNull(o, "milliseconds"), failingSince: strOrNull(o, "failing_since") };
}

/** Null while the DNS check is off. */
export function parseDns(value: unknown): Dns | null {
  if (value === null || value === undefined) return null;
  const o = rec(value, "dns");
  const device = o.device === null ? null : rec(o.device, "device");
  return {
    state: oneOf(o, "state", DNS_STATES),
    failingSince: strOrNull(o, "failing_since"),
    checkedAt: strOrNull(o, "checked_at"),
    server: question(o.server),
    internet: question(o.internet),
    device: device && { id: str(device, "id"), name: str(device, "name"), answers: bool(device, "answers") },
    pageUrl: strOrNull(o, "page_url"),
    mutedUntil: strOrNull(o, "muted_until"),
  };
}

/** Mute alerts about DNS for `minutes`; 0 ends the mute (R26). */
export async function muteDns(minutes: number): Promise<Dns | null> {
  return parseDns(await request("POST", `${NETWORK}/dns/mute`, { minutes }));
}
