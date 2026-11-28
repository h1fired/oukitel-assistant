# Oukitel Assistant

Self-hosted web dashboard for monitoring and controlling Oukitel power stations (P1000E Plus first) over the home network.

- Domain language: [GLOSSARY.md](GLOSSARY.md)
- Decisions: [docs/adr/](docs/adr/)
- Protocol code (vendored, MIT): [backend/oukitel_protocol/](backend/oukitel_protocol/)

## Run it

Requirements: [uv](https://docs.astral.sh/uv/) (it fetches Python 3.11 itself) and Node.js 24 with npm.

From the repository root (PowerShell, cmd or Git Bash):

```
uv run --project backend oukitel-assistant --demo
```

This installs what is missing, builds the frontend when its sources changed, and serves the
dashboard on `http://localhost:8000` (and `http://<this-pc-ip>:8000` from other devices on the
network). `--demo` runs against a Simulated Station; it is the only mode until the LAN gateway
lands. The first run shows the onboarding wizard against a fake Cloud Account (any email and
password work); the demo Station is then remembered in `data/demo.sqlite` (delete it to see the
wizard again). Other flags: `--port`, `--host`, `--data-dir` (default `data/`), `--no-build`.

## Develop

- Backend tests (API-seam tests plus the vendored protocol tests): `cd backend && uv run pytest`
- Frontend type check: `cd frontend && npm run typecheck`
- Frontend with hot reload: start the backend as above, then `cd frontend && npm run dev` and
  open `http://localhost:5173` (Vite forwards `/api` and `/ws` to port 8000).
