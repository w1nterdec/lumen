"""Connector layer — Phase 0 interface (plan p9).

NOTE (Phase 2): the live implementation now lives in
``server/api/app/connectors.py`` (same interface: authorize /
status / tools / revoke + ``execute``), because the API Docker
image only ships ``server/api``. This file keeps the interface
definition for reference; the API imports the live module.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class ToolSpec:
    name: str
    kind: str  # "read" | "write"
    risk_level: str  # L0 | L1 | L2 | L3


class Connector(ABC):
    type: str = ""

    @abstractmethod
    def authorize(self, user_id: str) -> str:
        """Return the OAuth authorization URL for this user."""
        raise NotImplementedError

    @abstractmethod
    def status(self, user_id: str) -> dict:
        raise NotImplementedError

    @abstractmethod
    def tools(self) -> list[ToolSpec]:
        raise NotImplementedError

    @abstractmethod
    def revoke(self, user_id: str) -> None:
        """Delete stored tokens + platform revoke + audit log."""
        raise NotImplementedError
