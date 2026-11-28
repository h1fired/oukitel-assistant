# Automations fire on events; they don't enforce state

An Automation changes Controls once, at the moment its trigger fires (a time, a battery crossing, mains lost/restored, a Port going idle). It does not keep the Station in a desired state. Missed triggers (for example, the server was off at 23:00) are recorded as skipped and not caught up. "Night charging" is therefore a pair of Automations (23:00 → fast, 07:00 → slow), created together by a template. We chose this because the owner's manual changes must win until the next trigger, and because an always-reconciling rule engine would silently undo them and is harder to reason about.

## Considered Options

- **State rules** ("between 23:00 and 07:00 AC charging speed is 100%, otherwise 30%", continuously reconciled): survives restarts and missed triggers, but fights manual changes and needs priority rules between overlapping windows.
