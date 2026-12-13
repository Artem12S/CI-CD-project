import logging
from pathlib import Path
import sys
from uuid import uuid4

from errors import LogWriteError


class StrictFileHandler(logging.FileHandler):
    """Передаёт сбои файлового обработчика вызывающему коду."""

    def handleError(self, record: logging.LogRecord) -> None:
        """Преобразует перехваченную обработчиком ошибку в LogWriteError.

        Args:
            record: Сообщение, которое не удалось записать.

        Raises:
            LogWriteError: Запись, форматирование или сброс сообщения
                завершились ошибкой. Исходная причина сохраняется.
        """
        # logging вызывает handleError внутри except исходной ошибки записи.
        cause = sys.exc_info()[1]
        raise LogWriteError(
            f"Не удалось записать журнал {self.baseFilename}: {cause}"
        ) from cause


def configure_log(path: Path | None = None, *, quiet: bool = False) -> Path:
    """Настраивает корневой логгер CLI для записи в UTF-8 и вывода в stderr.

    Каждый вызов заменяет обработчики корневого логгера. Если файл уже
    существует, новые сообщения добавляются в конец. Диагностика DEBUG,
    включая traceback, сохраняется в файл. По умолчанию терминал получает
    INFO и выше. Сбой записи вызывает LogWriteError. Внутренний отладочный
    вывод ошибок logging отключается.

    Args:
        path: Путь к журналу. Родительские каталоги создаются при открытии.
            По умолчанию каждый вызов создаёт отдельный файл в logs/ внутри
            текущего каталога.
        quiet: Ограничить вывод в терминал уровнем WARNING и выше.

    Returns:
        Путь к открытому журналу.

    Raises:
        OSError: Если каталог или файл недоступен для записи.
    """
    if path is None:
        path = Path("logs") / f"run-{uuid4().hex}.log"
    path = path.expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    file_handler = StrictFileHandler(path, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s"
    ))
    terminal_handler = logging.StreamHandler()
    # Порог меняется только у терминала, чтобы журнал сохранил все события.
    terminal_handler.setLevel(logging.WARNING if quiet else logging.INFO)
    logging.basicConfig(level=logging.DEBUG, format="%(message)s", force=True,
                        handlers=[file_handler, terminal_handler])
    logging.raiseExceptions = False
    return path
