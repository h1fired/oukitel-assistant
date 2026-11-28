# Python backend reuses the upstream protocol code

Browsers cannot open the raw UDP/TCP sockets the Station speaks, so a backend is required. We chose a Python (FastAPI) backend that uses the reverse-engineered protocol modules from `bordeux/ha-oukitel-powerstation` unchanged, with a React frontend, rather than porting the protocol to TypeScript for a single-language Node stack. The protocol is reverse-engineered and verified on real hardware; a port would fork it and cut us off from upstream fixes and new Model support.

Only the Home Assistant-free modules are vendored (copied unchanged into `backend/oukitel_protocol/`, see its `UPSTREAM.md`), not added as a submodule: the upstream package's `__init__.py` imports Home Assistant, and we want no HA dependency or import shims.

## Considered Options

- **Port protocol to TypeScript (Node backend)**: one language end to end, but a hand-port of AES/TTLV framing with no upstream to track.
- **Build on Home Assistant**: no backend to write, but requires running HA and constrains the UI to HA dashboards.
