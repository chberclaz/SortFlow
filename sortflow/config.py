"""Shared environment configuration for control-plane and ops services."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return int(raw)


@dataclass(frozen=True)
class HubConfig:
    host: str = "127.0.0.1"
    port: int = 8080
    token: str = "dev"
    engine_api_url: str = "http://127.0.0.1:9101"
    vault_file: str = ""
    gitops_root: str = ""

    @classmethod
    def from_env(cls) -> "HubConfig":
        return cls(
            host=_env("SF_HUB_HOST", "127.0.0.1"),
            port=_env_int("SF_HUB_PORT", 8080),
            token=_env("SF_TOKEN", "dev"),
            engine_api_url=_env("SF_ENGINE_API_URL", "http://127.0.0.1:9101"),
            vault_file=_env("SF_VAULT_FILE", ""),
            gitops_root=_env("SF_GITOPS_ROOT", ""),
        )


@dataclass(frozen=True)
class EngineConfig:
    host: str = "127.0.0.1"
    runner_port: int = 9100  # outbound Runner control channel (gRPC contract mirror)
    api_port: int = 9101  # Hub → Engine internal HTTP
    tick_seconds: float = 0.5
    token: str = "dev"
    vault_file: str = ""

    @classmethod
    def from_env(cls) -> "EngineConfig":
        return cls(
            host=_env("SF_ENGINE_HOST", "127.0.0.1"),
            runner_port=_env_int("SF_ENGINE_RUNNER_PORT", 9100),
            api_port=_env_int("SF_ENGINE_API_PORT", 9101),
            tick_seconds=float(_env("SF_ENGINE_TICK", "0.5")),
            token=_env("SF_TOKEN", "dev"),
            vault_file=_env("SF_VAULT_FILE", ""),
        )


@dataclass(frozen=True)
class RunnerConfig:
    runner_id: str = "srv-local-01"
    engine_host: str = "127.0.0.1"
    engine_port: int = 9100
    heartbeat_seconds: float = 2.0
    work_dir: str = "."

    @classmethod
    def from_env(cls) -> "RunnerConfig":
        return cls(
            runner_id=_env("SF_RUNNER_ID", "srv-local-01"),
            engine_host=_env("SF_ENGINE_HOST", "127.0.0.1"),
            engine_port=_env_int("SF_ENGINE_RUNNER_PORT", 9100),
            heartbeat_seconds=float(_env("SF_RUNNER_HEARTBEAT", "2.0")),
            work_dir=_env("SF_RUNNER_WORK_DIR", "."),
        )
