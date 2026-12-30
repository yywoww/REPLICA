"""Thread-safe JSONL writer with a process-local monotonic clock."""

import json
import os
import threading
import time
from pathlib import Path

from .model import Record, event_dict
from .privacy import assert_safe
from .schema import validate_record


class TelemetryWriter:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._origin = time.monotonic_ns()
        self._sequence = 0
        self._lock = threading.Lock()

    def write(self, record: Record) -> dict:
        event = event_dict(record)
        event["at"] = (time.monotonic_ns() - self._origin) / 1_000_000
        with self._lock:
            self._sequence += 1
            event["seq"] = self._sequence
            assert_safe(event.get("detail", {}))
            validate_record(event)
            line = json.dumps(event, ensure_ascii=True, separators=(",", ":")) + "\n"
            descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                os.write(descriptor, line.encode("utf-8"))
            finally:
                os.close(descriptor)
        return event
