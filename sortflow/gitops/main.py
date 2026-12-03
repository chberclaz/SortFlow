"""``sf-gitops`` entrypoint — deploy Line YAML from a directory/Git tree."""

from __future__ import annotations

import argparse
import json
import sys

from sortflow.gitops.sync import GitOpsSync


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sf-gitops",
        description="Validate and deploy SortFlow Line YAML from a directory (GitOps path)",
    )
    parser.add_argument("root", nargs="?", default=".", help="Directory to scan (default: .)")
    parser.add_argument("--hub-url", default=None, help="Hub base URL (default SF_HUB_URL or :8080)")
    parser.add_argument("--token", default=None)
    parser.add_argument("--watch", action="store_true", help="Poll for changes")
    parser.add_argument("--interval", type=float, default=2.0)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("-o", "--output", choices=["table", "json"], default="table")
    args = parser.parse_args(argv)

    import os

    hub = args.hub_url or os.environ.get("SF_HUB_URL", "http://127.0.0.1:8080")
    token = args.token or os.environ.get("SF_TOKEN", "dev")
    syncer = GitOpsSync(hub_url=hub, token=token, root=args.root)

    if args.watch:
        print(f"sf-gitops watching {args.root} → {hub}", flush=True)
        try:
            while True:
                results = syncer.sync(force=args.force)
                _print(results, args.output)
                import time

                time.sleep(args.interval)
        except KeyboardInterrupt:
            return 0
    results = syncer.sync(force=args.force)
    _print(results, args.output)
    return 0 if all(r.status in {"ok", "deployed", "unchanged"} for r in results) else 1


def _print(results, output: str) -> None:
    if output == "json":
        print(json.dumps([r.__dict__ for r in results], indent=2))
        return
    if not results:
        print("No YAML files found")
        return
    for r in results:
        extra = f" line={r.line} v{r.version}" if r.line else ""
        err = f" err={r.error}" if r.error else ""
        print(f"{r.status:10} {r.path}{extra}{err}")


if __name__ == "__main__":
    raise SystemExit(main())
