"""Deploy SortFlow Line YAML from a Git working tree / directory into Hub."""

from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from sortflow.compiler import SortFlowValidationError, validate_line_yaml


@dataclass
class DeployResult:
    path: str
    line: Optional[str] = None
    version: Optional[int] = None
    status: str = "ok"
    error: Optional[str] = None


@dataclass
class GitOpsSync:
    """Validate and deploy ``*.y{a}ml`` Line definitions under a root path."""

    hub_url: str = "http://127.0.0.1:8080"
    token: str = "dev"
    root: str = "."
    _fingerprints: Dict[str, str] = field(default_factory=dict)

    def discover(self) -> List[Path]:
        root = Path(self.root)
        files = sorted(set(root.rglob("*.yaml")) | set(root.rglob("*.yml")))
        out: List[Path] = []
        for path in files:
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            # Only consider SortFlow Line documents.
            if "kind: Line" in text or 'kind: "Line"' in text:
                out.append(path)
        return out

    def sync(self, force: bool = False) -> List[DeployResult]:
        results: List[DeployResult] = []
        for path in self.discover():
            try:
                raw = path.read_text(encoding="utf-8")
            except OSError as exc:
                results.append(DeployResult(path=str(path), status="error", error=str(exc)))
                continue
            digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
            key = str(path.resolve())
            if not force and self._fingerprints.get(key) == digest:
                results.append(DeployResult(path=str(path), status="unchanged"))
                continue
            try:
                doc = validate_line_yaml(raw)
            except SortFlowValidationError as exc:
                results.append(
                    DeployResult(path=str(path), status="invalid", error=f"{exc.code}: {exc.message}")
                )
                continue
            # Skip non-Line docs that somehow passed (shouldn't).
            name = doc.get("metadata", {}).get("name")
            try:
                status, body = self._deploy(raw)
            except Exception as exc:  # noqa: BLE001
                results.append(DeployResult(path=str(path), status="error", error=str(exc), line=name))
                continue
            if status >= 300:
                err = body.get("error", {}).get("message") if isinstance(body, dict) else str(body)
                results.append(DeployResult(path=str(path), status="rejected", error=err, line=name))
                continue
            self._fingerprints[key] = digest
            results.append(
                DeployResult(
                    path=str(path),
                    line=body.get("line") or name,
                    version=body.get("version"),
                    status="deployed",
                )
            )
        return results

    def watch(self, interval: float = 2.0, iterations: Optional[int] = None) -> List[DeployResult]:
        """Poll the tree and deploy on change. ``iterations`` limits loops (tests)."""
        all_results: List[DeployResult] = []
        n = 0
        while True:
            all_results.extend(self.sync())
            n += 1
            if iterations is not None and n >= iterations:
                break
            time.sleep(interval)
        return all_results

    def _deploy(self, content: str) -> tuple[int, Dict[str, Any]]:
        url = self.hub_url.rstrip("/") + "/api/v1/lines"
        data = json.dumps({"format": "yaml", "content": content}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.token}",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8") or "{}"
            try:
                return exc.code, json.loads(raw)
            except json.JSONDecodeError:
                return exc.code, {"error": {"message": raw}}


def sync_directory(
    root: str,
    hub_url: str = "http://127.0.0.1:8080",
    token: str = "dev",
    force: bool = False,
) -> List[DeployResult]:
    return GitOpsSync(hub_url=hub_url, token=token, root=root).sync(force=force)
