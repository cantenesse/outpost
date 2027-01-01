---
type: PRD
id: PRD-0007
title: WAN module
status: approved
---

# Problem

Outpost watches the devices at home but says nothing about the internet connection. When it
drops or slows down, the owner cannot tell from Outpost whether the router or the provider is
at fault, or when it happened.

# Goals

- One page shows whether the internet is working, how fast it is and how the router is doing.
- A phone alert records each outage and slowdown.
- A home that leaves it off sees no change.

# Non-goals

- Alerting from outside the home. An outside service does that.
- Traffic or speed per device.
- Changing anything on the router.
- Alerts for slow speed tests, router restarts or port errors.

# Requirements

## Network module
- **R19**: Review moves under Devices and leaves the top bar. Devices has a button to it, and it has a button back.
- **R20**: While New devices wait for review, Devices in the top bar is orange and shows how many. Not recognized devices do not count, as in PRD-0001 R15.
- **R24**: PRD-0001 R60's figures move from Settings to the foot of Activity as "Outpost performance, last 30 days". Waiting for review (now on Devices, R20) and the line about targets are dropped. (Added Jan 1, 2027)

## Module
- **R1**: WAN is a second module. The header's module label becomes a menu with Network and WAN. This replaces PRD-0001 R63.
- **R2**: WAN is optional, off by default, and set up in Settings > Integrations. While it is off, the header looks as it does today.

## Setup
- **R3**: Ping targets are editable. They start as the router, 1.1.1.1 and 8.8.8.8, with one marked as the router.
- **R4**: Router readings are a separate, optional part: address, SNMP community and internet port, with a Test button. The community is stored, never returned or logged, and only sent to the address it was saved for.
- **R5**: A speed test runs every 6 hours by default. The interval is editable, it can be turned off, and a button runs one now.

## Page
- **R6**: A status line says whether the internet is working and when it was checked.
- **R7**: Latency and packet loss for each target, now and as a graph. The two graphs share one card, "Connection quality", and are switched between.
- **R8**: Speed test results: the latest download and upload, and a graph of the last 7 days, since tests are hours apart.
- **R9**: Router uptime, traffic on the internet port and port errors, using 64-bit counters.
- **R21**: Router CPU and memory use, now and as a graph, when the router reports them.
- **R22**: Traffic into and out of each router port that carries any. One card, "WAN traffic", shows the internet port, every port incoming or every port outgoing, as picked. (R21 to R23 added Dec 31, 2026)
- **R23**: Graphs have a point a minute up to 6 hours, every 2 minutes for 24 hours and every 10 for 7 days, with a scale, the values at any time, and now, average and highest. Traffic points hold their highest minute.
- **R10**: A list of WAN events with start time and length.
- **R11**: The other graphs use the same time-range dropdown as Device Health.
- **R12**: A failed read says why and keeps the last figures, marked as old.

## Alerts
- **R13**: Internet down: no outside target answers, but the router does, for 2 minutes.
- **R14**: Router unreachable: the router does not answer for 2 minutes. It replaces the internet-down alert, and does not repeat an alert Outpost already sends for the router as a watched device.
- **R15**: Poor connection: latency over 100 ms or loss over 5% to the outside targets for 5 minutes. All three limits are editable.
- **R16**: One alert when a problem starts and one when it ends, with its length. An alert that cannot be sent is held and sent once the connection returns.
- **R17**: WAN alerts appear in Activity and follow quiet hours.

## History
- **R18**: WAN history follows the existing "Keep history for" setting.
