---
type: Reference
title: outpost data model
description: Which tables does outpost have (including the Discord messages, unreachable periods and daily summaries), what does each row mean, which invariants does the database enforce, and what does retention delete?
tags: [data-model, database]
generated: { by: claude-code/claude-opus-5-5, at: '2026-12-23T14:30:00Z' }
status: draft
---

All instants are `timestamptz`; keys are `uuid` unless noted. Network tables carry the
`network_` prefix.

| Table | Migration | Row means | Invariants |
|---|---|---|---|
| `accounts` | `0002` | The one account: `password_hash` (argon2id) | `singleton` is `NOT NULL`, `CHECK (singleton)` and `UNIQUE`, so a second row fails |
| `sessions` | `0002` | A signed-in browser: `token_hash` (SHA-256 of the cookie), `expires_at` | FK `account_id` → `accounts` on delete cascade, indexed; `token_hash` `UNIQUE` |
| `network_settings` | `0003` | A Configuration value that has changed from its default: `key` (primary key), `value` (JSONB), `changed_at` | A key with no row reads as its default |
| `network_monitor_state` | `0004` | The monitor itself: `heartbeat_at`, last check started and finished, `range_found` (from its own address), `range_confirmed_at` | Single row (`singleton` unique and `CHECK`) |
| `network_devices` | `0004` | One device: Chris's `name` and `notes` (the monitor never writes them), `review_state`, `watched`, `down_after_minutes` (null = setting), `muted_until`, `first_seen_at`, `last_seen_at` (last answered check), `first_missed_at` (first check missed since), current `state` | `CHECK` on `review_state` (`new`, `kept`, `not_recognized`), `state` (`up`, `down`, `online`, `away`) and `down_after_minutes` 1–1440 |
| `network_addresses` | `0004` | A hardware address (lower case, colon separated) and what the monitor sees for it: `is_private`, `maker`, `reported_name`, current `ip_address` (inet) | `hardware_address` `UNIQUE` and format `CHECK`, so one address is never two devices (R29); FK `device_id` cascade, indexed |
| `network_ip_history` | `0004` | One stretch of an address answering from one IP, `first_seen_at` to `last_seen_at` | FK `address_id` cascade, indexed |
| `network_checks` | `0004` | One check: range, start, finish, `devices_answering`, `outcome` (`ok` or `gateway_silent`) | `CHECK` on outcome and order |
| `network_state_periods` | `0004` | A device in one state from `started_at` to `ended_at` (null while open). Outages are the `down` rows | One open period per device (partial unique index); FK cascade |
| `network_no_data_periods` | `0004` | A stretch with no data: `reason` `monitor_off` (heartbeat gap) or `gateway_silent` (router did not answer) | One open period per reason (partial unique index) |
| `network_activity` | `0004`, `0005` | An Activity entry: `at`, `kind`, `device_id` or `no_data_period_id`, `detail`, `source` (`monitor`, `web`, `chat`), `before` and `after` (JSONB). Monitor kinds: `device_new`, `ip_changed`, `state_changed`, `no_data`. Kinds for Chris's changes (`0005`): `device_kept`, `device_changed`, `device_merged`, `device_not_recognized`, `device_muted`, `device_removed` | `CHECK` on kind and source; `kind` indexed; FKs cascade, so a `device_removed` entry has no `device_id` and keeps the name and hardware addresses in `before`. `0006` adds `device_rejoined` (a Not recognized device back after more than its down-after time) |
| `network_alerts` | `0006`, `0008` | An alert considered for one Activity entry: `kind` (`down`, `up`, `new_device`, `rejoin`, `repeated`; `0008` adds `test`), `text`, `changed_at` (scan start), `sent_at` or `reason_not_sent`, `channel_posted_at` or `channel_note`, `combined_count`, `false_alarm_at` | `activity_id` `UNIQUE`, FK cascade; `CHECK`s: exactly one of `sent_at` and `reason_not_sent`; posted and false alarm only if sent; `combined_count` (≥ 2) set exactly for `repeated` |
| `chat_messages` | `0006`, `0007` | A message in chat: `at`, `author` (`outpost`, `chris`), `kind` (`alert`, `summary`; `0007` adds `first_scan`, `question`, `answer`), `text`, `sources` (JSONB list of `{kind, label, link, ids}`: the records an answer came from), `changes` (JSONB list of `{activity_id, device_id, device_name, values: [{field, before, after}]}`), `matches` (`0007`, JSONB: `{query, tool, arguments, devices, picked}` for a request that matched several devices, plus `declined: true` once Neither was pressed in Discord), `origin` (`0013`: `web` or `discord`, default `web` — where a question or answer was asked), `alert_id`, `activity_id` (the `no_data` entry a restart summary is about) | `CHECK` on author, kind and origin; FKs set null when the alert or entry is deleted; `alert_id` `UNIQUE`. An answer's `at` is 1 ms after its question's, so the two sort in order |

