# Update Log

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
