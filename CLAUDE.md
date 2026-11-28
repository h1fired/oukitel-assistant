# Oukitel Assistant

Self-hosted web dashboard for monitoring and controlling Oukitel power stations (P1000E Plus first) over the home network. Python (FastAPI) backend in `backend/`, React (Vite + TS) frontend in `frontend/`. Protocol code in `backend/oukitel_protocol/` is vendored from upstream — do not edit it in place (see its `UPSTREAM.md`).

## Agent skills

### Issue tracker

Issues and specs live in GitHub Issues (h1fired/oukitel-assistant), via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: root `GLOSSARY.md` + `docs/adr/`. See `docs/agents/domain.md`.
