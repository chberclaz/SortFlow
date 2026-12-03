"""Control-M XML → SortFlow Line YAML migrator (TS-05).

Implements the deterministic reverse-engineering protocol from the v6 spec:
1. Inventory & dependency graph extraction
2. Static vs dynamic classification (Phase 1: static JOB → Parcel)
3. AutoEdit & secret sanitization
4. Triage modernization (defaults applied)
5. Output validated YAML
"""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

import yaml

from sortflow.compiler import validate_line_yaml

# %%ODATE → ${bdate}, %%ORDERID → ${parcel_run_id}, %%JOBNAME → ${parcel.id}
# %%\POOL\KEY → ${var.pool.POOL.KEY}
_AUTOEDIT_MAP = [
    (re.compile(r"%%ODATE\b"), "${bdate}"),
    (re.compile(r"%%ORDERID\b"), "${parcel_run_id}"),
    (re.compile(r"%%JOBNAME\b"), "${parcel.id}"),
    (re.compile(r"%%\\([A-Za-z0-9_]+)\\([A-Za-z0-9_]+)"), r"${var.pool.\1.\2}"),
]
_GENERIC_AUTOEDIT = re.compile(r"%%([A-Z0-9_]+)")


def sanitize_autoedit(text: str) -> str:
    """Replace Control-M AutoEdit tokens with SortFlow variable forms."""
    if not text:
        return text
    out = text
    for pattern, repl in _AUTOEDIT_MAP:
        out = pattern.sub(repl, out)
    # Remaining %%VAR → ${var.VAR}
    out = _GENERIC_AUTOEDIT.sub(r"${var.\1}", out)
    return out


def _signal_name(raw: str) -> str:
    """Normalize CTM condition names (hyphen → underscore for SortFlow signals)."""
    return raw.replace("-", "_")


def migrate_ctm_xml(ctm_xml: str) -> str:
    """Convert a Control-M DEFTABLE XML fragment into SortFlow Line YAML.

    Returns a YAML string that passes ``validate_line_yaml``.
    """
    root = ET.fromstring(ctm_xml.strip())
    # Accept <DEFTABLE><FOLDER>… or a bare <FOLDER>.
    folder = root if root.tag == "FOLDER" else root.find("FOLDER")
    if folder is None:
        # Try SMART_FOLDER
        folder = root.find("SMART_FOLDER") if root.tag == "DEFTABLE" else None
    if folder is None:
        raise ValueError("No FOLDER / SMART_FOLDER found in CTM XML")

    line_name = folder.attrib.get("FOLDER_NAME") or folder.attrib.get("DATACENTER") or "Migrated_Line"
    parcels: List[Dict[str, Any]] = []

    for job in folder.findall("JOB"):
        jobname = job.attrib["JOBNAME"]
        nodeid = job.attrib.get("NODEID", "localhost")
        cmdline = sanitize_autoedit(job.attrib.get("CMDLINE", ""))
        tasktype = (job.attrib.get("TASKTYPE") or "").upper()

        parcel: Dict[str, Any] = {
            "id": jobname,
            "runner": nodeid,
        }

        if tasktype == "FILEWATCHER" or "ctmfw" in cmdline.lower():
            parcel["type"] = "watcher"
            # Best-effort: keep command as watch path hint when present.
            parcel["watch"] = {
                "path": cmdline or "/path/to/watch",
                "mode": "CREATE",
            }
        else:
            parcel["type"] = "shell"
            parcel["command"] = cmdline

        wait_signals = [
            _signal_name(cond.attrib["NAME"])
            for cond in job.findall("INCOND")
        ]
        if wait_signals:
            parcel["wait_for_signals"] = wait_signals

        emit_signals = [
            _signal_name(cond.attrib["NAME"])
            for cond in job.findall("OUTCOND")
            if cond.attrib.get("SIGN", "+") == "+"
        ]
        if emit_signals:
            parcel.setdefault("on_success", {})["emit_signals"] = emit_signals

        locks = []
        for ctrl in job.findall("CONTROL"):
            ctype = ctrl.attrib.get("TYPE", "E").upper()
            mode = "exclusive" if ctype.startswith("E") else "shared"
            locks.append({"name": ctrl.attrib["NAME"], "mode": mode})
        if locks:
            parcel["locks"] = locks

        # Quantitative resources → quotas annotation (Phase 1: recorded on parcel).
        quotas = []
        for q in job.findall("QUANTITATIVE"):
            quotas.append(
                {
                    "name": q.attrib["NAME"],
                    "quantity": int(q.attrib.get("QUANT", q.attrib.get("QUANTITY", "1"))),
                }
            )
        if quotas:
            parcel["quotas"] = quotas

        parcels.append(parcel)

    doc: Dict[str, Any] = {
        "apiVersion": "sortflow/v1",
        "kind": "Line",
        "metadata": {
            "name": line_name,
            "tags": ["migrated", "control-m"],
        },
        "defaults": {
            "retries": {"max_attempts": 1, "backoff_seconds": 60},
            "on_failure": {"route_to": "quarantine"},
        },
        "parcels": parcels,
    }

    yaml_text = yaml.safe_dump(doc, sort_keys=False, default_flow_style=False)
    # Ensure the migrated document validates.
    validate_line_yaml(yaml_text)
    return yaml_text


def migrate_file(path: str, out: Optional[str] = None) -> str:
    with open(path, encoding="utf-8") as fh:
        raw = fh.read()
    result = migrate_ctm_xml(raw)
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(result)
    return result


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sf-migrate",
        description="Migrate Control-M DEFTABLE XML to SortFlow Line YAML",
    )
    parser.add_argument("xml_path", help="Path to CTM XML export")
    parser.add_argument("-o", "--output", help="Write YAML to this path")
    args = parser.parse_args(argv)
    try:
        result = migrate_file(args.xml_path, args.output)
    except Exception as exc:  # noqa: BLE001 — CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not args.output:
        print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
