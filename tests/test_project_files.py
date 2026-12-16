"""Проверка общего обхода файлов без запуска упаковки и парсеров."""

from pathlib import Path

import pytest

from project_files import project_entries


def test_order_and_excluded_subtrees(tmp_path):
    for name in ("b", "a", "data", "data/cache"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "example").touch()
    excluded = (tmp_path / "b",)
    paths = project_entries(tmp_path, excluded, ("data/cache",))
    assert [item.relative_to(tmp_path).as_posix() for item in paths] == [
        "a", "a/example", "data", "data/example",
    ]


def test_reject_relative_exclusion(tmp_path):
    with pytest.raises(ValueError, match="абсолютными"):
        list(project_entries(tmp_path, (Path("data"),)))
