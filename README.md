# Oukitel Assistant

Self-hosted web dashboard for monitoring and controlling Oukitel power stations (P1000E Plus first) over the home network.

- Domain language: [GLOSSARY.md](GLOSSARY.md)
- Decisions: [docs/adr/](docs/adr/)
- Protocol code (vendored, MIT): [backend/oukitel_protocol/](backend/oukitel_protocol/)

## Run it

Requirements: [uv](https://docs.astral.sh/uv/) (it fetches Python 3.11 itself) and Node.js 24 with npm.

From the repository root (PowerShell, cmd or Git Bash):

```
uv run --project backend oukitel-assistant
```

This installs what is missing, builds the frontend when its sources changed, and serves the
dashboard on `http://localhost:8000` (and `http://<this-pc-ip>:8000` from other devices on the
network). The first run shows the onboarding wizard: sign in with your WonderFree Cloud Account
(email, password and region), pick your Station, and the dashboard finds it on the home network
by its MAC address (or enter its IP address if it is not found). The Station is then remembered
in `data/oukitel.sqlite`. The Station must be on the same network as this PC and also have
internet access: it streams Telemetry only while it can reach the vendor cloud. Windows may ask
to allow Python through the firewall on the first run; allow it on private networks so the
Station's discovery replies get through.

The console log says what happens: Cloud Account login, discovery, connecting, the first
Telemetry, dropped links and reconnects. Passwords and keys are never logged. `--verbose` adds
the protocol's debug messages (frame counts, write acknowledgements).

`--demo` runs against a Simulated Station instead: the wizard takes any email and password, the
demo Station is remembered in `data/demo.sqlite` (delete it to see the wizard again), and its
situations (charging, outage, ...) can be picked on the main screen. Other flags: `--port`,
`--host`, `--data-dir` (default `data/`), `--no-build`.

## Automations

The clock button in the header opens the Automations panel: rules the dashboard runs on its own
— when something happens (a time, the battery crossing a level, mains power lost or restored, a
Port idling), and optional conditions hold, change one or more Controls (AC/DC on or off, AC
charging speed, LED). Templates cover night charging, saving battery in an outage, an output
schedule and turning an idle Port off. They run only while the dashboard is running; a trigger
missed while it was off shows up as skipped in "Recent events". See
[ADR 0002](docs/adr/0002-automations-fire-on-events-not-enforce-state.md).

## Develop

- Backend tests (API-seam tests plus the vendored protocol tests): `cd backend && uv run pytest`
- Frontend type check: `cd frontend && npm run typecheck`
- Frontend with hot reload: start the backend as above, then `cd frontend && npm run dev` and
  open `http://localhost:5173` (Vite forwards `/api` and `/ws` to port 8000).
