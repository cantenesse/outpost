---
type: PRD
id: PRD-0006
title: Device Health page
status: approved
---

# Problem

The owner watches the Pi-hole machine's CPU, memory, disk and network in Grafana, and nothing
tells him when that data stops arriving.

# Goals

- Outpost shows those readings on one page, reached from the Pi-hole page.
- A phone alert says when the readings stop.
- A home without InfluxDB sees no change.

# Non-goals

- Collecting readings: Telegraf does that and InfluxDB stores them.
- More than one machine.
- Changing anything on InfluxDB or the machine.

# Requirements

## Setup
- **R1**: InfluxDB 2 is an optional integration in Settings > Integrations, off by default: address, organization, bucket, machine name, network interface, alert delay and a token. It has Test, turn off and remove like the others.
- **R2**: The token is stored, never returned or logged, and only sent to the address it was saved for. A read-only token is enough.
- **R3**: While it is on, the Pi-hole page has a Device Health button beside Open Pi-hole admin. It opens its own page, which has a button back.

## Page
- **R4**: Current CPU, memory and disk use, and uptime.
- **R5**: Graphs of CPU and memory use over the chosen time range.
- **R11**: A dropdown picks the range for all graphs: 1 hour, 6 hours (default), 24 hours or 7 days.
- **R6**: A graph of network traffic in and out on the chosen interface over the same range.
- **R7**: Status of Telegraf (readings are arriving), InfluxDB (it answers) and Pi-hole (Outpost's last read).
- **R8**: The page shows when it was read. A failed read says why and keeps the last figures, marked as old.

## Alert
- **R9**: When no new reading has arrived for the alert delay (2 to 60 minutes, default 5), one phone alert says so, and whether InfluxDB answered. One more says when readings return.
- **R10**: These alerts appear in Activity and follow quiet hours, like the DNS alerts.
