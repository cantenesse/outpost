---
type: Architecture
title: outpost architecture
description: Which services make up outpost, how does a request reach the API, how are sign-in and the home-network guard enforced, how does the monitor loop find the range, scan and record No data, which modules serve devices, uptime and Review, how are alerts decided, held for quiet hours, sent to chat and ntfy, and shown in Activity, how are the Settings measures and retention computed, how does the production compose file differ from dev, and how do chat answers, chat changes and Undo work?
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
| `web` | `frontend/` | http://localhost:5176 | React 19 + TypeScript, built with Vite. |
| `ollama` | — | not published | Ollama serving chat's local model (`CHAT_MODEL`, default `qwen3:8b`) from the `ollama-models` volume. The `api` calls it at `CHAT_MODEL_URL`; nothing depends on it being up. |

`API_PORT` and `WEB_PORT` move the host ports in `compose.yaml` and the Makefile.

Production is `infra/compose.prod.yaml` (project `outpost-prod`): the same five services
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

`POST network/alerts/test` (Send test, R55) writes an alert of kind `test` with no Activity
entry, a chat message, and a post to the channel, ignoring quiet hours; it answers 201 with the
alert, whose `channel_note` says why it was not posted, if it was not. Tests replace the
`get_notifier` dependency in `routes.py`. In chat a test alert has no actions.

# Measures

`GET network/measures` (`backend/app/network/measures.py`) returns the five R60 figures for
the 30 days before now: the median seconds from outage start (`after.since` on the Down
entry) to `sent_at` over sent `down` and `repeated` alerts; the median from the device's
`first_seen_at` to `sent_at` over sent `new_device` alerts; false alarms out of alerts sent;
No data minutes clipped to the window; and New devices waiting (Not recognized excluded).
Test alerts count nowhere. Settings shows them in `frontend/src/pages/Measures.tsx`.

# Activity

`backend/app/network/activity.py`: `GET network/activity?kind=&device=&limit=&offset=`
(kinds `all`, `state`, `new`, `changes` — source web or chat — and `monitor`; newest first,
404 for an unknown device) returns each entry with its alert, the restart summary time, or
`no_alert` saying why none was considered. `POST network/alerts/{id}/false-alarm` marks a sent
alert (409 if it was not sent; marking twice keeps the first time). The UI is
`frontend/src/pages/Activity.tsx` with `components/ActivityWhat.tsx` and `AlertCell.tsx`.
Activity reads `?kind=` and `?device=` from the address, which chat's source links use.

# Chat and Undo

`backend/app/chat/` (playbook: [Chat and the local model](playbooks/chat-and-the-local-model.md)):

| File | What it does |
|---|---|
| `model.py` | `ChatModel.reply`: one POST to Ollama's `/api/chat` with the tools, `think: false`, temperature 0. Any failure, including 404 for a model not pulled, is `ModelUnavailable`. |
| `tools.py` | Read tools (`list_devices`, `find_device`, `find_address`, `device_outages`, `activity`) return records with ids and a `Source` each; write tools (`rename_device`, `keep_device`, `mark_not_recognized`, `set_watched`, `set_down_after`, `mute_device`) call the web's service functions with source `chat`; `web_only` answers remove and settings requests with the screen. No tool removes a device or changes a setting. A write to one of several devices a read found this turn, which Chris's message does not name, returns the matches instead (R48). |
| `service.py` | `ask` runs the loop (at most 6 model calls). A write that names several devices ends the turn with `matches` and changes nothing; `pick` applies the stored call to the chosen device without the model. With no records, no change and no `web_only`, the answer is the fixed `CANNOT_ANSWER`, whatever the model wrote. |
| `routes.py` | `GET/POST chat/messages`, `POST chat/messages/{id}/pick`. 409 while `chat_enabled` is off, 503 when the model fails (the transaction rolls back, so the question is not stored). |

`run_check` writes one `first_scan` chat message on the first scan (R2). Alerts are written to
`chat_messages` whatever `chat_enabled` says, so turning chat on shows them at their sent time.

Undo (`backend/app/network/undo.py`, `POST network/activity/{id}/undo` with `{source}`): an
entry of kind `device_changed`, `device_muted`, `device_kept` or `device_not_recognized` from
`web` or `chat` is undoable until a later such entry on the device sets one of its fields
(`after` keys overlap). Undo writes a `device_changed` entry with `undoes_id`, so the original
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
