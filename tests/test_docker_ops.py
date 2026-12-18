import json
from pathlib import Path
import subprocess
from unittest.mock import Mock

import pytest

import docker_ops
from docker_ops import DockerError, check_docker, run_docker, wait_container


# Создаёт искусственный результат subprocess для тестов Docker.
def completed(code=0, stdout=""):
    return subprocess.CompletedProcess([], code, stdout, "")


# Формирует JSON-ответ docker inspect с состоянием и HEALTHCHECK.
def state(status="running", health=None, code=0):
    data = {"Status": status, "ExitCode": code}
    if health:
        data["Health"] = {"Status": health}
    return completed(stdout=json.dumps(data))


@pytest.fixture
# Создаёт временный проект с Dockerfile для тестов.
def project(tmp_path):
    (tmp_path / "Dockerfile").write_text("FROM python:3.14-slim\n")
    return tmp_path


@pytest.fixture
# Подменяет subprocess.run и sleep, чтобы тесты не запускали настоящий Docker и не ждали.
def docker(monkeypatch):
    run = Mock(return_value=completed())
    monkeypatch.setattr(docker_ops.subprocess, "run", run)
    monkeypatch.setattr(docker_ops.time, "sleep", Mock())
    return run


@pytest.fixture
# Подменяет monotonic и позволяет точно управлять временем в тесте.
def clock(monkeypatch):
    # Задаёт, сколько секунд покажут часы при каждом следующем вызове.
    def set_times(*times):
        monkeypatch.setattr(docker_ops.time, "monotonic",
                            Mock(side_effect=times))
    return set_times


# Извлекает названия Docker-команд из вызовов Mock.
def commands(docker):
    return [call.args[0][1] for call in docker.call_args_list]


# Проверяет успешный запуск Docker и возврат очищенного stdout.
def test_run_docker_returns_output(docker):
    docker.return_value = completed(stdout=" 27.0 \n")
    assert run_docker(["version"], 5) == "27.0"
    assert docker.call_args.args[0] == ["docker", "version"]
    assert docker.call_args.kwargs["timeout"] == 5


@pytest.mark.parametrize(("error", "message"), [
    (FileNotFoundError("docker"), "Docker CLI не найден"),
    (subprocess.TimeoutExpired("docker", 5), "истёк таймаут 5 с"),
])
# Проверяет преобразование отсутствия CLI и таймаута в DockerError.
def test_run_docker_process_errors(docker, error, message):
    docker.side_effect = error
    with pytest.raises(DockerError, match=message) as raised:
        run_docker(["build"], 5)
    assert raised.value.__cause__ is error


# Проверяет ошибку при ненулевом коде Docker.
def test_run_docker_nonzero_code(docker):
    docker.return_value = completed(code=1)
    with pytest.raises(DockerError, match="docker build завершился с кодом 1"):
        run_docker(["build"], 5)


# Проверяет требование стабильной работы 10 секунд без HEALTHCHECK.
def test_wait_without_healthcheck_needs_ten_seconds(docker, clock):
    docker.return_value = state()
    clock(0, 0, 1, 5, 6, 10)
    wait_container("app", 60)
    assert docker.call_count == 3


@pytest.mark.parametrize(("response", "message"), [
    (state("exited", code=3), "остановился с кодом 3"),
    (state(health="unhealthy"), "unhealthy"),
])
# Проверяет ошибку остановленного или unhealthy контейнера.
def test_wait_failures(docker, clock, response, message):
    docker.return_value = response
    clock(0, 1)
    with pytest.raises(DockerError, match=message):
        wait_container("app", 60)


# Проверяет переход HEALTHCHECK из starting в healthy.
def test_wait_healthy(docker, clock):
    docker.side_effect = [state(health="starting"), state(health="healthy")]
    clock(0, 1, 2, 2)
    wait_container("app", 60)


# Проверяет ошибку, если контейнер не готов до дедлайна.
def test_wait_timeout(docker, clock):
    docker.return_value = state(health="starting")
    clock(0, 30)
    with pytest.raises(DockerError, match="не запустился за 20 с"):
        wait_container("app", 20)


