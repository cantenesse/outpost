import { request } from "./client";
import { type Json, bool, list, num, rec, str, strOrNull } from "./parse";

/** The Pi-hole page's figures (PRD-0005): the latest read, never a history. */

export type PiholeStep = { at: string; lookups: number; blocked: number; cached: number; forwarded: number };
export type PiholeDomain = { domain: string; count: number };

export type PiholeFigures = {
  totals: {
    lookups: number;
    blocked: number;
    percentBlocked: number;
    uniqueDomains: number;
    activeClients: number;
    blocklist: number;
    failed: number;
  };
  history: PiholeStep[];
  clients: { ip: string; lookups: number; deviceId: string | null; name: string | null }[];
  lookedUp: PiholeDomain[];
  blocked: PiholeDomain[];
};

export type Pihole = {
  enabled: boolean;
  adminUrl: string | null;
  /** Whether there is a Device Health page to go to (PRD-0006 R3). */
  deviceHealth: boolean;
  readAt: string | null;
  failingSince: string | null;
  note: string | null;
  figures: PiholeFigures | null;
};

const domain = (o: Json): PiholeDomain => ({ domain: str(o, "domain"), count: num(o, "count") });

function figures(value: unknown): PiholeFigures {
  const o = rec(value, "figures");
  const t = rec(o.totals, "totals");
  return {
    totals: {
      lookups: num(t, "lookups"),
      blocked: num(t, "blocked"),
      percentBlocked: num(t, "percent_blocked"),
      uniqueDomains: num(t, "unique_domains"),
      activeClients: num(t, "active_clients"),
      blocklist: num(t, "blocklist"),
      failed: num(t, "failed"),
    },
    history: list(o, "history", (s) => ({
      at: str(s, "at"),
      lookups: num(s, "lookups"),
      blocked: num(s, "blocked"),
      cached: num(s, "cached"),
      forwarded: num(s, "forwarded"),
    })),
    clients: list(o, "clients", (c) => ({
      ip: str(c, "ip"),
      lookups: num(c, "lookups"),
      deviceId: strOrNull(c, "device_id"),
      name: strOrNull(c, "name"),
    })),
    lookedUp: list(o, "looked_up", domain),
    blocked: list(o, "blocked", domain),
  };
}

export function parsePihole(body: unknown): Pihole {
  const o = rec(body, "pihole");
  return {
    enabled: bool(o, "enabled"),
    adminUrl: strOrNull(o, "admin_url"),
    deviceHealth: bool(o, "device_health"),
    readAt: strOrNull(o, "read_at"),
    failingSince: strOrNull(o, "failing_since"),
    note: strOrNull(o, "note"),
    figures: o.figures === null ? null : figures(o.figures),
  };
}

export async function getPihole(): Promise<Pihole> {
  return parsePihole(await request("GET", "/api/v1/network/pihole"));
}

/** Sent when an integration is saved or removed, so the top bar can follow (R3). */
export const INTEGRATIONS_CHANGED = "outpost:integrations";
