"""Проверка содержимого архивов, ошибок записи и совместимости с CLI."""

import logging
import os
from pathlib import Path
import tarfile
from unittest.mock import patch
import zipfile

import pytest

from archive import ArchiveError, create_archive
from create_archive import create_archive as pack
from errors import ProjectToolError
from validators import validate_env


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "web app"
    folder.mkdir()
    (folder / "main.py").write_text("print('привет')", encoding="utf-8")
    return folder

# Put files and make sure they come out as needed
def test_release_content(project, tmp_path):
    static = project / "static"
    static.mkdir()
    (static / "картинка.bin").write_bytes(b"\x00\xff")
    for name in ("Dockerfile", ".dockerignore", "requirements.txt",
                 "pyproject.toml", ".env.example"):
        (project / name).touch()

    output = tmp_path / "new folder" / "release 1.tar.gz"
    assert create_archive(project, output) == output
    with tarfile.open(output, "r:gz") as archive:
        assert set(archive.getnames()) == {
            "main.py", "static", "static/картинка.bin", "Dockerfile",
            ".dockerignore", "requirements.txt", "pyproject.toml",
            ".env.example",
        }
        assert archive.extractfile("static/картинка.bin").read() == b"\x00\xff"
        for name in archive.getnames():
            assert not Path(name).is_absolute()
            assert ".." not in Path(name).parts

# Default bad file drop test
def test_default_exclusions_inside_project(project):
    for directory in (".git", ".venv", "venv", "__pycache__", ".pytest_cache",
                      "node_modules", "logs", "artifacts"):
        folder = project / "nested" / directory
        folder.mkdir(parents=True)
        (folder / "hidden").touch()
    for name in (".env", ".env.prod", ".env.local", "id_rsa", "id_ed25519",
                 "id_ecdsa", "id_dsa", "secret.key", "private.pem",
                 "run.log", ".ci-archive-second.part"):
        (project / "nested" / name).touch()
    (project / "nested" / ".env.example").touch()
    output = project / "release.tar.gz"

    create_archive(project, output)
    with tarfile.open(output) as archive:
        assert set(archive.getnames()) == {
            "nested", "nested/.env.example", "main.py",
        }
    assert set(project.iterdir()) == {project / "main.py",
                                      project / "nested", output}

# Create a symlink+hardlink and ensure that there are no duplicates as-such
def test_paths_aliases_and_custom_env(project, tmp_path):
    folder = project / "keys"
    folder.mkdir()
    key = folder / "unusual"
    key.write_bytes(b"private")
    alias = tmp_path / "alias"
    alias.symlink_to(folder)
    (project / "hardlink").hardlink_to(key)
    journal = project / "report"
    journal.touch()
    env = project / "settings"
    env.write_text(f"DEBUG=No\nSSH_KEY_PATH={alias / key.name}",
                   encoding="utf-8")
    checked = validate_env(project, env)
    output = tmp_path / "out.tar.gz"

    create_archive(project, output, exclude_paths=(checked, journal, env))
    with tarfile.open(output) as archive:
        assert set(archive.getnames()) == {"main.py", "keys"}

# Folder drop test
def test_patterns_and_exact_directories(project, tmp_path):
    for name in ("data", "data/images", "nested", "nested/cache", "backup"):
        (project / name).mkdir()
    for name in ("data/images/photo", "nested/cache/item", "db.sqlite3",
                 "nested/db.sqlite3", "nested/UP.SQLITE3", "backup/report",
                 "nested/!name", ".env.example"):
        (project / name).touch()
    output = tmp_path / "out.tar.gz"
    create_archive(
        project, output,
        exclude_paths=(project / "backup", tmp_path / "missing"),
        exclude_patterns=("*.sqlite3", "data/*", "cache", "!name", ".env.*"),
    )
    with tarfile.open(output) as archive:
        assert set(archive.getnames()) == {
            "main.py", "data", "nested", "nested/UP.SQLITE3"
        }

# "idiot test" (as I call it)
def test_links_and_special_files_are_skipped(project, tmp_path, caplog):
    (project / "loop").symlink_to(project)
    (project / "redirect").symlink_to(project / "main.py")
    (project / "broken").symlink_to(tmp_path / "missing")
    os.mkfifo(project / "pipe")
    output = tmp_path / "release.tar.gz"
    caplog.set_level(logging.DEBUG)

    create_archive(project, output)
    with tarfile.open(output) as archive:
        assert archive.getnames() == ["main.py"]
    assert "Пропуск ссылки" in caplog.text

# Empty input = empty output
def test_empty_project(tmp_path):
    output = tmp_path / "empty.tar.gz"
    create_archive(tmp_path, output)
    with tarfile.open(output) as archive:
        assert not archive.getnames()