| `network_discord_connection` | `0009` | The one Discord connection (PRD-0002 R1 to R3): `bot_token` (the connection secret, plain text, never returned or logged), `token_saved_at`, `server_id`/`server_name`, `channel_id`/`channel_name`, `web_url` (the browser origin for Open in Outpost links), `account_id`/`account_name` (the linked account), `link_code` (the one-time code waiting to be posted), `connected_at`, `last_delivered_at`. No row means not connected; Disconnect deletes it | Single row (`singleton` unique and `CHECK`). `CHECK`s: each id with its name; a channel only with a server and a `web_url`; an account only with a channel, and `connected_at` set exactly when an account is linked |
| `network_discord_messages` | `0010` | The Discord outbox (PRD-0002 R10 to R18): one row per message for the channel. `id` is a `bigint` identity and orders delivery (every row of one check shares `queued_at`). `kind` (`alert`, `test`, `restart_summary`, `no_data`, `quiet_summary`; `0011` adds `catch_up`; `0013` adds `chat_reply` — an answer to a question asked in the channel — and `chat_notice` — a fixed reply, chat off or model down, whose text is in `body`) with the row it is about: `alert_id`, `chat_message_id` or `no_data_period_id`. `status` (`pending`, `posted`, `held` — queued while Discord was unreachable, `caught_up` — listed in a catch-up, `failed`, `skipped`), `silent`, `mentioned`, `discord_message_id`, `queued_at`, `posted_at`, `note` (why not posted, or why an edit was not made). `summary_id`: the message that listed this one — the quiet-hours summary for a silent alert, the catch-up for a held one. `reply_to_id`: the Down message an Up alert replies to. `edit_pending`/`edited_at`: the posted Down message must be / was edited because its outage ended. `unreachable_period_id` (`0011`): the period it was held in; for `catch_up`, the period it reports. `in_reply_to` (`0013`): the Discord id of the owner's message a chat row answers | `CHECK`s: kind and status in their lists; `alert_id` exactly for `alert` and `test`, `chat_message_id` exactly for `restart_summary` and `chat_reply`, `body` exactly for `chat_notice`, `no_data_period_id` exactly for `no_data`; `posted_at` exactly when `posted`; never both silent and mentioned. `discord_message_id` unique. FKs indexed and cascade from what the row is about (`unreachable_period_id` sets null); partial indexes on pending rows and on pending edits. An alert can have two `alert` rows: the held one (`caught_up`) and the outage message posted after the catch-up (R49) |
| `network_discord_unreachable_periods` | `0011` | A stretch when Outpost could not reach Discord (PRD-0002 R47 to R50): `started_at` (the first failed call), `ended_at` (the first probe Discord answered; null while open) | At most one open (unique partial index on `(ended_at IS NULL)`); `CHECK` order |

`0011` also adds the Activity kind `discord_unreachable`: one entry per ended unreachable
period, `at` its start, source `monitor`, no device.

`0007` also adds `network_activity.undoes_id`: the change an Undo reversed (FK to
`network_activity`, set null on delete, indexed, `CHECK undoes_id <> id`).

