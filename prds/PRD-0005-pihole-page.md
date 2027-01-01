---
type: PRD
id: PRD-0005
title: Pi-hole page, DNS tab
status: approved
---

# Problem

Outpost can tell whether DNS works, but not what the DNS server is doing. The owner has to
open Pi-hole, which lists devices by address rather than by the names set in Outpost.

# Goals

- One Outpost page shows how Pi-hole has been doing over the last 24 hours.
- Devices appear there by their Outpost names.
- A home without Pi-hole sees no change.

# Non-goals

- Pausing blocking, or changing anything else on Pi-hole.
- A health tab for the Pi-hole machine (InfluxDB data). It follows as its own update.
- Pi-hole data in chat, Discord, Overview or alerts.
- Pi-hole versions before 6.

# Requirements

## Setup
- **R1**: Pi-hole is an optional integration in Settings > Integrations, off by default, with its web address and an app password, and the same Test, turn off and remove as the others.
- **R2**: The password is stored, never returned or logged, and is only sent to the address it was saved for.
- **R3**: When the integration is on, the top bar has a Pi-hole entry. When it is off, there is none.

## DNS tab
- **R4**: Totals for the last 24 hours: lookups, blocked, percent blocked, active clients and unique domains. Also the number of domains on the blocklist.
- **R11**: A graph of lookups and blocked lookups over the last 24 hours, showing the count in each time step, not a running total.
- **R12**: A graph of lookups answered from cache and forwarded, over the same period and steps.
- **R5**: Failed lookups for the same period: those answered SERVFAIL or REFUSED. A name that does not exist is not a failure.
- **R6**: The 10 busiest devices, with lookups each. A device Outpost knows shows its Outpost name and links to its page; any other shows its address.
- **R7**: The 10 most looked up domains and the 10 most blocked domains.
- **R8**: The page shows when its figures were read. If Pi-hole cannot be read, it says why and keeps the last figures, marked as old.

## Privacy
- **R9**: Per-device counts and domain names appear only on this page. They do not reach chat, Discord, Activity or logs.
- **R10**: Outpost keeps only the latest figures, not a history of them.
