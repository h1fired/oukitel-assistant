# Oukitel Assistant

A self-hosted web dashboard for monitoring and controlling Oukitel portable power stations over the home network.

## Language

### Devices

**Station**:
One physical portable power station (e.g. an Oukitel P1000E Plus) that the dashboard talks to.
_Avoid_: Device, power bank, inverter, unit

**Model**:
The product family a Station belongs to, identified by its product key (e.g. `p11uve` = P1000E Plus / P1500E Plus). The Model decides which readings and controls a Station has.
_Avoid_: Product, type, SKU

**Port**:
A physical output socket group on a Station (AC, USB-A, USB-C, DC car). Each Port has its own power reading.
_Avoid_: Socket, outlet, output (when meaning the socket)

**Simulated Station**:
A fake Station inside the dashboard that produces believable Telemetry and accepts Controls, used for development, tests and demos without real hardware.
_Avoid_: Mock, demo device, fake

**Situation**:
A named set of conditions a Simulated Station reproduces on demand (charging, full, outage, low battery, solar, stale, offline, re-login needed).
_Avoid_: Scenario, mode, preset

**Station Preferences**:
The owner's per-Station dashboard choices: battery capacity override, low-battery threshold, and whether cloud-only Readings are fetched.
_Avoid_: Config, options, station settings (those are Controls on the Station itself)

**Cloud Account**:
The user's WonderFree/Oukitel app login, used once to obtain a Station's key and to fetch the few Readings a Station only reports to the cloud.
_Avoid_: Quectel account, user account, login

### Data

**Reading**:
A single value a Station reports at a moment in time (battery %, input watts, AC port watts, …).
_Avoid_: Sensor, metric, datapoint

**Snapshot**:
The dashboard's current picture of one Station: its latest Readings plus what is derived from them (status, time left or time to full, on battery).
_Avoid_: State, status (status is one derived field of the Snapshot), view model

**Telemetry**:
The live stream of Readings a Station pushes while connected.
_Avoid_: Status, state, data

**Power**:
How fast energy flows right now, in watts. Stations report only Power, never Energy.
_Avoid_: Load, consumption (ambiguous between Power and Energy)

**Energy**:
Accumulated Power over a period, in kWh, calculated by the dashboard from History.
_Avoid_: Usage, consumption

**History**:
Readings stored by the dashboard over time, so past power and energy can be shown.
_Avoid_: Log, archive, timeseries

### Actions

**Control**:
A setting on a Station the dashboard can change: switching a Port on or off, output frequency, output voltage, AC charging speed, LED mode.
_Avoid_: Command, action, setting

**AC charging speed**:
The ceiling on how much Power a Station may draw from the grid to charge its battery, as a percentage of its maximum. It limits speed, not how full the battery gets.
_Avoid_: AC charge limit, charge limit (sounds like a maximum battery level)

**Automation**:
An owner-defined rule the dashboard runs on its own: when something happens (a time, a battery level, mains lost or restored, a Port going idle), and optional conditions hold, change one or more Controls.
_Avoid_: Scenario, scene, routine, script

**Automation run**:
One firing of an Automation and its outcome: done, failed, or skipped.
_Avoid_: Alert (an Alert is a change in the Station's situation; a run is something the dashboard did), execution, job

**Alert**:
A noteworthy change in a Station's situation (mains power lost or restored, battery below a threshold, Station offline or stale) that may be delivered to the user.
_Avoid_: Notification (that is the delivery, not the event), event, alarm

**Guarded Control**:
A Control that can cut power to whatever is plugged in (e.g. turning the AC Port off), and so requires explicit confirmation.
_Avoid_: Dangerous action, critical command
