"""Пример результатов проверок B для демонстрационного проекта."""


def validate_configs(project, *, exclude_paths=()):
    return 1


def validate_env(project, env_file):
    return project / "example-key"
