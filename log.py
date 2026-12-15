import logging
import os
from pathlib import Path
import re
import stat
import sys
from uuid import uuid4


class _Journal(logging.FileHandler):
    """Файловый обработчик. failed отмечает потерю записи после открытия."""

    failed = False

    def _open(self):
        """Открывает новый файл или проверяет уже открытый перед записью.

        Returns:
            Текстовый поток журнала, готовый к добавлению записей.

        Raises:
            OSError: Выбран чужой файл, ссылка или специальный файл.
        """
        path = Path(self.baseFilename)
        try:
            return path.open("x", encoding="utf-8")
        except FileExistsError:
            pass

        # Проверяем тот же дескриптор, в который затем будем писать.
        if not path.is_file() or path.is_symlink():
            raise OSError("Журнал должен быть обычным файлом без ссылок")
        flags = os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK
        stream = os.fdopen(os.open(path, flags), "a+", encoding="utf-8")
        try:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise OSError("Журнал должен быть обычным файлом без ссылок")
            stream.seek(0)
            prefix = stream.buffer.read(100)
            pattern = rb"\d{4}-\d{2}-\d{2} [\d:,]+ "
            if not (re.match(b"CI-CD " + pattern, prefix) or
                    re.match(pattern + rb"INFO (__main__|main): ", prefix)):
                raise OSError("Укажите новый файл или журнал этой программы")
            stream.seek(0, os.SEEK_END)
            return stream
        except BaseException:
            stream.close()
            raise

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
    return any(isinstance(h, _Journal) and h.failed
               for h in logging.getLogger().handlers)


def configure_log(path: Path | None = None, *, quiet: bool = False) -> Path:
    """Настраивает корневой логгер CLI для записи в UTF-8 и вывода в stderr.

    Каждый вызов заменяет обработчики корневого логгера. Если файл уже
    существует, дополняется только журнал этой программы. Диагностика DEBUG,
    включая traceback, сохраняется в файл. По умолчанию терминал получает
    INFO и выше.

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
    file_handler = _Journal(path, encoding="utf-8")
    template = "CI-CD %(asctime)s %(levelname)s %(name)s: %(message)s"
    file_handler.setFormatter(logging.Formatter(template))
    terminal_handler = logging.StreamHandler()
    # Paramiko пишет traceback отдельными сообщениями уровня ERROR.
    terminal_handler.addFilter(
        lambda record: record.name.split(".")[0] != "paramiko"
    )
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
