"""Отправка архива на сервер по SFTP."""

from contextlib import contextmanager
import logging
from pathlib import Path, PurePosixPath
from threading import Event, Timer
from uuid import uuid4

import paramiko

from errors import ProjectToolError


class TransferError(ProjectToolError):
    """Ошибка подключения по SSH или передачи архива."""


# Проверяет локальный архив, адрес сервера, удалённый каталог, порт и таймаут до подключения.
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

    Returns:
        None, если все параметры допустимы.

    Raises:
        TransferError: Если хотя бы один параметр некорректен.
    """
    if not archive_path.is_absolute() or not archive_path.is_file():
        raise TransferError(f"Архив не найден: {archive_path}")
    if not host.strip() or not user.strip():
        raise TransferError("Не указан сервер или пользователь")
    if not remote_dir.is_absolute():
        raise TransferError(
            f"Удалённая папка должна быть абсолютной: {remote_dir}")
    if not 1 <= port <= 65535:
        raise TransferError(f"Некорректный порт: {port}")
    if timeout <= 0:
        raise TransferError("Таймаут SSH должен быть положительным")


# Создаёт SSH-соединение Paramiko по ключу с проверкой known_hosts и безопасной политикой доверия.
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
    if not key_path.is_absolute() or not known_hosts.is_absolute():
        raise TransferError("Нужны абсолютные пути к ключу и known_hosts")
    client = paramiko.SSHClient()
    connected = False
    try:
        try:
            client.load_host_keys(str(known_hosts))
        except (OSError, ValueError, paramiko.hostkeys.InvalidHostKey,
                paramiko.SSHException) as exc:
            raise TransferError(
                f"Не удалось прочитать known_hosts: {known_hosts}") from exc
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        client.connect(host, port=port, username=user,
                       key_filename=str(key_path), timeout=timeout,
                       banner_timeout=timeout, auth_timeout=timeout,
                       channel_timeout=timeout,
                       allow_agent=False, look_for_keys=False)
        connected = True
        return client
    except paramiko.PasswordRequiredException as exc:
        raise TransferError("Ключ SSH защищён парольной фразой") from exc
    except paramiko.BadHostKeyException as exc:
        raise TransferError(f"Ключ сервера {host} изменился") from exc
    except paramiko.AuthenticationException as exc:
        raise TransferError(f"Сервер {host} отклонил ключ SSH") from exc
    except (paramiko.SSHException, OSError, EOFError, ValueError) as exc:
        raise TransferError(
            f"Не удалось подключиться к {host}:{port}: {exc}") from exc
    finally:
        if not connected:
            _close_after_error(client)


# Пытается закрыть соединение после ошибки, не затирая исходное исключение вторичной ошибкой close.
def _close_after_error(connection):
    """Закрывает соединение, сохраняя исходную причину сбоя.

    Args:
        connection: Клиент SSH или SFTP.

    Returns:
        None после попытки закрытия.
    """
    try:
        connection.close()
    except Exception:
        logging.getLogger(__name__).debug(
            "Ошибка закрытия SSH/SFTP", exc_info=True)


@contextmanager
# Даёт with-интерфейс для гарантированного закрытия SSH/SFTP-соединения.
def _closing(connection):
    """Закрывает соединение даже при ошибке передачи или прерывании.

    Args:
        connection: Клиент SSH или SFTP.

    Yields:
        Соединение на время операции.
    """
    try:
        yield connection
    except BaseException:
        _close_after_error(connection)
        raise
    else:
        connection.close()


# Открывает SFTP-канал с отдельным таймаутом и закрывает клиент при зависании.
def _open_sftp(client, timeout):
    """Ограничивает ожидание ответа сервера при запуске SFTP.

    Args:
        client: Подключённый SSH-клиент.
        timeout: Максимальное ожидание в секундах.

    Returns:
        Открытый SFTP-клиент.

    Raises:
        TimeoutError: Сервер не завершил запуск SFTP вовремя.
    """
    # До возврата open_sftp() канал ещё недоступен для settimeout().
    expired = Event()

    # Прерывает зависшее открытие SFTP, устанавливая признак таймаута и закрывая SSH.
    def interrupt():
        """Прерывает ожидание ответа от подсистемы SFTP."""
        expired.set()
        _close_after_error(client)

    timer = Timer(timeout, interrupt)
    timer.start()
    try:
        sftp = client.open_sftp()
    except Exception as exc:
        if expired.is_set():
            raise TimeoutError("Истёк таймаут запуска SFTP") from exc
        raise
    finally:
        timer.cancel()
    if expired.is_set():
        _close_after_error(sftp)
        raise TimeoutError("Истёк таймаут запуска SFTP")
    return sftp


# Проверяет существование удалённого пути через SFTP stat.
def remote_exists(sftp: paramiko.SFTPClient, path: PurePosixPath) -> bool:
    """Проверяет, существует ли путь на сервере.

    Args:
        sftp: Открытая SFTP-сессия.
        path: Путь на сервере.

    Returns:
        True, если путь существует.
    """
    try:
        sftp.stat(str(path))
    except FileNotFoundError:
        return False
    return True


# Передаёт архив во временный .part-файл, проверяет загрузку и публикует его переименованием.
def upload(sftp: paramiko.SFTPClient, archive_path: Path,
           remote_dir: PurePosixPath) -> PurePosixPath:
    """Загружает архив под временным именем и переименовывает его.

    Args:
        sftp: Открытая SFTP-сессия.
        archive_path: Путь к локальному архиву.
        remote_dir: Существующая папка на сервере.

    Returns:
        Итоговый путь архива на сервере.

    Raises:
        TransferError: Папки нет на сервере или файл уже существует.
        OSError: Ошибка записи или несовпадение размера файла.
    """
    target = remote_dir / archive_path.name
    if not remote_exists(sftp, remote_dir):
        raise TransferError(f"Папка на сервере не найдена: {remote_dir}")
    if remote_exists(sftp, target):
        raise TransferError(f"Файл на сервере уже существует: {target}")
    temp = remote_dir / f".{archive_path.name}.{uuid4().hex}.part"
    try:
        # confirm=True сравнивает размер загруженного файла с локальным.
        sftp.put(str(archive_path), str(temp), confirm=True)
        sftp.rename(str(temp), str(target))
    except BaseException:
        try:
            sftp.remove(str(temp))
        except Exception:
            logging.getLogger(__name__).warning(
                "Не удалось удалить временный файл %s", temp)
        raise
    return target


# Выполняет полный цикл отправки: проверки, SSH, SFTP, загрузка и закрытие ресурсов.
def send_archive(archive_path: Path, *, host: str, user: str,
                 remote_dir: PurePosixPath, key_path: Path,
                 known_hosts: Path, port: int = 22,
                 timeout: int = 30) -> PurePosixPath:
    """Отправляет архив на сервер по SFTP.

    Args:
        archive_path: Абсолютный путь к локальному архиву.
        host: Адрес сервера.
        user: Имя пользователя на сервере.
        remote_dir: Абсолютная существующая папка на сервере.
        key_path: Путь к закрытому ключу без парольной фразы.
        known_hosts: Файл с доверенными ключами серверов.
        port: Порт SSH.
        timeout: Время ожидания сетевой операции в секундах.

    Returns:
        Путь к отправленному архиву на сервере.

    Raises:
        TransferError: Ошибка параметров, подключения или передачи.
    """
    check_arguments(archive_path, host, user, remote_dir, port, timeout)
    client = connect(host, user, port, key_path, known_hosts, timeout)
    try:
        with _closing(client):
            with _closing(_open_sftp(client, timeout)) as sftp:
                sftp.get_channel().settimeout(timeout)
                target = upload(sftp, archive_path, remote_dir)
    except (paramiko.SSHException, OSError, EOFError, ValueError) as exc:
        raise TransferError(f"Ошибка передачи архива: {exc}") from exc
    logging.getLogger(__name__).info("Архив отправлен: %s:%s", host, target)
    return target
