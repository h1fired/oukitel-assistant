"""Controls: checking a requested change against the Model and the Guarded Control rule.

A Guarded Control (turning a Port off, changing the output frequency or voltage) is refused
unless the request says it was confirmed, so no client can skip the confirmation. ``plan``
turns a request into the thing-model write; the supervisor sends it and confirms it.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import ControlSpec
from .snapshot import StationSnapshot


class ControlError(Exception):
    """A Control that was not applied. ``code`` is stable; ``message`` is English fallback text."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Write:
    spec: ControlSpec
    raw: int | bool


def plan(snapshot: StationSnapshot, control_id: str, value: object, confirmed: bool) -> Write:
    """The write for a requested change. Raises ControlError when the Model has no such Control,
    the value is not allowed, or a Guarded Control was not confirmed."""
    spec = next((c.spec for c in snapshot.controls if c.spec.id == control_id), None)
    if spec is None:
        raise ControlError(422, "unknown-control", f"This Station has no Control {control_id!r}.")
    raw = spec.raw(value)
    if raw is None:
        raise ControlError(422, "invalid-value", f"{value!r} is not a valid value for the {spec.label}.")
    if _guarded(spec, raw) and not confirmed:
        raise ControlError(409, "confirmation-required", guard_message(snapshot, spec, value))
    return Write(spec, raw)


def _guarded(spec: ControlSpec, raw: int | bool) -> bool:
    return spec.guard == "always" or (spec.guard == "off" and raw is False)


def guard_message(snapshot: StationSnapshot, spec: ControlSpec, value: object) -> str:
    """What the confirmation has to make clear."""
    if spec.kind == "switch":
        ports = [p for p in snapshot.ports if p.id in spec.ports]
        drawing = sum(p.watts for p in ports if p.on)
        draw = f" (drawing {round(drawing)} W now)" if drawing > 0 else ""
        return f"Turning off {spec.label} cuts power to whatever is plugged into it{draw}. Confirm to turn it off."
    return (
        f"Changing the {spec.label} to {value} {spec.unit} can damage devices that expect the current value, "
        "and the AC output may restart. Confirm to change it."
    )
