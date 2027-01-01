---
type: Architecture
title: outpost architecture
description: Which services make up outpost, how does a request reach the API, how are sign-in and the home-network guard enforced, how does the monitor loop find the range, scan and record No data, which modules serve devices, uptime and Review, how are alerts decided, held for quiet hours, sent to chat and ntfy, and shown in Activity, how are the Settings measures and retention computed, how does the production compose file differ from dev, how do chat answers, chat changes and Undo work, how is Discord connected from Settings, how are alerts queued, rendered and posted to the Discord channel with mentions, quiet hours and the address switch, how is one Down message kept per outage and edited when the device returns, how are alerts held while Discord is unreachable and caught up after, how do the buttons on Discord alerts reach Outpost over the Gateway, change devices with source discord, and edit the message, how are messages in the Discord channel answered through chat, with Undo, Pick and Neither buttons and the From Discord mark, and how is the daily summary written, held, posted late or skipped, and how are the Discord filter and the four Discord figures computed?
tags: [architecture, overview]
generated: { by: claude-code/claude-opus-5-5, at: '2026-12-23T14:30:00Z' }
status: draft
---

# Services

| Service | Code | Dev address | Role |
|---|---|---|---|
| `db` | — | not published (`make psql`) | Postgres 19. Schema is owned by Alembic migrations. |
| `api` | `backend/` | http://localhost:8003 | FastAPI on Python 3.14; owns all data access. Runs migrations and the dev seed on start. |
| `monitor` | `backend/` | — | Same image as `api`, command `python -m app.network.monitor`. Runs the checks (see Monitor) and touches a heartbeat file its health check reads. |
| `discord` | `backend/` | — | Same image as `api`, command `python -m app.discord.bot`. Posts the Discord outbox (see Alerts in Discord), keeps the Gateway websocket open in a thread for button presses and channel messages (see Buttons in Discord, Chat in Discord), and touches a heartbeat file its health check reads. Outbound only. |
| `web` | `frontend/` | http://localhost:5176 | React 19 + TypeScript, built with Vite. |
| `ollama` | — | not published | Ollama serving chat's local model (`CHAT_MODEL`, default `qwen3:8b`) from the `ollama-models` volume. The `api` calls it at `CHAT_MODEL_URL`; nothing depends on it being up. |

`API_PORT` and `WEB_PORT` move the host ports in `compose.yaml` and the Makefile.

Production is `infra/compose.prod.yaml` (project `outpost-prod`): the same six services
from the `prod` image targets, each `restart: unless-stopped`, configured from `infra/.env`.
The `monitor` runs with `network_mode: host` and `NET_RAW` and reaches `db` on a port
published on the host's loopback; `web` (Caddy) is the only service on the LAN and proxies
`/api`. `TRUSTED_PROXY_NETWORKS` is the compose network's fixed subnet and
`ALLOWED_CLIENT_NETWORKS` is `HOME_NETWORK`, so the guard sees the real browser address.
`arp-scan` carries the `cap_net_raw` file capability (backend `Dockerfile`), because the prod
image runs as a non-root user. See `docs/running-in-docker.md`.

# Request flow

The browser only talks to the UI's own origin. `/api/*` and `/healthz` are proxied to the
API by Vite in development and by Caddy in the production image, so there is no CORS and
no API URL in the bundle.

In the API, every request passes two gates:

1. `HomeNetworkOnly` (ASGI middleware, `backend/app/core/home_network.py`) returns 403 unless
   the client address is inside `ALLOWED_CLIENT_NETWORKS`. `/healthz` is exempt. The client
   address is the TCP peer, or, when the peer is in `TRUSTED_PROXY_NETWORKS`, the right-most
   `X-Forwarded-For` entry that is not a trusted proxy. Dev leaves `TRUSTED_PROXY_NETWORKS`
   blank: Vite does not add `X-Forwarded-For`, so the API sees the `web` container's address.
2. `current_account` (dependency) returns 401 unless the `outpost_session` cookie matches an
   unexpired row in `sessions`. Every router under `/api/v1/` uses it except `auth/*`.

