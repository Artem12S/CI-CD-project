# CI-CD-project

Утилита проверяет конфигурацию Python-проекта, запускает pytest, собирает
Docker-образ и проверяет запуск контейнера. После успешных проверок
команда `deploy` создаёт архив исходников и отправляет его по SFTP.

| Команда | Что делает |
| --- | --- |
| `check` | Проверяет JSON, YAML, настройки `.env` и запускает тесты |
| `build` | Собирает образ и проверяет запуск контейнера |
| `package` | Проверяет `.env` и создаёт локальный архив `.tar.gz` |
| `deploy` | Выполняет все проверки, собирает архив и передаёт его на сервер |

Команда `deploy` завершает работу после передачи файла. Распаковку и запуск
приложения на сервере выполняют отдельно.

## Установка

Понадобятся Git и Python 3.14 с поддержкой `venv` и `pip` на macOS или Linux.
Для `build` и `deploy` нужен работающий Docker. Первую проверку можно
выполнить без Docker и SSH-сервера.

```sh
git clone https://github.com/Artem12S/CI-CD-project.git
cd CI-CD-project
python3.14 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python main.py --help
```

Команды ниже выполняются из корня репозитория. При открытии нового терминала
перейдите в папку `CI-CD-project` и снова активируйте окружение командой
`. .venv/bin/activate`.

## Первый запуск

Проверьте саму утилиту. Она запустит собственные тесты в отдельном процессе.

```sh
python main.py check --only tests --project . -v
```

При успехе в терминале появится `Тесты прошли`. В начале вывода указан путь
к журналу с подробным результатом pytest и длительностью проверки.

## Проверка проекта

Предположим, приложение находится в соседней папке `web-app`. Установите
его зависимости и pytest в окружение приложения. Передайте путь к Python
из этого окружения через `--python`.

```sh
python main.py check --only tests --project ../web-app \
  --python ../web-app/.venv/bin/python --test-timeout 120 \
  --log-file logs/web-app.log
```

По умолчанию используется Python, запустивший утилиту. На тесты отводится
300 секунд. Если pytest не нашёл ни одного теста, проверка считается неудачной.
Запускайте тесты и сборки только для проектов, коду которых доверяете.

### Конфигурации и настройки окружения

Для полной проверки `check`, упаковки `package` и отправки `deploy`
создайте в корне приложения файл `.env`.
Укажите путь к существующему закрытому ключу. Относительный путь к ключу
отсчитывается от корня приложения. Другой файл настроек можно задать
через `--env-file`.

```dotenv
DEBUG=No
SSH_KEY_PATH=~/.ssh/deploy_key
```

Флаг `DEBUG` (или `Debug`) должен иметь значение `No` в любом регистре.
Каждую переменную задайте один раз. Поддерживаются кавычки и комментарии
после пробела. Утилита проверяет доступность файла ключа для чтения.
Для подключения по SSH нужен действующий ключ без парольной фразы.

Для `check --only config` и `check --only tests` файл `.env` не требуется.
Проверка конфигураций рекурсивно читает файлы UTF-8 с расширениями
`.json`, `.yaml` и `.yml` в любом регистре, включая все документы внутри
одного YAML-файла.

```sh
python main.py check --only config --project ../web-app
python main.py check --only env --project ../web-app
python main.py check --project ../web-app --python ../web-app/.venv/bin/python
```

## Создание архива

```sh
python main.py package --project ../web-app --exclude '*.sqlite3' --exclude 'data/uploads'
```

По умолчанию архив получает уникальное имя в `artifacts/` в каталоге
запуска. Для `--output` выберите свободное имя с расширением `.tar.gz`.
Архив содержит файлы с путями относительно корня приложения.

- При проверке конфигураций и упаковке утилита пропускает символические
  ссылки, специальные файлы и каталоги `.git`, `.venv`, `venv`, `__pycache__`,
  `.pytest_cache`, `node_modules`, `logs` и `artifacts` на любой глубине.
