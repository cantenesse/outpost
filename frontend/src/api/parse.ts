import { isRecord } from "./client";

/** Narrowing helpers for API replies: each throws when the reply is not the expected shape. */

export class ReplyError extends Error {
  constructor(what: string) {
    super(`Unexpected reply: ${what}`);
    this.name = "ReplyError";
  }
}

export type Json = Record<string, unknown>;

export function rec(value: unknown, what: string): Json {
  if (!isRecord(value)) throw new ReplyError(what);
  return value;
}

export function str(o: Json, key: string): string {
  const value = o[key];
  if (typeof value !== "string") throw new ReplyError(key);
  return value;
}

export function strOrNull(o: Json, key: string): string | null {
  const value = o[key];
  if (value !== null && typeof value !== "string") throw new ReplyError(key);
  return value;
}

export function num(o: Json, key: string): number {
  const value = o[key];
  if (typeof value !== "number") throw new ReplyError(key);
  return value;
}

export function numOrNull(o: Json, key: string): number | null {
  const value = o[key];
  if (value !== null && typeof value !== "number") throw new ReplyError(key);
  return value;
}

export function bool(o: Json, key: string): boolean {
  const value = o[key];
  if (typeof value !== "boolean") throw new ReplyError(key);
  return value;
}

export function list<T>(o: Json, key: string, item: (value: Json) => T): T[] {
  const value = o[key];
  if (!Array.isArray(value)) throw new ReplyError(key);
  return value.map((entry: unknown) => item(rec(entry, key)));
}

export function oneOf<T extends string>(o: Json, key: string, allowed: readonly T[]): T {
  const value = o[key];
  const found = allowed.find((candidate) => candidate === value);
  if (found === undefined) throw new ReplyError(key);
  return found;
}

export function strings(o: Json, key: string): string[] {
  const value = o[key];
  if (!Array.isArray(value) || value.some((v) => typeof v !== "string")) throw new ReplyError(key);
  return value as string[];
}

export function numsOrNull(o: Json, key: string): (number | null)[] {
  const value = o[key];
  if (!Array.isArray(value) || value.some((v) => v !== null && typeof v !== "number")) throw new ReplyError(key);
  return value as (number | null)[];
}
