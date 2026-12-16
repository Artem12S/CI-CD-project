import logging
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

import main as cli
import pipeline
from errors import ProjectToolError
from pytest_runner import CheckError


@pytest.fixture
def command(monkeypatch):
    # Подменяем функции там, где их вызывают после импорта.
    monkeypatch.setattr(sys, "argv", [
        "main.py", "check", "--only", "tests", "--project", "web app",
        "--python", "env/bin/python", "--log-file", "check.log",
        "--test-timeout", "15",
    ])
    configure = Mock(return_value=Path("check.log"))
    runner = Mock()
    monkeypatch.setattr(cli, "configure_log", configure)
    monkeypatch.setattr(pipeline, "run_tests", runner)
    return configure, runner


def test_success_forwards_arguments(command, caplog):
    configure, runner = command
    with caplog.at_level(logging.INFO):
        assert cli.main() == 0
    configure.assert_called_once_with(Path.cwd() / "check.log", quiet=False)
    runner.assert_called_once_with(
        Path.cwd() / "web app", Path.cwd() / "env/bin/python", 15
    )
    assert "Тесты прошли" in caplog.text


@pytest.mark.parametrize(("error", "code", "message"), [
    (CheckError("Тесты не найдены"), 1, "Тесты не найдены"),
    (ProjectToolError("Ошибка другого модуля"), 1, "Ошибка другого модуля"),
    (KeyboardInterrupt(), 130, "Выполнение прервано пользователем"),
])
def test_runner_failure_is_reported(command, caplog, error, code, message):
    _, runner = command
    runner.side_effect = error
    assert cli.main() == code
    assert message in caplog.text
    assert sum(message in record.message for record in caplog.records) == 1


def test_log_error_stops_check(command, capsys):
    configure, runner = command
    configure.side_effect = OSError("каталог недоступен")
    assert cli.main() == 1
    runner.assert_not_called()
    assert "Не удалось открыть журнал" in capsys.readouterr().out


def test_default_settings_use_current_project_and_python(
    command, monkeypatch, tmp_path,
):
    configure, runner = command
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["main.py", "check", "--only", "tests"])

    assert cli.main() == 0

    configure.assert_called_once_with(None, quiet=False)
    runner.assert_called_once_with(tmp_path, Path(sys.executable), 300)


def test_invalid_timeout(command, monkeypatch, capsys):
    configure, runner = command
    monkeypatch.setattr(sys, "argv", [
        "main.py", "check", "--only", "tests", "--test-timeout", "0",
    ])

    # argparse останавливает запуск до открытия журнала и вызова pytest.
    with pytest.raises(SystemExit) as error:
        cli.main()

    assert error.value.code == 2
    output = capsys.readouterr().err
    assert "--test-timeout должен быть положительным" in output
    configure.assert_not_called()
    runner.assert_not_called()


def test_conflicting_modes(command, monkeypatch, capsys):
    configure, runner = command
    monkeypatch.setattr(sys, "argv", [
        "main.py", "check", "--only", "tests", "--verbose", "-q",
    ])

    with pytest.raises(SystemExit) as error:
        cli.main()

    assert error.value.code == 2
    output = capsys.readouterr().err
    assert "--quiet" in output
    assert "--verbose" in output
    configure.assert_not_called()
    runner.assert_not_called()


@pytest.mark.parametrize("arguments", [
    ["--help"],
    ["check", "--help"],
])
def test_help_finishes_without_setup(command, monkeypatch, capsys, arguments):
    configure, runner = command
    monkeypatch.setattr(sys, "argv", ["main.py", *arguments])

    with pytest.raises(SystemExit) as error:
        cli.main()

    assert error.value.code == 0
    output = capsys.readouterr().out
    assert "--help" in output
    assert "Запуск:" in output
    assert "показать справку" in output
    configure.assert_not_called()
    runner.assert_not_called()


def test_unexpected_error_is_reported_without_traceback(command, capsys):
    _, runner = command
    failure = RuntimeError("Сбой реализации шага")
    runner.side_effect = failure

    assert cli.main() == 1
    captured = capsys.readouterr()
    assert "Непредвиденная ошибка" in captured.out
    assert "check.log" in captured.out
    output = captured.out + captured.err
    assert str(failure) not in output
    assert "Traceback" not in output


@pytest.mark.parametrize("stage", ["parse_arguments", "configure_log"])
def test_preparation_failure(command, monkeypatch, capsys, stage):
    _, runner = command

    def fail(*args, **kwargs):
        raise RuntimeError("сбой подготовки")

    monkeypatch.setattr(cli, stage, fail)
    assert cli.main() == 1
    captured = capsys.readouterr()
    assert "Не удалось подготовить" in captured.out
    assert "Traceback" not in captured.out + captured.err
    runner.assert_not_called()


@pytest.mark.parametrize("stage", ["parse_arguments", "configure_log"])
def test_preparation_interrupted(command, monkeypatch, capsys, stage):
    _, runner = command

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, stage, interrupt)
    assert cli.main() == 130
    captured = capsys.readouterr()
    assert "Выполнение прервано" in captured.out
    assert "Traceback" not in captured.out + captured.err
    runner.assert_not_called()


def test_failure_writing_final_result(command, monkeypatch):
    _, runner = command
    monkeypatch.setattr(cli, "log_failed", lambda: True)
    assert cli.main() == 1
    runner.assert_called_once()
