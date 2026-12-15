"""Запускает CLI с искусственной ошибкой внутри шага проверки."""

import sys

import main
import pipeline


def fail_tests(project, python, timeout):
    raise RuntimeError("internal failure")


if __name__ == "__main__":
    # Подмена действует только в этом дочернем процессе.
    pipeline.run_tests = fail_tests
    sys.exit(main.main())
