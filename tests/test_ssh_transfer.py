from pathlib import PurePosixPath
from unittest.mock import Mock

import paramiko
import pytest

import ssh_transfer
from ssh_transfer import TransferError, connect, send_archive, upload

REMOTE = PurePosixPath("/srv/releases")


@pytest.fixture
# Создаёт временный архив-заглушку для теста передачи.
def archive(tmp_path):
    path = tmp_path / "release.tar.gz"
    path.write_bytes(b"data")
    return path


# Имитирует stat: на сервере существует только целевой каталог.
def remote_stat(path):
    # На сервере есть только папка REMOTE.
    if path != str(REMOTE):
        raise FileNotFoundError(path)


@pytest.fixture
# Создаёт Mock SFTP-клиента с заданным состоянием удалённых путей.
def sftp():
    client = Mock()
    client.stat.side_effect = remote_stat
    return client


@pytest.fixture
# Подменяет Paramiko SSHClient и связывает его с Mock SFTP.
def client(monkeypatch, sftp):
    ssh = Mock()
    ssh.open_sftp.return_value = sftp
    monkeypatch.setattr(ssh_transfer.paramiko, "SSHClient",
                        Mock(return_value=ssh))
    return ssh


# Вызывает send_archive с безопасными тестовыми параметрами.
def send(archive, **kwargs):
    options = {"host": "example.com", "user": "deploy", "remote_dir": REMOTE,
               "key_path": archive.parent / "id_ed25519",
               "known_hosts": archive.parent / "known_hosts"}
    options.update(kwargs)
    return send_archive(archive, **options)


# Проверяет успешную передачу, параметры безопасности, rename и закрытие клиентов.
def test_send_archive_success(archive, client, sftp):
    assert send(archive, port=2222, timeout=5) == REMOTE / "release.tar.gz"

    kwargs = client.connect.call_args.kwargs
    assert kwargs["port"] == 2222
    assert kwargs["channel_timeout"] == 5
    sftp.get_channel.return_value.settimeout.assert_called_once_with(5)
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
# Проверяет понятные ошибки Paramiko и сохранение исходной причины.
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
# Проверяет отказ при ошибочном или нечитаемом known_hosts.
def test_bad_known_hosts(client, tmp_path, error):
    client.load_host_keys.side_effect = error
    with pytest.raises(TransferError, match="known_hosts"):
        connect("example.com", "deploy", 22, tmp_path / "key",
                tmp_path / "known_hosts", 5)
    client.connect.assert_not_called()


# Проверяет запрет перезаписи существующего удалённого файла.
def test_existing_file_is_not_overwritten(archive, sftp):
    sftp.stat.side_effect = None
    with pytest.raises(TransferError, match="уже существует"):
        upload(sftp, archive, REMOTE)
    sftp.put.assert_not_called()


# Проверяет ошибку отсутствующего удалённого каталога.
def test_missing_remote_dir(archive, sftp):
    with pytest.raises(TransferError, match="Папка на сервере не найдена"):
        upload(sftp, archive, PurePosixPath("/missing"))


# Проверяет удаление .part и отсутствие rename при сбое загрузки.
def test_failed_upload_removes_temp_file(archive, client, sftp):
    sftp.put.side_effect = OSError("size mismatch")
    with pytest.raises(TransferError, match="size mismatch"):
        send(archive)
    temp = sftp.put.call_args.args[1]
    sftp.remove.assert_called_once_with(temp)
    sftp.rename.assert_not_called()
    sftp.close.assert_called_once()
    client.close.assert_called_once()


# Проверяет, что сбой удаления .part не затирает исходную ошибку.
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
# Проверяет валидацию параметров без подключения к серверу.
def test_invalid_arguments(archive, client, kwargs, message):
    with pytest.raises(TransferError, match=message):
        send(archive, **kwargs)
    client.connect.assert_not_called()


# Проверяет отказ при отсутствии локального архива.
def test_missing_archive(tmp_path, client):
    with pytest.raises(TransferError, match="Архив не найден"):
        send(tmp_path / "missing.tar.gz")


@pytest.mark.parametrize("option", ["key_path", "known_hosts"])
# Проверяет обязательность абсолютных путей ключа и known_hosts.
def test_relative_key_files(archive, client, option):
    with pytest.raises(TransferError, match="абсолютные"):
        send(archive, **{option: archive.relative_to(archive.parent)})
    client.connect.assert_not_called()


