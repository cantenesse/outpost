---
type: Reference
title: outpost overview
description: What is outpost, how is the repository laid out, and how do I run it?
tags:
- overview
generated:
  by: claude-code/claude-opus-5-5
  at: '2026-12-23T13:41:52Z'
status: draft
---

# What it is

Outpost watches the devices on one home network for one person. It finds every device by
hardware address, tracks whether watched devices are up, alerts on outages and new devices,
and answers questions about the network in chat. It answers only on the home network and
behind a single password. Network is its first module (PRD-0001); WAN, which
watches the internet connection, is optional (PRD-0007).

# Layout

| Path | Holds |
|---|---|
| `backend/app/auth/` | The one account, argon2 password hash, session cookie, `current_account` |
| `backend/app/core/home_network.py` | The 403 guard for clients outside `ALLOWED_CLIENT_NETWORKS` |
| `backend/app/network/` | The Network module: `settings.py`, `monitor.py` |
| `backend/migrations/versions/` | Alembic migrations, one per schema change |
| `frontend/src/api/` | The only code that calls `fetch` |
| `frontend/src/components/`, `frontend/src/pages/` | `Header`, `ChangePassword`; `SignIn`, `SetPassword`, `Overview`, `Settings` |
| `frontend/src/theme.css` | Mock colours, light and dark; dark unless light mode is chosen in Settings |

See [architecture](/architecture.md) and [data model](/data-model.md).

# Run it

`make up`, then open http://localhost:5176 and sign in with `outpost-dev` (the dev seed).
Details in [local development](/playbooks/local-development.md).
