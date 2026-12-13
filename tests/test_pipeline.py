import logging
from pathlib import Path
from unittest.mock import Mock

import pytest

from errors import ProjectToolError
import pipeline
from pytest_runner import CheckError


@pytest.fixture
def fixed_clock(monkeypatch):
    # Начало и конец шага всегда разделяют 2,5 секунды без реального ожидания.
    clock = Mock(side_effect=[10, 12.5])
    monkeypatch.setattr(pipeline, "monotonic", clock)


def test_step_returns_result_and_forwards_arguments(caplog, fixed_clock):
    result = Path("release.tar.gz")
    calls = []

    def archive(project, *, output):
        calls.append(project)
        return output

    with caplog.at_level(logging.INFO):
        actual = pipeline.run_step(
            "Архивирование", archive, Path("project"), output=result
        )

    assert actual is result
    assert calls == [Path("project")]
    assert caplog.messages == [
        "Запуск Архивирование",
        "Шаг Архивирование выполнен за 2.5 с",
    ]


@pytest.mark.parametrize(("error", "level", "message"), [
    (ProjectToolError("Ошибка конфигурации"), logging.ERROR,
     "Ошибка конфигурации"),
    (CheckError("Тесты не найдены"), logging.ERROR, "Тесты не найдены"),
    (ValueError("Неожиданная ошибка"), logging.DEBUG, "Ошибка шага"),
    (KeyboardInterrupt(), logging.WARNING, "прервана пользователем"),
])
def test_failed_step_preserves_exception_and_stops_sequence(
    error, level, message, caplog, fixed_clock,
):
    calls = []

    def fail():
        calls.append("Проверка")
        raise error

    def send():
        calls.append("Отправка")

    caplog.set_level(logging.DEBUG)
    with pytest.raises(type(error)) as raised:
        pipeline.run_step("Проверка", fail)
        pipeline.run_step("Отправка", send)

    # Повторный raise должен передать тот же объект исключения.
    assert raised.value is error
    assert calls == ["Проверка"]
    start, failure = caplog.records
    assert start.message == "Запуск Проверка"
    assert failure.levelno == level
    assert message in failure.message
    assert "2.5 с" in failure.message
