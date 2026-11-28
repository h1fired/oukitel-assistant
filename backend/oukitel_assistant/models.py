"""Model catalog: what a Station of a given Model has, from its product key.

Built on the vendored thing-model parser and product manifest (``resolve_manifest``), so which
Ports exist (and which can be switched) follows the Model's thing model. What the thing model
does not say (default battery capacity, firmware quirks) is curated here per product key.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from typing import Literal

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


@dataclass(frozen=True)
class Model:
    product_key: str
    name: str
    default_capacity_wh: float
    ports: tuple[PortSpec, ...]
    # A remaining-time value the firmware reports when it does not know (None: no such quirk).
    remaining_time_sentinel: int | None
    manifest: ProductManifest

    def has_reading(self, tag: int) -> bool:
        return self.manifest.has_tag(tag)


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
        product_key=product_key,
        name=manifest.model,
        default_capacity_wh=curated.get("default_capacity_wh", _FALLBACK_CAPACITY_WH),
        ports=ports,
        remaining_time_sentinel=curated.get("remaining_time_sentinel"),
        manifest=manifest,
    )
