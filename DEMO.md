# Локальная демонстрация за три шага

Проверим копию проекта, запустим её тесты в Docker и передадим архив
на SFTP-сервер на том же ноутбуке. В `integration-ac` архив создаёт Git,
а отправку выполняет `send_archive`. Это отдельные проверки, полный `deploy`
пока недоступен.

## Подготовка на каждом ноутбуке

Подойдёт Unix-система с Python 3.14, Git, `ssh-keygen` и Docker для
Linux-контейнеров. Выполните [установку](README.md#установка).
Все команды запускайте в одном терминале из корня репозитория
с активной `.venv`. Если используете Colima, сначала выполните `colima start`.
Нужен свободный локальный порт 2222. Заранее пройдите все шаги с интернетом,
чтобы скачать образы и зависимости. Перед показом повторите подготовку.

<details>
<summary>1. Подготовить копию проекта и Dockerfile</summary>

```sh
docker version
DEMO=$(mktemp -d)
export DEMO
mkdir "$DEMO/app"
git archive HEAD | tar -xf - -C "$DEMO/app"
git archive --format=tar.gz -o "$DEMO/release.tar.gz" HEAD

cat > "$DEMO/app/Dockerfile" <<'EOF'
FROM python:3.14-slim
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY *.py pytest.ini ./
COPY tests/ tests/
HEALTHCHECK --interval=2s --start-period=60s CMD test -f /tmp/passed
CMD ["sh", "-c", "python -m pytest -q && touch /tmp/passed && sleep 60"]
EOF
```

Контейнер получает статус `healthy` только после успешного pytest. Пауза даёт
утилите время прочитать результат проверки и удалить контейнер.

</details>

<details>
<summary>2. Запустить временный SFTP-сервер</summary>

```sh
docker build -q -t ci-demo-sftp - <<'EOF'
FROM alpine:3.22
RUN apk add --no-cache openssh && adduser -D demo && passwd -d demo
CMD ["sh","-c","ssh-keygen -A && exec /usr/sbin/sshd -D -e -o AuthenticationMethods=publickey -o AuthorizedKeysFile=/etc/ssh/demo.pub -o ForceCommand=internal-sftp"]
EOF
ssh-keygen -q -t ed25519 -N '' -f "$DEMO/key"
SFTP=$(docker run --rm -d -p 127.0.0.1:2222:22 ci-demo-sftp)
docker exec -i "$SFTP" sh -c 'cat > /etc/ssh/demo.pub' < "$DEMO/key.pub"
```

У сервера отдельный тестовый пользователь. Закрытый ключ остаётся
за пределами проекта. Системный SSH-сервер включать не нужно.

</details>

## Что показать

**1. Тесты и сборка.** В журнале видна сводка pytest. После сборки
появится сообщение об успешном запуске и удалении контейнера.

```sh
python main.py check --only tests --project "$DEMO/app" --log-file "$DEMO/test.log" -v
tail -n 6 "$DEMO/test.log"
python main.py build --project "$DEMO/app" --startup-timeout 90 -v
```

**2. Передача по SFTP.** Возьмите открытый ключ сервера прямо из контейнера.
Отправьте архив и сравните полученный файл с оригиналом.

```sh
docker exec "$SFTP" cat /etc/ssh/ssh_host_ed25519_key.pub | sed 's/^/[127.0.0.1]:2222 /' > "$DEMO/known_hosts"
if python - <<'PY'
import os
from pathlib import Path, PurePosixPath
from ssh_transfer import send_archive, TransferError

d = Path(os.environ["DEMO"])
try:
    print(send_archive(d / "release.tar.gz", host="127.0.0.1", port=2222,
                       user="demo", remote_dir=PurePosixPath("/home/demo"),
                       key_path=d / "key", known_hosts=d / "known_hosts"))
except TransferError as error:
    raise SystemExit(str(error))
PY
then
  docker exec "$SFTP" cat /home/demo/release.tar.gz > "$DEMO/received.tar.gz"
  cmp "$DEMO/release.tar.gz" "$DEMO/received.tar.gz" && echo "Файлы совпадают"
fi
```

Ожидаемый результат — `/home/demo/release.tar.gz` и `Файлы совпадают`.
Повторите этот шаг, чтобы показать отказ от перезаписи существующего файла.

**3. Ошибка.** Укажите отсутствующий Dockerfile. Покажите понятное
сообщение в терминале, путь к журналу и код завершения `1`.

```sh
python main.py build --project "$DEMO/app" --dockerfile "$DEMO/app/Missing"
echo "$?"
```

## После показа

Остановите сервер и удалите временный закрытый ключ. Контейнер удалится
автоматически. Копия и журнал останутся во временном каталоге.

```sh
docker stop "$SFTP"
rm "${DEMO:?}/key"
unset SFTP DEMO
```