- Архиватор также исключает выбранный файл окружения, ключ, журнал,
  `.env`, `.env.*` (кроме `.env.example`), стандартные имена ключей SSH,
  `*.key`, `*.pem` и `*.log`.
- Повторяйте `--exclude` для баз данных, загрузок и старых архивов.
  Утилита применяет шаблон без `/` к имени, а шаблон с `/` к пути от корня проекта.
  Заключайте шаблоны в кавычки, чтобы их обрабатывала утилита.

Проверьте содержимое `.env.example` и других файлов с настройками перед
отправкой. Список файлов готового архива можно посмотреть командой
`tar -tzf путь-к-архиву.tar.gz`.

## Проверка Docker

Запустите Docker Engine. Убедитесь, что `docker version` показывает разделы
`Client` и `Server`. В корне проверяемого приложения должен быть `Dockerfile`.

```sh
python main.py build --project ../web-app --startup-timeout 90 -v
```

Утилита собирает образ с уникальным тегом и запускает контейнер в фоне.
Если задан `HEALTHCHECK`, она ждёт статуса `healthy`. Иначе контейнер
должен проработать 10 секунд. После проверки утилита удаляет контейнер
и тег образа. При ошибке или прерывании она также пытается их удалить.

| Параметр | Значение по умолчанию |
| --- | --- |
| `--dockerfile` | `Dockerfile` в корне приложения. Можно указать другой файл внутри проекта |
| `--build-timeout` | 600 секунд на сборку |
| `--startup-timeout` | 60 секунд на запуск, минимум 10 |

Dockerfile должен оставаться внутри проекта после раскрытия ссылок.
Держите ключ SSH за пределами проекта. Добавьте в `.dockerignore` целевого
приложения локальные настройки и секреты, особенно если используете `COPY . .`.
Правила `.gitignore` и исключения архива не меняют состав контекста Docker.

## Полный цикл с отправкой по SSH

Подготовьте `.env`, Dockerfile и файл `known_hosts`
с проверенным ключом сервера. Для пользователя SSH нужен доступ на запись
в существующий каталог сервера. Замените адрес, логин и пути своими.

```sh
python main.py deploy --project ../web-app --python ../web-app/.venv/bin/python \
  --host server.example.org --user deploy --remote-dir /srv/releases \
  --known-hosts ~/.ssh/known_hosts --exclude '*.sqlite3' -v
```

По умолчанию используются `~/.ssh/known_hosts`, порт 22 (`--port`) и таймаут
30 секунд на каждую операцию SSH (`--ssh-timeout`). Укажите абсолютный
путь в `--remote-dir`. Утилита передаёт архив под временным именем,
проверяет размер и переименовывает файл. Если имя занято, передача
завершается ошибкой. При сбое локальный архив остаётся на диске.

<details>
<summary>Повторная отправка готового архива через Python</summary>

Для повторной отправки готового файла вызовите [`send_archive`](ssh_transfer.py).

```python
from pathlib import Path, PurePosixPath
from ssh_transfer import TransferError, send_archive

try:
    remote = send_archive(
        Path("release.tar.gz").resolve(),
        host="server.example.org",
        user="deploy",
        remote_dir=PurePosixPath("/srv/releases"),
        key_path=Path.home() / ".ssh" / "deploy_key",
        known_hosts=Path.home() / ".ssh" / "known_hosts",
    )
except TransferError as error:
    raise SystemExit(str(error))

print(remote)
```

Укажите абсолютные пути к ключу, архиву и `known_hosts`.

</details>

## Журнал и диагностика

Относительные пути в аргументах CLI отсчитываются от каталога запуска.
Указывайте параметры после имени команды. Справка по отдельной команде
доступна через флаг `--help`, например `python main.py deploy --help`.

