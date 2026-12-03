"""Line YAML schema validator and DAG cycle detector (TS-01)."""

from __future__ import annotations

import argparse
import re
import sys
from typing import Dict, List, Set

import yaml

from sortflow.errors import (
    SF_ERR_DAG_CYCLE,
    SF_ERR_DUP_PARCEL,
    SF_ERR_EMPTY_LINE,
    SF_ERR_LEGACY_VAR,
    SF_ERR_SCHEMA,
    SortFlowValidationError,
)

# Re-export for suite imports that expect the name on this module.
__all__ = ["SortFlowValidationError", "validate_line_yaml", "main"]

# Control-M AutoEdit variables must be migrated to ${...} forms.
_AUTOEDIT_RE = re.compile(r"%%[A-Z0-9_\\]+")
# Soft warning: vault-style secrets should use ${secret.*} not plaintext passwords.
_PLAINTEXT_SECRET_HINT = re.compile(
    r"(?i)(password|passwd|secret|token|api[_-]?key)\s*[:=]\s*['\"]?[^\s'\"$]{4,}"
)


def validate_line_yaml(raw_yaml: str) -> dict:
    """Validate a SortFlow Line YAML document.

    Checks:
      - apiVersion/kind schema
      - AutoEdit ``%%`` rejection
      - non-empty unique parcel ids
      - acyclic signal DAG (emit → wait edges)
    """
    doc = yaml.safe_load(raw_yaml)
    if not isinstance(doc, dict) or doc.get("apiVersion") != "sortflow/v1" or doc.get("kind") != "Line":
        raise SortFlowValidationError(SF_ERR_SCHEMA, "Invalid apiVersion or kind")

    if _AUTOEDIT_RE.search(raw_yaml):
        raise SortFlowValidationError(
            SF_ERR_LEGACY_VAR,
            "Unmigrated Control-M %% variable detected",
        )

    parcels = doc.get("parcels", [])
    if not parcels:
        raise SortFlowValidationError(SF_ERR_EMPTY_LINE, "Line must contain at least one parcel")

    emitters: Dict[str, List[str]] = {}
    waiters: Dict[str, List[str]] = {}
    parcel_ids: Set[str] = set()
    warnings: List[str] = []

    for p in parcels:
        if not isinstance(p, dict) or "id" not in p:
            raise SortFlowValidationError(SF_ERR_SCHEMA, "Each parcel must have an id")
        pid = p["id"]
        if pid in parcel_ids:
            raise SortFlowValidationError(SF_ERR_DUP_PARCEL, f"Duplicate parcel id: {pid}")
        parcel_ids.add(pid)
        for sig in p.get("on_success", {}).get("emit_signals", []) or []:
            emitters.setdefault(sig, []).append(pid)
        for sig in p.get("wait_for_signals", []) or []:
            waiters.setdefault(sig, []).append(pid)

    # Orphan wait signals (no producer in this Line) → warning only.
    for sig, consumers in waiters.items():
        if sig not in emitters:
            warnings.append(
                f"Orphan signal '{sig}' waited by {consumers} with no emitter in this Line"
            )

    adj: Dict[str, Set[str]] = {pid: set() for pid in parcel_ids}
    for sig, producers in emitters.items():
        for consumer in waiters.get(sig, []):
            for producer in producers:
                adj[producer].add(consumer)

    visiting: Set[str] = set()
    visited: Set[str] = set()

    def dfs(node: str) -> None:
        if node in visiting:
            raise SortFlowValidationError(
                SF_ERR_DAG_CYCLE,
                f"Cyclic dependency involving {node}",
                details={"node": node},
            )
        if node in visited:
            return
        visiting.add(node)
        for nxt in adj[node]:
            dfs(nxt)
        visiting.remove(node)
        visited.add(node)

    for pid in parcel_ids:
        dfs(pid)

    # Soft vault hint (does not fail validation).
    if _PLAINTEXT_SECRET_HINT.search(raw_yaml) and "${secret." not in raw_yaml:
        warnings.append(
            "Possible plaintext credential; prefer ${secret.<name>} Vault references"
        )

    doc.setdefault("_sortflow", {})["warnings"] = warnings
    return doc


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sf-validate", description="Validate SortFlow Line YAML")
    parser.add_argument("path", help="Path to a Line YAML file")
    args = parser.parse_args(argv)
    with open(args.path, encoding="utf-8") as fh:
        raw = fh.read()
    try:
        doc = validate_line_yaml(raw)
    except SortFlowValidationError as exc:
        print(exc, file=sys.stderr)
        return 1
    name = doc.get("metadata", {}).get("name", "<unnamed>")
    warnings = doc.get("_sortflow", {}).get("warnings", [])
    print(f"OK: Line '{name}' ({len(doc.get('parcels', []))} parcels)")
    for w in warnings:
        print(f"WARNING: {w}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
