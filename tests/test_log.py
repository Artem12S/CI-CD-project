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
    first = configure_log(tmp_path / "nested" / "first.log")
    root_logger.info("Начало проверки")
    second = configure_log(tmp_path / "second.log")
    root_logger.warning("Результат проверки")

    assert capsys.readouterr().err.splitlines() == [
        "Начало проверки", "Результат проверки"
    ]
    for path, message in [(first, "Начало проверки"),
                          (second, "Результат проверки")]:
        line, = path.read_text(encoding="utf-8").splitlines()
        assert line.endswith(message)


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


@pytest.mark.parametrize("name", ["paramiko", "paramiko.transport"])
def test_ssh_traceback_goes_to_file_only(tmp_path, root_logger, capsys, name):
    log = configure_log(tmp_path / "report")
    logging.getLogger(name).error("Traceback (most recent call last):")
    root_logger.error("Ошибка шага SSH")
    assert capsys.readouterr().err == "Ошибка шага SSH\n"
    assert "Traceback" in log.read_text(encoding="utf-8")


@pytest.mark.parametrize("data", [b"", b"private", b"CI-CD project", b"\xff"])
def test_existing_file_is_preserved(tmp_path, root_logger, data):
    path = tmp_path / "existing.log"
    path.write_bytes(data)
    with pytest.raises(FileExistsError):
        configure_log(path)
    assert path.read_bytes() == data


@pytest.mark.parametrize("link", ["symlink", "hardlink"])
def test_existing_link_is_rejected(tmp_path, root_logger, link):
    journal = configure_log(tmp_path / "journal")
    root_logger.info("Запись")
    before = journal.read_bytes()
    alias = tmp_path / "alias"
    if link == "symlink":
        alias.symlink_to(journal)
    else:
        alias.hardlink_to(journal)
    with pytest.raises(FileExistsError):
        configure_log(alias)
    assert journal.read_bytes() == before


def test_dangling_link_cannot_create_log(tmp_path, root_logger):
    alias = tmp_path / "alias"
    target = tmp_path / "missing"
    alias.symlink_to(target)
    with pytest.raises(FileExistsError):
        configure_log(alias)
    assert not target.exists()


def test_disk_failure_stops_next_step(tmp_path, root_logger, capsys):
    from unittest.mock import Mock, patch
    from errors import ProjectToolError
    from pipeline import run_step

    configure_log(tmp_path / "test.log")
    handler = root_logger.handlers[0]
    action = Mock()
    with patch.object(handler.stream, "write", side_effect=OSError("full")):
        with pytest.raises(ProjectToolError, match="Журнал"):
            run_step("Docker", action)
        root_logger.warning("Предупреждение")
    action.assert_not_called()
    terminal = capsys.readouterr().err
    assert terminal.count("Сбой записи журнала") == 1
    assert "Предупреждение" in terminal
    assert "Traceback" not in terminal