# Give the functions an already existing output to cause error
def test_refuse_existing_file_and_dangling_link(project, tmp_path):
    output = tmp_path / "existing.tar.gz"
    output.write_bytes(b"original")
    with pytest.raises(ArchiveError, match="существует") as error:
        create_archive(project, output)
    assert isinstance(error.value, ProjectToolError)
    assert output.read_bytes() == b"original"

    link = tmp_path / "link.tar.gz"
    link.symlink_to(tmp_path / "missing")
    with pytest.raises(ArchiveError, match="существует"):
        create_archive(project, link)
    assert link.is_symlink()

# Give the functions relative paths to cause errors
def test_invalid_arguments(project, tmp_path):
    output = tmp_path / "out.tar.gz"
    with pytest.raises(ArchiveError, match="каталогу"):
        create_archive(Path("."), output)
    with pytest.raises(ArchiveError, match="каталогу"):
        create_archive(tmp_path / "missing", output)
    with pytest.raises(ArchiveError, match="абсолютный"):
        create_archive(project, Path("out.tar.gz"))
    with pytest.raises(ArchiveError, match="tar.gz"):
        create_archive(project, tmp_path / "out.zip")
    with pytest.raises(ArchiveError, match="абсолютными"):
        create_archive(project, output, exclude_paths=(Path("skip"),))
    assert not output.exists()

# Pretend that tar failed for whatever reason and cause error
def test_write_failure_removes_partial_output(project, tmp_path):
    output = tmp_path / "out.tar.gz"
    failure = OSError("disk full")
    with patch.object(tarfile.TarFile, "add", side_effect=failure):
        with pytest.raises(ArchiveError, match="создать архив") as error:
            create_archive(project, output)
    assert isinstance(error.value.__cause__, OSError)
    assert list(tmp_path.iterdir()) == [project]

# Race condition
def test_another_process_published_first(project, tmp_path):
    output = tmp_path / "out.tar.gz"
    link = os.link

    def publish(source, destination):
        output.write_bytes(b"first")
        link(source, destination)

    with patch("create_archive.os.link", side_effect=publish):
        with pytest.raises(ArchiveError, match="занят"):
            create_archive(project, output)
    assert output.read_bytes() == b"first"
    assert set(tmp_path.iterdir()) == {project, output}

# Test every archive type
@pytest.mark.parametrize("kind", ["gz", "xz", "bz2", "zip", "lz4", "zst"])
def test_original_formats_and_parameters(project, tmp_path, kind):
    (project / "a.txt").touch()
    (project / "b.md").touch()
    output = tmp_path / f"demo.{kind}"
    assert pack(
        artifactInput=project, artifactOutput=output, archiveFormat=kind,
        excludedPaths=(project / "a.txt",), excludedFilesByPattern=("*.md",),
    ) == output

    if kind == "zip":
        with zipfile.ZipFile(output) as archive:
            data = archive.read("main.py")
    elif kind == "lz4":
        import lz4.frame

        with lz4.frame.open(output) as stream:
            with tarfile.open(fileobj=stream, mode="r|") as archive:
                data = archive.extractfile(archive.next()).read()
    else:
        with tarfile.open(output) as archive:
            data = archive.extractfile("main.py").read()
    assert data == (project / "main.py").read_bytes()

# Pointless test
def test_unknown_format_falls_back_to_gzip(project, tmp_path, caplog):
    output = tmp_path / "demo"
    assert pack(project, output, "other") == output
    assert "выбран gzip" in caplog.text
    with tarfile.open(output, "r:gz") as archive:
        assert archive.getnames() == ["main.py"]

# Create bad file (real-ish way) and make sure it's not in the artifact
def test_private_env_directory(project, tmp_path):
    folder = project / ".env.production"
    folder.mkdir()
    (folder / "secret").touch()
    output = tmp_path / "demo.tar.gz"
    create_archive(project, output)
    with tarfile.open(output) as archive:
        assert archive.getnames() == ["main.py"]

# Single file test, also seemingly pointless
def test_parent_is_file(project, tmp_path):
    parent = tmp_path / "file"
    parent.write_bytes(b"existing data")
    with pytest.raises(ArchiveError):
        create_archive(project, parent / "release.tar.gz")
    assert parent.read_bytes() == b"existing data"

# Pretend the directory is read-only (controlled folder access/HMDFS/...) and cause error
def test_publication_failure_leaves_no_temporary_file(project, tmp_path):
    output = tmp_path / "demo.tar.gz"
    with patch("create_archive.os.link", side_effect=PermissionError()):
        with pytest.raises(ArchiveError, match="создать архив"):
            create_archive(project, output)
    assert list(tmp_path.iterdir()) == [project]
