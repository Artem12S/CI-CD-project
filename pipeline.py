"""Порядок проверок, сборки и доставки проекта."""

from argparse import Namespace
import logging
from pathlib import Path
from time import monotonic

from errors import ProjectToolError
from log import log_failed
from pytest_runner import run_tests

logger = logging.getLogger(__name__)


def run_step(name: str, action, *args, **kwargs):
    """Выполняет шаг, записывает его исход и возвращает результат операции.

    Args:
        name: Название шага для сообщений в журнале.
        action: Вызываемая операция.
        *args: Позиционные аргументы операции.
        **kwargs: Именованные аргументы операции.

    Returns:
        Результат action без преобразований.

    Raises:
        Exception: Исходное исключение операции после записи ошибки в журнал.
        KeyboardInterrupt: Прерывание пользователем после записи в журнал.
    """
    logger.info("Запуск %s", name)
    if log_failed():
        raise ProjectToolError("Журнал недоступен")
    # Разность показаний monotonic не зависит от перевода системных часов.
    start = monotonic()
    try:
        result = action(*args, **kwargs)
    except KeyboardInterrupt:
        logger.warning(
            "Выполнение прервано пользователем на шаге %s через %.1f с",
            name, monotonic() - start,
        )
        raise
    except ProjectToolError as exc:
        logger.error("Ошибка шага %s через %.1f с: %s",
                     name, monotonic() - start, exc)
        raise
    except Exception:
        # Подробности неожиданной ошибки запишет main вместе с traceback.
        logger.debug("Ошибка шага %s через %.1f с", name, monotonic() - start)
        raise
    logger.info("Шаг %s выполнен за %.1f с", name, monotonic() - start)
    return result


def run_pipeline(args: Namespace, log_path: Path) -> None:
    """Выполняет выбранные шаги по порядку до первой ошибки.

    Args:
        args: Проверенные параметры из parse_arguments.
        log_path: Абсолютный путь журнала текущего запуска.

    Returns:
        None после последнего шага. Пути результатов выводятся в журнал.

    Raises:
        ProjectToolError: Ошибка одного из исполнителей.
        ImportError: Отсутствует нужный модуль или его зависимость.
        KeyboardInterrupt: Пользователь прервал сценарий.
    """
    command = args.command
    if command == "check" and args.only:
        command = args.only
    project = args.project
    # В обычном режиме подробности шагов остаются в файле журнала.
    if args.verbose:
        details = logger.info
    else:
        details = logger.debug

    # Импортируем только нужные модули, чтобы шаги работали независимо.
    if command in ("config", "check", "deploy"):
        from validators import validate_configs

        details("Поиск конфигураций: *.json, *.yaml, *.yml")
        excluded = (log_path,)
        if command == "deploy":
            excluded = (log_path, args.output)
        count = run_step("JSON/YAML", validate_configs, project,
                         exclude_paths=excluded)
        level = logging.INFO if command == "config" else logging.DEBUG
        logger.log(level, "Проверено файлов JSON/YAML: %d", count)

    if command in ("env", "check", "package", "deploy"):
        from validators import validate_env

        details("Файл окружения: %s", args.env_file)
        key = run_step(".env", validate_env, project, args.env_file)

    if command in ("tests", "check", "deploy"):
        details("Интерпретатор: %s", args.python)
        details("Таймаут pytest: %d с", args.test_timeout)
        run_step("pytest", run_tests, project, args.python, args.test_timeout)
        logger.info("Тесты прошли")

    if command in ("build", "deploy"):
        from docker_ops import check_docker

        details("Dockerfile: %s", args.dockerfile)
        details("Таймауты Docker: сборка %d с, запуск %d с",
                args.build_timeout, args.startup_timeout)
        run_step("Docker", check_docker, project, args.dockerfile,
                 build_timeout=args.build_timeout,
                 startup_timeout=args.startup_timeout)

    if command in ("package", "deploy"):
        from archive import create_archive

        # Исключаем и файлы с нестандартными именами.
        archive = run_step("tar.gz", create_archive, project, args.output,
                           exclude_paths=(key, args.env_file, log_path),
                           exclude_patterns=tuple(args.exclude))
        logger.info("Архив: %s", archive)

    if command == "deploy":
        from ssh_transfer import send_archive

        details("Сервер: %s, порт %d", args.host, args.port)
        remote = run_step("SSH", send_archive, archive, key_path=key,
                          host=args.host, user=args.user, port=args.port,
                          remote_dir=args.remote_dir, timeout=args.ssh_timeout,
                          known_hosts=args.known_hosts)
        logger.info("Проверено файлов JSON/YAML: %d. Архив на сервере: %s",
                    count, remote)
    elif command == "check":
        logger.info("Все проверки пройдены. Файлов JSON/YAML: %d", count)
