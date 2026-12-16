# CI-DI-Project
# Copyright 2026 team-orangeBlue. All rights reserved.
# Copyright 2026 CI-DI contributors. All rights reserved.
"""Создание архивов проекта с поддержкой исходных форматов file_handlers."""

import logging
import os
from pathlib import Path
import tarfile
from tempfile import NamedTemporaryFile
import zipfile

from errors import ProjectToolError
from project_files import project_entries


logger = logging.getLogger(__name__)


class ArchiveError(ProjectToolError):
    """Ошибка подготовки, записи или публикации архива."""


# Начало адаптации списков исключений из file_handlers, коммит bd8635f.
DEFAULT_PATTERNS = (
    "id_rsa", "id_dsa", "id_ed25519", "id_ecdsa", ".env",
    "*.key", "*.pem", "*.log", ".git", ".ci-archive-*.part",
)
# Конец адаптации.


def _archive_entries(project, excluded_paths, patterns):
    """Отбирает каталоги и файлы до их добавления в архив.

    Args:
        project: Абсолютный путь проекта.
        excluded_paths: Точные исключения, в том числе временный файл.
        patterns: Дополнительные шаблоны пользователя.

    Yields:
        Пары из пути на диске и относительного имени в архиве.
    """
    masks = DEFAULT_PATTERNS + patterns
    for path in project_entries(project, excluded_paths, masks):
        relative = path.relative_to(project)
        if any(part.startswith(".env.") and part != ".env.example"
               for part in relative.parts):
            continue
        yield path, relative.as_posix()


def _write_tar(stream, mode, entries):
    """Записывает tar с выбранным способом сжатия.

    Args:
        stream: Открытый двоичный поток.
        mode: Режим записи tarfile.
        entries: Пары путей и относительных имён архива.

    Returns:
        None после закрытия tar.

    Raises:
        tarfile.TarError: Ошибка формирования tar.
        OSError: Ошибка доступа к данным.
    """
    # Для gzip используем постоянное имя вместо случайного имени .part.
    filename = "artifact.tar" if mode == "w:gz" else None
    with tarfile.open(name=filename, fileobj=stream, mode=mode) as archive:
        for path, name in entries:
            # При рекурсии tarfile заново добавил бы исключённые файлы.
            archive.add(path, arcname=name, recursive=False)


def _write_archive(stream, archive_format, entries):
    """Выбирает способ упаковки, общий для обоих интерфейсов.

    Args:
        stream: Открытый временный файл.
        archive_format: Короткое имя формата из исходного архиватора.
        entries: Пары путей и имён для упаковки.

    Returns:
        None после записи архива в поток.

    Raises:
        ImportError: Недоступен модуль сжатия.
        tarfile.TarError: Ошибка формирования tar.
        OSError: Ошибка чтения или записи.
    """
    match archive_format:
        case "gz" | "xz" | "bz2" | "zst":
            _write_tar(stream, "w:" + archive_format, entries)
        case "zip":
            with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
                for path, name in entries:
                    archive.write(path, name)
        case "lz4":
            import lz4.frame

            with lz4.frame.open(stream, "wb") as compressed:
                _write_tar(compressed, "w|", entries)
        case _:
            logger.warning("Неизвестный формат %s, выбран gzip",
                           archive_format)
            _write_tar(stream, "w:gz", entries)


def create_archive(
    artifactInput: Path,
    artifactOutput: Path,
    archiveFormat: str = "gz",
    excludedPaths: tuple[Path, ...] = (),
    excludedFilesByPattern: tuple[str, ...] = (),
) -> Path:
    """Создаёт архив, сохраняя исходные имена параметров file_handlers.

    Args:
        artifactInput: Абсолютный путь каталога проекта.
        artifactOutput: Абсолютный путь нового файла.
        archiveFormat: gz, xz, bz2, zip, lz4 или zst. Для других имён — gz.
        excludedPaths: Абсолютные пути исключений.
        excludedFilesByPattern: Шаблоны fnmatchcase для имён и путей.

    Returns:
        Путь опубликованного архива.

    Raises:
        ArchiveError: Неверный параметр, ошибка обхода или записи, занятое имя.
    """
    if not artifactOutput.is_absolute():
        raise ArchiveError("Требуется абсолютный путь архива")
    if not artifactInput.is_absolute() or not artifactInput.is_dir():
        raise ArchiveError("Нужен абсолютный путь к каталогу проекта")
    if artifactOutput.exists(follow_symlinks=False):
        raise ArchiveError(f"Файл уже существует: {artifactOutput}")

    logger.info("Подготовка архива %s", artifactOutput)
    try:
        artifactOutput.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            dir=artifactOutput.parent, prefix=".ci-archive-", suffix=".part"
        ) as temp:
            excluded = excludedPaths + (artifactOutput, Path(temp.name))
            entries = _archive_entries(
                artifactInput, excluded, excludedFilesByPattern
            )
            _write_archive(temp, archiveFormat, entries)
            temp.flush()
            # link создаёт итоговое имя только для уже записанного файла.
            # Если имя занято другим процессом, его файл останется цел.
            os.link(temp.name, artifactOutput)
    except FileExistsError as exc:
        raise ArchiveError(f"Путь уже занят: {exc.filename}") from exc
    except (OSError, ValueError, tarfile.TarError, zipfile.LargeZipFile,
            RuntimeError, ImportError) as exc:
        raise ArchiveError(
            f"Не удалось создать архив {artifactOutput}: {exc}"
        ) from exc
    logger.info("Архив готов: %s", artifactOutput)
    return artifactOutput
