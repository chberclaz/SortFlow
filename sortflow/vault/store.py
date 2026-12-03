"""In-memory and file-backed Vault with ``${secret.*}`` injection.

Secrets are never written to audit/event logs by callers — inject_env returns
resolved values for ephemeral Runner env only. The on-disk format is a simple
YAML map (local/dev); production KMS backends can replace this class later.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Dict, Optional

import yaml

_SECRET_REF = re.compile(r"^\$\{secret\.([A-Za-z0-9_.-]+)\}$")
_SECRET_EMBEDDED = re.compile(r"\$\{secret\.([A-Za-z0-9_.-]+)\}")


class MemoryVault:
    """Ephemeral secret map for tests and local runs."""

    def __init__(self, secrets: Optional[Dict[str, str]] = None) -> None:
        self._secrets: Dict[str, str] = dict(secrets or {})

    def put(self, name: str, value: str) -> None:
        self._secrets[name] = value

    def delete(self, name: str) -> None:
        self._secrets.pop(name, None)

    def list_names(self) -> list[str]:
        return sorted(self._secrets.keys())

    def resolve(self, ref: str) -> str:
        match = _SECRET_REF.match(ref.strip())
        if not match:
            # Also allow bare secret names.
            if ref in self._secrets:
                return self._secrets[ref]
            raise KeyError(f"secret not found: {ref}")
        name = match.group(1)
        if name not in self._secrets:
            raise KeyError(f"secret not found: {name}")
        return self._secrets[name]

    def inject_env(self, env: Dict[str, str]) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for key, value in env.items():
            out[key] = self._expand(value)
        return out

    def _expand(self, value: str) -> str:
        def repl(match: re.Match[str]) -> str:
            name = match.group(1)
            if name not in self._secrets:
                raise KeyError(f"secret not found: {name}")
            return self._secrets[name]

        return _SECRET_EMBEDDED.sub(repl, value)


class FileVault(MemoryVault):
    """YAML file-backed vault: ``{ secrets: { name: value } }`` or flat map."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        super().__init__(self._load())

    def _load(self) -> Dict[str, str]:
        if not self.path.exists():
            return {}
        data = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
        if isinstance(data, dict) and "secrets" in data and isinstance(data["secrets"], dict):
            return {str(k): str(v) for k, v in data["secrets"].items()}
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}
        return {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"secrets": dict(sorted(self._secrets.items()))}
        self.path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    def put(self, name: str, value: str) -> None:
        super().put(name, value)
        self.save()

    def delete(self, name: str) -> None:
        super().delete(name)
        self.save()


def load_vault_from_env() -> MemoryVault:
    """Load FileVault from ``SF_VAULT_FILE`` or an empty MemoryVault."""
    path = os.environ.get("SF_VAULT_FILE", "").strip()
    if path:
        return FileVault(path)
    # Optional inline secrets: SF_SECRET_<NAME>=value
    secrets: Dict[str, str] = {}
    for key, value in os.environ.items():
        if key.startswith("SF_SECRET_"):
            secrets[key[len("SF_SECRET_") :].lower()] = value
    return MemoryVault(secrets)
