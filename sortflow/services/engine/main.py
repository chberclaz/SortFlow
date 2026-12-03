"""``sf-engine`` entrypoint."""

from __future__ import annotations

import argparse
import sys

from sortflow.config import EngineConfig
from sortflow.services.engine.runtime import EngineRuntime


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sf-engine", description="SortFlow Engine skeleton")
    parser.add_argument("--host", default=None, help="Bind host (default SF_ENGINE_HOST)")
    parser.add_argument(
        "--runner-port", type=int, default=None, help="Runner control port (default 9100)"
    )
    parser.add_argument("--api-port", type=int, default=None, help="Hub API port (default 9101)")
    args = parser.parse_args(argv)

    cfg = EngineConfig.from_env()
    cfg = EngineConfig(
        host=args.host or cfg.host,
        runner_port=args.runner_port if args.runner_port is not None else cfg.runner_port,
        api_port=args.api_port if args.api_port is not None else cfg.api_port,
        tick_seconds=cfg.tick_seconds,
        token=cfg.token,
        vault_file=cfg.vault_file,
    )
    print(
        f"sf-engine listening runners={cfg.host}:{cfg.runner_port} "
        f"api={cfg.host}:{cfg.api_port}",
        flush=True,
    )
    runtime = EngineRuntime(cfg)
    runtime.start(blocking=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
