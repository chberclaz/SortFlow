"""``sf-runner`` entrypoint."""

from __future__ import annotations

import argparse

from sortflow.config import RunnerConfig
from sortflow.services.runner.client import RunnerClient


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sf-runner", description="SortFlow Runner skeleton")
    parser.add_argument("--runner-id", default=None)
    parser.add_argument("--engine-host", default=None)
    parser.add_argument("--engine-port", type=int, default=None)
    args = parser.parse_args(argv)

    cfg = RunnerConfig.from_env()
    cfg = RunnerConfig(
        runner_id=args.runner_id or cfg.runner_id,
        engine_host=args.engine_host or cfg.engine_host,
        engine_port=args.engine_port if args.engine_port is not None else cfg.engine_port,
        heartbeat_seconds=cfg.heartbeat_seconds,
        work_dir=cfg.work_dir,
    )
    client = RunnerClient(cfg)
    client.start(blocking=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
