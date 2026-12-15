import logging
from pathlib import Path

import pytest

from log import clean_output, configure_log


@pytest.fixture
def root_logger(monkeypatch):
    root = logging.getLogger()
    level = root.level
    # force=True закрывает прежние обработчики, в том числе обработчики pytest.
    monkeypatch.setattr(root, "handlers", [])
    previous_setting = logging.raiseExceptions
    yield root

    # После теста закрываем файлы и возвращаем настройки pytest.
    for handler in root.handlers:
        handler.close()
    root.setLevel(level)
    logging.raiseExceptions = previous_setting


def test_reconfigure_writes_each_message_once(tmp_path, root_logger, capsys):
    path = tmp_path / "nested" / "check.log"
    configure_log(path)
    root_logger.info("Начало проверки")
    assert configure_log(path) == path
    root_logger.warning("Результат проверки")

    for output in (path.read_text(encoding="utf-8"), capsys.readouterr().err):
        assert output.count("Начало проверки") == 1
        assert output.count("Результат проверки") == 1


def test_default_creates_new_log_per_run(tmp_path, monkeypatch, root_logger):
    monkeypatch.chdir(tmp_path)
    first = configure_log()
    second = configure_log()
    assert first != second
    assert first.parent == second.parent == Path("logs")
    assert first.is_file() and second.is_file()


def test_invalid_log_directory(tmp_path):
    file = tmp_path / "ordinary-file"
    file.touch()
    with pytest.raises(OSError):
        configure_log(file / "check.log")


def test_traceback_is_written_only_to_file(tmp_path, root_logger, capsys):
    path = configure_log(tmp_path / "check.log")
    try:
        raise ValueError("диагностика")
    except ValueError:
        root_logger.debug("Подробности сбоя", exc_info=True)
    root_logger.error("Проверка остановлена")

    output = capsys.readouterr().err
    assert output == "Проверка остановлена\n"
    journal = path.read_text(encoding="utf-8")
    assert "Traceback" in journal
    assert "ValueError: диагностика" in journal


def test_quiet_preserves_log_and_warnings(tmp_path, root_logger, capsys):
    path = configure_log(tmp_path / "check.log", quiet=True)
    root_logger.debug("Диагностика")
    root_logger.info("Начало")
    root_logger.warning("Предупреждение")
    root_logger.error("Ошибка")

    assert capsys.readouterr().err.splitlines() == ["Предупреждение", "Ошибка"]
    journal = path.read_text(encoding="utf-8")
    for message in ("Диагностика", "Начало", "Предупреждение", "Ошибка"):
        assert message in journal


def test_clean_output_keeps_diagnostics():
    assert clean_output(None) == ""
    assert clean_output("AssertionError") == "AssertionError"
    assert clean_output(b"test\xff") == "test�"


@pytest.mark.parametrize("text", [
    "PASSWORD=sample",
    "Authorization: Bearer sample",
    "SSH_KEY_PATH = sample",
    '{"api_key": "sample"}',
    "-----BEGIN OPENSSH PRIVATE KEY-----\nsample",
    "-----BEGIN PRIVATE KEY-----\nsample\n-----END PRIVATE KEY-----",
])
def test_clean_output_hides_secret(text):
    assert "sample" not in clean_output(text)
