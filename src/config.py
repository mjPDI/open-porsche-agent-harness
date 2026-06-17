"""
Service configuration — loads from config.yml at project root.

All service-wide settings live in config.yml and are exposed here
as a typed dataclass. Environment variables can override any value
(e.g. LOG_LEVEL=DEBUG overrides logging.level).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.yml"


@dataclass
class LoggingConfig:
    """Controls structlog output to files and console."""

    level: str = "INFO"
    dir: str = "logs"
    rotation_hours: int = 24
    retention_count: int = 7
    console: bool = True

    @property
    def log_dir(self) -> Path:
        """Resolve the log directory relative to the project root."""
        path = Path(self.dir)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        return path


@dataclass
class ModelConfig:
    """LLM model selection. The default may be overridden at startup by _select_model() based on copilot-api availability."""

    default: str = "claude-sonnet-4.6"


@dataclass
class ChannelConfig:
    """Communication channel configuration.

    respond_to controls which EventTypes trigger adapter.send() — unmatched events are silently ignored.
    Set enabled=False to skip adapter startup even when credentials are present.
    """

    adapter: str = "slack"
    enabled: bool = True
    respond_to: list[str] = field(default_factory=lambda: ["message"])
    slack: dict[str, Any] = field(default_factory=dict)


@dataclass
class CopilotConfig:
    """Copilot API proxy configuration."""

    port: int = 4141
    startup_timeout: int = 30  # seconds to wait for copilot-api to be ready


@dataclass
class ApprovalConfig:
    """Approval flow configuration.

    'actions' maps tool_name → approval_level (none|notify|require).
    'default' is the fallback for tools not listed in 'actions'.
    """

    default: str = "none"  # none | notify | require
    timeout_seconds: int = 180
    actions: dict[str, str] = field(default_factory=dict)


@dataclass
class StorageConfig:
    """SQLite persistence. Set db_path to ':memory:' in tests."""

    db_path: str = "data/harness.db"
    fts_rebuild_interval: int = 300  # seconds between FTS5 safety-net rebuilds


@dataclass
class MCPServerEntry:
    """One MCP server entry from config.yml."""

    name: str
    transport: str  # "stdio" or "http"
    command: str | None = None
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    url: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    description: str = ""


@dataclass
class MCPConfig:
    """MCP configuration — list of available servers."""

    servers: list[MCPServerEntry] = field(default_factory=list)


@dataclass
class ServiceConfig:
    """Top-level config aggregating all subsystems. Loaded once at startup."""

    logging: LoggingConfig = field(default_factory=LoggingConfig)
    model: ModelConfig = field(default_factory=ModelConfig)
    channel: ChannelConfig = field(default_factory=ChannelConfig)
    approval: ApprovalConfig = field(default_factory=ApprovalConfig)
    copilot: CopilotConfig = field(default_factory=CopilotConfig)
    storage: StorageConfig = field(default_factory=StorageConfig)
    mcp: MCPConfig = field(default_factory=MCPConfig)


def load_config(path: Path | None = None) -> ServiceConfig:
    """Load configuration from a YAML file.

    Falls back to defaults if the file doesn't exist.
    Environment variables override YAML values:
        - LOG_LEVEL → logging.level
        - LOG_DIR → logging.dir
        - LOG_ROTATION_HOURS → logging.rotation_hours
        - LOG_RETENTION_COUNT → logging.retention_count
        - LOG_CONSOLE → logging.console
        - DEFAULT_MODEL → model.default
        - SQLITE_DB_PATH → storage.db_path
    """
    import os

    config_path = path or DEFAULT_CONFIG_PATH
    raw: dict[str, Any] = {}

    if config_path.exists():
        with open(config_path, encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}

    # Build logging config
    log_raw = raw.get("logging", {})
    logging_config = LoggingConfig(
        level=(os.environ.get("LOG_LEVEL") or log_raw.get("level") or "INFO").upper(),
        dir=os.environ.get("LOG_DIR") or log_raw.get("dir") or "logs",
        rotation_hours=int(
            os.environ.get("LOG_ROTATION_HOURS") or log_raw.get("rotation_hours") or 24
        ),
        retention_count=int(
            os.environ.get("LOG_RETENTION_COUNT") or log_raw.get("retention_count") or 7
        ),
        console=_parse_bool(
            os.environ.get("LOG_CONSOLE") or str(log_raw.get("console", True))
        ),
    )

    # Build model config
    model_raw = raw.get("model", {})
    model_config = ModelConfig(
        default=os.environ.get("DEFAULT_MODEL")
        or model_raw.get("default")
        or "claude-sonnet-4.6",
    )

    # Build channel config
    chan_raw = raw.get("channel", {})
    channel_config = ChannelConfig(
        adapter=chan_raw.get("adapter") or "slack",
        enabled=_parse_bool(
            os.environ.get("CHANNEL_ENABLED") or str(chan_raw.get("enabled", True))
        ),
        respond_to=chan_raw.get("respond_to") or ["message"],
        slack=chan_raw.get("slack") or {},
    )

    # Build approval config
    appr_raw = raw.get("approval", {})
    approval_config = ApprovalConfig(
        default=appr_raw.get("default") or "none",
        timeout_seconds=int(appr_raw.get("timeout_seconds") or 180),
        actions=appr_raw.get("actions") or {},
    )

    # Build copilot config
    cop_raw = raw.get("copilot", {})
    copilot_config = CopilotConfig(
        port=int(os.environ.get("COPILOT_PORT") or cop_raw.get("port") or 4141),
        startup_timeout=int(
            os.environ.get("COPILOT_STARTUP_TIMEOUT")
            or cop_raw.get("startup_timeout")
            or 30
        ),
    )

    # Build storage config
    stor_raw = raw.get("storage", {})
    storage_config = StorageConfig(
        db_path=os.environ.get("SQLITE_DB_PATH")
        or stor_raw.get("db_path")
        or "data/harness.db",
        fts_rebuild_interval=int(
            os.environ.get("FTS_REBUILD_INTERVAL")
            or stor_raw.get("fts_rebuild_interval")
            or 300
        ),
    )

    # Build MCP config
    mcp_raw = raw.get("mcp", {})
    mcp_servers: list[MCPServerEntry] = []
    for name, entry in (mcp_raw.get("servers") or {}).items():
        # Auto-detect transport: explicit field wins, else infer from keys.
        transport = entry.get("transport")
        if transport is None:
            if entry.get("command"):
                transport = "stdio"
            elif entry.get("url"):
                transport = "http"
            else:
                transport = "stdio"
        raw_env = entry.get("env") or {}
        expanded_env = {k: _expand_env_vars(v) for k, v in raw_env.items()}
        raw_headers = entry.get("headers") or {}
        expanded_headers = {k: _expand_env_vars(v) for k, v in raw_headers.items()}
        mcp_servers.append(
            MCPServerEntry(
                name=name,
                transport=transport,
                command=entry.get("command"),
                args=entry.get("args") or [],
                env=expanded_env,
                url=entry.get("url"),
                headers=expanded_headers,
                description=entry.get("description") or "",
            )
        )
    mcp_config = MCPConfig(servers=mcp_servers)

    return ServiceConfig(
        logging=logging_config,
        model=model_config,
        channel=channel_config,
        approval=approval_config,
        copilot=copilot_config,
        storage=storage_config,
        mcp=mcp_config,
    )


def _parse_bool(value: str) -> bool:
    """Parse a string to bool (for env var overrides)."""
    return value.lower() in ("true", "1", "yes")


def _expand_env_vars(value: str) -> str:
    """Expand ``${VAR}`` references in a string from ``os.environ``.

    Unresolved references are left as-is (the MCP server will see the
    literal ``${VAR}`` and can decide how to handle it).
    """
    import os
    import re

    def _replace(match: re.Match) -> str:
        return os.environ.get(match.group(1)) or match.group(0)

    return re.sub(r"\$\{([^}]+)}", _replace, value)
