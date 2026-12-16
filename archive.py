"""Интерфейс упаковки исходников для команд package и deploy."""

from pathlib import Path

from create_archive import ArchiveError, create_archive as pack


def create_archive(
    project: Path,
    output: Path,
    *,
    exclude_paths: tuple[Path, ...] = (),
    exclude_patterns: tuple[str, ...] = (),
) -> Path:
    """Создаёт архив .tar.gz без перезаписи предыдущих сборок.

    Args:
        project: Абсолютный путь корня проекта.
        output: Абсолютное имя нового файла с расширением .tar.gz.
        exclude_paths: Пути ключа, .env, журнала и других исключений.
        exclude_patterns: Шаблоны для имён или относительных путей.

    Returns:
        Путь созданного архива.

    Raises:
        ArchiveError: Ошибка пути, расширения, обхода или упаковки.
    """
    if not output.name.endswith(".tar.gz"):
        raise ArchiveError("Для доставки нужен архив .tar.gz")
    return pack(project, output, "gz", exclude_paths, exclude_patterns)
