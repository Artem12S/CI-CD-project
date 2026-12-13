import logging
from pathlib import Path

import pytest

from errors import LogWriteError
from log import StrictFileHandler, configure_log


@pytest.fixture
def root_logger(monkeypatch):
    root = logging.getLogger()
    level = root.level
    # force=True закрывает прежние обработчики, в том числе обработчики pytest.
    monkeypatch.setattr(root, "handlers", [])
    monkeypatch.setattr(logging, "raiseExceptions", logging.raiseExceptions)
    try:
        yield root
    finally:
        for handler in root.handlers:
            handler.close()
        root.setLevel(level)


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


@pytest.mark.parametrize("method", ["write", "flush"])
def test_log_failure_raises_custom_error(
    tmp_path, root_logger, monkeypatch, capsys, method,
):
    path = configure_log(tmp_path / "check.log")
    handler = next(
        h for h in root_logger.handlers if isinstance(h, StrictFileHandler)
    )
    cause = OSError("disk full")

    def fail(*args):
        raise cause

    # Восстанавливаем flush до закрытия обработчика в фикстуре.
    with monkeypatch.context() as patch:
        patch.setattr(handler.stream, method, fail)
        with pytest.raises(
            LogWriteError, match="Не удалось записать журнал",
        ) as error:
            root_logger.info("Сообщение")

    assert error.value.__cause__ is cause
    assert str(path) in str(error.value)
    assert "disk full" in str(error.value)
    assert "Traceback" not in capsys.readouterr().err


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
