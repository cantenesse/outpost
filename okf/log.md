# Update Log

## 2026-12-31
* **PRD-0007** R21 to R23: router CPU, memory and ports (migration `0021`), and detailed graphs (`LineChart.tsx`).
* Review sets a device type when keeping a device. Overview, the device list and the figures and integration status on Settings read again every 30 seconds while in view (`frontend/src/usePoll.ts`).
* **PRD-0007**: Added the WAN module to [architecture](architecture.md) and [overview](overview.md), and migration `0020` to [data model](data-model.md).
* **PRD-0006**: Added the InfluxDB reader and the Device Health page to [architecture](architecture.md) and migration `0019` to [data model](data-model.md).
* **PRD-0005**: Added the Pi-hole reader and page to [architecture](architecture.md) and migration `0018` to [data model](data-model.md).

## 2026-12-29
* **PRD-0003**: Added integrations, the DNS check and the backup name lookup to [architecture](architecture.md) and migration `0016` to [data model](data-model.md). Added the learning [A DNS cache hides that the internet is gone](learnings/a-dns-cache-hides-that-the-internet-is-gone.md).

## 2026-12-27
* Added WiFi networks from the UniFi controller to [architecture](architecture.md) and migration `0015` to [data model](data-model.md).
* **WO-0012**: Added the daily summary, the `discord` Activity filter and the four Discord figures to [architecture](architecture.md); migration `0014` (`network_daily_summaries`, the `daily_summary` kinds), the summary settings keys and Discord retention to [data model](data-model.md); the summary check to [Connecting Discord](playbooks/connecting-discord.md).
* **WO-0011**: Added chat in Discord (reading channel messages, `ask` and `pick` with source `discord`, the chat outbox kinds, Undo, Pick and Neither buttons, From Discord) to [architecture](architecture.md); migration `0013` (`chat_messages.origin`, `chat_reply` and `chat_notice`, `body`, `in_reply_to`) to [data model](data-model.md); the channel check to [Chat and the local model](playbooks/chat-and-the-local-model.md) and [Connecting Discord](playbooks/connecting-discord.md).
* **WO-0010**: Added buttons in Discord (the Gateway, rendering, handling, `handled` in chat) and undoable false alarms to [architecture](architecture.md); migration `0012` (source `discord`, kind `alert_false_alarm`, `network_activity.alert_id`) to [data model](data-model.md); the buttons check to [Connecting Discord](playbooks/connecting-discord.md).
* **WO-0009**: Added one message per outage, the unreachable period and the catch-up, and each alert's Discord outcome in Activity to [architecture](architecture.md); migration `0011` (`network_discord_unreachable_periods`, the `catch_up` kind, the `discord_unreachable` Activity kind) to [data model](data-model.md); the outage and unreachable check to [Connecting Discord](playbooks/connecting-discord.md).
* **WO-0008**: Added alerts in Discord, the `discord` service and the three Send test results to [architecture](architecture.md); migration `0010` (`network_discord_messages`) and the Discord settings keys to [data model](data-model.md); the alerts check to [Connecting Discord](playbooks/connecting-discord.md). Added the learning [pytest collects app code whose name starts with test](learnings/pytest-collects-imported-test-names.md).
* **WO-0007**: Added the Discord connection to [architecture](architecture.md) and migration `0009` (`network_discord_connection`) to [data model](data-model.md). Added the playbook [Connecting Discord](playbooks/connecting-discord.md).

## 2026-12-24
* Added the second scan of missed devices to [architecture](architecture.md) and the learning [A full sweep misses healthy devices](learnings/a-full-sweep-misses-healthy-devices.md).

## 2026-12-23
* **Initialization**: Created the command_control knowledge bundle.
* **WO-0001**: Filled [overview](overview.md). Added [architecture](architecture.md), [data model](data-model.md), [local development](playbooks/local-development.md), and the learning [API tests need a home-network client address](learnings/api-tests-need-a-home-network-client-address.md).
* **WO-0001**: Moved the dev ports to 8003 and 5176. Added the learning [A port conflict can pass the health check against another app](learnings/a-port-conflict-can-pass-health-against-another-app.md).
* **WO-0003**: Added the devices, uptime and Review modules to [architecture](architecture.md) and the change activity kinds to [data model](data-model.md). Added the playbook [Reviewing devices](playbooks/reviewing-devices.md) and the learning [A failed request rolls back test setup that was not committed](learnings/a-failed-request-rolls-back-test-setup-that-was-not-committed.md).
* **WO-0004**: Added alerts and Activity to [architecture](architecture.md), `network_alerts` and `chat_messages` to [data model](data-model.md), alerts and `TZ` to [local development](playbooks/local-development.md). Added the learning [created_at is the same for every row written in one transaction](learnings/created-at-is-the-same-for-every-row-in-a-transaction.md).
* **WO-0005**: Added chat, Undo and the `ollama` service to [architecture](architecture.md), migration `0007` to [data model](data-model.md), the model pull to [local development](playbooks/local-development.md). Added the playbook [Chat and the local model](playbooks/chat-and-the-local-model.md) and the learning [JSONB does not keep key order](learnings/jsonb-does-not-keep-key-order.md).
* **WO-0006**: Added quiet hours, Send test, the measures and the production stack to [architecture](architecture.md), migration `0008` and retention to [data model](data-model.md). Added the playbook [Running in production](playbooks/running-in-production.md) and the learning [cap_add does not reach a non-root process](learnings/cap-add-does-not-reach-a-non-root-process.md).
* **WO-0002**: Added the monitoring tables to [data model](data-model.md), the monitor loop to [architecture](architecture.md), and the fake scanner to [local development](playbooks/local-development.md). Added the learning [The monitor can start before the API has migrated](learnings/the-monitor-can-start-before-the-api-has-migrated.md).
* **PRD-0004**: Added device types to [architecture](architecture.md) and migration `0017` to [data model](data-model.md).
