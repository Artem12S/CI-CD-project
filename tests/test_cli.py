import os
from pathlib import Path
import subprocess
import sys
import tarfile

import pytest


MAIN = Path(__file__).resolve().parents[1] / "main.py"


def run_cli(folder, *arguments):
    return subprocess.run(
        [sys.executable, str(MAIN), *arguments],
        cwd=folder, capture_output=True, text=True, timeout=30,
    )


def run_check(folder, *arguments):
    return run_cli(folder, "check", "--only", "tests",
                   "--log-file", "logs/check.log", *arguments)


def write_test(project, body):
    (project / "test_demo.py").write_text(
        f"def test_demo():\n    {body}\n", encoding="utf-8"
    )


@pytest.mark.parametrize(("body", "timeout", "code", "message"), [
    ("assert True", 20, 0, "Тесты прошли"),
    ("assert False", 20, 1, "Один или несколько тестов не прошли"),
    (None, 20, 1, "Тесты не найдены"),
    ("import time\n    time.sleep(30)", 1, 1, "Истёк таймаут"),
])
def test_project(tmp_path, body, timeout, code, message):
    # Пробел в пути помогает обнаружить ошибочное разбиение аргументов.
    project = tmp_path / "web app"
    project.mkdir()
    # При --only tests даже повреждённый .env не должен мешать pytest.
    (project / ".env").write_text('SSH_KEY_PATH="key', encoding="utf-8")
    if body is not None:
        write_test(project, body)

    result = run_check(
        tmp_path, "--project", project.name,
        "--python", os.path.relpath(sys.executable, tmp_path),
        "--test-timeout", str(timeout),
    )
    journal = (tmp_path / "logs/check.log").read_text(encoding="utf-8")
    assert "Запуск pytest" in journal
    assert "Traceback" not in result.stdout + result.stderr
    assert "AssertionError" not in result.stdout + result.stderr
    assert result.returncode == code, result.stderr
    assert message in result.stderr
    assert message in journal
    if body == "assert False":
        assert "AssertionError" in journal


def check_output(folder, flag, body, exit_code):
    write_test(folder, body)
    result = run_check(folder, flag, "--test-timeout", "20")
    assert result.returncode == exit_code, result.stderr
    output = result.stdout + result.stderr
    journal = (folder / "logs/check.log").read_text(encoding="utf-8")
    assert "Запуск pytest" in journal
    assert "details-only" not in output
    return output, journal


@pytest.mark.parametrize(("flag", "body", "code"), [
    ("--verbose", "assert True", 0),
    ("-v", "raise RuntimeError('details-only')", 1),
])
def test_verbose(tmp_path, flag, body, code):
    output, journal = check_output(tmp_path, flag, body, code)
    assert f"Интерпретатор: {sys.executable}" in output
    assert "Таймаут pytest: 20 с" in output
    if code == 1:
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
    assert "Непредвиденная ошибка" in result.stdout
    assert str(path) in result.stdout
    assert "Traceback" not in result.stdout + result.stderr
    assert "internal failure" not in result.stdout + result.stderr
    journal = path.read_text(encoding="utf-8")
    assert "Traceback" in journal
    assert "RuntimeError: internal failure" in journal


def test_package_excludes_env_key_and_log(tmp_path):
    (tmp_path / "app.py").touch()
    (tmp_path / "key file").touch()
    (tmp_path / ".env").write_text(
        'DEBUG=No\nSSH_KEY_PATH="key file" # demo\n', encoding="utf-8")
    result = run_cli(tmp_path, "package", "--output", "out.tar.gz",
                     "--log-file", "current.txt")
    assert result.returncode == 0, result.stderr
    with tarfile.open(tmp_path / "out.tar.gz") as archive:
        assert archive.getnames() == ["app.py"]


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
    result = run_cli(tmp_path, "check", "--only", "env",
                     "--log-file", str(log))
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
    result = run_cli(tmp_path, "check", "--only", "tests", "--log-file", name)
    assert result.returncode == 2
    assert file.read_bytes() == b"invalid"


def test_repeated_run_preserves_existing_log(tmp_path):
    write_test(tmp_path, "assert True")
    first = run_check(tmp_path)
    assert first.returncode == 0, first.stderr
    journal = tmp_path / "logs/check.log"
    before = journal.read_bytes()
    second = run_check(tmp_path)
    assert second.returncode == 1
    assert "Файл уже существует" in second.stdout
    assert "Traceback" not in second.stdout + second.stderr
    assert journal.read_bytes() == before
