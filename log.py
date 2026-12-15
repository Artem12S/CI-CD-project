import logging
from pathlib import Path
import re
from uuid import uuid4


def configure_log(path: Path | None = None, *, quiet: bool = False) -> Path:
    """Настраивает корневой логгер CLI для записи в UTF-8 и вывода в stderr.

    Каждый вызов заменяет обработчики корневого логгера. Если файл уже
    существует, новые сообщения добавляются в конец. Диагностика DEBUG,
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
    file_handler = logging.FileHandler(path, encoding="utf-8")
    template = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    file_handler.setFormatter(logging.Formatter(template))
    terminal_handler = logging.StreamHandler()
    # Порог меняется только у терминала, чтобы журнал сохранил все события.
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
