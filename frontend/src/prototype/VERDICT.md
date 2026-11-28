# Prototype verdict — main screen

**Question:** What should the main screen look like?

**Answer (2026-11-28):** Variant **A — "Power flow"** won, as is.

Validated elements to carry into the real UI:
- Animated energy-flow diagram as the hero: sources (Grid, Solar/DC) → battery ring → output groups (AC, USB-A, Type-C, Car DC); flow speed scales with watts; vertical orientation on phones.
- Battery ring shows %, net charge/discharge watts, and time label ("Full in ≈ …" / "≈ … left"; "≈" marks our own estimate).
- Status pill (Charging / On battery / Low battery / Full / No data + "updated Ns ago") and an active-Alert banner on top.
- Stat row: Input, Output, In today, Out today.
- Port cards with toggles for switchable Ports, "Always on" for the rest.
- History card: 24 h power/battery chart (uPlot), 7-day energy bars.
- Station settings card: AC charge limit slider, frequency segmented, voltage select, LED segmented.
- Guarded Controls confirm in a modal (Port off, frequency/voltage change).
- Dark default + light theme via CSS tokens.

Variants B (Cockpit) and C (Status first) were rejected. This code is throwaway: rewrite properly when folding in.
