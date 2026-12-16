"""Обход проекта для проверки конфигураций и создания архива."""

from collections.abc import Iterator
from fnmatch import fnmatchcase
import logging
from pathlib import Path
import stat


# Начало адаптации списка из file_handlers, коммит bd8635f.
SKIP_DIRS = {
    ".git", ".venv", "venv", "__pycache__", ".pytest_cache",
    "node_modules", "logs", "artifacts",
}
# Конец адаптации.


def project_entries(
    project: Path,
    exclude_paths: tuple[Path, ...],
    patterns: tuple[str, ...] = (),
) -> Iterator[Path]:
    """Обходит проект без перехода по ссылкам на файлы и каталоги.

    Args:
        project: Абсолютный путь корня проекта.
        exclude_paths: Абсолютные пути к файлам или целым каталогам.
        patterns: Шаблоны для имени или относительного пути с разделителем /.

    Yields:
        Пути к обычным файлам и каталогам, кроме корня и исключений.

    Raises:
        ValueError: Передан относительный путь или отсутствует каталог.
        OSError: Не удалось получить сведения о файле или открыть каталог.
    """
    if not project.is_absolute() or not project.is_dir():
        raise ValueError(f"Нужен абсолютный путь к каталогу: {project}")

    # У жёстких ссылок на один файл совпадают устройство и inode.
    excluded = set()
    for path in exclude_paths:
        if not path.is_absolute():
            raise ValueError("Пути исключений должны быть абсолютными")
        try:
            info = path.stat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        excluded.add((info.st_dev, info.st_ino))

    pending = [project]
    while pending:
        path = pending.pop()
        info = path.stat() if path == project else path.lstat()
        if stat.S_ISLNK(info.st_mode):
            logging.getLogger(__name__).debug("Пропуск ссылки %s", path)
            continue
        if (info.st_dev, info.st_ino) in excluded:
            continue

        directory = stat.S_ISDIR(info.st_mode)
        if path != project:
            if directory and path.name in SKIP_DIRS:
                continue
            if not directory and not stat.S_ISREG(info.st_mode):
                continue
            relative = path.relative_to(project).as_posix()
            if _matches(path.name, relative, patterns):
                continue
            yield path

        # Стек извлекает последнего потомка первым.
        if directory:
            pending.extend(sorted(path.iterdir(), reverse=True))


def _matches(name: str, relative: str, patterns: tuple[str, ...]) -> bool:
    """Сравнивает имя или путь с шаблонами без изменения регистра.

    Args:
        name: Имя файла или каталога.
        relative: Путь от корня проекта с разделителем /.
        patterns: Исключения пользователя.

    Returns:
        True при совпадении хотя бы одного шаблона.
    """
    for mask in patterns:
        target = relative if "/" in mask else name
        if fnmatchcase(target, mask):
            return True
    return False
