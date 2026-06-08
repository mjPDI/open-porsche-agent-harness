"""
Centralized structured logging.

Configures structlog on top of stdlib logging with:
- JSON output to a rotating log file (TimedRotatingFileHandler)
- Pretty console output in dev (optional, controlled by config)
- All log events are structured key-value pairs

Call ``setup_logging()`` once at application startup (e.g. in the FastAPI
lifespan). After that, use ``structlog.get_logger()`` anywhere.
"""

from __future__ import annotations

import logging
import logging.handlers
from datetime import datetime
from pathlib import Path

import structlog

from .config import LoggingConfig, ServiceConfig, load_config


def setup_logging(config: ServiceConfig | None = None) -> None:
    """Initialize structured logging for the application.

    Must be called exactly once at startup. Idempotent but clears all
    handlers on re-init, so repeated calls reset the logging state.

    Args:
        config: Service configuration. If None, loads from config.yml.
    """
    if config is None:
        config = load_config()

    log_config = config.logging
    log_dir = log_config.log_dir
    log_dir.mkdir(parents=True, exist_ok=True)

    # --- stdlib logging setup ---
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, log_config.level, logging.INFO))

    # Clear existing handlers to avoid duplicates on re-init
    root_logger.handlers.clear()

    # File handler — rotating JSON logs
    timestamp = datetime.now().strftime("%Y-%m-%dT%H-%M-%S")
    file_handler = logging.handlers.TimedRotatingFileHandler(
        filename=log_dir / f"harness-{timestamp}.log",
        when="H",
        interval=log_config.rotation_hours,
        backupCount=log_config.retention_count,
        encoding="utf-8",
    )
    file_handler.setLevel(getattr(logging, log_config.level, logging.INFO))
    root_logger.addHandler(file_handler)

    # Console handler — optional pretty output
    console_handler: logging.StreamHandler | None = None
    if log_config.console:
        console_handler = logging.StreamHandler()
        console_handler.setLevel(getattr(logging, log_config.level, logging.INFO))
        root_logger.addHandler(console_handler)

    # Tame noisy third-party loggers — Socket Mode reconnection and heartbeat
    # chatter floods the logs at INFO; WARNING keeps only actionable messages.
    for name in ("slack_bolt", "slack_sdk", "slack_sdk.web", "slack_sdk.socket_mode"):
        logging.getLogger(name).setLevel(logging.WARNING)

    # --- structlog configuration ---
    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    # Formatter for file handler — human-readable
    file_formatter = structlog.stdlib.ProcessorFormatter(
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.dev.ConsoleRenderer(colors=False),
        ],
    )
    file_handler.setFormatter(file_formatter)

    # Formatter for console handler — pretty dev output
    if console_handler is not None:
        console_formatter = structlog.stdlib.ProcessorFormatter(
            processors=[
                structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                structlog.dev.ConsoleRenderer(),
            ],
        )
        console_handler.setFormatter(console_formatter)
