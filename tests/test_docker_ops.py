import json
from pathlib import Path
import subprocess
from unittest.mock import Mock

import pytest

import docker_ops
from docker_ops import DockerError, check_docker, run_docker, wait_container


def completed(code=0, stdout=""):
    return subprocess.CompletedProcess([], code, stdout, "")


def state(status="running", health=None, code=0):
    data = {"Status": status, "ExitCode": code}
    if health:
        data["Health"] = {"Status": health}
    return completed(stdout=json.dumps(data))


@pytest.fixture
def project(tmp_path):
    (tmp_path / "Dockerfile").write_text("FROM python:3.14-slim\n")
    return tmp_path


@pytest.fixture
def docker(monkeypatch):
    run = Mock(return_value=completed())
    monkeypatch.setattr(docker_ops.subprocess, "run", run)
    monkeypatch.setattr(docker_ops.time, "sleep", Mock())
    return run


@pytest.fixture
def clock(monkeypatch):
    def set_times(*times):
        monkeypatch.setattr(docker_ops.time, "monotonic",
                            Mock(side_effect=times))
    return set_times


def commands(docker):
    return [call.args[0][1] for call in docker.call_args_list]


def test_run_docker_returns_output(docker):
    docker.return_value = completed(stdout=" 27.0 \n")
    assert run_docker(["version"], 5) == "27.0"
    assert docker.call_args.args[0] == ["docker", "version"]
    assert docker.call_args.kwargs["timeout"] == 5


@pytest.mark.parametrize(("error", "message"), [
    (FileNotFoundError("docker"), "Docker CLI не найден"),
    (subprocess.TimeoutExpired("docker", 5), "истёк таймаут 5 с"),
])
def test_run_docker_process_errors(docker, error, message):
    docker.side_effect = error
    with pytest.raises(DockerError, match=message) as raised:
        run_docker(["build"], 5)
    assert raised.value.__cause__ is error


def test_run_docker_nonzero_code(docker):
    docker.return_value = completed(code=1)
    with pytest.raises(DockerError, match="docker build завершился с кодом 1"):
        run_docker(["build"], 5)


def test_wait_without_healthcheck_needs_ten_seconds(docker, clock):
    docker.return_value = state()
    clock(0, 0, 5, 10)
    wait_container("app", 60)
    assert docker.call_count == 3


@pytest.mark.parametrize(("response", "message"), [
    (state("exited", code=3), "остановился с кодом 3"),
    (state(health="unhealthy"), "unhealthy"),
])
def test_wait_failures(docker, clock, response, message):
    docker.return_value = response
    clock(0, 1)
    with pytest.raises(DockerError, match=message):
        wait_container("app", 60)


def test_wait_healthy(docker, clock):
    docker.side_effect = [state(health="starting"), state(health="healthy")]
    clock(0, 1, 2)
    wait_container("app", 60)


def test_wait_timeout(docker, clock):
    docker.return_value = state(health="starting")
    clock(0, 30)
    with pytest.raises(DockerError, match="не запустился за 20 с"):
        wait_container("app", 20)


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


def test_check_docker_cleans_up_after_failure(project, docker, monkeypatch):
    error = DockerError("Контейнер получил статус unhealthy")
    monkeypatch.setattr(docker_ops, "wait_container", Mock(side_effect=error))
    with pytest.raises(DockerError) as raised:
        check_docker(project, project / "Dockerfile")
    assert raised.value is error
    assert commands(docker)[-2:] == ["rm", "rmi"]


def test_check_docker_cleans_up_after_interrupt(project, docker, monkeypatch):
    monkeypatch.setattr(docker_ops, "wait_container",
                        Mock(side_effect=KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        check_docker(project, project / "Dockerfile")
    assert commands(docker)[-2:] == ["rm", "rmi"]


def test_cleanup_error_keeps_original_error(project, docker, caplog):
    docker.side_effect = [completed(), completed(code=1),
                          completed(code=1), completed(code=1)]
    with pytest.raises(DockerError, match="docker build"):
        check_docker(project, project / "Dockerfile")
    assert "docker rmi завершился с кодом 1" in caplog.text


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
def test_invalid_arguments(project, docker, dockerfile, kwargs, message):
    with pytest.raises(DockerError, match=message):
        check_docker(project, project / dockerfile, **kwargs)
    docker.assert_not_called()


def test_relative_path_is_rejected(docker):
    with pytest.raises(DockerError, match="абсолютными"):
        check_docker(Path("app"), Path("app/Dockerfile"))


def test_dockerfile_outside_project(project, tmp_path_factory, docker):
    other = tmp_path_factory.mktemp("other") / "Dockerfile"
    other.touch()
    with pytest.raises(DockerError, match="вне проекта"):
        check_docker(project, other)
