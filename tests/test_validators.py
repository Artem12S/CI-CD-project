"""Проверки конфигураций и .env на временной файловой системе."""

import os
from pathlib import Path
from unittest.mock import patch

import pytest

from errors import ProjectToolError
from validators import ValidationError, validate_configs, validate_env


def test_nested_configs_and_multiple_documents(tmp_path):
    folder = tmp_path / "inside.yaml"
    folder.mkdir()
    (tmp_path / "a.JsOn").write_text('{"name":"сайт"}', encoding="utf-8")
    (folder / "b.YML").write_text("a: 1\n---\nb: 2", encoding="utf-8")
    (folder / "c.YAML").write_text("[]", encoding="utf-8")
    (folder / "bad.txt").write_text("{", encoding="utf-8")
    assert validate_configs(tmp_path) == 3


def test_empty_project(tmp_path):
    assert validate_configs(tmp_path) == 0


@pytest.mark.parametrize("folder", [
    ".git", ".venv", "venv", "__pycache__", ".pytest_cache",
    "node_modules", "logs", "artifacts",
])
def test_ignored_folder_at_any_depth(tmp_path, folder):
    hidden = tmp_path / "nested" / folder
    hidden.mkdir(parents=True)
    (hidden / "bad.json").write_text("{", encoding="utf-8")
    assert validate_configs(tmp_path) == 0


def test_configs_exclude_files_folders_and_links(tmp_path):
    folder = tmp_path / "skip"
    folder.mkdir()
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    (folder / "bad.yaml").write_text("[", encoding="utf-8")
    (tmp_path / "link.json").symlink_to(bad)
    (tmp_path / "linked").symlink_to(folder)
    (tmp_path / "loop").symlink_to(tmp_path)
    (tmp_path / "missing.yml").symlink_to(tmp_path / "nowhere")
    excluded = (folder, bad, tmp_path / "future", tmp_path.parent)
    assert validate_configs(tmp_path, exclude_paths=excluded) == 0


@pytest.mark.parametrize(("name", "body", "line"), [
    ("bad.json", '{\n"example-value": }', 2),
    ("bad.yaml", "valid: 1\n---\nexample-value: ]", 3),
    ("bad.yml", "x: !!python/object:example-value {}", 1),
])
def test_syntax_error_has_location_without_source(tmp_path, name, body, line):
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    position = f"строка {line}, столбец"
    with pytest.raises(ValidationError, match=position) as err:
        validate_configs(tmp_path)
    assert str(path) in str(err.value)
    assert "example-value" not in str(err.value)
    assert isinstance(err.value, ProjectToolError)
    assert err.value.__cause__ is not None


@pytest.mark.parametrize("body", ["NaN", "Infinity", "-Infinity", ""])
def test_strict_json(tmp_path, body):
    (tmp_path / "bad.json").write_text(body, encoding="utf-8")
    with pytest.raises(ValidationError, match="bad.json"):
        validate_configs(tmp_path)


def test_invalid_config_encoding(tmp_path):
    (tmp_path / "file.yml").write_bytes(b"\xff")
    with pytest.raises(ValidationError, match="UTF-8"):
        validate_configs(tmp_path)


def test_cannot_read_config(tmp_path):
    (tmp_path / "file.json").touch()
    with patch.object(Path, "read_text", side_effect=PermissionError()):
        with pytest.raises(ValidationError, match="file.json"):
            validate_configs(tmp_path)


def test_unreadable_directory(tmp_path):
    with patch.object(Path, "iterdir", side_effect=PermissionError()):
        with pytest.raises(ValidationError, match="обход"):
            validate_configs(tmp_path)


def test_invalid_config_paths(tmp_path):
    with pytest.raises(ValidationError, match="каталог"):
        validate_configs(Path("relative"))
    with pytest.raises(ValidationError, match="каталог"):
        validate_configs(tmp_path / "missing")
    with pytest.raises(ValidationError, match="абсолютными"):
        validate_configs(tmp_path, exclude_paths=(Path("skip"),))