# Проверяет обработку некорректной кодировки known_hosts.
def test_non_utf8_known_hosts(tmp_path, monkeypatch):
    hosts = tmp_path / "known_hosts"
    hosts.write_bytes(b"\xff")
    network = Mock()
    monkeypatch.setattr(paramiko.SSHClient, "connect", network)
    with pytest.raises(TransferError, match="known_hosts") as caught:
        connect("example.com", "deploy", 22, tmp_path / "key", hosts, 5)
    assert isinstance(caught.value.__cause__, UnicodeError)
    network.assert_not_called()


# Проверяет закрытие ресурсов и логирование вторичных ошибок.
def test_cleanup_after_transfer_failure(archive, client, sftp, caplog):
    original = OSError("upload failed")
    sftp.put.side_effect = original
    sftp.remove.side_effect = paramiko.SSHException("remove failed")
    sftp.close.side_effect = OSError("sftp close failed")
    client.close.side_effect = EOFError("ssh close failed")
    caplog.set_level("DEBUG")
    with pytest.raises(TransferError, match="upload failed") as caught:
        send(archive)
    assert caught.value.__cause__ is original
    assert "sftp close failed" in caplog.text
    assert "ssh close failed" in caplog.text
    sftp.close.assert_called_once()
    client.close.assert_called_once()


# Проверяет закрытие клиента после ошибки подключения.
def test_cleanup_after_connect_failure(client, archive):
    client.connect.side_effect = paramiko.AuthenticationException()
    client.close.side_effect = OSError("secondary")
    with pytest.raises(TransferError, match="отклонил"):
        send(archive)
    client.close.assert_called_once()


# Проверяет закрытие обоих клиентов при ошибке настройки SFTP.
def test_sftp_setup_failure_closes_both(archive, client, sftp):
    sftp.get_channel.return_value.settimeout.side_effect = EOFError("lost")
    with pytest.raises(TransferError, match="lost"):
        send(archive)
    sftp.close.assert_called_once()
    client.close.assert_called_once()
    sftp.put.assert_not_called()


# Проверяет обработку ошибки закрытия после успешной передачи.
def test_failed_close_after_success_is_reported(archive, client, sftp):
    sftp.close.side_effect = OSError("close failed")
    with pytest.raises(TransferError, match="close failed"):
        send(archive)
    client.close.assert_called_once()


# Проверяет сохранение KeyboardInterrupt при сбое очистки.
def test_interrupt_kept_when_cleanup_fails(archive, client, sftp):
    sftp.put.side_effect = KeyboardInterrupt()
    sftp.close.side_effect = OSError("close failed")
    with pytest.raises(KeyboardInterrupt):
        send(archive)
    sftp.remove.assert_called_once()
    client.close.assert_called_once()


# Проверяет таймаут зависшего открытия SFTP.
def test_sftp_timeout_during_open(archive, client, monkeypatch):
    timer = Mock()
    monkeypatch.setattr(ssh_transfer, "Timer", timer)

    # Имитирует обрыв соединения после срабатывания таймера.
    def stall():
        timer.call_args.args[1]()
        raise EOFError("closed")

    client.open_sftp.side_effect = stall
    with pytest.raises(TransferError, match="таймаут запуска SFTP"):
        send(archive, timeout=7)
    assert timer.call_args.args[0] == 7
    timer.return_value.cancel.assert_called_once()
    client.close.assert_called()


# Проверяет закрытие канала, открывшегося после таймаута.
def test_late_sftp_channel_is_closed(archive, client, sftp, monkeypatch):
    timer = Mock()
    monkeypatch.setattr(ssh_transfer, "Timer", timer)

    # Возвращает канал уже после таймаута, чтобы проверить его закрытие.
    def delayed():
        timer.call_args.args[1]()
        return sftp

    client.open_sftp.side_effect = delayed
    with pytest.raises(TransferError, match="таймаут запуска SFTP"):
        send(archive)
    sftp.close.assert_called_once()
    sftp.put.assert_not_called()


# Проверяет преобразование EOF при открытии SFTP.
def test_open_sftp_eof_is_transfer_error(archive, client):
    client.open_sftp.side_effect = EOFError("connection closed")
    with pytest.raises(TransferError, match="connection closed") as caught:
        send(archive)
    assert isinstance(caught.value.__cause__, EOFError)
    client.close.assert_called_once()
