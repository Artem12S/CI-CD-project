from pathlib import PurePosixPath
from unittest.mock import Mock

import paramiko
import pytest

import ssh_transfer
from ssh_transfer import TransferError, connect, send_archive, upload

REMOTE = PurePosixPath("/srv/releases")


@pytest.fixture
def archive(tmp_path):
    path = tmp_path / "release.tar.gz"
    path.write_bytes(b"data")
    return path


def remote_stat(path):
    # На сервере есть только папка REMOTE.
    if path != str(REMOTE):
        raise FileNotFoundError(path)


@pytest.fixture
def sftp():
    client = Mock()
    client.stat.side_effect = remote_stat
    return client


@pytest.fixture
def client(monkeypatch, sftp):
    ssh = Mock()
    ssh.open_sftp.return_value = sftp
    monkeypatch.setattr(ssh_transfer.paramiko, "SSHClient",
                        Mock(return_value=ssh))
    return ssh


def send(archive, **kwargs):
    options = {"host": "example.com", "user": "deploy", "remote_dir": REMOTE,
               "key_path": archive.parent / "id_ed25519",
               "known_hosts": archive.parent / "known_hosts"}
    options.update(kwargs)
    return send_archive(archive, **options)


def test_send_archive_success(archive, client, sftp):
    assert send(archive, port=2222, timeout=5) == REMOTE / "release.tar.gz"

    kwargs = client.connect.call_args.kwargs
    assert kwargs["port"] == 2222
    assert kwargs["key_filename"] == str(archive.parent / "id_ed25519")
    assert kwargs["allow_agent"] is False
    assert kwargs["look_for_keys"] is False
    client.load_host_keys.assert_called_once_with(
        str(archive.parent / "known_hosts"))
    policy = client.set_missing_host_key_policy.call_args.args[0]
    assert isinstance(policy, paramiko.RejectPolicy)

    local, temp = sftp.put.call_args.args
    assert local == str(archive)
    assert temp.startswith("/srv/releases/.release.tar.gz.")
    sftp.rename.assert_called_once_with(temp, "/srv/releases/release.tar.gz")
    sftp.close.assert_called_once()
    client.close.assert_called_once()


@pytest.mark.parametrize(("error", "message"), [
    (paramiko.PasswordRequiredException(), "парольной фразой"),
    (paramiko.BadHostKeyException("host", Mock(), Mock()), "изменился"),
    (paramiko.AuthenticationException(), "отклонил ключ"),
    (paramiko.SSHException("not found in known_hosts"), "Не удалось"),
    (TimeoutError("timed out"), "Не удалось подключиться"),
])
def test_connect_errors(client, tmp_path, error, message):
    client.connect.side_effect = error
    with pytest.raises(TransferError, match=message) as raised:
        connect("example.com", "deploy", 22, tmp_path / "key",
                tmp_path / "known_hosts", 5)
    assert raised.value.__cause__ is error
    client.close.assert_called_once()


@pytest.mark.parametrize("error", [
    FileNotFoundError("known_hosts"),
    paramiko.hostkeys.InvalidHostKey("line", ValueError("base64")),
])
def test_bad_known_hosts(client, tmp_path, error):
    client.load_host_keys.side_effect = error
    with pytest.raises(TransferError, match="known_hosts"):
        connect("example.com", "deploy", 22, tmp_path / "key",
                tmp_path / "known_hosts", 5)
    client.connect.assert_not_called()


def test_existing_file_is_not_overwritten(archive, sftp):
    sftp.stat.side_effect = None
    with pytest.raises(TransferError, match="уже существует"):
        upload(sftp, archive, REMOTE)
    sftp.put.assert_not_called()


def test_missing_remote_dir(archive, sftp):
    with pytest.raises(TransferError, match="Папка на сервере не найдена"):
        upload(sftp, archive, PurePosixPath("/missing"))


def test_failed_upload_removes_temp_file(archive, client, sftp):
    sftp.put.side_effect = OSError("size mismatch")
    with pytest.raises(TransferError, match="size mismatch"):
        send(archive)
    temp = sftp.put.call_args.args[1]
    sftp.remove.assert_called_once_with(temp)
    sftp.rename.assert_not_called()
    sftp.close.assert_called_once()
    client.close.assert_called_once()


def test_remove_error_keeps_original_error(archive, sftp, caplog):
    error = OSError("connection lost")
    sftp.put.side_effect = error
    sftp.remove.side_effect = OSError("no connection")
    with pytest.raises(OSError) as raised:
        upload(sftp, archive, REMOTE)
    assert raised.value is error
    assert "Не удалось удалить временный файл" in caplog.text


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"host": ""}, "Не указан сервер"),
    ({"remote_dir": PurePosixPath("releases")}, "абсолютной"),
    ({"port": 70000}, "Некорректный порт"),
    ({"timeout": 0}, "Таймаут SSH"),
])
def test_invalid_arguments(archive, client, kwargs, message):
    with pytest.raises(TransferError, match=message):
        send(archive, **kwargs)
    client.connect.assert_not_called()


def test_missing_archive(tmp_path, client):
    with pytest.raises(TransferError, match="Архив не найден"):
        send(tmp_path / "missing.tar.gz")
