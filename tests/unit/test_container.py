"""Composition root: settings, data-dir discovery, and AWS wiring (no network calls)."""
from pathlib import Path

import pytest

from nine_lives.handlers import container as container_mod
from nine_lives.handlers.container import Container, Settings
from nine_lives.infrastructure.dynamodb_incidents import DynamoDbIncidentStore
from nine_lives.infrastructure.dynamodb_ledger import DynamoDbDispatchLedger
from nine_lives.infrastructure.dynamodb_run_log import DynamoDbRunLog


def test_data_dir_prefers_env(monkeypatch, tmp_path):
    monkeypatch.setenv("NINE_LIVES_DATA_DIR", str(tmp_path))
    assert container_mod._data_dir() == tmp_path


def test_data_dir_falls_back_to_repo_root(monkeypatch):
    monkeypatch.delenv("NINE_LIVES_DATA_DIR", raising=False)
    found = container_mod._data_dir()
    assert (found / "messages.json").exists()
    assert found.name == "data"


def test_data_dir_missing_raises(monkeypatch):
    monkeypatch.delenv("NINE_LIVES_DATA_DIR", raising=False)
    monkeypatch.setattr(Path, "exists", lambda self: False)
    with pytest.raises(FileNotFoundError):
        container_mod._data_dir()


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("NINE_LIVES_BACKEND", "dynamodb")
    monkeypatch.setenv("NINE_LIVES_MODEL_ID", "m")
    monkeypatch.setenv("NINE_LIVES_INCIDENTS_TABLE", "incidents-x")
    monkeypatch.setenv("NINE_LIVES_MAX_TURNS", "5")
    s = Settings.from_env()
    assert (s.backend, s.model_id, s.incidents_table, s.max_turns) == ("dynamodb", "m", "incidents-x", 5)


def test_aws_wiring_uses_dynamodb_and_bedrock(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    c = Container(Settings(backend="dynamodb", model="bedrock", model_id="us.anthropic.example",
                           region="us-east-1", incidents_table="I", ledger_table="L",
                           run_log_table="R"))
    assert isinstance(c.ledger, DynamoDbDispatchLedger)
    assert isinstance(c.incidents, DynamoDbIncidentStore)
    assert c.incidents._table.name == "I"
    assert isinstance(c.run_log, DynamoDbRunLog)
    assert c.ledger._table.name == "L"
    assert c.run_log._table.name == "R"
    assert c.base_model().get_config()["model_id"] == "us.anthropic.example"
    assert c.model_id == "us.anthropic.example"


def test_scripted_model_id():
    assert Container(Settings(backend="memory", model="scripted")).model_id == "scripted"
