"""Common Input, Action, and metadata records used by REPLICA adapters."""

from dataclasses import asdict, dataclass, field
from typing import Any, Literal


@dataclass(frozen=True)
class MetadataRecord:
    name: str
    detail: dict[str, Any] = field(default_factory=dict)
    layer: Literal["metadata"] = "metadata"


@dataclass(frozen=True)
class InputRecord:
    kind: str
    detail: dict[str, Any] = field(default_factory=dict)
    layer: Literal["input"] = "input"


@dataclass(frozen=True)
class ActionRecord:
    action_id: str
    category: str
    source: str
    detail: dict[str, Any] = field(default_factory=dict)
    layer: Literal["action"] = "action"

    def as_event(self) -> dict[str, Any]:
        detail = {"actionId": self.action_id, "category": self.category,
                  "actionSource": self.source, **self.detail}
        return {"layer": self.layer, "name": "invoked", "detail": detail}


Record = MetadataRecord | InputRecord | ActionRecord


def event_dict(record: Record) -> dict[str, Any]:
    if isinstance(record, ActionRecord):
        return record.as_event()
    return asdict(record)
