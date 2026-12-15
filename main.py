"""Точка входа в утилиту проверки и доставки Python-проекта."""

import logging
import sys

from arguments import parse_arguments
from errors import ProjectToolError
from log import configure_log, log_failed
from pipeline import run_pipeline


def main() -> int:
    """Настраивает журнал и запускает выбранный сценарий.

    Returns:
        0 при успехе, 1 при ошибке, 130 при прерывании пользователем.

    Raises:
        SystemExit: argparse завершает разбор с кодом 2 при ошибке аргументов
            или с кодом 0 при запросе справки.
    """
    log_path = None
    logger = logging.getLogger(__name__)
    try:
        args = parse_arguments()
        try:
            log_path = configure_log(args.log_file, quiet=args.quiet)
        except OSError as exc:
            print(f"Не удалось открыть журнал: {exc}", file=sys.stderr)
            return 1

        logger.info("Журнал: %s", log_path)
        logger.info("Проект: %s", args.project)
        run_pipeline(args, log_path.absolute())
        return 1 if log_failed() else 0
    except ProjectToolError:
        # Причину уже сообщил run_step. Повторять её в терминале не нужно.
        return 1
    except KeyboardInterrupt:
        print("Выполнение прервано.", file=sys.stderr)
        return 130
    except ImportError as exc:
        logger.debug("Ошибка импорта", exc_info=True)
        logger.error("Не удалось подключить модуль %s. Проверьте файлы "
                     "проекта и установленные зависимости.", exc.name)
        return 1
    except Exception:
        if log_path is None:
            print("Не удалось подготовить запуск проверки.", file=sys.stderr)
        else:
            # Диагностика DEBUG доступна только в файле даже с --verbose.
            logger.debug("Непредвиденная ошибка", exc_info=True)
            print(f"Непредвиденная ошибка. Подробности в журнале: "
                  f"{log_path}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
