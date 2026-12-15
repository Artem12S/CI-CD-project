"""Имитация успешной проверки контейнера без обращения к Docker."""


def check_docker(
    project, dockerfile, *, build_timeout=600, startup_timeout=60
):
    return None
