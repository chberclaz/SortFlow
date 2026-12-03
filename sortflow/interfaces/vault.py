"""SortFlow Vault — thin interface (Phase 3 will add secret injection)."""

from __future__ import annotations

from typing import Dict, Protocol


class VaultInterface(Protocol):
    def resolve(self, ref: str) -> str:
        """Resolve ``${secret.<name>}`` to a value (never log the result)."""

    def inject_env(self, env: Dict[str, str]) -> Dict[str, str]:
        """Expand secret placeholders in an env map."""


class NullVault:
    """Pass-through Vault: leaves unresolved refs as-is."""

    def resolve(self, ref: str) -> str:
        return ref

    def inject_env(self, env: Dict[str, str]) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for key, value in env.items():
            if value.startswith("${secret.") and value.endswith("}"):
                # Phase 2: do not fetch secrets; mark unresolved for Runner.
                name = value[len("${secret.") : -1]
                out[key] = f"<unresolved:{name}>"
            else:
                out[key] = value
        return out
