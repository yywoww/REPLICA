"""Framework-neutral adapter contract."""

from abc import ABC, abstractmethod


class InputAdapter(ABC):
    @abstractmethod
    def install(self) -> None:
        """Attach observers without changing application behavior."""
