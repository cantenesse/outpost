import type { FieldValue } from "../api";
import { plural, when } from "../format";

/** Words for the values a change lists, before and after (R47, mock 04). */

const LABELS: Record<string, string> = {
  name: "Name",
  notes: "Notes",
  review_state: "Review",
  watched: "Alerts",
  down_after_minutes: "Down after",
  muted_until: "Muted until",
  false_alarm_at: "False alarm",
  type_id: "Type",
};

const REVIEW: Record<string, string> = { new: "New", kept: "Kept", not_recognized: "Not recognized" };

export function fieldLabel(field: string): string {
  return LABELS[field] ?? field.replace(/_/g, " ");
}

export function fieldValue(field: string, value: FieldValue): string {
  if (field === "watched") return value === true ? "Watched" : "Not watched";
  if (field === "review_state") return typeof value === "string" ? (REVIEW[value] ?? value) : "none";
  if (field === "down_after_minutes") return typeof value === "number" ? plural(value, "minute") : "the default";
  if (field === "muted_until") return typeof value === "string" ? when(value) : "not muted";
  if (field === "false_alarm_at") return typeof value === "string" ? `marked ${when(value)}` : "not marked";
  if (field === "type_id") return value === null ? "Other" : "changed";
  if (value === null || value === "") return "none";
  return String(value);
}

/** 6:49 PM today; otherwise the day too. */
export function stamp(iso: string): string {
  return when(iso).replace(/^Today, /, "");
}
