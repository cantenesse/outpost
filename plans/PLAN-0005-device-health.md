---
type: Plan
id: PLAN-0005
title: Device Health page (PRD-0006)
status: approved
---

1. Migration 0019: `influxdb` becomes an allowed integration key; one row for the latest
   readings; Activity and alert kinds for readings stopping and returning.
2. Monitor: query InfluxDB once a minute (the longer ranges less often, averaged, to spare the
   machine), keep only the latest result of each range, and send the alerts
   (R2, R8 to R10).
3. API: save, test and remove the integration, and one read of the figures.
4. Web: the settings card, the button on the Pi-hole page, and the Device Health page using
   the existing line graph (R1, R3 to R7).
5. Tests with each step, against saved sample replies. Update `okf/`.
