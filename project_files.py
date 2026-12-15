from collections.abc import Iterator
from fnmatch import fnmatchcase
import logging
from pathlib import Path
import stat


SKIP_DIRS = {
    ".git", ".venv", "venv", "__pycache__", ".pytest_cache",
    "node_modules", "logs", "artifacts",
}


def project_entries(
    project: Path,
    exclude_paths: tuple[Path, ...],
    patterns: tuple[str, ...] = (),
) -> Iterator[Path]:
    """Check the project
    :param project: root of artifact
    :param exclude_paths: absolute paths to drop
    :param patterns: Files to look for that should be dropped

    Yield paths to files that must be included

    raise ValueError: path doesn't exist OR a path is relative
    raise OSError: permission error likely
    """
    if not project.is_absolute() or not project.is_dir():
        raise ValueError(f"Please provide an absolute path to the root of your project instead of: {project}")

    excluded = set()
    for path in exclude_paths:
        if not path.is_absolute():
            raise ValueError("Please do not use relative paths")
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
            logging.getLogger(__name__).debug("Skipping symlink %s", path)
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

        # reverse sort gives alphabetic order
        if directory:
            pending.extend(sorted(path.iterdir(), reverse=True))


def _matches(name: str, relative: str, patterns: tuple[str, ...]) -> bool:
    """Check file against glob patterns

    :param name: folder name
    :param relative: path from root
    :param patterns: user-set glob patterns to drop

    Return true if any template matches
    """
    for mask in patterns:
        target = relative if "/" in mask else name
        if fnmatchcase(target, mask):
            return True
    return False
