import os
from pathlib import Path

import yaml

from src.config import (
    LoggingConfig,
    ModelConfig,
    ServiceConfig,
    _parse_bool,
    load_config,
)


class TestLoggingConfig:
    def test_defaults(self):
        c = LoggingConfig()
        assert c.level == "INFO"
        assert c.dir == "logs"
        assert c.rotation_hours == 24
        assert c.retention_count == 7
        assert c.console is True

    def test_log_dir_relative(self):
        c = LoggingConfig(dir="my_logs")
        assert c.log_dir.name == "my_logs"
        assert c.log_dir.is_absolute()

    def test_log_dir_absolute(self, tmp_path):
        c = LoggingConfig(dir=str(tmp_path / "abs_logs"))
        assert c.log_dir == tmp_path / "abs_logs"


class TestModelConfig:
    def test_defaults(self):
        c = ModelConfig()
        assert c.default == "claude-opus-4-20250514"


class TestServiceConfig:
    def test_defaults(self):
        c = ServiceConfig()
        assert isinstance(c.logging, LoggingConfig)
        assert isinstance(c.model, ModelConfig)


class TestLoadConfig:
    def test_loads_from_yaml(self, tmp_path):
        config_file = tmp_path / "config.yml"
        config_file.write_text(
            yaml.dump(
                {
                    "logging": {"level": "DEBUG", "rotation_hours": 12},
                    "model": {"default": "gpt-4o"},
                }
            )
        )
        config = load_config(config_file)
        assert config.logging.level == "DEBUG"
        assert config.logging.rotation_hours == 12
        assert config.model.default == "gpt-4o"
        # Defaults still applied for unset values
        assert config.logging.retention_count == 7
        assert config.logging.console is True

    def test_missing_file_uses_defaults(self, tmp_path):
        config = load_config(tmp_path / "nonexistent.yml")
        assert config.logging.level == "INFO"
        assert config.model.default == "claude-opus-4-20250514"

    def test_empty_file_uses_defaults(self, tmp_path):
        config_file = tmp_path / "config.yml"
        config_file.write_text("")
        config = load_config(config_file)
        assert config.logging.level == "INFO"

    def test_env_var_overrides(self, tmp_path, monkeypatch):
        config_file = tmp_path / "config.yml"
        config_file.write_text(yaml.dump({"logging": {"level": "INFO"}}))
        monkeypatch.setenv("LOG_LEVEL", "DEBUG")
        monkeypatch.setenv("DEFAULT_MODEL", "test-model")
        config = load_config(config_file)
        assert config.logging.level == "DEBUG"
        assert config.model.default == "test-model"

    def test_env_var_log_console(self, tmp_path, monkeypatch):
        config_file = tmp_path / "config.yml"
        config_file.write_text(yaml.dump({"logging": {"console": True}}))
        monkeypatch.setenv("LOG_CONSOLE", "false")
        config = load_config(config_file)
        assert config.logging.console is False


class TestParseBool:
    def test_true_values(self):
        assert _parse_bool("true") is True
        assert _parse_bool("True") is True
        assert _parse_bool("1") is True
        assert _parse_bool("yes") is True

    def test_false_values(self):
        assert _parse_bool("false") is False
        assert _parse_bool("0") is False
        assert _parse_bool("no") is False
        assert _parse_bool("anything") is False
