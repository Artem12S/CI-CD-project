"""Команды CLI, проверка аргументов и подготовка путей."""

import argparse
import re
from pathlib import Path, PurePosixPath
import sys
from uuid import uuid4


class _Parser(argparse.ArgumentParser):
    """Русская справка и сообщения CLI для стандартных ошибок argparse."""

    def format_help(self) -> str:
        """Форматирует справку, сохраняя английские имена параметров.

        Returns:
            Текст для параметра --help.
        """
        text = super().format_help()
        text = text.replace("usage: ", "Запуск: ", 1)
        text = text.replace("positional arguments:", "Команды:")
        text = text.replace("options:", "Параметры:")
        return text.replace("show this help message and exit",
                            "показать справку и выйти")

    def error(self, message: str):
        """Завершает разбор при ошибке в команде.

        Args:
            message: Причина ошибки от argparse или проверки параметров.

        Raises:
            SystemExit: Код 2 после вывода сообщения.
        """
        phrases = {
            "the following arguments are required:": "Обязательные параметры:",
            "unrecognized arguments:": "Неизвестные параметры:",
            "not allowed with argument": "несовместим с параметром",
            "expected one argument": "требуется значение",
            "invalid int value:": "ожидалось целое число, получено",
            "invalid choice:": "недопустимое значение",
            "choose from": "доступные варианты",
            "ambiguous option:": "неоднозначный параметр",
            "could match": "возможные варианты",
            "ignored explicit argument": "лишнее значение",
        }
        message = message.removeprefix("argument ")
        for source, translation in phrases.items():
            message = message.replace(source, translation)
        usage = self.format_usage().replace("usage: ", "Запуск: ", 1)
        self.exit(2, f"{usage}{self.prog}: ошибка: {message}\n")


def local_path(value: str) -> Path:
    """Преобразует путь из CLI в абсолютный, сохраняя ссылки venv.

    Args:
        value: Путь от каталога запуска, от домашней папки или от корня.

    Returns:
        Абсолютный локальный путь.

    Raises:
        argparse.ArgumentTypeError: Пустой путь или неизвестный пользователь.
    """
    if not value.strip():
        raise argparse.ArgumentTypeError("путь не может быть пустым")
    try:
        return Path(value).expanduser().absolute()
    except RuntimeError as exc:
        raise argparse.ArgumentTypeError("неизвестная домашняя папка") from exc


def build_parser() -> argparse.ArgumentParser:
    """Создаёт описание команд и их параметров.

    Returns:
        Парсер CLI с командами check, build, package и deploy.
    """
    parser = _Parser(description="Проверка и доставка проекта")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="проверить проект")
    build = commands.add_parser("build", help="проверить сборку и запуск")
    package = commands.add_parser("package", help="создать архив")
    deploy = commands.add_parser("deploy", help="проверить и отправить архив")

    for cmd in (check, build, package, deploy):
        cmd.add_argument("--project", type=local_path, default=Path.cwd(),
                         help="каталог проекта (по умолчанию текущий)")
        cmd.add_argument("--log-file", type=local_path,
                         help="новый файл или журнал утилиты (logs/)")
        # Начало адаптации из Python Argparse Tutorial, Conflicting options.
        # https://docs.python.org/3.14/howto/argparse.html#conflicting-options
        group = cmd.add_mutually_exclusive_group()
        group.add_argument("-v", "--verbose", action="store_true",
                           help="показать параметры шагов")
        group.add_argument("-q", "--quiet", action="store_true",
                           help="показывать только предупреждения и ошибки")
        # Конец адаптации из Python Argparse Tutorial.

    check.add_argument("--only", choices=["config", "env", "tests"],
                       help="одна проверка (по умолчанию все три)")
    for cmd in (check, deploy):
        cmd.add_argument("--python", type=local_path, default=sys.executable,
                         help="интерпретатор (по умолчанию Python CLI)")
        cmd.add_argument("--test-timeout", type=int, default=300,
                         help="таймаут pytest, с (300)")
    for cmd in (check, package, deploy):
        cmd.add_argument("--env-file", type=local_path, help=".env проекта")
    for cmd in (build, deploy):
        cmd.add_argument("--dockerfile", type=local_path,
                         help="по умолчанию Dockerfile в корне проекта")
        cmd.add_argument("--build-timeout", type=int, default=600,
                         help="таймаут сборки, с (600)")
        cmd.add_argument("--startup-timeout", type=int, default=60,
                         help="ожидание запуска, с (60, минимум 10)")
    for cmd in (package, deploy):
        cmd.add_argument("--output", type=local_path,
                         help="новый архив .tar.gz (в artifacts/)")
        cmd.add_argument("--exclude", action="append", default=[],
                         help="шаблон исключений, можно повторять")

    deploy.add_argument("--host", required=True, type=str.strip, help="сервер")
    deploy.add_argument("--user", required=True, type=str.strip, help="логин")
    deploy.add_argument("--remote-dir", type=PurePosixPath, required=True,
                        help="абсолютный путь каталога на сервере")
    deploy.add_argument("--port", type=int, default=22, help="порт SSH (22)")
    deploy.add_argument("--ssh-timeout", type=int, default=30,
                        help="таймаут операции SSH, с (30)")
    deploy.add_argument("--known-hosts", type=local_path,
                        default="~/.ssh/known_hosts",
                        help="ключи серверов (~/.ssh/known_hosts)")
    return parser


