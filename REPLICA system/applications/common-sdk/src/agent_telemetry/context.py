"""Convenience API for emitting Input and business-level Action events."""

from typing import Any

from .model import ActionRecord, InputRecord, MetadataRecord
from .writer import TelemetryWriter


class RunContext:
    def __init__(self, writer: TelemetryWriter):
        self.writer = writer

    def metadata(self, name: str, **detail: Any) -> dict:
        return self.writer.write(MetadataRecord(name=name, detail=detail))

    def input(self, kind: str, **detail: Any) -> dict:
        return self.writer.write(InputRecord(kind=kind, detail=detail))

    def action(self, action_id: str, category: str, source: str, **detail: Any) -> dict:
        return self.writer.write(ActionRecord(action_id=action_id, category=category,
                                              source=source, detail=detail))