def test_env_with_quotes_spaces_and_comments(tmp_path, monkeypatch, caplog):
    project = tmp_path / "web app"
    project.mkdir()
    key = project / "a # b=2"
    key.write_bytes(b"example-value")
    env = tmp_path / "settings"
    env.write_text(
        "# DEBUG=Yes\n\n DEBUG = ' No ' # проверка\n"
        'SSH_KEY_PATH = "a # b=2"  # комментарий\nOTHER=test\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("DEBUG", "original")
    caplog.set_level("DEBUG")
    assert validate_env(project, env) == key
    assert os.environ["DEBUG"] == "original"
    assert key.name not in caplog.text
    assert "example-value" not in caplog.text


@pytest.mark.parametrize("mode", ["absolute", "home", "relative"])
def test_env_key_path(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("HOME", str(tmp_path))
    key = tmp_path / "private key"
    key.touch()
    paths = dict(absolute=key, home="~/private key", relative=key.name)
    env = tmp_path / ".env"
    env.write_text(f"DEBUG=nO\nSSH_KEY_PATH={paths[mode]} # key",
                   encoding="utf-8")
    assert validate_env(tmp_path, env) == key


@pytest.mark.parametrize(("body", "message"), [
    ("SSH_KEY_PATH=k", "DEBUG"),
    ("debug=No\nSSH_KEY_PATH=k", "DEBUG"),
    ("DEBUG=Yes\nSSH_KEY_PATH=k", "DEBUG"),
    ("DEBUG=\nSSH_KEY_PATH=k", "DEBUG"),
    ("DEBUG=No", "SSH_KEY_PATH"),
    ("DEBUG=No\nSSH_KEY_PATH=   # empty", "SSH_KEY_PATH"),
    ("DEBUG=No\nDEBUG=No", "Повтор DEBUG"),
    ("DEBUG=No\nSSH_KEY_PATH=k\nSSH_KEY_PATH=k", "Повтор SSH_KEY_PATH"),
    ("DEBUG=No\nSSH_KEY_PATH=missing", "обычный файл"),
    ("DEBUG=No\nSSH_KEY_PATH=.", "обычный файл"),
    ("DEBUG=No\nSSH_KEY_PATH='k", "кавычек"),
    ("DEBUG=No\nSSH_KEY_PATH='k' other", "кавычек"),
    ("DEBUG\nSSH_KEY_PATH=k", "знак ="),
])
def test_invalid_env(tmp_path, body, message):
    (tmp_path / "k").touch()
    env = tmp_path / ".env"
    env.write_text(body, encoding="utf-8")
    with pytest.raises(ValidationError, match=message):
        validate_env(tmp_path, env)


def test_env_does_not_expand_variables(tmp_path, monkeypatch):
    (tmp_path / "k").touch()
    monkeypatch.setenv("KEY_DIR", str(tmp_path))
    env = tmp_path / ".env"
    env.write_text("DEBUG=No\nSSH_KEY_PATH=${KEY_DIR}/k", encoding="utf-8")
    with pytest.raises(ValidationError, match="SSH_KEY_PATH"):
        validate_env(tmp_path, env)


def test_invalid_env_files(tmp_path):
    env = tmp_path / ".env"
    with pytest.raises(ValidationError, match="файлу"):
        validate_env(tmp_path, env)
    env.write_bytes(b"\xff")
    with pytest.raises(ValidationError, match="UTF-8"):
        validate_env(tmp_path, env)
    with pytest.raises(ValidationError, match="абсолютный"):
        validate_env(Path("."), env)
    with pytest.raises(ValidationError, match="абсолютный"):
        validate_env(tmp_path, Path(".env"))


def test_unreadable_key(tmp_path):
    key = tmp_path / "private"
    key.touch()
    env = tmp_path / ".env"
    env.write_text("DEBUG=No\nSSH_KEY_PATH=private", encoding="utf-8")
    original = Path.open

    def open_file(path, *args, **kwargs):
        if path == key:
            raise PermissionError("example-value")
        return original(path, *args, **kwargs)

    with patch.object(Path, "open", open_file):
        with pytest.raises(ValidationError, match="SSH_KEY_PATH") as error:
            validate_env(tmp_path, env)
    assert isinstance(error.value.__cause__, PermissionError)
    assert "example-value" not in str(error.value)


@pytest.mark.parametrize("body", [
    "day: 2026-02-31", "!!bool maybe", '!!int ""', "!!timestamp invalid",
])
def test_invalid_yaml_values(tmp_path, body):
    (tmp_path / "values.yml").write_text(body, encoding="utf-8")
    with pytest.raises(ValidationError, match="values.yml"):
        validate_configs(tmp_path)


def test_task_debug_spelling(tmp_path):
    key = tmp_path / "mykey"
    key.touch()
    env = tmp_path / ".env"
    env.write_text("Debug=No\nSSH_KEY_PATH=mykey", encoding="utf-8")
    assert validate_env(tmp_path, env) == key


@pytest.mark.parametrize("flags", [
    "Debug=Yes\nDEBUG=No", "DEBUG=No\nDebug=No",
])
def test_conflicting_debug_spellings(tmp_path, flags):
    (tmp_path / "mykey").touch()
    env = tmp_path / ".env"
    env.write_text(flags + "\nSSH_KEY_PATH=mykey", encoding="utf-8")
    with pytest.raises(ValidationError, match="Повтор DEBUG"):
        validate_env(tmp_path, env)


def test_yaml_error_without_line_number(tmp_path):
    import yaml

    (tmp_path / "control.yml").write_text("value: \x01", encoding="utf-8")
    with pytest.raises(ValidationError, match="control.yml") as error:
        validate_configs(tmp_path)
    assert isinstance(error.value.__cause__, yaml.YAMLError)
