import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from pytest_runner import CheckError, run_tests


@pytest.fixture
def launch():
    # В юнит-тестах заменяем только запуск внешнего процесса.
    with patch("pytest_runner.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        yield run


def test_runs_selected_interpreter_in_project(tmp_path, monkeypatch, launch):
    monkeypatch.chdir(tmp_path)
    project = tmp_path / "web app"
    project.mkdir()
    python = Path(".venv/bin/python")

    assert run_tests(project, python, 15) is None

    launch.assert_called_once_with(
        [str(tmp_path / python), "-m", "pytest"], cwd=project, timeout=15,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        encoding="utf-8", errors="replace",
    )


def test_missing_project_stops_before_launch(tmp_path, launch):
    with pytest.raises(CheckError, match="Каталог проекта не найден"):
        run_tests(tmp_path / "missing", Path("python"), 10)
    launch.assert_not_called()


def test_regular_file_cannot_be_project(tmp_path, launch):
    project = tmp_path / "project.py"
    project.touch()

    with pytest.raises(CheckError, match="Каталог проекта не найден"):
        run_tests(project, Path("python"), 10)
    launch.assert_not_called()


@pytest.mark.parametrize(("code", "message"), [
    (5, "Тесты не найдены"),
    (1, "Один или несколько тестов не прошли"),
    (3, "pytest завершился с кодом 3"),
])
def test_unsuccessful_pytest_result(tmp_path, launch, code, message):
    launch.return_value.returncode = code
    with pytest.raises(CheckError, match=message):
        run_tests(tmp_path, Path("python"), 10)


@pytest.mark.parametrize(("cause", "message"), [
    (FileNotFoundError("python"), "Не удалось запустить Python"),
    (subprocess.TimeoutExpired("pytest", 10), "Истёк таймаут pytest"),
])
def test_process_errors_keep_original_cause(tmp_path, launch, cause, message):
    launch.side_effect = cause
    with pytest.raises(CheckError, match=message) as error:
        run_tests(tmp_path, Path("python"), 10)
    assert error.value.__cause__ is cause


def test_interpreter_symlink_is_preserved(tmp_path, monkeypatch, launch):
    # Такую ссылку часто создаёт venv для системного Python.
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "system-python"
    target.touch()
    interpreter = Path(".venv/bin/python")
    interpreter.parent.mkdir(parents=True)
    interpreter.symlink_to(target)

    run_tests(tmp_path, interpreter, 10)

    assert launch.call_args.args[0][0] == str(tmp_path / interpreter)


def test_missing_pytest_in_selected_interpreter(tmp_path, launch):
    launch.return_value.returncode = 1
    launch.return_value.stdout = "python: No module named pytest\n"
    with pytest.raises(CheckError, match="не установлен pytest"):
        run_tests(tmp_path, Path("python"), 10)


def test_pytest_failure_hides_token(tmp_path, launch, caplog):
    launch.return_value.returncode = 1
    launch.return_value.stdout = "API_TOKEN=example-value\nAssertionError"
    caplog.set_level("DEBUG")

    with pytest.raises(CheckError, match="тестов не прошли"):
        run_tests(tmp_path, Path("python"), 10)

    assert "example-value" not in caplog.text
    assert "AssertionError" in caplog.text


def test_timeout_hides_password(tmp_path, launch, caplog):
    launch.side_effect = subprocess.TimeoutExpired(
        "python", 10, output=b"password: example-value\nstarting"
    )
    caplog.set_level("DEBUG")
    with pytest.raises(CheckError, match="Истёк таймаут"):
        run_tests(tmp_path, Path("python"), 10)

    assert "example-value" not in caplog.text
    assert "starting" in caplog.text
