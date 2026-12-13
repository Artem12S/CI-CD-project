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


@pytest.mark.parametrize(("body", "timeout", "exit_code", "message"), [
    ("assert True", 20, 0, "Тесты прошли"),
    ("assert False", 20, 1, "Один или несколько тестов не прошли"),
    (None, 20, 1, "Тесты не найдены"),
    ("import time\n    time.sleep(30)", 1, 1, "Истёк таймаут"),
])
def test_check_target_project(tmp_path, body, timeout, exit_code, message):
    # Пробел в пути помогает обнаружить ошибочное разбиение аргументов.
    project = tmp_path / "web app"
    project.mkdir()
    if body is not None:
        write_test(project, body)

    result = run_check(
        tmp_path, "--project", project.name,
        "--python", os.path.relpath(sys.executable, tmp_path),
        "--test-timeout", str(timeout),
    )

    assert result.returncode == exit_code, result.stderr
    assert message in result.stderr
    journal = (tmp_path / "logs/check.log").read_text(encoding="utf-8")
    assert "Запуск pytest" in journal
    assert message in journal
    assert "Traceback" not in result.stdout + result.stderr
    assert "AssertionError" not in result.stdout + result.stderr
    if body == "assert False":
        assert "AssertionError" in journal


@pytest.mark.parametrize(("flag", "fails"), [
    ("--verbose", False), ("-v", True), ("-q", False), ("--quiet", True),
])
def test_output_modes(tmp_path, flag, fails):
    body = "raise RuntimeError('details-only')" if fails else "assert True"
    write_test(tmp_path, body)
    result = run_check(tmp_path, flag, "--test-timeout", "20")
    output = result.stdout + result.stderr
    journal = (tmp_path / "logs/check.log").read_text(encoding="utf-8")
    assert result.returncode == (1 if fails else 0)
    assert "Запуск pytest" in journal
    assert "details-only" not in output
    if fails:
        assert "Один или несколько тестов не прошли" in output
        assert "details-only" in journal
    if flag in ("-q", "--quiet"):
        assert "Запуск pytest" not in output
        if not fails:
            assert output == ""
    else:
        assert f"Интерпретатор: {sys.executable}" in output
        assert "Таймаут pytest: 20 с" in output


@pytest.mark.parametrize("flags", [[], ["--verbose"]])
def test_internal_error_is_logged_without_terminal_traceback(tmp_path, flags):
    # Подменяем run_tests внутри дочернего процесса, где выполняется CLI.
    script = """
import sys
from unittest.mock import patch
import main

with patch("main.run_tests", side_effect=RuntimeError("internal failure")):
    sys.exit(main.main())
"""
    path = tmp_path / "check.log"
    result = subprocess.run(
        [sys.executable, "-c", script, "check", "--only", "tests",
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
