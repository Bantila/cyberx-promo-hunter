# Развёртывание CyberX Promo Hunter на Ubuntu 24.04

После настройки VPS будет читать посты и правки одного Telegram-канала и отправлять карточки подписчикам в личный чат. Для запуска нужны SSH-доступ к серверу, обычный Linux-пользователь с sudo, аккаунт Telegram для чтения канала и отдельный Telegram-бот. Домен и входящий порт для бота не нужны. Серверу нужен исходящий доступ к Telegram, а для сборки — к реестру Docker и PyPI.

## 1. Перенесите проект на сервер

В PowerShell на своём ПК откройте папку проекта. Замените значение первой строки на свой SSH-адрес. Команды упакуют файлы текущего коммита, включая Dockerfile и Compose. Сессии, локальная среда Python и секреты в коммит не входят.

```powershell
$server = 'ubuntu@АДРЕС_VPS'
New-Item -ItemType Directory -Force .tmp | Out-Null
git archive --format=tar.gz --output=.tmp/hunter-src.tar.gz HEAD Dockerfile .dockerignore compose.yaml requirements.txt hunter.py promo.py config.example.json
if ($LASTEXITCODE) { throw 'Проверьте, что файлы развёртывания входят в HEAD' }
$sshOptions = @('-o', 'UserKnownHostsFile=.cache/vps-known-hosts', '-o', 'ControlMaster=no')
New-Item -ItemType Directory -Force .cache | Out-Null
scp @sshOptions .tmp/hunter-src.tar.gz "${server}:hunter-src.tar.gz"
if ($LASTEXITCODE) { throw 'Передача архива по SSH не удалась' }
ssh @sshOptions $server
```

При первом подключении сверьте отпечаток ключа сервера с указанным провайдером VPS. Локальная запись о ключе сохраняется в .cache проекта. Далее все команды выполняйте **в SSH-сеансе на VPS** под обычным пользователем. Для первого запуска используйте отдельную пустую папку.

```bash
mkdir -p ~/cyberx-promo-hunter
cd ~/cyberx-promo-hunter
tar -xzf ~/hunter-src.tar.gz
ls Dockerfile compose.yaml config.example.json
```

## 2. Установите Docker и Compose

