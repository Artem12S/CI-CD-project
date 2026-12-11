"""Отправка архива на сервер по SFTP."""

import logging
from pathlib import Path, PurePosixPath

import paramiko

from errors import ProjectToolError


class TransferError(ProjectToolError):
    """Ошибка подключения по SSH или передачи архива."""


def check_arguments(archive_path: Path, host: str, user: str,
                    remote_dir: PurePosixPath, port: int,
                    timeout: int) -> None:
    """Проверяет параметры отправки до подключения к серверу.

    Args:
        archive_path: Абсолютный путь к локальному архиву.
        host: Адрес сервера.
        user: Имя пользователя на сервере.
        remote_dir: Абсолютная папка на сервере.
        port: Порт SSH.
        timeout: Время ожидания сетевой операции в секундах.

    Raises:
        TransferError: Если хотя бы один параметр некорректен.
    """
    if not archive_path.is_absolute() or not archive_path.is_file():
        raise TransferError(f"Архив не найден: {archive_path}")
    if not host or not user:
        raise TransferError("Не указан сервер или пользователь")
    if not remote_dir.is_absolute():
        raise TransferError(
            f"Удалённая папка должна быть абсолютной: {remote_dir}")
    if not 1 <= port <= 65535:
        raise TransferError(f"Некорректный порт: {port}")
    if timeout <= 0:
        raise TransferError("Таймаут SSH должен быть положительным")


def connect(host: str, user: str, port: int, key_path: Path,
            known_hosts: Path, timeout: int) -> paramiko.SSHClient:
    """Подключается к серверу по ключу с проверкой known_hosts.

    Args:
        host: Адрес сервера.
        user: Имя пользователя.
        port: Порт SSH.
        key_path: Путь к закрытому ключу без парольной фразы.
        known_hosts: Файл с доверенными ключами серверов.
        timeout: Время ожидания сетевой операции в секундах.

    Returns:
        Открытое SSH-соединение.

    Raises:
        TransferError: Не удалось прочитать known_hosts, ключ сервера
            неизвестен или изменён, ключ отклонён или сервер недоступен.
    """
    client = paramiko.SSHClient()
    try:
        client.load_host_keys(str(known_hosts))
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        client.connect(host, port=port, username=user,
                       key_filename=str(key_path), timeout=timeout,
                       banner_timeout=timeout, auth_timeout=timeout,
                       allow_agent=False, look_for_keys=False)
    except paramiko.PasswordRequiredException as exc:
        client.close()
        raise TransferError("Ключ SSH защищён парольной фразой") from exc
    except paramiko.BadHostKeyException as exc:
        client.close()
        raise TransferError(f"Ключ сервера {host} изменился") from exc
    except paramiko.AuthenticationException as exc:
        client.close()
        raise TransferError(f"Сервер {host} отклонил ключ SSH") from exc
    except (paramiko.SSHException, OSError) as exc:
        client.close()
        raise TransferError(
            f"Не удалось подключиться к {host}:{port}: {exc}") from exc
    return client
