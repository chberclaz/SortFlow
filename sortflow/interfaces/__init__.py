"""Thin Phase 2 interfaces for Board, Vault, and Gate (full impl in Phase 3)."""

from sortflow.interfaces.board import BoardInterface, NullBoard
from sortflow.interfaces.vault import VaultInterface, NullVault
from sortflow.interfaces.gate import GateInterface, NullGate

__all__ = [
    "BoardInterface",
    "NullBoard",
    "VaultInterface",
    "NullVault",
    "GateInterface",
    "NullGate",
]
