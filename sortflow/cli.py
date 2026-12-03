"""CTM CLI → modern `sf` translator and sf_* shim mapping (TS-02)."""

from __future__ import annotations

import argparse
import sys
from typing import Dict, List, Union


# Documented legacy wrapper binaries → modern `sf` equivalents.
# See docs/sf-shim-mapping.md for flag-level details.
SF_SHIM_MAP: Dict[str, Dict[str, str]] = {
    "ctmorder": {"wrapper": "sf_dispatch", "sf": "sf dispatch"},
    "ctmcreate": {"wrapper": "sf_inject", "sf": "sf inject"},
    "ctmpsm": {
        "wrapper": "sf_psm",
        "sf": "sf status / sf hold / sf release / sf rerun / sf bypass / sf kill",
    },
    "ctmcontb": {"wrapper": "sf_sig", "sf": "sf signal add / sf signal rm / sf signal list"},
    "ctmvar": {"wrapper": "sf_var", "sf": "sf var set / sf var get / sf var rm"},
    "ctmfw": {"wrapper": "sf_watch", "sf": "sf watch"},
    "ctmping": {"wrapper": "sf_ping", "sf": "sf runner ping"},
    "ctmshout": {"wrapper": "sf_beacon", "sf": "sf beacon send"},
    "ctmdefine": {"wrapper": "sf_def", "sf": "sf deploy"},
}


def _parse_ctm_args(tokens: List[str]) -> Dict[str, Union[str, bool]]:
    args: Dict[str, Union[str, bool]] = {}
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.startswith("-") and i + 1 < len(tokens) and not tokens[i + 1].startswith("-"):
            args[tok.upper()] = tokens[i + 1]
            i += 2
        else:
            args[tok.upper()] = True
            i += 1
    return args


def translate_ctm_cli(ctm_cmd: str) -> str:
    """Translate a Control-M utility invocation into a modern `sf` command."""
    tokens = ctm_cmd.strip().split()
    if not tokens:
        raise ValueError("Empty CTM command")
    tool = tokens[0]
    args = _parse_ctm_args(tokens[1:])

    if tool == "ctmorder":
        cmd = f"sf dispatch --line {args['-FOLDER']}"
        if "-NAME" in args and args["-NAME"] != "*":
            cmd += f" --parcel {args['-NAME']}"
        if "-ODATE" in args:
            cmd += f" --bdate {args['-ODATE']}"
        if "-FORCE" in args:
            cmd += " --force"
        return cmd

    if tool == "ctmcreate":
        cmd = (
            f"sf inject --name {args['-JOBNAME']} "
            f"--runner {args['-NODEID']} --cmd {args['-CMDLINE']}"
        )
        if "-OWNER" in args:
            cmd += f" --run-as {args['-OWNER']}"
        if "-INCOND" in args:
            cmd += f" --wait-signal {args['-INCOND']}"
        if "-OUTCOND" in args:
            cmd += f" --emit-signal {args['-OUTCOND']}"
        return cmd

    if tool == "ctmvar":
        action = args.get("-ACTION", "LIST")
        raw_var = str(args.get("-VAR", "")).lstrip("%\\")
        pool, _, key = raw_var.partition("\\")
        if action == "SET":
            return f"sf var set {key} {args['-VAREXPR']} --pool {pool}"
        if action == "DELETE":
            return f"sf var rm {key} --pool {pool}"
        return f"sf var get {key} --pool {pool}"

    if tool == "ctmfw":
        return (
            f"sf watch --path {args['-FILE']} "
            f"--min-size {args.get('-MINSIZE', 0)} "
            f"--stable-for {args.get('-MONINT', 5)}"
        )

    if tool == "ctmcontb":
        action = str(args.get("-ACTION", args.get("-ADD", "LIST"))).upper()
        if "-ADD" in args or action == "ADD":
            name = args.get("-COND", args.get("-ADD"))
            return f"sf signal add {name}"
        if "-DELETE" in args or action == "DELETE":
            name = args.get("-COND", args.get("-DELETE"))
            return f"sf signal rm {name}"
        return "sf signal list"

    if tool == "ctmpsm":
        # Minimal PSM triage mapping for Phase 1.
        if "-HOLD" in args:
            return f"sf hold {args.get('-UPDATE', '<run_id>')}"
        if "-FREE" in args:
            return f"sf release {args.get('-UPDATE', '<run_id>')}"
        if "-RERUN" in args:
            return f"sf rerun {args.get('-UPDATE', '<run_id>')}"
        if "-FORCEOK" in args:
            return f"sf bypass {args.get('-UPDATE', '<run_id>')}"
        if "-KILL" in args:
            return f"sf kill {args.get('-UPDATE', '<run_id>')}"
        return "sf status"

    raise ValueError(f"Unsupported CTM utility: {tool}")


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sf-translate",
        description="Translate a Control-M CLI invocation to modern sf",
    )
    parser.add_argument("command", nargs="+", help="CTM command tokens")
    args = parser.parse_args(argv)
    try:
        print(translate_ctm_cli(" ".join(args.command)))
    except (ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
