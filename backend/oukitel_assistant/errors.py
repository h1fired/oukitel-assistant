"""The one error type the API refuses requests with.

Anything below the HTTP layer (onboarding, Controls, the supervisor, settings validation) raises
``ApiError`` for a problem the user can act on; the app's single exception handler turns it into
``{"detail": {"code", "message", ...}}`` with its status.
"""

from __future__ import annotations

from typing import Any


class ApiError(Exception):
    """A refused request. ``code`` is stable; ``message`` is English fallback text; ``extra``
    adds fields to the detail (e.g. ``field`` naming the offending input)."""

    def __init__(self, status: int, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra

    @property
    def detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.extra}


def unknown_station() -> ApiError:
    """The Station in the path is not registered."""
    return ApiError(404, "unknown-station", "Unknown Station")
