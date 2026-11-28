# Vendored: Oukitel protocol library

Copied **unchanged** from [bordeux/ha-oukitel-powerstation](https://github.com/bordeux/ha-oukitel-powerstation)
(MIT, © 2026 Chris Bednarczyk — see `LICENSE`).

- Upstream commit: `e20fb2d973cc798b3daabf3105b4a3f3abb3bcca` (2026-09-23)
- Source dir: `custom_components/oukitel_power_station/`

## What was taken

| File | Purpose |
|---|---|
| `protocol.py` | TTLV framing, AES-128-CBC session, `OukitelConnection` (LAN TCP 6607) |
| `discovery.py` | UDP 6606 LAN discovery |
| `cloud.py` | Quectel cloud login, device list, `authKey`, cloud shadow |
| `tsl.py` | Thing-model (`productTSL`) parser |
| `product.py` | Per-Model manifest + firmware quirks |
| `const.py` | Tags, ports, constants |
| `tsl/*.json` | Bundled thing-model snapshots (`p11uve` = P1000E/P1500E Plus) |
| `tests/test_{protocol,tsl,cloud}.py` | Upstream offline tests (only the `BASE` path line changed) |
| `REVERSE_ENGINEERING.md` | Protocol write-up |

## What was NOT taken

Everything Home Assistant-specific: `__init__.py`, `coordinator.py`, `config_flow.py`, entity
platforms (`sensor.py`, `switch.py`, …). Note `coordinator.py` holds the reconnect / stall-detection
/ cloud-shadow polling glue — worth reading when writing our own connection supervisor.

## Updating

Re-copy the files above from a newer upstream commit, re-apply the `BASE` path line in the tests,
bump the commit here, and run `pytest oukitel_protocol/tests`. Do not edit vendored files in place;
keep local adaptations in our own code.

Our code imports two private names from `discovery.py`: `_broadcast_targets` and
`_DiscoveryProtocol` (in `oukitel_assistant/lan_gateway.py`). Upstream may rename or change them
without notice, so check they still exist and behave the same after every re-vendor, and run
`pytest tests/test_lan_gateway.py`.
