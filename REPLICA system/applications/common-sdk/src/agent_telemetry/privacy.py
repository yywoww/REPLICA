"""Privacy projection for structural interaction telemetry."""

from typing import Any


FORBIDDEN_KEYS = {
    "content", "value", "password", "token", "authorization",
    "cookie", "email", "username", "path", "url", "clipboard",
}


def assert_safe(value: Any, path: str = "detail") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).lower() in FORBIDDEN_KEYS:
                raise ValueError(f"forbidden telemetry field: {path}.{key}")
            assert_safe(item, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            assert_safe(item, f"{path}[{index}]")


def redact(value: dict[str, Any]) -> dict[str, Any]:
    safe = {key: item for key, item in value.items()
            if str(key).lower() not in FORBIDDEN_KEYS}
    assert_safe(safe)
    return safe
