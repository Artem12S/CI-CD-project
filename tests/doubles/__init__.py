"""Заменители модулей B и C только для тестов и демонстрации."""

from tests.doubles import archive, docker_ops, ssh_transfer, validators

MODULES = {
    "validators": validators,
    "docker_ops": docker_ops,
    "archive": archive,
    "ssh_transfer": ssh_transfer,
}
