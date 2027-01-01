---
type: Plan
id: PLAN-0006
title: WAN module (PRD-0007)
status: approved
---

## Choices
- **Ping:** the system `ping`, added to the backend image and allowed a raw socket the same way
  as `arp-scan`. Every 30 seconds, kept as one row per target per minute.
- **Speed test:** Outpost's own test against Cloudflare's speed endpoints over several
  connections. Ookla's program may not be redistributed, so it cannot ship in the image.
  Results will not match Ookla's exactly, and Cloudflare could limit or change the endpoints.
- **Router:** `snmpwalk`, added to the image. 64-bit counters.
- **Timing:** pings and speed tests run beside the scan loop in the monitor, so neither delays
  a device check.

## Steps
1. Review under Devices, with the count in the top bar (R19, R20).
2. Migration 0020: WAN settings, ping, speed, router and event tables, new alert kinds.
3. Monitor: pings, outage and poor-connection rules, alerts, held and sent later
   (R3, R13 to R17). History follows retention (R18).
4. Monitor: speed test and router readings (R4, R5).
5. API: settings, Test, run now, and the page's data.
6. Web: module menu, settings card, WAN page (R1, R2, R6 to R12).
7. Tests with each step, against saved sample replies. Update `okf/`.

## Check on a real network
- Ping works from the monitor container.
- The speed test gets close to the line speed.
- Router traffic matches the router's own figures.
