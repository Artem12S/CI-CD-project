"""Сборка Docker-образа и проверка запуска контейнера."""

import json
import logging
from pathlib import Path
import subprocess
import time
from uuid import uuid4

from errors import ProjectToolError

STABLE_SECONDS = 10
COMMAND_TIMEOUT = 30


class DockerError(ProjectToolError):
    """Ошибка Docker CLI, сборки или запуска контейнера."""


def run_docker(args: list[str], timeout: int, cwd: Path | None = None) -> str:
    """Выполняет команду docker и возвращает её вывод.

    Args:
        args: Аргументы команды без слова docker.
        timeout: Время ожидания команды в секундах.
        cwd: Рабочий каталог команды.

    Returns:
        Стандартный вывод команды без пробелов по краям.

    Raises:
        DockerError: Docker не найден, истёк таймаут или команда
            завершилась с ненулевым кодом.
    """
    try:
        result = subprocess.run(["docker", *args], cwd=cwd, timeout=timeout,
                                capture_output=True, encoding="utf-8",
                                errors="replace")
    except FileNotFoundError as exc:
        raise DockerError("Docker CLI не найден") from exc
    except subprocess.TimeoutExpired as exc:
        raise DockerError(
            f"docker {args[0]}: истёк таймаут {timeout} с") from exc
    if result.returncode:
        logging.getLogger(__name__).debug(
            "Вывод docker %s:\n%s%s", args[0], result.stdout, result.stderr)
        raise DockerError(
            f"docker {args[0]} завершился с кодом {result.returncode}")
    return result.stdout.strip()


def check_arguments(project: Path, dockerfile: Path,
                    build_timeout: int, startup_timeout: int) -> None:
    """Проверяет пути и таймауты перед вызовом Docker.

    Args:
        project: Абсолютный путь к контексту сборки.
        dockerfile: Абсолютный путь к Dockerfile внутри project.
        build_timeout: Время на сборку в секундах.
        startup_timeout: Время на запуск контейнера в секундах.

    Raises:
        DockerError: Если хотя бы один аргумент некорректен.
    """
    if not project.is_absolute() or not dockerfile.is_absolute():
        raise DockerError("Пути проекта и Dockerfile должны быть абсолютными")
    if not dockerfile.is_file():
        raise DockerError(f"Dockerfile не найден: {dockerfile}")
    if not dockerfile.is_relative_to(project):
        raise DockerError(f"Dockerfile находится вне проекта: {dockerfile}")
    if build_timeout <= 0:
        raise DockerError("Таймаут сборки должен быть положительным")
    if startup_timeout < STABLE_SECONDS:
        raise DockerError(
            f"Таймаут запуска должен быть не меньше {STABLE_SECONDS} с")


def wait_container(name: str, startup_timeout: int) -> None:
    """Ждёт, пока контейнер станет healthy или проработает 10 секунд.

    Если в образе есть HEALTHCHECK, ожидается статус healthy. Иначе
    контейнер должен непрерывно работать STABLE_SECONDS секунд.

    Args:
        name: Имя запущенного контейнера.
        startup_timeout: Максимальное время ожидания в секундах.

    Raises:
        DockerError: Контейнер остановился, стал unhealthy или не успел
            запуститься за startup_timeout.
    """
    start = time.monotonic()
    while True:
        output = run_docker(["inspect", "--format", "{{json .State}}", name],
                            COMMAND_TIMEOUT)
        state = json.loads(output)
        elapsed = time.monotonic() - start
        if state["Status"] != "running":
            raise DockerError(
                f"Контейнер остановился с кодом {state['ExitCode']}")
        health = state.get("Health")
        if health is None and elapsed >= STABLE_SECONDS:
            return
        if health is not None and health["Status"] == "healthy":
            return
        if health is not None and health["Status"] == "unhealthy":
            raise DockerError("Контейнер получил статус unhealthy")
        if elapsed >= startup_timeout:
            raise DockerError(
                f"Контейнер не запустился за {startup_timeout} с")
        time.sleep(1)


def remove_resources(name: str, tag: str) -> list[str]:
    """Удаляет проверочный контейнер и образ.

    Args:
        name: Имя контейнера.
        tag: Тег образа.

    Returns:
        Сообщения о неудачных удалениях. Пустой список при успехе.
    """
    errors = []
    for args in (["rm", "--force", name], ["rmi", tag]):
        try:
            run_docker(args, COMMAND_TIMEOUT)
        except DockerError as exc:
            errors.append(str(exc))
    return errors


def check_docker(project: Path, dockerfile: Path, *,
                 build_timeout: int = 600, startup_timeout: int = 60) -> None:
    """Собирает образ, проверяет запуск контейнера и удаляет их.

    Args:
        project: Абсолютный путь к контексту сборки.
        dockerfile: Абсолютный путь к Dockerfile внутри project.
        build_timeout: Время на сборку в секундах.
        startup_timeout: Время на запуск контейнера в секундах.

    Raises:
        DockerError: Ошибка аргументов, Docker, сборки, запуска
            или очистки после успешной проверки.
    """
    check_arguments(project, dockerfile, build_timeout, startup_timeout)
    run_docker(["version"], COMMAND_TIMEOUT)
    run_id = uuid4().hex[:12]
    tag = f"ci-check:{run_id}"
    name = f"ci-check-{run_id}"
    logger = logging.getLogger(__name__)
    try:
        run_docker(["build", "--file", str(dockerfile), "--tag", tag, "."],
                   build_timeout, cwd=project)
        logger.info("Образ собран: %s", tag)
        run_docker(["run", "--detach", "--name", name, tag], COMMAND_TIMEOUT)
        wait_container(name, startup_timeout)
    except BaseException:
        # Ошибка очистки не должна заменить исходную причину сбоя.
        for message in remove_resources(name, tag):
            logger.warning("Очистка Docker: %s", message)
        raise
    errors = remove_resources(name, tag)
    if errors:
        raise DockerError("Не удалось удалить ресурсы: " + "; ".join(errors))
    logger.info("Контейнер %s запущен успешно и удалён", name)
