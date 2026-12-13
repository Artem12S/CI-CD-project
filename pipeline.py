"""Выполнение отдельных шагов конвейера с журналированием."""

from collections.abc import Callable
import logging
from time import monotonic
from typing import Any

from errors import LogWriteError, ProjectToolError


def run_step(
    name: str,
    action: Callable[..., Any],
    *args: Any,
    **kwargs: Any,
) -> Any:
    """Выполняет шаг, записывает его исход и возвращает результат операции.

    Args:
        name: Название шага для сообщений в журнале.
        action: Вызываемая операция.
        *args: Позиционные аргументы операции.
        **kwargs: Именованные аргументы операции.

    Returns:
        Результат action без преобразований.

    Raises:
        LogWriteError: Отказ журнала передаётся без повторной записи ошибки.
        Exception: Исходное исключение операции после записи ошибки в журнал.
        KeyboardInterrupt: Прерывание пользователем после записи в журнал.
    """
    logger = logging.getLogger(__name__)
    logger.info("Запуск %s", name)
    # Разность показаний monotonic не зависит от перевода системных часов.
    start = monotonic()
    try:
        # Возвращаем результат операции, чтобы передать его следующему шагу.
        result = action(*args, **kwargs)
    except LogWriteError:
        # Попытка записать эту же ошибку снова обратится к сломанному файлу.
        raise
    except KeyboardInterrupt:
        logger.warning(
            "Проверка прервана пользователем на шаге %s через %.1f с",
            name, monotonic() - start,
        )
        raise
    except Exception as exc:
        if isinstance(exc, ProjectToolError):
            logger.error(
                "Шаг %s завершился ошибкой через %.1f с: %s",
                name, monotonic() - start, exc,
            )
        else:
            logger.debug("Ошибка шага %s через %.1f с",
                         name, monotonic() - start)
        raise
    logger.info("Шаг %s выполнен за %.1f с", name, monotonic() - start)
    return result
