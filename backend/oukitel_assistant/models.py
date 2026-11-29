"""Model catalog: what a Station of a given Model has, from its product key.

Built on the vendored thing-model parser and product manifest (``resolve_manifest``), so which
Ports exist (and which can be switched) and which Controls exist (with their allowed values)
follow the Model's thing model. What the thing model does not say (default battery capacity,
firmware quirks, which Controls are guarded, friendly values) is curated here.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from typing import Literal, cast

from oukitel_protocol.product import ProductManifest, resolve_manifest

from . import tags

PortKind = Literal["ac", "usb", "typec", "dc"]


@dataclass(frozen=True)
class PortSpec:
    id: str
    label: str
    kind: PortKind
    tag: int  # struct tag carrying the Port's Readings
    power_subtag: int
    volts_subtag: int | None = None
    switch_tag: int | None = None  # None: the Port cannot be switched on this Model ("Always on")

    @property
    def switchable(self) -> bool:
        return self.switch_tag is not None

    @property
    def switch_control(self) -> str | None:
        """Id of the Control that switches this Port (shared by Ports on one switch)."""
        return _SWITCH_CONTROL_IDS.get(self.switch_tag) if self.switch_tag is not None else None


ControlKind = Literal["switch", "choice", "range"]
# When a change needs explicit confirmation: never, always, or only when switching off.
Guard = Literal["never", "always", "off"]


@dataclass(frozen=True)
class ControlSpec:
    """A Control the Model has: which tag it writes and which values it takes."""

    id: str
    label: str  # how guard messages name it, e.g. "output frequency"
    tag: int
    kind: ControlKind
    guard: Guard
    # "choice": (value as the UI sees it, raw thing-model value), in display order
    choices: tuple[tuple[object, int], ...] = ()
    # "range": the allowed whole numbers
    min: int | None = None
    max: int | None = None
    step: int | None = None
    # False: the Station never reports this value over the LAN (only to the cloud), so a change
    # cannot be confirmed from its Telemetry.
    reported: bool = True
    ports: tuple[str, ...] = ()  # "switch": the Ports it powers
    unit: str = ""  # of the UI value, e.g. "Hz"

    def needs_confirmation(self, raw: int | bool) -> bool:
        """The Guarded Control rule: whether changing to the thing-model value ``raw`` needs
        explicit confirmation. The only place it is written; the snapshot passes it on."""
        return self.guard == "always" or (self.guard == "off" and raw is False)

    def values(self) -> tuple[object, ...]:
        """Every UI value the Control takes."""
        if self.kind == "switch":
            return (True, False)
        if self.kind == "choice":
            return tuple(v for v, _ in self.choices)
        assert self.min is not None and self.max is not None and self.step is not None
        return tuple(range(self.min, self.max + 1, self.step))

    def raw(self, value: object) -> int | bool | None:
        """The thing-model value for a UI value; None when the Control does not take it."""
        if self.kind == "switch":
            return value if isinstance(value, bool) else None
        if isinstance(value, bool) or (self.kind == "range" and not isinstance(value, (int, float))):
            return None
        if self.kind == "choice":
            return next((raw for v, raw in self.choices if v == value), None)
        assert self.min is not None and self.max is not None and self.step is not None
        if not (self.min <= cast(float, value) <= self.max) or (cast(float, value) - self.min) % self.step:
            return None
        return int(cast(float, value))

    def value(self, raw: object) -> object:
        """The UI value for a reported thing-model value; None when unknown."""
        if self.kind == "switch":
            return raw if isinstance(raw, bool) else None
        if self.kind == "choice":
            return next((v for v, r in self.choices if r == raw and not isinstance(raw, bool)), None)
        return raw if isinstance(raw, (int, float)) and not isinstance(raw, bool) else None


@dataclass(frozen=True)
class Model:
    product_key: str
    name: str
    default_capacity_wh: float
    ports: tuple[PortSpec, ...]
    # A remaining-time value the firmware reports when it does not know (None: no such quirk).
    remaining_time_sentinel: int | None
    manifest: ProductManifest
    controls: tuple[ControlSpec, ...] = ()

    def control(self, control_id: str) -> ControlSpec | None:
        return next((c for c in self.controls if c.id == control_id), None)

    def has_reading(self, tag: int) -> bool:
        return self.manifest.has_tag(tag)

    def cloud_only_tags(self) -> tuple[int, ...]:
        """The tags a Station of this Model reports only to the vendor cloud, never over the LAN."""
        return self.manifest.cloud_only_tags()


class UnknownModel(LookupError):
    pass


# Every Port a WonderFree thing model may describe, in display order. A Model gets the ones its
# thing model has; the switch only where its thing model has the switch tag.
_ALL_PORTS = (
    PortSpec("ac", "AC", "ac", tags.AC_DATA, 2, volts_subtag=3, switch_tag=tags.AC_SWITCH),
    PortSpec("usb1", "USB-A 1", "usb", tags.USB_DATA, 2, switch_tag=tags.USB_SWITCH),
    PortSpec("usb2", "USB-A 2", "usb", tags.USB_DATA, 3, switch_tag=tags.USB_SWITCH),
    PortSpec("typec1", "Type-C 1", "typec", tags.TYPEC_DATA, 2),
    PortSpec("typec2", "Type-C 2", "typec", tags.TYPEC_DATA, 5),
    PortSpec("typec3", "Type-C 3", "typec", tags.TYPEC_DATA, 6),
    PortSpec("typec4", "Type-C 4", "typec", tags.TYPEC_DATA, 7),
    PortSpec("dc", "Car DC", "dc", tags.DC_DATA, 2, volts_subtag=3, switch_tag=tags.DC_SWITCH),
)

_SWITCH_CONTROL_IDS = {tags.AC_SWITCH: "acPort", tags.USB_SWITCH: "usbPort", tags.DC_SWITCH: "dcPort"}

# Friendly values for enum Controls (raw thing-model value -> value the UI sends and sees). A
# Model offers the ones its thing model lists. Output voltage needs none: raw value = volts.
_FREQUENCY_HZ = {0: 50, 1: 60}
_LED_MODES = {0: "off", 1: "high", 2: "flash", 3: "sos"}
# Upstream's AC charging-speed slider starts at 3 % (the thing model says 0).
_AC_CHARGING_SPEED_FLOOR = 3

# Knowledge the thing model does not carry. Only p11uve is verified (see the spec).
_CURATED: dict[str, dict] = {
    "p11uve": {  # P1000E Plus / P1500E Plus
        "default_capacity_wh": 1024,
        # Verified live: remain_time is pinned to 5940 min, meaning "unknown".
        "remaining_time_sentinel": 5940,
    },
}
_FALLBACK_CAPACITY_WH = 1024


def model_name(product_key: str) -> str:
    """Display name of a Model, e.g. "P1000E/P1500E Plus"; the product key when unknown."""
    try:
        return model_for(product_key).name
    except UnknownModel:
        return product_key


@cache
def model_for(product_key: str) -> Model:
    """The Model for a product key. Raises UnknownModel when no thing model is known for it."""
    manifest = resolve_manifest(product_key) if product_key else None
    if manifest is None:
        raise UnknownModel(product_key)
    curated = _CURATED.get(product_key, {})
    ports = tuple(
        PortSpec(
            p.id,
            p.label,
            p.kind,
            p.tag,
            p.power_subtag,
            volts_subtag=p.volts_subtag if p.volts_subtag and manifest.has_subtag(p.tag, p.volts_subtag) else None,
            switch_tag=p.switch_tag if p.switch_tag and manifest.has_tag(p.switch_tag) else None,
        )
        for p in _ALL_PORTS
        if manifest.has_subtag(p.tag, p.power_subtag)
    )
    return Model(
        controls=_controls(manifest, ports),
        product_key=product_key,
        name=manifest.model,
        default_capacity_wh=curated.get("default_capacity_wh", _FALLBACK_CAPACITY_WH),
        ports=ports,
        remaining_time_sentinel=curated.get("remaining_time_sentinel"),
        manifest=manifest,
    )


def _controls(manifest: ProductManifest, ports: tuple[PortSpec, ...]) -> tuple[ControlSpec, ...]:
    """The Controls a thing model has. Turning a Port off and changing what the AC output
    delivers can harm whatever is plugged in, so those are Guarded Controls."""
    cloud_only = set(manifest.cloud_only_tags())
    out: list[ControlSpec] = []
    for tag, control_id in _SWITCH_CONTROL_IDS.items():
        switched = tuple(p for p in ports if p.switch_tag == tag)
        if switched:
            label = switched[0].label if len(switched) == 1 else _GROUP_LABELS.get(switched[0].kind, switched[0].label)
            out.append(ControlSpec(control_id, label, tag, "switch", "off", ports=tuple(p.id for p in switched)))

    def choice(
        control_id: str, label: str, tag: int, guard: Guard, values: dict[int, object] | None, unit: str = ""
    ) -> None:
        if not manifest.has_tag(tag):
            return
        raws = sorted(r for r in manifest.enum_options(tag) if values is None or r in values)
        choices = tuple(((values[r] if values is not None else r), r) for r in raws)
        reported = tag not in cloud_only
        out.append(ControlSpec(control_id, label, tag, "choice", guard, choices=choices, reported=reported, unit=unit))

    if manifest.has_tag(tags.AC_CHARGING_SPEED):
        spec = manifest.tag_spec(tags.AC_CHARGING_SPEED)
        out.append(
            ControlSpec(
                "acChargingSpeed",
                "AC charging speed",
                tags.AC_CHARGING_SPEED,
                "range",
                "never",
                min=max(int(spec.get("min") or 0), _AC_CHARGING_SPEED_FLOOR),
                max=int(spec.get("max") or 100),
                step=int(spec.get("step") or 1),
                reported=tags.AC_CHARGING_SPEED not in cloud_only,
                unit="%",
            )
        )
    choice("outputFrequency", "output frequency", tags.OUTPUT_FREQUENCY, "always", _FREQUENCY_HZ, "Hz")
    choice("outputVoltage", "output voltage", tags.OUTPUT_VOLTAGE, "always", None, "V")
    choice("led", "LED light", tags.LED_MODE, "never", _LED_MODES)
    return tuple(out)


_GROUP_LABELS = {"ac": "AC", "usb": "USB-A", "typec": "Type-C", "dc": "Car DC"}