`0012` (PLAN-0002 work order D) adds the source `discord` (a button in the Discord channel),
the kind `alert_false_alarm` (an alert marked a false alarm from any source: `before`/`after`
hold `false_alarm_at`, undoable), and `network_activity.alert_id`: the alert a change was made
from (FK to `network_alerts`, set null on delete, indexed). Discord changes and false alarms set
it; an Undo copies it from the entry it undid.

`0014` (PLAN-0002 work order F, the daily summary):

- `network_daily_summaries`: one row per day summarized (`day` `UNIQUE`). It holds `due_at`
  (indexed), what it said (`title`; `body` for a quiet day; `fields` JSONB
  `[[label, value], …]`; `text`, as chat shows it), `waiting` (New devices then, `CHECK >= 0`,
  for the Review button), `status` (`pending`, `posted`, `posted_late`, `skipped`;
  `CHECK`: posted or posted late exactly when `posted_at` is set), `note`, and
  `chat_message_id` and `activity_id` (FKs, set null, indexed).
- `network_discord_messages` gains kind `daily_summary` and `daily_summary_id` (FK, cascade,
  indexed), with `CHECK ((kind = 'daily_summary') = (daily_summary_id IS NOT NULL))`.
  A late summary's row carries `unreachable_period_id`.
- `network_activity` and `chat_messages` gain the kind `daily_summary`.

`0008` (work order F):

- `network_alerts` kind `test` (Send test, R55). A test alert has no Activity entry:
  `activity_id` is nullable, and `CHECK ((kind = 'test') = (activity_id IS NULL))`.
- `network_alerts.held_at`: sent to chat during quiet hours with its phone notification held
  (R54); `summary_at`: when the end-of-quiet-hours summary took it. `CHECK`s: held only if
  sent, summarized only if held; a partial index finds the held alerts still waiting.
- `network_monitor_state.retention_ran_at`: when retention last ran (R61).
- Indexes on `network_state_periods.ended_at` and `network_no_data_periods.ended_at`, which
  retention filters by.

`0016` (PRD-0003, integrations and the DNS check):

- `network_integrations`: one row per integration set up in Settings, by `key`: `enabled`, its
  settings (`config`), its `secret`, `from_environment`, and whether it works (`last_ok_at`,
  `failing_since`, `failing_note`). A null `config` means it was removed.
- `network_integration_tests`: a press of Test, run by the monitor. A `CHECK` keeps no secret
  on a finished one.
- `network_dns_state`: the DNS check's one row, with its state, each question's last result and
  the failed checks in a row.
- `network_dns_periods`: a stretch DNS failed in one way; at most one is open. `failing_from`
  is when DNS stopped working, the same for periods that follow each other.
- `network_activity` gains the kinds `dns_changed` and `dns_muted`, `network_alerts` the kinds
  `dns_failing` and `dns_working`. These name no device, and neither does a `repeated` alert
  about DNS. `network_alerts.retry_until`: its phone notification is tried again until then.

`0015` (WiFi networks, filled only while UniFi is on):

- `network_addresses.ssid`: the WiFi network the address was on when it last answered. Null
  when it answered without being a WiFi client. A silent address keeps its last one.
- `network_monitor_state.wifi_read_at`: when the controller was last read; null means never,
  and the web interface then has no WiFi column.

`0019` (PRD-0006, Device Health): `influxdb` is an integration key; `network_health_state`
holds one row (the latest figures as `data`, and when readings were last heard, watched and
reported stopped), deleted when InfluxDB is turned off, removed or moved. Activity gains
`health_changed`; alerts gain `health_stopped` and `health_returned`.

`0020` (PRD-0007, WAN): `wan` and `router` are integration keys. `network_wan_pings` has one row
per target and minute, with the sum of answer times so that minutes add up; `network_wan_speeds`
one per finished speed test; `network_wan_router` bytes a second between two reads;
`network_wan_events` the outages and poor connections, one open at most; `network_wan_state` one
row, the latest. All but the last follow retention. Activity gains `wan_changed`; alerts gain
`wan_down`, `wan_router`, `wan_poor` and `wan_over`.

