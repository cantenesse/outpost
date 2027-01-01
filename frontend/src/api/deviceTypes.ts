import { request } from "./client";
import { type Json, bool, list, num, rec, str, strOrNull } from "./parse";

export type DeviceType = { id: string; name: string; devices: number };

export type ImportChange = {
  deviceId: string;
  name: string | null;
  hardwareAddress: string;
  typeFrom: string;
  typeTo: string;
  newName: string | null;
};

export type ImportProblem = { line: number; text: string; reason: string };

export type ImportResult = {
  changes: ImportChange[];
  newTypes: string[];
  unmatched: ImportProblem[];
  unreadable: ImportProblem[];
  unchanged: number;
  applied: boolean;
};

const BASE = "/api/v1/network/device-types";

function parseTypes(body: unknown): DeviceType[] {
  return list(rec(body, "device types"), "types", (o) => ({
    id: str(o, "id"),
    name: str(o, "name"),
    devices: num(o, "devices"),
  }));
}

function problem(o: Json): ImportProblem {
  return { line: num(o, "line"), text: str(o, "text"), reason: str(o, "reason") };
}

function parseImport(body: unknown): ImportResult {
  const o = rec(body, "import");
  const names = o.new_types;
  return {
    changes: list(o, "changes", (c) => ({
      deviceId: str(c, "device_id"),
      name: strOrNull(c, "name"),
      hardwareAddress: str(c, "hardware_address"),
      typeFrom: str(c, "type_from"),
      typeTo: str(c, "type_to"),
      newName: strOrNull(c, "new_name"),
    })),
    newTypes: Array.isArray(names) ? names.map(String) : [],
    unmatched: list(o, "unmatched", problem),
    unreadable: list(o, "unreadable", problem),
    unchanged: num(o, "unchanged"),
    applied: bool(o, "applied"),
  };
}

const path = (id: string) => `${BASE}/${encodeURIComponent(id)}`;

export const getDeviceTypes = async () => parseTypes(await request("GET", BASE));
export const addDeviceType = async (name: string) => parseTypes(await request("POST", BASE, { name }));
export const renameDeviceType = async (id: string, name: string) =>
  parseTypes(await request("PATCH", path(id), { name }));
export const moveDeviceType = async (id: string, direction: "up" | "down") =>
  parseTypes(await request("POST", `${path(id)}/move`, { direction }));
export const deleteDeviceType = async (id: string) => parseTypes(await request("DELETE", path(id)));
export const previewImport = async (text: string) =>
  parseImport(await request("POST", `${BASE}/import/preview`, { text }));
export const applyImport = async (text: string) => parseImport(await request("POST", `${BASE}/import`, { text }));