# Sign-in

One account (R66). `GET auth/state` tells the UI whether a password exists. With none, the
UI shows `SetPassword` and `POST auth/password` creates the account and signs in; after that
the route answers 409. `POST auth/sign-in` checks the argon2 hash and sets an HttpOnly,
SameSite=Lax cookie holding a random token; only its SHA-256 is stored. `PUT auth/password`
needs the current password and ends every other session.

# Settings

`GET/PUT network/settings` read and write the Configuration values. Defaults and validation
live in the `NetworkSettings` model in `backend/app/network/settings.py`; a value is stored
only once it changes, with `changed_at`. A PUT carries any subset; one invalid value fails
the whole request with 422.

# Discord connection

`backend/app/discord/` (PLAN-0002 work order A). Outpost connects to Discord as a bot the
owner creates; the bot token is the connection secret. All traffic is outbound REST through
`DiscordClient` (`client.py`): `HttpDiscordClient` calls `https://discord.com/api/v10` with
the token in the `Authorization` header only, and `FakeDiscordClient` (`DISCORD_CLIENT=fake`,
set in `compose.yaml`) answers as server Home, channel network and account chris with the
secret `outpost-dev`. The dev seed connects the fake when no connection row exists.

`connection.py` holds the steps behind `/api/v1/network/discord` (`routes.py`):

| Route | Does |
|---|---|
| `GET discord` | The card's state (`DiscordState`), never the token |
| `PUT discord/secret` | Checks the token with Discord, stores it, returns the bot's servers. 422 when Discord rejects it, 502 when it does not answer. Replacing keeps the channel and account while the bot is still in that server |
| `GET discord/servers/{id}/channels` | Text channels for step 2. 409 with no secret, 404 for a server the bot is not in |
| `PUT discord/connection` | Server, channel and the browser's origin (`web_url`); issues a new `link_code`. 422 when they do not belong together. A new server drops the linked account |
| `POST discord/link` | Links the author of a recent channel message holding the code (bots ignored). 409 when none does |
| `DELETE discord` | Deletes the row (R6) |

A token rejected later answers 409 ("Replace it"). The UI is `DiscordCard` on Settings,
outside the settings form: three steps while not connected (one server and one channel are
picked for you), then Change, Replace and Disconnect.

# Monitor

`backend/app/network/monitor.py`. At start it reads `/proc/net/route` for its interface,
gateway and directly connected range, and stores that range as `range_found`. Then, every
5 seconds, `tick`:

1. writes the heartbeat to `network_monitor_state`; a gap longer than two check intervals
   since the last one is recorded as one `monitor_off` No data period (R20);
2. once a day, deletes history older than `retention_months` (R61; see
   [data model](/data-model.md));
3. does nothing more while `network_range` is unset, which is how first start waits for
   `POST network/range/confirm` (R1);
4. once a check interval has passed since the last check began, scans the range and calls
   `run_check` (see [data model](/data-model.md)).

The scanner (`backend/app/network/scanner.py`) is chosen by `SCANNER`. `arp` runs
`arp-scan` on the interface and gets reported names from reverse DNS against the gateway;
the router "answered" when its IP is among the ARP replies. Devices seen in the last day
that miss the sweep are asked again in a second, short scan before they count as missed
([why](learnings/a-full-sweep-misses-healthy-devices.md)). `fake` (set for the dev
`monitor` in `compose.yaml`) reads `backend/dev/fake_network.json` on every check.

After a scan the router answered, the monitor reads the integrations that are on (PRD-0003):

- `backend/app/network/integrations.py` holds what they share: a settings model each, one
  `network_integrations` row each, and saving, status, Test and Remove. Secrets are never
  returned, and a route whose body holds one checks it itself, because FastAPI's own 422
  repeats what was sent. Test is written by the api and run by the monitor on its next pass,
  because with host networking the monitor reaches addresses the api cannot.
