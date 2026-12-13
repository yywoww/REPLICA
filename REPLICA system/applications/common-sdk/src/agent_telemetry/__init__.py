"""Shared REPLICA event schema, writer, and adapter interfaces."""

from .adapters import BridgeAdapter, InputAdapter
from .context import RunContext
from .model import ActionRecord, InputRecord, MetadataRecord, Record
from .privacy import assert_safe, redact
from .schema import SCHEMA, validate_jsonl, validate_record
from .writer import TelemetryWriter

__all__ = [
    "ActionRecord", "BridgeAdapter", "InputAdapter", "InputRecord",
    "MetadataRecord", "Record", "RunContext", "SCHEMA", "TelemetryWriter",
    "assert_safe", "redact", "validate_jsonl", "validate_record",
]