`0021`: `network_wan_router` gains `cpu`, `memory` and `ports`, `{port: [received, sent]}` in bytes a
second, so a router with many ports still adds one row a minute.

`0018` (PRD-0005, the Pi-hole page): `pihole` is an integration key, and
`network_pihole_state` holds one row, the latest figures (`figures`, `read_at`, `tried_at`).
It is deleted when Pi-hole is turned off, removed or moved to another address.

`0017` (PRD-0004, device types):

| Table | Migration | One row | Invariants |
| --- | --- | --- | --- |
| `network_device_types` | `0017` | A type the owner can give a device: `name`, `position` (the order on the Devices page). Starts with Infrastructure, Machines, Personal, Media and IoT | Unique `lower(name)` |

`network_devices.type_id` points at it and is set to null when the type is deleted. Null shows
as Other, which is not a row.

# Retention

`backend/app/network/retention.py` deletes, once a day from the monitor loop, history older
than `retention_months`: `network_checks` by `started_at`, `network_activity` by `at`
(cascading its alerts), state and No data periods by `ended_at` (open ones are kept until
they end, and a kept No data period keeps its Activity entry), `network_alerts` by
`changed_at`, `chat_messages` by `at`, and DNS failures by `ended_at` (an open one is kept).
Devices, addresses, IP history, settings and the
Discord connection are never deleted by retention. `network_discord_messages` rows go with
the alert, chat message, No data period or daily summary they are about (cascade), and the
rest by `queued_at`. `network_daily_summaries` go by `due_at`, and unreachable periods by
`ended_at`; an open one is kept.

# How Chris's changes write these rows

- Keep: `review_state` → `kept`, the name, `watched`; one `device_kept` entry.
- False alarm: sets `network_alerts.false_alarm_at` once; one `alert_false_alarm` entry with
  `alert_id`. Its Undo sets `false_alarm_at` back to null.
- Merge: the device's `network_addresses` rows (with their IP history) and its Activity
  entries move to the kept device; its own state periods are deleted with it. One
  `device_merged` entry lists the hardware addresses before and after.
- Remove: deletes the device; addresses, IP history, periods and its Activity cascade. The
  hardware address is then unknown, so the next check that sees it creates a New device.

# How a check writes these rows

`run_check` in `backend/app/network/checks.py` (rules in its docstring):

- A new hardware address creates a device (`new`, watched only if `watch_new_devices`), its
  address, its first IP history row, an open state period and a `device_new` entry.
- A known address on a new IP closes nothing: it adds an IP history row and an `ip_changed`
  entry, and the device keeps its id, name, settings and periods.
- A state change ends the open period and opens the next. A watched device's `down` period
  starts at `first_missed_at`, not at the check that noticed it.
- A check where the router did not answer opens (or keeps open) a `gateway_silent` period and
  touches no device. When a No data period closes, it writes a `no_data` entry and clears
  `first_missed_at` on Up and Online devices.

# Settings keys

Defaults and ranges are in `NetworkSettings` (`backend/app/network/settings.py`):
`network_range` (IPv4 /16–/30, null until confirmed), `check_interval_seconds` (60),
`down_after_minutes` (3), `repeated_outage_limit` (3 per rolling hour),
`watch_new_devices` (false), `alert_on_not_recognized_rejoin` (true),
`phone_notifications` (true), `ntfy_topic_url` (https, null), `quiet_hours`
(`{start, end}` or null), `chat_enabled` (true), `retention_months` (12),
`discord_alerts` (true; nothing is posted until Discord is connected), `discord_mentions`
(`{down: true, new_devices: true, up: false, daily_summary: false}`, sent whole),
`discord_show_addresses` (true), `daily_summary_enabled` (true), `daily_summary_time`
(`08:00:00`, in `TZ`).
