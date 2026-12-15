import os
from pathlib import Path
import subprocess
import sys

import pytest


MAIN = Path(__file__).resolve().parents[1] / "main.py"


def run_check(folder, *arguments):
    return subprocess.run(
        [sys.executable, str(MAIN), "check", "--only", "tests",
         "--log-file", "logs/check.log", *arguments],
        cwd=folder, capture_output=True, text=True, timeout=30,
    )


def write_test(project, body):
    (project / "test_demo.py").write_text(
        f"def test_demo():\n    {body}\n", encoding="utf-8"
    )


def check_project(folder, body, timeout=20):
    # Пробел в пути помогает обнаружить ошибочное разбиение аргументов.
    project = folder / "web app"
    project.mkdir()
    if body is not None:
        write_test(project, body)

    result = run_check(
        folder, "--project", project.name,
        "--python", os.path.relpath(sys.executable, folder),
        "--test-timeout", str(timeout),
    )
    journal = (folder / "logs/check.log").read_text(encoding="utf-8")
    assert "Запуск pytest" in journal
    assert "Traceback" not in result.stdout + result.stderr
    assert "AssertionError" not in result.stdout + result.stderr
    return result, journal


def test_passing_project(tmp_path):
    result, journal = check_project(tmp_path, "assert True")
    assert result.returncode == 0, result.stderr
    assert "Тесты прошли" in result.stderr
    assert "Тесты прошли" in journal


def test_failing_project(tmp_path):
    result, journal = check_project(tmp_path, "assert False")
    assert result.returncode == 1
    assert "Один или несколько тестов не прошли" in result.stderr
    assert "Один или несколько тестов не прошли" in journal
    assert "AssertionError" in journal


def test_empty_project(tmp_path):
    result, journal = check_project(tmp_path, body=None)
    assert result.returncode == 1
    assert "Тесты не найдены" in result.stderr
    assert "Тесты не найдены" in journal


def test_project_timeout(tmp_path):
    body = "import time\n    time.sleep(30)"
    result, journal = check_project(tmp_path, body, timeout=1)
    assert result.returncode == 1
    assert "Истёк таймаут" in result.stderr
    assert "Истёк таймаут" in journal


def check_output(folder, flag, body, exit_code):
    write_test(folder, body)
    result = run_check(folder, flag, "--test-timeout", "20")
    assert result.returncode == exit_code, result.stderr
    output = result.stdout + result.stderr
    journal = (folder / "logs/check.log").read_text(encoding="utf-8")
    assert "Запуск pytest" in journal
    assert "details-only" not in output
    return output, journal


def test_verbose_success(tmp_path):
    output, _ = check_output(tmp_path, "--verbose", "assert True", 0)
    assert f"Интерпретатор: {sys.executable}" in output
    assert "Таймаут pytest: 20 с" in output


def test_verbose_failure(tmp_path):
    body = "raise RuntimeError('details-only')"
    output, journal = check_output(tmp_path, "-v", body, 1)
    assert f"Интерпретатор: {sys.executable}" in output
    assert "Таймаут pytest: 20 с" in output
    assert "Один или несколько тестов не прошли" in output
    assert "details-only" in journal


def test_quiet_success(tmp_path):
    output, _ = check_output(tmp_path, "-q", "assert True", 0)
    assert output == ""


def test_quiet_failure(tmp_path):
    body = "raise RuntimeError('details-only')"
    output, journal = check_output(tmp_path, "--quiet", body, 1)
    assert "Запуск pytest" not in output
    assert "Один или несколько тестов не прошли" in output
    assert "details-only" in journal


@pytest.mark.parametrize("flags", [[], ["--verbose"]])
def test_internal_error_is_logged_without_terminal_traceback(tmp_path, flags):
    # Запускаем сценарий из корня проекта, чтобы он мог импортировать main.
    path = tmp_path / "check.log"
    result = subprocess.run(
        [sys.executable, "-m", "tests.cli_failure", "check", "--only", "tests",
         "--log-file", str(path), *flags],
        cwd=MAIN.parent, capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == 1
    assert "Непредвиденная ошибка" in result.stderr
    assert str(path) in result.stderr
    assert "Traceback" not in result.stdout + result.stderr
    assert "internal failure" not in result.stdout + result.stderr
    journal = path.read_text(encoding="utf-8")
    assert "Traceback" in journal
    assert "RuntimeError: internal failure" in journal


def test_demo_runs_real_pytest_without_server(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "tests.demo"],
        cwd=tmp_path, env={**os.environ, "PYTHONPATH": str(MAIN.parent)},
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "ДЕМО" in result.stderr
    assert "/srv/demo/" in result.stderr
    journal, = (tmp_path / "logs").glob("*.log")
    text = journal.read_text(encoding="utf-8")
    assert "1 passed" in text
    assert "Шаг SSH выполнен" in text


@pytest.mark.parametrize("kind", ["direct", "symlink", "hardlink", "missing"])
def test_log_does_not_change_ssh_key(tmp_path, kind):
    key = tmp_path / "key #1"
    if kind != "missing":
        key.write_bytes(b"test key")
    (tmp_path / ".env").write_text(
        'DEBUG=No\nSSH_KEY_PATH="key #1" # key\n', encoding="utf-8")
    log = tmp_path / "alias"
    if kind == "symlink":
        log.symlink_to(key)
    elif kind == "hardlink":
        log.hardlink_to(key)
    else:
        log = key
    result = subprocess.run(
        [sys.executable, str(MAIN), "check", "--only", "env",
         "--log-file", str(log)], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 2
    assert "SSH_KEY_PATH" in result.stderr
    if kind == "missing":
        assert not key.exists()
    else:
        assert key.read_bytes() == b"test key"


@pytest.mark.parametrize("name", [".env", "bad.json", "data.YAML", "bad.yml"])
def test_log_cannot_change_config(tmp_path, name):
    file = tmp_path / name
    file.write_bytes(b"invalid")
    result = run_check(tmp_path, "--log-file", name)
    assert result.returncode == 2
    assert file.read_bytes() == b"invalid"


def test_repeated_runs_can_share_a_log(tmp_path):
    write_test(tmp_path, "assert True")
    for _ in range(2):
        result = run_check(tmp_path)
        assert result.returncode == 0, result.stderr
    text = (tmp_path / "logs/check.log").read_text(encoding="utf-8")
    assert text.count("Тесты прошли") == 2
