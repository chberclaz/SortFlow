"""``sf-hub`` entrypoint."""

from __future__ import annotations

import argparse

from sortflow.config import HubConfig
from sortflow.services.hub.app import HubApp


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sf-hub", description="SortFlow Hub skeleton")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--engine-api-url", default=None)
    args = parser.parse_args(argv)

    cfg = HubConfig.from_env()
    cfg = HubConfig(
        host=args.host or cfg.host,
        port=args.port if args.port is not None else cfg.port,
        token=cfg.token,
        engine_api_url=args.engine_api_url or cfg.engine_api_url,
        vault_file=cfg.vault_file,
        gitops_root=cfg.gitops_root,
    )
    HubApp(cfg).start(blocking=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
