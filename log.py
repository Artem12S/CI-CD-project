import logging
from pathlib import Path
import re
import sys
from uuid import uuid4


class _Journal(logging.FileHandler):
    """Файловый обработчик. failed отмечает потерю записи после открытия."""

    failed = False

    def handleError(self, record):
        """Сообщает о первой ошибке записи без обращения к самому журналу.

        Args:
            record: Запись, которую не удалось сохранить.

        Returns:
            None после отключения файлового обработчика.
        """
        self.failed = True
        self.setLevel(logging.CRITICAL + 1)
        print("Сбой записи журнала:", self.baseFilename, file=sys.stderr)


def log_failed() -> bool:
    """Проверяет состояние текущего журнала.

    Returns:
        True после ошибки записи в файл.
    """
    for handler in logging.getLogger().handlers:
        if isinstance(handler, _Journal) and handler.failed:
            return True
    return False


def _show_in_terminal(record: logging.LogRecord) -> bool:
    """Оставляет техническую диагностику Paramiko в файле.

    Args:
        record: Запись, которую получил обработчик терминала.

    Returns:
        True для сообщений за пределами Paramiko.
    """
    return record.name.split(".")[0] != "paramiko"


def configure_log(path: Path | None = None, *, quiet: bool = False) -> Path:
    """Настраивает корневой логгер CLI для записи в UTF-8 и вывода в stderr.

    Каждый вызов создаёт новый журнал и заменяет прежние обработчики.
    Диагностика DEBUG, включая traceback, сохраняется в файле.

    Args:
        path: Путь к журналу. Родительские каталоги создаются при открытии.
            По умолчанию каждый вызов создаёт отдельный файл в logs/ внутри
            текущего каталога.
        quiet: Ограничить вывод в терминал уровнем WARNING и выше.

    Returns:
        Путь к открытому журналу.

    Raises:
        OSError: Путь уже занят или файл невозможно создать.
    """
    if path is None:
        path = Path("logs") / f"run-{uuid4().hex}.log"
    path = path.expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Режим x создаёт файл только при свободном имени.
    try:
        file_handler = _Journal(path, mode="x", encoding="utf-8")
    except FileExistsError as exc:
        raise FileExistsError(f"Файл уже существует: {path}") from exc
    template = "CI-CD %(asctime)s %(levelname)s %(name)s: %(message)s"
    file_handler.setFormatter(logging.Formatter(template))
    terminal_handler = logging.StreamHandler()
    terminal_handler.addFilter(_show_in_terminal)
    terminal_handler.setLevel(logging.WARNING if quiet else logging.INFO)
    # force=True заменяет старые обработчики при повторном вызове.
    logging.basicConfig(level=logging.DEBUG, force=True, format="%(message)s",
                        handlers=[file_handler, terminal_handler])
    logging.raiseExceptions = False
    return path


def clean_output(output: str | bytes | None) -> str:
    """Скрывает известные виды секретов в диагностике внешних процессов.

    Args:
        output: Текст, байты незавершённого процесса или None.

    Returns:
        Текст без блоков приватных ключей и значений известных параметров.
        Произвольные секреты без меток функция распознать не может.
    """
    if isinstance(output, bytes):
        output = output.decode("utf-8", errors="replace")

    # При таймауте конец блока ключа может отсутствовать.
    key = (r"-----BEGIN [^-\n]*PRIVATE KEY-----.*?"
           r"(-----END [^-\n]*PRIVATE KEY-----|\Z)")
    output = re.sub(key, "[ключ скрыт]", output or "", flags=re.DOTALL)

    # Скрываем значение до конца строки, сохраняя имя параметра.
    names = r"(password|token|secret|api_key|ssh_key_path|authorization)"
    return re.sub(names + r"[\"']?[ \t]*[:=].*", r"\1=[скрыто]", output,
                  flags=re.IGNORECASE)