# Проверяет полный успешный порядок команд и очистку.
def test_check_docker_success(project, docker, monkeypatch):
    wait = Mock()
    monkeypatch.setattr(docker_ops, "wait_container", wait)
    check_docker(project, project / "Dockerfile", build_timeout=100)

    assert commands(docker) == ["version", "build", "run", "rm", "rmi"]
    build = docker.call_args_list[1]
    assert build.kwargs["cwd"] == project
    assert build.kwargs["timeout"] == 100
    tag = build.args[0][-2]
    assert docker.call_args_list[-1].args[0] == ["docker", "rmi", tag]
    assert wait.call_args.args[1] == 60


# Проверяет очистку после ошибки проверки контейнера.
def test_check_docker_cleans_up_after_failure(project, docker, monkeypatch):
    error = DockerError("Контейнер получил статус unhealthy")
    monkeypatch.setattr(docker_ops, "wait_container", Mock(side_effect=error))
    with pytest.raises(DockerError) as raised:
        check_docker(project, project / "Dockerfile")
    assert raised.value is error
    assert commands(docker)[-2:] == ["rm", "rmi"]


# Проверяет очистку после Ctrl+C.
def test_check_docker_cleans_up_after_interrupt(project, docker, monkeypatch):
    monkeypatch.setattr(docker_ops, "wait_container",
                        Mock(side_effect=KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        check_docker(project, project / "Dockerfile")
    assert commands(docker)[-2:] == ["rm", "rmi"]


# Проверяет, что ошибка операции важнее ошибки очистки.
def test_cleanup_error_keeps_original_error(project, docker, caplog):
    docker.side_effect = [completed(), completed(code=1),
                          completed(code=1), completed(code=1)]
    with pytest.raises(DockerError, match="docker build"):
        check_docker(project, project / "Dockerfile")
    assert "docker rmi завершился с кодом 1" in caplog.text


# Проверяет сообщение о неудачной очистке после успеха.
def test_cleanup_error_after_success(project, docker, monkeypatch):
    monkeypatch.setattr(docker_ops, "wait_container", Mock())
    docker.side_effect = [completed(), completed(), completed(),
                          completed(), completed(code=1)]
    with pytest.raises(DockerError, match="Не удалось удалить ресурсы"):
        check_docker(project, project / "Dockerfile")


@pytest.mark.parametrize(("dockerfile", "kwargs", "message"), [
    ("missing", {}, "Dockerfile не найден"),
    ("Dockerfile", {"build_timeout": 0}, "Таймаут сборки"),
    ("Dockerfile", {"startup_timeout": 5}, "не меньше 10 с"),
])
# Проверяет отказ до обращения к Docker при неверных параметрах.
def test_invalid_arguments(project, docker, dockerfile, kwargs, message):
    with pytest.raises(DockerError, match=message):
        check_docker(project, project / dockerfile, **kwargs)
    docker.assert_not_called()


# Проверяет запрет относительных путей.
def test_relative_path_is_rejected(docker):
    with pytest.raises(DockerError, match="абсолютными"):
        check_docker(Path("app"), Path("app/Dockerfile"))


# Проверяет запрет Dockerfile вне проекта.
def test_dockerfile_outside_project(project, tmp_path_factory, docker):
    other = tmp_path_factory.mktemp("other") / "Dockerfile"
    other.touch()
    with pytest.raises(DockerError, match="вне проекта"):
        check_docker(project, other)


# Проверяет обработку отказа ОС в запуске Docker.
def test_permission_denied(docker):
    docker.side_effect = PermissionError("denied")
    with pytest.raises(DockerError, match="запустить") as caught:
        run_docker(["version"], 5)
    assert caught.value.__cause__ is docker.side_effect


# Проверяет фильтрацию секретов из stdout и stderr в логе.
def test_failed_build_filters_both_streams(docker, caplog):
    docker.return_value = subprocess.CompletedProcess(
        [], 1, "TOKEN=one-secret", "build failed\npassword: two-secret")
    caplog.set_level("DEBUG")
    with pytest.raises(DockerError):
        run_docker(["build"], 30)
    assert "secret" not in caplog.text
    assert "build failed" in caplog.text


@pytest.mark.parametrize("kind", ["parent", "link"])
# Проверяет, что ни «..», ни ссылка не позволяют взять Dockerfile вне проекта.
def test_dockerfile_alias_outside_project(tmp_path, docker, kind):
    root = tmp_path / "web"
    root.mkdir()
    outside = tmp_path / "Containerfile"
    outside.touch()
    file = root / ".." / outside.name
    if kind == "link":
        file = root / "Dockerfile"
        file.symlink_to(outside)
    with pytest.raises(DockerError, match="вне проекта"):
        check_docker(root, file)
    docker.assert_not_called()


# Ссылка на сам каталог проекта допустима, если Dockerfile лежит внутри.
def test_symlink_to_project(tmp_path, project, docker, monkeypatch):
    alias = tmp_path / "alias"
    alias.symlink_to(project, target_is_directory=True)
    monkeypatch.setattr(docker_ops, "wait_container", Mock())
    check_docker(alias, project / "Dockerfile")
    assert "build" in commands(docker)


@pytest.mark.parametrize("body", [
    "not-json", "null", "[]", "{}", '{"Status":"exited"}',
    '{"Status":"running","Health":{}}',
    '{"Status":"running","Health":{"Status":"invalid"}}',
])
# Проверяет защиту от некорректного JSON ответа inspect.
def test_bad_inspect_output(docker, body):
    docker.return_value = completed(stdout=body)
    with pytest.raises(DockerError, match="inspect"):
        wait_container("demo", 10)


@pytest.mark.parametrize("health", [None, "healthy"])
# Проверяет, что поздний ответ не даёт ложный успех.
def test_late_inspect_cannot_report_success(docker, clock, health):
    docker.return_value = state(health=health)
    clock(0, 25)
    with pytest.raises(DockerError, match="за 10 с"):
        wait_container("demo", 10)
    assert docker.call_args.kwargs["timeout"] == 10


# Проверяет передачу оставшегося времени в inspect.
def test_remaining_inspect_budget(docker, clock):
    docker.side_effect = [state(health="starting"), state(health="healthy")]
    clock(0, 8, 9.25, 10)
    wait_container("demo", 10)
    assert docker.call_args.kwargs["timeout"] == 0.75


# Проверяет, что sleep не продлевает общий дедлайн.
def test_sleep_cannot_extend_deadline(docker, clock):
    docker.return_value = state(health="starting")
    clock(0, 9.75, 10.1)
    with pytest.raises(DockerError, match="за 10 с"):
        wait_container("demo", 10)
    docker_ops.time.sleep.assert_called_once_with(0.25)
    docker.assert_called_once()


# Проверяет успех ровно на границе 10 секунд.
def test_stable_at_exact_deadline(docker, clock):
    docker.return_value = state()
    clock(0, 10)
    wait_container("demo", 10)


# Проверяет особый сценарий с docker wait на оставшееся время.
def test_minimum_timeout_without_healthcheck(docker, clock):
    clock(0, 0.25)
    docker.side_effect = [state(), subprocess.TimeoutExpired("wait", 9.75)]
    wait_container("demo", 10)
    assert commands(docker) == ["inspect", "wait"]
    assert docker.call_args.kwargs["timeout"] == 9.75


@pytest.mark.parametrize(("response", "message"), [
    (completed(stdout="0"), "остановился"),
    (completed(code=1), "docker wait"),
])
# Проверяет остановку контейнера или ошибку команды wait.
def test_wait_stopped_or_failed(docker, clock, response, message):
    clock(0, 1)
    docker.side_effect = [state(), response]
    with pytest.raises(DockerError, match=message):
        wait_container("demo", 10)


# Проверяет ошибку отсутствующего проекта.
def test_missing_project_directory(tmp_path, docker):
    with pytest.raises(DockerError, match="Каталог проекта"):
        check_docker(tmp_path / "absent", tmp_path / "Dockerfile")
    docker.assert_not_called()


# Проверяет ошибку разрешения пути.
def test_dockerfile_resolution_error(project, docker, monkeypatch):
    monkeypatch.setattr(Path, "resolve", Mock(side_effect=PermissionError()))
    with pytest.raises(DockerError, match="проверить путь"):
        check_docker(project, project / "Dockerfile")
    docker.assert_not_called()


# Если к концу ожидания статус всё ещё starting, контейнер не готов.
def test_not_ready_at_deadline(docker, clock):
    clock(0, 10)
    docker.return_value = state(health="starting")
    with pytest.raises(DockerError, match="за 10 с"):
        wait_container("demo", 10)
