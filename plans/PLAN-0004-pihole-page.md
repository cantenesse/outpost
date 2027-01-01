---
type: Plan
id: PLAN-0004
title: Pi-hole page, DNS tab (PRD-0005)
status: approved
---

1. Migration 0018: `pihole` becomes an allowed integration key; table `network_pihole_state`
   holds one row, the latest figures and when they were read (R10).
2. Monitor: a Pi-hole client that signs in with the app password, reuses its session, and
   reads totals, history and the top lists once a minute. A failed read keeps the old figures
   and records why. It never affects scanning (R1, R2, R8).
3. API: save, test and remove for the Pi-hole integration, and one read of the figures.
   Addresses are matched to Outpost devices when read (R6).
4. Web: a card in Settings > Integrations; a Pi-hole entry in the top bar while it is on;
   the DNS tab with totals, two graphs drawn in SVG (no new library) and the lists
   (R3 to R7, R11, R12).
5. Tests with each step, against saved sample replies. Update `okf/`.

The branch starts from the fork's `main`, because migration 0018 follows 0017.
