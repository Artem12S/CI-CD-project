"""Демонстрация deploy на временном проекте без Docker, ключа и сервера."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests.doubles import MODULES


if __name__ == "__main__":
    print("ДЕМО. Реальны только CLI, журнал и pytest. Проверки B и C, "
          "архив и отправка имитируются.", file=sys.stderr)
    with TemporaryDirectory() as folder, patch.dict(sys.modules, MODULES):
        # Подмены устанавливаются до импорта CLI и действуют до конца демо.
        import main

        project = Path(folder)
        (project / "test_app.py").write_text(
            "def test_sum():\n    assert 2 + 2 == 4\n", encoding="utf-8"
        )
        sys.argv = [
            "main.py", "deploy", "--project", folder, "--verbose",
            "--host", "demo.invalid", "--user", "demo",
            "--remote-dir", "/srv/demo",
        ]
        sys.exit(main.main())
