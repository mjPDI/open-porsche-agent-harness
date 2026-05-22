import logging
from pathlib import Path

import structlog

from src.config import LoggingConfig, ModelConfig, ServiceConfig
from src.logger import setup_logging


class TestSetupLogging:
    def test_creates_log_directory(self, tmp_path):
        log_dir = tmp_path / "test_logs"
        config = ServiceConfig(
            logging=LoggingConfig(dir=str(log_dir), console=False),
        )
        setup_logging(config)
        assert log_dir.exists()

    def test_file_handler_created(self, tmp_path):
        log_dir = tmp_path / "test_logs"
        config = ServiceConfig(
            logging=LoggingConfig(dir=str(log_dir), console=False),
        )
        setup_logging(config)
        root = logging.getLogger()
        file_handlers = [
            h
            for h in root.handlers
            if isinstance(h, logging.handlers.TimedRotatingFileHandler)
        ]
        assert len(file_handlers) == 1

    def test_console_handler_when_enabled(self, tmp_path):
        log_dir = tmp_path / "test_logs"
        config = ServiceConfig(
            logging=LoggingConfig(dir=str(log_dir), console=True),
        )
        setup_logging(config)
        root = logging.getLogger()
        stream_handlers = [
            h
            for h in root.handlers
            if isinstance(h, logging.StreamHandler)
            and not isinstance(h, logging.handlers.TimedRotatingFileHandler)
        ]
        assert len(stream_handlers) == 1

    def test_no_console_handler_when_disabled(self, tmp_path):
        log_dir = tmp_path / "test_logs"
        config = ServiceConfig(
            logging=LoggingConfig(dir=str(log_dir), console=False),
        )
        setup_logging(config)
        root = logging.getLogger()
        stream_handlers = [
            h
            for h in root.handlers
            if isinstance(h, logging.StreamHandler)
            and not isinstance(h, logging.handlers.TimedRotatingFileHandler)
        ]
        assert len(stream_handlers) == 0

    def test_log_level_set(self, tmp_path):
        log_dir = tmp_path / "test_logs"
        config = ServiceConfig(
            logging=LoggingConfig(dir=str(log_dir), level="DEBUG", console=False),
        )
        setup_logging(config)
        root = logging.getLogger()
        assert root.level == logging.DEBUG

    def test_writes_to_file(self, tmp_path):
        log_dir = tmp_path / "test_logs"
        config = ServiceConfig(
            logging=LoggingConfig(dir=str(log_dir), console=False),
        )
        setup_logging(config)
        logger = structlog.get_logger()
        logger.info("test_event", key="value")
        # Flush handlers
        for handler in logging.getLogger().handlers:
            handler.flush()
        log_files = list(log_dir.glob("harness-*.log"))
        assert len(log_files) == 1
        content = log_files[0].read_text()
        assert "test_event" in content
        assert "value" in content

    def test_rotation_interval_configured(self, tmp_path):
        log_dir = tmp_path / "test_logs"
        config = ServiceConfig(
            logging=LoggingConfig(dir=str(log_dir), rotation_hours=12, console=False),
        )
        setup_logging(config)
        root = logging.getLogger()
        file_handlers = [
            h
            for h in root.handlers
            if isinstance(h, logging.handlers.TimedRotatingFileHandler)
        ]
        assert file_handlers[0].interval == 12 * 3600  # hours to seconds