Если команды `sudo docker info` и `sudo docker compose version` уже работают, переходите к шагу 3. На чистом Ubuntu 24.04 подключите официальный репозиторий Docker. Если уже установлены другие пакеты Docker или containerd, сначала проверьте раздел о конфликтах в инструкции поставщика. [Установка Docker Engine на Ubuntu](https://docs.docker.com/engine/install/ubuntu/)

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl nano
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: noble
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo docker compose version
```

## 3. Настройте аккаунт и получателей

```bash
cd ~/cyberx-promo-hunter
umask 077
mkdir -p secrets data
chmod 700 secrets data
printf 'HUNTER_UID=%s\nHUNTER_GID=%s\n' "$(id -u)" "$(id -g)" > .env
cp -n config.example.json secrets/config.json
nano secrets/config.json
```

| Поле | Что указать |
|---|---|
| `api_id`, `api_hash` | Пару из раздела **API development tools** на my.telegram.org. Первое значение — число, второе — строка. [Получение данных приложения](https://core.telegram.org/api/obtaining_api_id) |
| `bot_token` | Токен отдельного бота, созданного через /newbot у BotFather. Остановите другие экземпляры, которые опрашивают этого бота. [Создание бота](https://core.telegram.org/bots/features#creating-a-new-bot) |
| `channel_username` | Имя публичного канала без @. Для проверки всей цепочки можно начать со своего публичного тестового канала. Аккаунт чтения должен быть подписан на выбранный канал. |
| `channel_id` | При первом входе оставьте `null`. На следующем шаге программа напечатает положительное число для этого поля. |
| `allowed_users` | Список положительных числовых Telegram ID людей, которым разрешена подписка. Каждый из них затем отправляет /start боту в личном чате. |

## 4. Соберите образ и войдите в Telegram

```bash
sudo docker compose config --quiet
sudo docker compose build
sudo docker compose run --rm hunter login
```

Введите в SSH-терминале телефон аккаунта чтения, код входа и, если включена двухэтапная проверка, пароль Telegram. После успешного входа появится строка вида `Канал @имя, channel_id = …`. Сверьте имя, откройте `nano secrets/config.json` и замените `null` выведенным числом без кавычек. Файл `data/reader.session` позволяет сервису подключаться после перезапуска. Доступ к нему должен быть только у владельца и администратора VPS. Для хранения с защитой при копировании диска используйте зашифрованный том. [Сессии Telethon](https://docs.telethon.dev/en/stable/concepts/sessions.html)

Если свой числовой ID неизвестен, отправьте боту любое сообщение в личном чате. До первого запуска polling можно посмотреть поле `message.from.id` методом getUpdates. Следующая команда читает токен из конфигурации и выводит только ID отправителей личных сообщений. Внесите нужный ID вместо числа-примера в allowed_users. [Формат обновлений Bot API](https://core.telegram.org/bots/api#getupdates)

```bash
sudo docker compose run --rm -T --entrypoint python hunter - <<'PY'
import asyncio, json
from aiogram import Bot
async def main():
    with open("secrets/config.json") as f:
        token = json.load(f)["bot_token"]
    async with Bot(token) as bot:
        for update in await bot.get_updates(timeout=3):
            msg = update.message
            if msg and msg.chat.type == "private" and msg.from_user:
                print(msg.from_user.id)
asyncio.run(main())
PY
```

## 5. Запустите и проверьте доставку

```bash
sudo docker compose up -d
sudo docker compose ps -a
sudo docker compose logs --tail=50 hunter
```

1. Проверьте, что контейнер остаётся в состоянии `Up`. Пустой журнал при обычной работе возможен.
2. Откройте личный чат своего бота и отправьте /start. Ожидаемый ответ — «Уведомления CyberX включены». Это проверяет токен, доставку команд и список разрешённых пользователей.
3. Для полной проверки опубликуйте в своём тестовом канале сообщение «🎁 Промокод: Demo-42», скрыв сам код спойлером. Дождитесь карточки с кодом и ссылкой. Отредактируйте пост, заменив код на Demo-43. Дождитесь карточки об обновлении. На канале CyberX дождитесь следующей подходящей публикации. При первом запуске сервис пропускает архив.
4. Если начинали с тестового канала, остановите сервис, укажите в конфигурации имя канала CyberX, выполните `sudo docker compose run --rm hunter login`, внесите выведенный ID и повторите `sudo docker compose up -d`.

## Обновление, резервная копия и остановка

Перед обновлением остановите экземпляр и сделайте согласованную копию базы, сессии и конфигурации. Архив содержит действующие секреты. Храните его в закрытом каталоге, для переноса используйте шифрование.

```bash
cd ~/cyberx-promo-hunter
sudo docker compose stop
umask 077
mkdir -p backups
tar -czf "backups/hunter-$(date -u +%Y%m%dT%H%M%SZ).tar.gz" data secrets .env
```

Передайте новый архив исходников по шагу 1, распакуйте в ту же папку, затем выполните `sudo docker compose up -d --build` и повторите проверку /start. Для обычного перезапуска достаточно `sudo docker compose restart hunter`. Чтобы выключить сервис до ручного запуска, используйте `sudo docker compose stop`. После перезагрузки VPS ранее работавший контейнер запускается по политике unless-stopped. [Политики перезапуска Docker](https://docs.docker.com/engine/containers/start-containers-automatically/)

При восстановлении разверните ту же версию исходников в отдельной папке, остановите старый экземпляр, распакуйте сохранённый архив в новую папку. Если изменился Linux-пользователь, заново создайте .env с его UID/GID и передайте ему права на data и secrets. Запустите один экземпляр и проверьте /start и следующую карточку.

## Если сервис не работает

| Симптом | Что проверить |
|---|---|
| Контейнер постоянно перезапускается | Посмотрите `sudo docker compose logs --tail=50 hunter`. При сообщении о первичном входе остановите сервис и повторите шаг 4. |
| «Проверьте channel_id» | Сверьте имя канала и положительный ID, который напечатал login. Для режима run аккаунт чтения должен состоять в канале. |
| Ошибка PermissionError | Сравните `id -u`, `id -g`, содержимое .env и `ls -ldn data secrets`. Команды создания каталогов выполняются от того же обычного пользователя, чей UID передан контейнеру. |
| Бот молчит на /start | Используйте личный чат, проверьте свой числовой ID в allowed_users, токен нужного бота и отсутствие другого polling-процесса или webhook для этого токена. После редактирования JSON перезапустите контейнер. |
| /start работает, но карточек нет | Проверьте имя канала, подписку аккаунта чтения и публикацию после запуска. При восстановлении сервис дочитывает новые посты и сверяет последние 50 сообщений на пропущенные правки. |
