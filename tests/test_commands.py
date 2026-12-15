"""Проверка команд CLI и взаимодействия участников проекта."""

from pathlib import Path, PurePosixPath
import sys
from unittest.mock import Mock, create_autospec

import pytest

from arguments import parse_arguments
import docker_ops
from errors import ProjectToolError
import main
import pipeline
import ssh_transfer
from tests.doubles import archive, validators


DEPLOY = [
    "deploy", "--host", "demo.invalid", "--user", "alice",
    "--remote-dir", "/srv/releases",
]
STEPS = ["config", "env", "tests", "docker", "archive", "ssh"]


@pytest.fixture
def operations(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setitem(sys.modules, "validators", validators)
    monkeypatch.setitem(sys.modules, "archive", archive)

    # Общий Mock сохраняет порядок вызовов, autospec проверяет их аргументы.
    calls = Mock()
    functions = [
        ("config", validators, "validate_configs"),
        ("env", validators, "validate_env"),
        ("tests", pipeline, "run_tests"),
        ("docker", docker_ops, "check_docker"),
        ("archive", archive, "create_archive"),
        ("ssh", ssh_transfer, "send_archive"),
    ]
    for name, module, function in functions:
        original = getattr(module, function)
        operation = create_autospec(original, return_value=None)
        monkeypatch.setattr(module, function, operation)
        calls.attach_mock(operation, name)

    calls.config.return_value = 3
    calls.env.return_value = tmp_path / "private key"
    calls.archive.return_value = tmp_path / "ready.tar.gz"
    calls.ssh.return_value = PurePosixPath("/srv/releases/ready.tar.gz")
    monkeypatch.setattr(main, "configure_log", Mock(
        return_value=tmp_path / "current.log",
    ))
    return calls


def invoke(monkeypatch, arguments):
    monkeypatch.setattr(sys, "argv", ["main.py", *arguments])
    return main.main()


@pytest.mark.parametrize(("arguments", "expected"), [
    (["check", "--only", "config"], ["config"]),
    (["check", "--only", "env"], ["env"]),
    (["check", "--only", "tests"], ["tests"]),
    (["check"], ["config", "env", "tests"]),
    (["build"], ["docker"]),
    (["package"], ["env", "archive"]),
    (DEPLOY, STEPS),
])
def test_command_order(operations, monkeypatch, arguments, expected):
    assert invoke(monkeypatch, arguments) == 0
    assert [call[0] for call in operations.mock_calls] == expected


def test_deploy_defaults(tmp_path, operations, monkeypatch, caplog):
    caplog.set_level("INFO")
    assert invoke(monkeypatch, DEPLOY) == 0
    output = operations.archive.call_args.args[1]
    assert output.parent == tmp_path / "artifacts"
    assert output.match("release-*.tar.gz")
    journal = tmp_path / "current.log"
    key = tmp_path / "private key"
    env = tmp_path / ".env"

    operations.config.assert_called_once_with(
        tmp_path, exclude_paths=(journal, output)
    )
    operations.env.assert_called_once_with(tmp_path, env)
    operations.tests.assert_called_once_with(
        tmp_path, Path(sys.executable), 300
    )
    operations.docker.assert_called_once_with(
        tmp_path, tmp_path / "Dockerfile",
        build_timeout=600, startup_timeout=60
    )
    operations.archive.assert_called_once_with(
        tmp_path, output, exclude_paths=(key, env, journal),
        exclude_patterns=()
    )
    # Передаём результат архиватора, даже если его имя отличается от запроса.
    operations.ssh.assert_called_once_with(
        tmp_path / "ready.tar.gz", host="demo.invalid", user="alice",
        remote_dir=PurePosixPath("/srv/releases"), key_path=key,
        known_hosts=Path.home() / ".ssh/known_hosts", port=22, timeout=30,
    )
    assert "/srv/releases/ready.tar.gz" in caplog.text
    assert "Проверено файлов JSON/YAML: 3" in caplog.text
    assert str(key) not in caplog.text


def test_deploy_custom_paths(tmp_path, operations, monkeypatch):
    project = tmp_path / "web app"
    env = tmp_path / "settings"
    journal = tmp_path / "activity.txt"
    output = tmp_path / "custom.tar.gz"
    main.configure_log.return_value = journal
    assert invoke(monkeypatch, [
        *DEPLOY, "--project", "web app", "--env-file", "settings",
        "--python", "env/bin/python", "--test-timeout", "18",
        "--dockerfile", "web app/Containerfile", "--build-timeout", "33",
        "--startup-timeout", "10", "--output", "custom.tar.gz",
        "--exclude", "*.db", "--exclude", "images/*", "--log-file",
        "activity.txt", "--known-hosts", "hosts", "--port", "2222",
        "--ssh-timeout", "7", "--quiet",
    ]) == 0
    main.configure_log.assert_called_once_with(journal, quiet=True)
    operations.env.assert_called_once_with(project, env)
    operations.tests.assert_called_once_with(
        project, tmp_path / "env/bin/python", 18
    )
    operations.docker.assert_called_once_with(
        project, project / "Containerfile",
        build_timeout=33, startup_timeout=10
    )
    operations.archive.assert_called_once_with(
        project, output,
        exclude_paths=(tmp_path / "private key", env, journal),
        exclude_patterns=("*.db", "images/*"),
    )
    options = operations.ssh.call_args.kwargs
    assert options["known_hosts"] == tmp_path / "hosts"
    assert options["port"] == 2222
    assert options["timeout"] == 7


@pytest.mark.parametrize("stage", STEPS)
def test_deploy_stops_at_first_error(operations, monkeypatch, caplog, stage):
    failure = ProjectToolError("Ошибка этапа " + stage)
    getattr(operations, stage).side_effect = failure
    assert invoke(monkeypatch, DEPLOY) == 1
    expected = STEPS[:STEPS.index(stage) + 1]
    assert [call[0] for call in operations.mock_calls] == expected
    assert caplog.text.count(str(failure)) == 1


def test_failed_transfer_preserves_archive(operations, monkeypatch):
    path = operations.archive.return_value
    path.write_bytes(b"release")
    operations.ssh.side_effect = ProjectToolError("Передача прервана")
    assert invoke(monkeypatch, DEPLOY) == 1
    assert path.read_bytes() == b"release"


def test_interrupt_before_archive(operations, monkeypatch):
    operations.docker.side_effect = KeyboardInterrupt()
    assert invoke(monkeypatch, DEPLOY) == 130
    operations.archive.assert_not_called()
    operations.ssh.assert_not_called()


@pytest.mark.parametrize("arguments", [
    ["deploy"], [*DEPLOY, "--port", "0"], [*DEPLOY, "--port", "65536"],
    [*DEPLOY, "--ssh-timeout", "-1"], [*DEPLOY, "--remote-dir", "folder"],
    [*DEPLOY, "--host", " "], [*DEPLOY, "--user", ""],
    [*DEPLOY, "--test-timeout", "0"], ["build", "--build-timeout", "0"],
    ["build", "--startup-timeout", "9"], ["package", "--output", "app.zip"],
    ["package", "-v", "-q"], ["check", "--only", "docker"],
    ["check", "--project", ""],
    ["package", "--log-file", ".env"],
    ["package", "--log-file", "out.tar.gz", "--output", "out.tar.gz"],
])
def test_invalid_arguments_stop_before_log(operations, monkeypatch, arguments):
    with pytest.raises(SystemExit) as exc:
        invoke(monkeypatch, arguments)
    assert exc.value.code == 2
    main.configure_log.assert_not_called()
    assert operations.mock_calls == []


def test_repeat_package_gets_new_name(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["main.py", "package"])
    assert parse_arguments().output != parse_arguments().output


def test_missing_docker_module(operations, monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "docker_ops", None)
    assert invoke(monkeypatch, ["build"]) == 1
    message = caplog.text
    assert "docker_ops" in message
    assert "Traceback" not in message


@pytest.mark.parametrize("kind", ["link", "hardlink", "parent"])
def test_log_and_input_alias_detected(operations, tmp_path, monkeypatch, kind):
    source = tmp_path / ".env"
    source.write_text("test data", encoding="utf-8")
    alias = tmp_path / "alias"
    if kind == "link":
        alias.symlink_to(source)
    elif kind == "hardlink":
        alias.hardlink_to(source)
    else:
        alias = tmp_path / "folder" / ".." / ".env"
    with pytest.raises(SystemExit) as exc:
        invoke(monkeypatch, ["package", "--log-file", str(alias)])
    assert exc.value.code == 2
    main.configure_log.assert_not_called()
    assert source.read_text(encoding="utf-8") == "test data"


def test_unknown_home_stops_before_logging(operations, monkeypatch):
    monkeypatch.setattr(Path, "expanduser", Mock(side_effect=RuntimeError()))
    with pytest.raises(SystemExit) as exc:
        invoke(monkeypatch, ["build", "--project", "~unknown/project"])
    assert exc.value.code == 2
    main.configure_log.assert_not_called()


def test_unquoted_key_with_comment(operations, tmp_path, monkeypatch):
    (tmp_path / ".env").write_text(
        "DEBUG=No\nSSH_KEY_PATH=demo key  # comment\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        invoke(monkeypatch, ["package", "--log-file", "demo key"])
    assert exc.value.code == 2
    main.configure_log.assert_not_called()


def test_separate_key_and_log(operations, tmp_path, monkeypatch):
    (tmp_path / ".env").write_text(
        "DEBUG=No\nSSH_KEY_PATH=demo\n", encoding="utf-8")
    assert invoke(monkeypatch, ["package", "--log-file", "other.log"]) == 0


@pytest.mark.parametrize(("args", "expected"), [
    (["check", "--unknown"], "Неизвестные параметры"),
    (["check", "--test-timeout", "bad"], "целое число"),
    (["check", "--only", "none"], "доступные варианты"),
    (["deploy"], "Обязательные параметры"),
    (["check", "-q", "-v"], "несовместим"),
])
def test_russian_argument_errors(args, expected, monkeypatch, capsys):
    with pytest.raises(SystemExit) as exc:
        invoke(monkeypatch, args)
    assert exc.value.code == 2
    message = capsys.readouterr().err
    assert "Запуск:" in message
    assert expected in message


def test_log_path_check_failure(operations, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(Path, "resolve", Mock(side_effect=PermissionError()))
    with pytest.raises(SystemExit) as exc:
        invoke(monkeypatch, ["build", "--log-file", "report.log"])
    assert exc.value.code == 2
    assert "проверить путь" in capsys.readouterr().err
    main.configure_log.assert_not_called()
