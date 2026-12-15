"""Имитация ответа сервера без сетевого подключения."""


def send_archive(archive_path, *, host, user, remote_dir, key_path,
                 known_hosts, port=22, timeout=30):
    return remote_dir / archive_path.name
