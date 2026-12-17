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


@pytest.mark.parametrize(("body", "code", "message"), [
    ("assert True", 0, "Тесты прошли"),
    ("assert False", 1, "Один или несколько тестов не прошли"),
])
def test_project(tmp_path, body, code, message):
    # Пробел в пути помогает обнаружить ошибочное разбиение аргументов.
    project = tmp_path / "web app"
    project.mkdir()
    (project / "test_demo.py").write_text(
        f"def test_demo():\n    {body}\n", encoding="utf-8"
    )
    result = run_cli(
        tmp_path, "check", "--only", "tests", "--project", project.name,
        "--log-file", "check.log", "--test-timeout", "20",
    )
    journal = (tmp_path / "check.log").read_text(encoding="utf-8")
    assert "Запуск pytest" in journal
    assert "Traceback" not in result.stdout + result.stderr
    assert "AssertionError" not in result.stdout + result.stderr
    assert result.returncode == code, result.stderr
    assert message in result.stderr
    assert message in journal
    if body == "assert False":
        assert "AssertionError" in journal


def test_internal_error_is_logged_without_terminal_traceback(tmp_path):
    # Запускаем сценарий из корня проекта, чтобы он мог импортировать main.
    path = tmp_path / "check.log"
    result = subprocess.run(
        [sys.executable, "-m", "tests.cli_failure", "check", "--only", "tests",
         "--log-file", str(path)],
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
