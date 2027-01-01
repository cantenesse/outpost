---
type: PRD
id: PRD-0004
title: Device types
status: approved
---

# Problem

The device list is one long table. With dozens of devices, the owner cannot see the
computers, the media players or the smart home devices as groups.

# Goals

- Every device can have one type, chosen by the owner.
- The Devices page shows devices by type, and can show one type alone.
- A home with an existing list of devices can fill in types in one step.
- Until a device is given a type, the list has no sections.

# Non-goals

- Guessing a type (PRD-0001 R6 and D2 stand).
- Types in chat, Discord, Review, Overview or alerts.

# Requirements

## Types
- **R1**: Settings has a Device types section. The owner can add, rename, reorder and delete types. Names are unique.
- **R2**: Outpost starts with Infrastructure, Machines, Personal, Media and IoT, plus Other. Other cannot be renamed or deleted.
- **R3**: A device has one type. One without a chosen type is Other. Deleting a type makes its devices Other; Settings says how many first.
- **R4**: The type is set on the device's own page. The change is recorded in Activity and can be undone.

## Devices page
- **R5**: When at least one device has a type, the list is split into sections in the order set in Settings, with Other last. Each section shows its count.
- **R6**: Within a section, the order is as today: devices needing attention first.
- **R7**: A row of type buttons shows one type alone. It works together with the state filters and search.
- **R8**: The list has a MAC address column.
- **R13**: A Copy list button copies the devices shown, as tab-separated text. It works over plain HTTP.

## Import
- **R9**: Settings imports a text file with one device per line: `MAC|name|type`. Blank lines and lines starting with `#` are ignored.
- **R10**: Devices are matched by MAC address. Before anything changes, Outpost shows what will change, which lines match no device and which lines it cannot read.
- **R11**: Applying sets each matched device's type, creating types that do not exist. A name is filled in only where the device has none.
- **R12**: Each changed device gets its own Activity entry that can be undone.
- **R14**: Review asks for the type when a device is named and kept, one at a time or after the first scan. Undo takes it back. (Added Dec 31, 2026)
