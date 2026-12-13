import os
from pathlib import Path
import subprocess
import sys

import pytest


MAIN = Path(__file__).resolve().parents[1] / "main.py"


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
        (project / "test_demo.py").write_text(
            f"def test_demo():\n    {body}\n", encoding="utf-8"
        )

    result = subprocess.run(
        [sys.executable, str(MAIN), "check", "--only", "tests",
         "--project", project.name,
         "--python", os.path.relpath(sys.executable, tmp_path),
         "--test-timeout", str(timeout), "--log-file", "logs/check.log"],
        cwd=tmp_path, capture_output=True, text=True, timeout=30,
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
    (tmp_path / "test_demo.py").write_text(
        f"def test_demo():\n    {body}\n", encoding="utf-8"
    )
    result = subprocess.run(
        [sys.executable, str(MAIN), "check", "--only", "tests", flag,
         "--log-file", "check.log", "--test-timeout", "20"],
        cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )
    output = result.stdout + result.stderr
    journal = (tmp_path / "check.log").read_text(encoding="utf-8")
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
    script = (
        "import sys; from unittest.mock import patch; import main; "
        "sys.argv = ['main.py', 'check', '--only', 'tests', "
        "'--log-file', sys.argv[1], *sys.argv[2:]]; "
        "patch('main.run_tests', side_effect=RuntimeError('internal failure'))"
        ".start(); sys.exit(main.main())"
    )
    path = tmp_path / "check.log"
    result = subprocess.run(
        [sys.executable, "-c", script, str(path), *flags],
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


@pytest.mark.parametrize("stage", [
    "startup", "operation", "reporting", "completion", "traceback",
])
def test_cli_stops_on_file_write_failure(tmp_path, stage):
    # Отдельный процесс изолирует сбои записи от журнала самого pytest.
    script = """
import logging
from pathlib import Path
import sys
from unittest.mock import patch

import main
from log import StrictFileHandler
from pytest_runner import CheckError

stage, folder = sys.argv[1:]
folder = Path(folder)
original_configure = main.configure_log
failures = 0
trigger = {
    "startup": "Журнал:",
    "operation": "Событие шага",
    "reporting": "завершился ошибкой",
    "completion": "Тесты прошли",
    "traceback": "Непредвиденная ошибка",
}[stage]

def configure(path, **kwargs):
    result = original_configure(path, **kwargs)
    handler = next(h for h in logging.getLogger().handlers
                   if isinstance(h, StrictFileHandler))
    original_write = handler.stream.write
    def write(text):
        global failures
        if failures or trigger in text:
            failures += 1
            raise OSError("disk full")
        return original_write(text)
    patch.object(handler.stream, "write", side_effect=write).start()
    return result

def action(*args):
    (folder / "started").touch()
    if stage == "traceback":
        raise RuntimeError("internal failure")
    if stage == "reporting":
        raise CheckError("Ошибка проверки")
    logging.getLogger("operation").info("Событие шага")
    (folder / "completed").touch()

sys.argv = ["main.py", "check", "--only", "tests",
            "--log-file", str(folder / "check.log")]
with patch.object(main, "configure_log", configure):
    with patch.object(main, "run_tests", action):
        code = main.main()
print(f"write failures={failures}")
sys.exit(code)
"""
    result = subprocess.run(
        [sys.executable, "-c", script, stage, str(tmp_path)],
        cwd=MAIN.parent, capture_output=True, text=True, timeout=20,
    )

    assert result.returncode == 1, result.stderr
    assert "Не удалось записать журнал" in result.stderr
    assert str(tmp_path / "check.log") in result.stderr
    assert "disk full" in result.stderr
    assert "Traceback" not in result.stderr + result.stdout
    assert "Тесты прошли" not in result.stderr
    assert result.stdout.strip() == "write failures=1"
    assert (tmp_path / "started").exists() == (stage != "startup")
    assert (tmp_path / "completed").exists() == (stage == "completion")
    if stage == "traceback":
        assert "Сохранить подробности не удалось" in result.stderr
        assert "internal failure" not in result.stderr
