"""Проверка синтаксиса JSON/YAML и настроек доставки."""

import json
import logging
from pathlib import Path
import re

import yaml

from errors import ProjectToolError
from project_files import project_entries


class ValidationError(ProjectToolError):
    """Ошибка конфигурации, файла окружения или доступа к ключу."""


def _invalid_constant(value: str) -> None:
    """Запрещает расширения JSON, которые json.loads принимает по умолчанию.

    Args:
        value: NaN, Infinity или -Infinity.

    Raises:
        ValidationError: Значение не предусмотрено форматом JSON.
    """
    raise ValidationError(f"недопустимая константа {value}")


def _check_config(path: Path) -> None:
    """Читает и проверяет один файл без вывода его содержимого.

    Args:
        path: Путь к конфигурации JSON или YAML.

    Returns:
        None после проверки содержимого файла.

    Raises:
        ValidationError: Ошибка чтения, кодировки или формата файла.
    """
    try:
        text = path.read_text(encoding="utf-8")
        if path.suffix.lower() == ".json":
            json.loads(text, parse_constant=_invalid_constant)
        else:
            # Загрузчик возвращает генератор. Ошибка возможна и в конце файла.
            for _ in yaml.safe_load_all(text):
                pass
    except json.JSONDecodeError as exc:
        raise ValidationError(
            f"Ошибка JSON в {path}, строка {exc.lineno}, столбец {exc.colno}"
        ) from exc
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        message = f"Ошибка YAML в {path}"
        if mark is not None:
            message += f", строка {mark.line + 1}, столбец {mark.column + 1}"
        raise ValidationError(message) from exc
    except ValidationError as exc:
        raise ValidationError(f"Ошибка JSON в {path}: {exc}") from exc
    except (OSError, UnicodeError) as exc:
        raise ValidationError(f"Не удалось прочитать {path} в UTF-8") from exc
    # Явные теги YAML могут вызвать ошибку преобразования внутри PyYAML.
    except (ValueError, OverflowError, RecursionError, LookupError,
            AttributeError) as exc:
        raise ValidationError(f"Ошибка разбора конфигурации {path}") from exc


def validate_configs(
    project: Path,
    *,
    exclude_paths: tuple[Path, ...] = (),
) -> int:
    """Проверяет все файлы JSON и все документы YAML проекта.

    Args:
        project: Абсолютный путь корневого каталога.
        exclude_paths: Абсолютные пути исключаемых файлов и каталогов.

    Returns:
        Количество проверенных файлов, включая ноль для пустого проекта.

    Raises:
        ValidationError: Ошибка пути, обхода, чтения или синтаксиса.
    """
    count = 0
    try:
        for path in project_entries(project, exclude_paths):
            if path.suffix.lower() not in (".json", ".yaml", ".yml"):
                continue
            if path.is_file():
                _check_config(path)
                count += 1
    except (OSError, ValueError) as exc:
        raise ValidationError(f"Ошибка обхода {project}: {exc}") from exc
    return count


def _read_env(env_file: Path) -> dict[str, str]:
    """Извлекает два параметра без подстановки переменных процесса.

    Args:
        env_file: Проверяемый файл окружения.

    Returns:
        Словарь значений DEBUG и SSH_KEY_PATH.

    Raises:
        ValidationError: Ошибка чтения, синтаксиса или повторное объявление.
    """
    if not env_file.is_absolute() or not env_file.is_file():
        raise ValidationError("Нужен абсолютный путь к файлу .env")
    try:
        lines = env_file.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        raise ValidationError("Не удалось прочитать .env в UTF-8") from exc

    values = {}
    for number, line in enumerate(lines, start=1):
        name, separator, value = line.partition("=")
        name = name.strip()
        # В ТЗ флаг записан как Debug, в интерфейсе команды как DEBUG.
        if name == "Debug":
            name = "DEBUG"
        if name not in ("DEBUG", "SSH_KEY_PATH"):
            continue
        if name in values:
            raise ValidationError(f"Повтор {name} в .env, строка {number}")
        if not separator:
            raise ValidationError(f"Нужен знак = для {name}, строка {number}")

        # В кавычках решётка входит в значение, за ними начинает комментарий.
        value = value.strip()
        if value.startswith(("'", '"')):
            value, end, tail = value[1:].partition(value[0])
            if not end or (tail.strip() and not tail.lstrip().startswith("#")):
                raise ValidationError(f"Ошибка кавычек, строка {number}")
        else:
            value = re.split(r"(?<!\S)#", value, maxsplit=1)[0].strip()
        values[name] = value
    return values


def validate_env(project: Path, env_file: Path) -> Path:
    """Проверяет режим DEBUG и доступность файла приватного ключа.

    Args:
        project: Абсолютный путь проекта, от которого отсчитывается путь ключа.
        env_file: Абсолютный путь файла окружения.

    Returns:
        Абсолютный путь к читаемому ключу. Его формат проверяет SSH-модуль.

    Raises:
        ValidationError: Неверный путь, некорректная настройка или нет ключа.
    """
    if not project.is_absolute() or not project.is_dir():
        raise ValidationError("Нужен абсолютный путь к каталогу проекта")
    values = _read_env(env_file)
    if values.get("DEBUG", "").strip().lower() != "no":
        raise ValidationError("В .env требуется DEBUG=No")
    raw_key = values.get("SSH_KEY_PATH", "")
    if not raw_key.strip():
        raise ValidationError("В .env нужен непустой SSH_KEY_PATH")

    try:
        # Для абсолютного пути оператор / оставляет правый операнд.
        key = project / Path(raw_key).expanduser()
        if not key.is_file():
            raise ValidationError("SSH_KEY_PATH не указывает на обычный файл")
        with key.open("rb"):
            pass
    except (OSError, ValueError, RuntimeError) as exc:
        raise ValidationError("Не удалось открыть ключ SSH_KEY_PATH") from exc
    logging.getLogger(__name__).debug("Проверены DEBUG и доступ к ключу")
    return key