- `wifi.py` reads the WiFi network of each client from a self-hosted UniFi controller
  (`POST /api/login`, then `GET /api/s/<site>/stat/sta`). A failed read changes nothing, is
  shown in Settings, and is not tried again for 10 minutes or until the settings change.
  `UNIFI_*` in the environment is copied into the row until UniFi is saved in Settings.
- `dns_check.py` asks the owner's DNS server two questions (`dns_query.py`), keeps its state
  in `network_dns_state`, and sends its alerts through `send_alert`. The internet question is
  a new name each time ([why](learnings/a-dns-cache-hides-that-the-internet-is-gone.md)).

- `pihole.py` reads Pi-hole 6's API (PRD-0005) once a minute, in its own transaction and on
  one reused session. Only the latest figures are kept (`network_pihole_state`);
  `pihole_page.py` matches addresses to devices when the page asks. Lookups by device and
  domain names stay out of chat, Discord, Activity and logs.
- `health.py` reads Telegraf's readings from InfluxDB 2 (`influx.py`, PRD-0006) once a
  minute, the longer graph ranges less often. It keeps only the latest (`network_health_state`)
  and alerts once when the newest reading is older than the chosen delay, once when readings
  return. Time the monitor itself was not running does not count as silence.
- `wan.py` is the WAN module (PRD-0007). `start_wan` runs three threads beside the scan loop,
  each with its own sessions, and none holds a transaction open while it waits on the network:
  pings every 30 seconds (`ping.py`, the system `ping`), the router's figures every minute
  (`snmp.py`, net-snmp's tools, 64-bit counters, the community only ever in a private file) and
  the speed test when it is due or asked for (`speed.py`, against Cloudflare, since Ookla's
  program may not be redistributed). `judge` decides events from the rounds in memory: an outage
  after 2 minutes, a poor connection when every outside address is bad in each third of the set
  time. Its alerts use `retry=True`, so `retry_unsent` sends them once the internet is back.
  `wan` and `router` are integration keys; the header offers the module while `wan` is on.

Each works in its own savepoint, so one that fails leaves the device check recorded. An alert
about DNS that ntfy never answered is tried again for a day (`retry_unsent`). The monitor and
`discord` also wrap the process's name lookup (`backup_dns.py`), so ntfy and Discord are found
through a backup DNS server while the home's own is failing.

`GET network/monitor` gives the header its status: `waiting_for_range`, `checking`, or
`not_checking` when the heartbeat is older than two check intervals, plus seconds since the
last check finished.

# Devices, uptime and Review

Routes in `backend/app/network/routes.py` stay thin and call three service modules, each a
set of plain functions taking the session, typed arguments and `now`:

| Module | Answers |
|---|---|
| `uptime.py` | Uptime per window (`24h`, `7d`, `30d`), the 7-day timeline and the outage list, from state periods and merged No data periods. Only Up and Down time counts; No data is cut out of both and reported on its own; Online and Away count toward nothing. |
| `devices.py` | `GET network/overview` (counts and Down now; `?tz=` is the browser's zone, which decides where "today" starts), `GET network/devices` (`?filter=`, `?q=`; Down, then Not recognized, then New first), `GET/PATCH/DELETE network/devices/{id}`, `POST network/devices/{id}/mute`. |
| `review.py` | `GET network/review`, `POST network/review/keep` (one or many, all or none), `POST network/devices/{id}/merge`, `POST network/devices/{id}/not-recognized`. |

Every change Chris makes writes one `network_activity` entry with `source` (`web` now, `chat`
from work order E) and the values `before` and `after`. The service functions take `source`
so chat can call them unchanged. Domain exceptions map to 404, 409 and 422 in one context
manager, `device_errors`.

Changing `watched` keeps the state honest: Online and Up swap at once; a Down device that is
no longer watched turns Away, which ends the outage; an Away device that becomes watched stays
Away until the next check turns it Down, with the outage starting at the change.

The UI screens are `frontend/src/pages/Overview.tsx`, `Devices.tsx`, `Device.tsx` and
`Review.tsx`; the typed client is `frontend/src/api/devices.ts`.

`network/types.py` holds device types (PRD-0004): the list in Settings and the import of a
`MAC|name|type` file, which previews before it applies. A type change is a `device_changed`
entry with `type_id`, so Undo covers it; Undo is refused once the old type is deleted. The
Devices page builds its sections, type buttons and Copy list in the browser. Copy list falls
back to `execCommand`, because `navigator.clipboard` does not exist over plain http.

# Alerts

`run_check` raises an alert for Down, Up (from Down), a new hardware address, and a Not
recognized device that answers after more than its down-after time (R31; a shorter return is
an ordinary `state_changed` entry). Each goes through `send_alert` in
`backend/app/network/alerts.py`, which writes one `network_alerts` row for the Activity
entry, sent or not. Rules, in order (module docstring has the detail):

1. First scan (no earlier `ok` check): not sent, "Found by the first scan".
2. The first `ok` check after a `monitor_off` period: Up and Down are not sent; one chat
   message of kind `summary` lists what that check found changed and links to the period's
   `no_data` entry (R21). New-device and rejoin alerts still go out.
3. Muted device: not sent, "No alert. Muted until <time>." (R39).
4. Rejoin with `alert_on_not_recognized_rejoin` off: not sent.
5. Repeated outages (R22): count the device's `down` periods that started in the trailing
   60 minutes. The Down that first takes the count over `repeated_outage_limit` sends one
   alert of kind `repeated` with the count; every Down and Up after it is not sent while the
   count stays over.

A sent alert is a `chat_messages` row (kind `alert`) and an HTTPS POST to `ntfy_topic_url`
through the `Notifier` interface (`backend/app/network/notifier.py`); a refused or missing
channel is noted in `channel_note` and does not stop the chat message. `changed_at` is when
the check's scan began, so an alert's delay is scan plus send time (R58).

Alert text holds clock times in the `TZ` environment value (`config.py`, default UTC; the
compose files pass it through, tests force UTC).

Quiet hours (R54), read in `TZ` and possibly spanning midnight, never stop an alert: it is
still sent to chat, but instead of posting, `send_alert` sets `held_at` and notes "Held for
quiet hours. In the 7:00 AM summary." Only alerts that would have been posted are held. Each
`run_check`, before anything else, calls `send_quiet_hours_summary`: outside quiet hours it
posts one notification listing every held alert not yet summarized and sets `summary_at` on
them, whether or not the channel accepts it.

`POST network/alerts/test` (Send test, R55, PRD-0002 R18) writes an alert of kind `test` with
no Activity entry, a chat message, a post to ntfy and a post straight to the Discord channel
(not through the outbox), ignoring quiet hours. It answers 201 with the alert plus `results`:
`chat`, `discord` and `ntfy`, each `{outcome: sent|off|failed, text}`; Settings shows them as
"Chat: sent. Discord: posted to # network. ntfy: off." Tests replace the `get_notifier` and
`get_discord_client` dependencies. In chat a test alert has no actions.

# Alerts in Discord

PLAN-0002 work order B. Discord sits beside ntfy; the rules above still decide what is sent.
`backend/app/discord/outbox.py` queues `network_discord_messages` rows in the check's own
transaction, so a check never waits on Discord. Nothing is queued unless the connection is
complete (account linked) and `discord_alerts` is on.

| Queued by | Kind | Mention | Rendered as |
|---|---|---|---|
| `send_alert` (sent alerts only) | `alert` | `discord_mentions`: `down` for down and repeated, `new_devices` for new device and rejoin, `up` for up | `render.py`: one function per alert kind |
| `restart_summary` | `restart_summary` | never (R15) | the chat summary's text |
| `_record_no_data` in `checks.py` | `no_data` | never (R15) | the `no_data` entry's detail |
| `send_quiet_hours_summary` | `quiet_summary` | always (R16) | every silent alert not yet summarized |

In quiet hours every row is `silent` (Discord's suppress-notifications flag, `1 << 12`) and
unmentioned; the alert rows get `summary_id` when the first check after quiet hours queues
the summary. ntfy still holds and summarizes as before.

The `discord` service (`bot.py`) makes one pass every 2 seconds (`run_pass`): while an
unreachable period is open it only probes; otherwise `deliver_next` posts pending rows, then
`edit_next` makes pending edits — one row per transaction, oldest `id` first. Each message is rendered when posted, from the records as
they are then, with `discord_show_addresses` read at that moment: off leaves out the address
fields and scrubs any IPv4 or hardware address from the text (`render.hide_addresses`). A
message is one embed with an Open in Outpost link button to `web_url` + `/devices/<id>` (or
`/activity`); Down uses `<t:unix:R>` so "16 minutes ago" keeps counting. Outcomes: posted
(`discord_message_id`, `posted_at`, the connection's `last_delivered_at`); 401, 403 or 404 →
`failed` with the reason in `note`; 429 → the service sleeps `retry_after` and retries the
row (for posts and edits; no period opens); no answer or 5xx → an unreachable period opens
(below). A row found after Disconnect or with the switch off is `skipped` with the reason.
With `DISCORD_CLIENT=fake` the dev service logs each message and edit
(`docker compose logs discord`).

**One message per outage** (work order C, R19 to R22). `alert_up` calls
`outbox.queue_outage_end` whether or not the Up alert was sent: the outage's Down row (the
latest `pending` or `posted` row of its `down` alert) gets `edit_pending`, and the Up alert's
row, if one was queued, gets `reply_to_id` and is posted with a `message_reference`. A muted
device's Up is not sent, so only the edit happens. A Down is always posted as a Down; the edit
re-renders it with `edit=True`, which renders an ended outage as "back up" with no mention
and no flags. An edit answered 404 (deleted in Discord) or refused only sets `note` (R51).
While the outage goes on nothing is posted again for it (R21).

**Unreachable** (`backend/app/discord/unreachable.py`, R47 to R50, R57). The first
`DiscordUnreachable` (connection error, timeout, 5xx) opens a `network_discord_unreachable_periods`
row and marks every pending row `held`; rows queued while it is open are queued as `held`.
Chat and ntfy never wait on Discord. Each pass then probes with `GET /users/@me/guilds`; any
answer (even 401) runs `recover`: the period ends, a `discord_unreachable` Activity entry is
written, held alert, restart-summary and No data rows become `caught_up` with `summary_id`
set to one new `catch_up` row (mentioned when any listed alert's kind is on in "Mention me
for"; silent and unmentioned in quiet hours), and each held `down` alert whose outage is
still open gets a new unmentioned `alert` row after it (R49). A pending catch-up is never
held, so it posts before the next one. Disconnecting while a period is open ends it and skips
the held rows. `unreachable_since` feeds `GET network/monitor`
(`discord_unreachable_since`, the notice under the header) and `GET network/discord`
(`unreachable_since`, the Discord card); both are null when not connected.

# Buttons in Discord

PLAN-0002 work order D (R5, R23 to R31, R52, R55).

- **Gateway** (`backend/app/discord/gateway.py`, written on `websockets`, no `discord.py`).
  `Gateway.run_session` connects, identifies with intents `GUILDS | GUILD_MESSAGES |
  MESSAGE_CONTENT` (33281), heartbeats on the interval from HELLO and when Discord sends op 1,
  remembers `session_id`, `resume_gateway_url` and `seq` from READY, and resumes after op 7 or a
  dropped connection. Close codes 4004 (token) and 4013/4014 (intents: Message Content is off
  in the Developer Portal) raise `GatewayRefused`; `run` waits 60 s then tries again. `run`
  ends a session when the stored token changes or Discord is disconnected. `bot.py` starts it
  in a daemon thread; with `DISCORD_CLIENT=fake` there is no Gateway (the token is never read).
- **Rendering** (`actions.py`, called from `outbox._render_alert` through a function-level
  import, since `actions` needs `undo`, which imports `checks`, which imports `outbox`). Every
  alert render, posted or edited, works out its buttons from the records: Down/repeated get
  Mute 1 hour (Unmute and "Muted until … by <account>" while muted) and False alarm until
  marked; an ended outage's edit drops Mute (R19). New device gets Name and keep and Not
  recognized while New, plus the R31 footer pointing to Review; rejoin gets Name and keep; a
  kept device's title becomes "Kept as <name>. Watched/Not watched.". The latest Activity entry
  with `source = 'discord'` and this `alert_id` adds "<what>. Changed by <account> from Discord
  at <time>." and Undo while available (never on an Undo or a mute), or the reason once not.
  Buttons carry `custom_id` `outpost:<action>:<alert id>[:<entry id>]`.
- **Handling** (`interactions.py`). `dispatcher` gives each `INTERACTION_CREATE` its own
  transaction and answers through `DiscordClient.respond` (`POST
  /interactions/{id}/{token}/callback`, no bot token). `handle` refuses, as an ephemeral reply
  (flag 64), a press outside the channel, by anyone but `account_id` (R29), on a message that is
  not an alert row, or on a removed device. Actions call `mute_device`, `mark_false_alarm`,
  `mark_not_recognized`, `keep_devices` and `undo_change` with source `discord` and the alert.
  Name and keep answers a form (callback 9; Label components holding a text input and a select;
  action-row text inputs are also read). A change answers callback 7, the message rendered with
  `edit=True`. An action that no longer applies (already muted, already kept, already a false
  alarm, Undo unavailable) answers privately, changes nothing, and sets `edit_pending` so the
  outbox edits the message to the device as it is now (R30).
- **Chat in Outpost**: `GET chat/messages` alerts carry `handled: {activity_id, at, text,
  undo}` from that latest Discord entry; `AlertCard` shows "<text> Changed from Discord at
  <time>." with Undo (source `chat`).

# Chat in Discord

PLAN-0002 work order E (R4, R32 to R41). `backend/app/discord/channel_chat.py`.

- **Reading.** `dispatcher` hands each `MESSAGE_CREATE` to a one-thread `ThreadPoolExecutor`
  (`bot.start_gateway`), so a model call of up to `CHAT_TIMEOUT_SECONDS` never blocks the
  Gateway heartbeat. `answer_in_own_transaction` runs `answer` in its own transaction.
- **Who is answered.** `question_in` accepts only a typed message (type 0 or 19) from
  `account_id`, not a bot or webhook, in the connection's server and channel. Anything else,
  including the link code posted again, returns None: no reply, nothing stored.
- **Answering.** `ask(..., source="discord")` inside a savepoint. Both messages get
  `origin = 'discord'`; write tools reach the device functions with source `discord` through
  `Context.source`, so Activity reads "Changed from Discord". The answer is queued as a
  `chat_reply` outbox row with `in_reply_to` (the question's Discord id, posted as a
  `message_reference`). `ChatOff` and `ModelUnavailable` roll the savepoint back and queue a
  `chat_notice` row with the fixed `CHAT_OFF` or `UNAVAILABLE` text in `body`.
- **Posting.** Chat rows (`CHAT_KINDS`) are posted even with `discord_alerts` off and are never
  held: while Discord is unreachable they stay `pending` and post after recovery, outside the
  catch-up. `render_reply` builds the message from the chat message as it is now: the answer as
  `content`, an embed with "Field: ~~before~~ to **after**" lines and a "From:" line of
  Markdown links to each record in Outpost (a screen pointer becomes only the Open in Outpost
  link), and the buttons.
- **Buttons** (`custom_id` `outpost:chat_undo|chat_neither:<chat message id>` or
  `outpost:chat_pick:<chat message id>:<device id>`, handled by `interactions._chat_press`).
  Undo takes back every change in the answer that can still be undone, newest first. A device
  button calls `pick(..., source="discord")` and queues the new answer as a reply to the
  matches message. Neither calls `pick` with no device: `matches.declined = true`, a "Neither"
  question and a "Nothing was changed." answer are stored, nothing changes. Each press answers
  callback 7 with the answer re-rendered: "Picked …", "Neither. Nothing was changed." or
  "Undone." in the footer and no buttons left to press. Pick with chat off answers privately;
  Undo and alert buttons work with chat off or the model down.
- **R39.** Only `answer` and a Discord pick queue chat rows; `POST chat/messages` never does.
- **Chat in Outpost** marks `origin = 'discord'` messages with a From Discord tag
  (`MessageItem`); `MatchPicker` disables a declined request.

# Measures

`GET network/measures` (`backend/app/network/measures.py`) returns the five R60 figures for
the 30 days before now: the median seconds from outage start (`after.since` on the Down
entry) to `sent_at` over sent `down` and `repeated` alerts; the median from the device's
`first_seen_at` to `sent_at` over sent `new_device` alerts; false alarms out of alerts sent;
No data minutes clipped to the window; and New devices waiting (Not recognized excluded).
Test alerts count nowhere. Activity shows them, but for the
review backlog, in `frontend/src/pages/Measures.tsx`.

`discord` (`read_discord_measures`, PRD-0002 R56) is null while Discord is not connected.
Its window starts at the later of 30 days ago and `connected_at`. It holds: alerts posted
(each alert once, at its first posted row) with the median from `sent_at` to that post;
alerts held (alerts with a row queued in an unreachable period, which are left out of
posted) and the catch-ups; the longest unreachable period clipped to the window; and
posted alerts handled in Discord, meaning a change with source `discord` and the alert's
`alert_id`, or a Discord change to the same device after the post and before the device's
next posted alert. Activity shows them as four tiles under "Discord, since …".

# Daily summary

`backend/app/discord/daily_summary.py` (PRD-0002 R42 to R46, R58). `tick` in
`app/network/monitor.py` calls `write_due_summary` on every pass once the range is
confirmed. The summary is due at `daily_summary_time` today in `TZ`. Once due, if no
`network_daily_summaries` row exists for yesterday, it writes in that one transaction: the
chat message (kind `daily_summary`, on time whatever Discord does), the `daily_summary`
Activity entry, the summary row, and a `daily_summary` outbox row. The outbox row is held
like an alert while a period is open, mentions per `discord_mentions.daily_summary`, and is
silent in quiet hours. While `daily_summary_enabled` is off or Discord is not connected it
writes nothing anywhere (PLAN-0002 Q6). The summary is posted even with `discord_alerts`
off, because it has its own switch.

- **Content** (`build`): the day is midnight to midnight in `TZ`. It covers watched devices
  up now, down periods overlapping the day, devices first seen that day with their review
  state, New devices waiting and the oldest one's wait, and merged No data time. A day with
  no outage, no new device and no No data is the one-line `body` form; otherwise there are
  five `fields`. The row keeps what it said, so a late post says the same.
- **Review button**: a link button to `/review` while `waiting` > 0. Chat reads the same
  count from `MessageRead.summary` (`SummaryCard.tsx`).
- **Late and skipped** (R58): `unreachable.recover` marks the held row `caught_up`, keeps the
  summary out of the catch-up, and queues a new row after it with the period's id. That id
  is what makes the renderer add "Due at … Posted late" and what makes `settle_summary` set
  `posted_late`. Writing the next summary first skips any summary row still `held`, recording
  the summary as `skipped` with a note.
- **Status**: `settle_summary` in `outbox.py` copies each post's outcome onto the summary
  (`posted`, `posted_late`, or `skipped` with the note). Activity shows it as
  `daily_summary` (`summary_outcomes` in `outcomes.py`).

# Activity

`backend/app/network/activity.py`: `GET network/activity?kind=&device=&limit=&offset=`
(kinds `all`, `state`, `new`, `changes` — source web, chat or discord — `monitor`, and
`discord` — kinds `daily_summary` and `discord_unreachable`, or source discord; newest first,
404 for an unknown device) returns each entry with its alert, the restart summary time, or
`no_alert` saying why none was considered. Each alert carries `discord`
(`app/discord/outcomes.py`, R53): the status of its first outbox row (`pending`, `posted`,
`held`, `caught_up`, `not_posted`), `posted_at` (for `caught_up`, the catch-up's), `silent`,
`mentioned`, `reply`, `edited_at`, `note`; null when nothing was queued. `POST network/alerts/{id}/false-alarm` marks a sent
alert (409 if it was not sent; marking twice keeps the first time) and writes an undoable
`alert_false_alarm` entry with source `web` (PLAN-0002 Q5). Activity tags Discord changes
"Changed from Discord", summaries "Daily summary" and unreachable periods "Discord". A
summary entry carries `daily_summary`: `pending`, `held`, `posted`, `posted_late` or
`not_posted`, with `due_at`, `posted_at`, `silent`, `mentioned` and `note`. The UI is
`frontend/src/pages/Activity.tsx` with `components/ActivityWhat.tsx` and `AlertCell.tsx`.
Activity reads `?kind=` and `?device=` from the address, which chat's source links use.

# Chat and Undo

`backend/app/chat/` (playbook: [Chat and the local model](playbooks/chat-and-the-local-model.md)):

| File | What it does |
|---|---|
| `model.py` | `ChatModel.reply`: one POST to Ollama's `/api/chat` with the tools, `think: false`, temperature 0. Any failure, including 404 for a model not pulled, is `ModelUnavailable`. |
| `tools.py` | Read tools (`list_devices`, `find_device`, `find_address`, `device_outages`, `activity`) return records with ids and a `Source` each; write tools (`rename_device`, `keep_device`, `mark_not_recognized`, `set_watched`, `set_down_after`, `mute_device`) call the web's service functions with source `chat`; `web_only` answers remove and settings requests with the screen. No tool removes a device or changes a setting. A write to one of several devices a read found this turn, which Chris's message does not name, returns the matches instead (R48). |
| `service.py` | `ask` runs the loop (at most 6 model calls). A write that names several devices ends the turn with `matches` and changes nothing; `pick` applies the stored call to the chosen device without the model (no device: Neither, from Discord). Both take `source` (`chat` or `discord`), which sets `origin` and the Activity source. With no records, no change and no `web_only`, the answer is the fixed `CANNOT_ANSWER`, whatever the model wrote. |
| `routes.py` | `GET/POST chat/messages`, `POST chat/messages/{id}/pick`. 409 while `chat_enabled` is off, 503 when the model fails (the transaction rolls back, so the question is not stored). |

`run_check` writes one `first_scan` chat message on the first scan (R2). Alerts are written to
`chat_messages` whatever `chat_enabled` says, so turning chat on shows them at their sent time.

Undo (`backend/app/network/undo.py`, `POST network/activity/{id}/undo` with `{source}`): an
entry of kind `device_changed`, `device_muted`, `device_kept`, `device_not_recognized` or
`alert_false_alarm` from `web`, `chat` or `discord` is undoable until a later such entry on the
device sets one of its fields (`after` keys overlap; `false_alarm_at` only counts for the same
`alert_id`). Undoing a false alarm clears the alert's `false_alarm_at`, so the false-alarm
figure drops. The Route accepts only `web` and `chat`; Discord's Undo comes over the Gateway.
Undo writes a `device_changed` entry with `undoes_id` and the original's `alert_id`, so the original
then reads "Undone.". Removing a device deletes its entries; a missing entry that a chat
message lists answers 409 "the device was removed". `GET network/activity` and chat messages
carry `undo: {available, reason}`.

The UI is `frontend/src/chat/`: `ChatPanel` (beside Overview, Device and Review through
`WithChat` in `App.tsx`, hidden on a 409 and under 700 px), `ChatPage` (`/chat`), `AlertCard`,
`ChangeCard`, `MatchPicker`; `useChat` polls every 5 seconds.

# Environments

One Dockerfile per service with `dev` and `prod` targets on the same base image and lockfile.
The backend base installs `arp-scan` for the monitor. Development bind-mounts source; `prod`
bakes it in and runs as a non-root user. `DEV_SEED=true` is set in `compose.yaml` only.