def _same_path(first: Path, second: Path) -> bool:
    """Сравнивает существующие файлы и ещё не созданные пути.

    Args:
        first: Путь журнала.
        second: Путь другого файла.

    Returns:
        True при совпадении путей или файлов на диске.
    """
    if first.resolve() == second.resolve():
        return True
    return first.exists() and second.exists() and first.samefile(second)


def _check_log_path(args: argparse.Namespace) -> None:
    """Исключает запись журнала поверх входных и выходных файлов.

    Args:
        args: Параметры команды после заполнения значений по умолчанию.

    Returns:
        None, если явный путь не конфликтует с параметрами команды.

    Raises:
        ValueError: Журнал совпадает с другим файлом.
        OSError: Невозможно проверить пути.
    """
    log = args.log_file
    if log is None:
        return
    if log.suffix.lower() in (".json", ".yml", ".yaml"):
        raise ValueError("Нельзя использовать конфигурацию как журнал")
    for name in ("env_file", "dockerfile", "output", "known_hosts", "python"):
        path = getattr(args, name, None)
        if path is not None and _same_path(log, path):
            option = "--" + name.replace("_", "-")
            raise ValueError(f"Укажите разные файлы для --log-file и {option}")

    # До открытия журнала защищаем даже ещё не созданный путь ключа.
    env = getattr(args, "env_file", None)
    if not env or not env.is_file():
        return
    if getattr(args, "only", None) in ("config", "tests"):
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition("=")
        if name.strip() != "SSH_KEY_PATH":
            continue
        value = value.strip()
        if value.startswith(("'", '"')):
            value = value[1:].partition(value[0])[0]
        else:
            value = re.split(r"(?<!\S)#", value, maxsplit=1)[0].strip()
        key = args.project / Path(value).expanduser()
        if value and _same_path(log, key):
            raise ValueError("Журнал совпадает с файлом SSH_KEY_PATH")


def parse_arguments() -> argparse.Namespace:
    """Проверяет выбранную команду и задаёт пути по умолчанию.

    Returns:
        Параметры CLI с локальными Path и удалённым PurePosixPath.

    Raises:
        SystemExit: Код 2 при ошибке аргументов, 0 при запросе справки.
    """
    parser = build_parser()
    args = parser.parse_args()
    # Только стандартные .env и Dockerfile ищем от корня проекта.
    if args.command in ("check", "package", "deploy"):
        args.env_file = args.env_file or args.project / ".env"
    if args.command in ("build", "deploy"):
        args.dockerfile = args.dockerfile or args.project / "Dockerfile"
        if args.startup_timeout < 10:
            parser.error("--startup-timeout должен быть не меньше 10 секунд")
    if args.command in ("package", "deploy"):
        if args.output is None:
            name = f"release-{uuid4().hex}.tar.gz"
            args.output = Path.cwd() / "artifacts" / name
        if not args.output.name.endswith(".tar.gz"):
            parser.error("--output должен иметь расширение .tar.gz")
    if args.command == "deploy":
        if not args.host or not args.user:
            parser.error("--host и --user не могут быть пустыми")
        if not args.remote_dir.is_absolute():
            parser.error("--remote-dir должен быть абсолютным путём")
        if not 1 <= args.port <= 65535:
            parser.error("--port должен быть в диапазоне от 1 до 65535")

    # argparse превращает дефисы в именах параметров в подчёркивания.
    for name, value in vars(args).items():
        option = "--" + name.replace("_", "-")
        if name.endswith("_timeout") and value <= 0:
            parser.error(f"{option} должен быть положительным")
    try:
        _check_log_path(args)
    except (OSError, UnicodeError, RuntimeError):
        parser.error("Не удалось проверить путь --log-file")
    except ValueError as exc:
        parser.error(str(exc))
    return args
