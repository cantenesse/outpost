---
type: Plan
id: PLAN-0003
title: Device types (PRD-0004)
status: approved
---

1. Migration 0017: table `network_device_types` (name unique, position); `network_devices.type_id`,
   set to null when its type is deleted.
2. API: list, add, rename, reorder and delete types; type on the device list and device page;
   `PATCH /devices/{id}` accepts it, with Activity and Undo.
3. API: import preview and apply.
4. Web: Device types section and import in Settings; type on the device page; sections,
   type buttons, MAC column and Copy list on Devices.
5. Tests with each step (R1 to R13). Update `okf/` data model and architecture.

The branch starts from the fork's `main`, because migration 0017 follows 0016 (PR 17,
not yet merged in cantenesse/outpost).
