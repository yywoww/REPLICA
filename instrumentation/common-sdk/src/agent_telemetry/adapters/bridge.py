"""Bridge for renderer or native adapters to forward safe structural events."""

from collections.abc import Callable
from typing import Any

from ..context import RunContext
from .base import InputAdapter


class BridgeAdapter(InputAdapter):
    def __init__(self, context: RunContext, subscribe: Callable[[Callable[[dict], None]], None]):
        self.context = context
        self.subscribe = subscribe

    def install(self) -> None:
        self.subscribe(self.receive)

    def receive(self, payload: dict[str, Any]) -> None:
        layer = payload.get("layer")
        detail = dict(payload.get("detail") or {})
        if layer == "input":
            self.context.input(str(payload.get("kind") or "other"), **detail)
        elif layer == "action":
            self.context.action(str(detail.pop("actionId")), str(detail.pop("category")),
                                str(detail.pop("actionSource")), **detail)