| Параметр | Действие |
| --- | --- |
| `--project` | Выбирает каталог приложения. По умолчанию текущий |
| `--log-file` | Создаёт новый файл или дополняет журнал утилиты. По умолчанию создаётся `logs/run-<uuid>.log` |
| `-v`, `--verbose` | Показывает параметры выполняемых шагов |
| `-q`, `--quiet` | Оставляет в терминале предупреждения и ошибки |

Флаги `-v` и `-q` нельзя использовать вместе.
Для `--log-file` выберите отдельный путь. Утилита отклоняет ссылки,
файлы JSON и YAML, совпадения с входными файлами и существующие файлы
без признаков журнала программы. При сбое записи текущая операция может
завершиться, но следующие шаги не запускаются и CLI сообщает об ошибке.

Подробная диагностика Paramiko остаётся в журнале. Из вывода pytest и
ошибок Docker удаляются известные форматы секретов. Перед публикацией
проверьте журнал вручную, поскольку произвольные секреты могут остаться.

| Код завершения | Значение |
| --- | --- |
| `0` | Успех или вывод справки |
| `1` | Ошибка запуска или выполнения проверки |
| `2` | Ошибка в аргументах команды |
| `130` | Прерывание с клавиатуры |

## Тесты и демонстрация

```sh
pytest -q
python -m tests.demo
```

Тесты утилиты запускаются без Docker и SSH-сервера. Команда `python -m tests.demo`
показывает порядок шагов `deploy` на временном проекте. Она действительно
запускает pytest, а проверку конфигураций, Docker, упаковку и отправку имитирует.

<details>
<summary>Полный deploy на одном компьютере с Docker и OpenSSH</summary>

Пример для macOS и Linux. Утилита проверяет копию проекта, запускает
тесты на компьютере и в Docker, создаёт архив и передаёт его в локальный
контейнер OpenSSH. Системный SSH-сервер включать не нужно.

После установки выполните команды в одном терминале из корня репозитория
с активной `.venv`. Понадобятся `ssh-keygen`, Docker для Linux-контейнеров
и интернет для загрузки образов и зависимостей. Если используете Colima,
сначала выполните `colima start`.

### 1. Подготовить копию проекта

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

### 2. Запустить временный сервер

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

### 3. Запустить deploy

```sh
python main.py deploy --project "$DEMO/app" --startup-timeout 90 -v \
  --host 127.0.0.1 --port "$PORT" --user demo --remote-dir /home/demo \
  --known-hosts "$DEMO/known_hosts" --exclude '*.db' \
  --output "$DEMO/release.tar.gz" --log-file "$DEMO/deploy.log"
```

Проверьте результат pytest в журнале.
Сравните полученный архив с исходным и проверьте список файлов.

```sh
grep 'passed in' "$DEMO/deploy.log"
docker exec "$SFTP" cat /home/demo/release.tar.gz > "$DEMO/received.tar.gz"
cmp "$DEMO/release.tar.gz" "$DEMO/received.tar.gz" && echo "Файлы совпадают"
tar -tzf "$DEMO/received.tar.gz"
```

В архиве должны быть исходники, Dockerfile, JSON и YAML. Файлы `.env`,
`demo.db` и закрытый ключ в архив попасть не должны. При повторном запуске
используйте новое имя архива или повторите подготовку с начала.

### 4. Проверить обработку ошибки

Повредите YAML в копии. Проверка укажет строку и столбец, а команда
завершится с кодом 1. Последняя команда восстанавливает файл.

```sh
printf 'mode: ]\n' > "$DEMO/app/config.yaml"
python main.py check --only config --project "$DEMO/app"
echo "$?"
printf 'mode: demo\n' > "$DEMO/app/config.yaml"
```

### Завершить демонстрацию

Остановите сервер и удалите временный закрытый ключ. Копия, журнал
и архив останутся во временной папке.

```sh
docker stop "$SFTP"
rm "${DEMO:?}/key"
unset SFTP DEMO PORT
```

</details>
