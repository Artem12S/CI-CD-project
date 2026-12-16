# Полный deploy на одном ноутбуке

Пример для macOS и Linux. Утилита проверяет копию проекта, запускает
тесты на компьютере и в Docker, создаёт архив и передаёт его в локальный
контейнер OpenSSH. Системный SSH-сервер включать не нужно.

На каждом ноутбуке выполните [установку](README.md#установка).
Понадобятся Git, Python 3.14, Docker для Linux-контейнеров и `ssh-keygen`.
Заранее скачайте образы и зависимости, пройдя все шаги с интернетом.
Команды выполняйте в одном терминале из корня ветки `dev` с активной
`.venv`. Если используете Colima, сначала выполните `colima start`.

## 1. Подготовить копию проекта

```sh
docker version
DEMO=$(mktemp -d)
mkdir "$DEMO/app"
git archive HEAD | tar -xf - -C "$DEMO/app"
printf '{"mode":"demo"}\n' > "$DEMO/app/settings.json"
printf 'mode: demo\n' > "$DEMO/app/config.yaml"
printf 'DEBUG=No\nSSH_KEY_PATH=../key\n' > "$DEMO/app/.env"
printf '.env\n**/__pycache__\n.pytest_cache\n*.db\n' > "$DEMO/app/.dockerignore"
touch "$DEMO/app/demo.db"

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

Команда `git archive` копирует файлы последнего коммита. Docker отмечает
контейнер как `healthy` только после успешного запуска pytest.

## 2. Запустить временный сервер

```sh
docker build -q -t ci-demo-sftp - <<'EOF'
FROM alpine:3.22
RUN apk add --no-cache openssh && adduser -D demo && passwd -d demo
CMD ["sh","-c","ssh-keygen -A && exec /usr/sbin/sshd -D -e -o AuthenticationMethods=publickey -o AuthorizedKeysFile=/etc/ssh/demo.pub -o ForceCommand=internal-sftp"]
EOF
ssh-keygen -q -t ed25519 -N '' -f "$DEMO/key"
SFTP=$(docker run --rm -d -p 127.0.0.1::22 ci-demo-sftp)
PORT=$(docker port "$SFTP" 22/tcp | cut -d: -f2)
docker exec -i "$SFTP" sh -c 'cat > /etc/ssh/demo.pub' < "$DEMO/key.pub"
for i in 1 2 3 4 5; do
  if docker exec "$SFTP" test -s /etc/ssh/ssh_host_ed25519_key.pub; then break; fi
  sleep 1
done
docker exec "$SFTP" cat /etc/ssh/ssh_host_ed25519_key.pub |
  sed "s/^/[127.0.0.1]:$PORT /" > "$DEMO/known_hosts"
```

Docker выбирает свободный порт на локальном интерфейсе. Закрытый ключ
лежит за пределами проекта. Открытый ключ сервера получаем из контейнера.

## 3. Показать полный цикл

```sh
python main.py deploy --project "$DEMO/app" --startup-timeout 90 -v \
  --host 127.0.0.1 --port "$PORT" --user demo --remote-dir /home/demo \
  --known-hosts "$DEMO/known_hosts" --exclude '*.db' \
  --output "$DEMO/release.tar.gz" --log-file "$DEMO/deploy.log"
```

Покажите шесть шагов в терминале и строку с результатом pytest в журнале.
Сравните полученный архив с исходным и проверьте список файлов.

```sh
grep 'passed in' "$DEMO/deploy.log"
docker exec "$SFTP" cat /home/demo/release.tar.gz > "$DEMO/received.tar.gz"
cmp "$DEMO/release.tar.gz" "$DEMO/received.tar.gz" && echo "Файлы совпадают"
tar -tzf "$DEMO/received.tar.gz"
```

В архиве должны быть исходники, Dockerfile, JSON и YAML. Файлы `.env`,
`demo.db` и закрытый ключ в архив попасть не должны. При повторном показе
используйте новое имя архива или повторите подготовку с начала.

## 4. Показать ошибку

Повредите YAML в копии. Проверка укажет строку и столбец, а команда
завершится с кодом 1. Последняя команда восстанавливает файл.

```sh
printf 'mode: ]\n' > "$DEMO/app/config.yaml"
python main.py check --only config --project "$DEMO/app"
echo "$?"
printf 'mode: demo\n' > "$DEMO/app/config.yaml"
```

## После показа

Остановите сервер и удалите временный закрытый ключ. Копия, журнал
и архив останутся во временной папке.

```sh
docker stop "$SFTP"
rm "${DEMO:?}/key"
unset SFTP DEMO PORT
```
