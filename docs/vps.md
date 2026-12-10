# Развёртывание CyberX Promo Hunter на Ubuntu 24.04

После настройки VPS будет читать посты и правки одного Telegram-канала и отправлять карточки подписчикам в личный чат. Для запуска нужны SSH-доступ к серверу, обычный Linux-пользователь с sudo, аккаунт Telegram для чтения канала и отдельный Telegram-бот. Домен и входящий порт для бота не нужны. Серверу нужен исходящий доступ к Telegram, а для сборки — к реестру Docker и PyPI.

## 1. Склонируйте проект на VPS

Откройте SSH-терминал на телефоне или компьютере и подключитесь к VPS под обычным пользователем с sudo. Все команды ниже выполняются на сервере.

```bash
sudo apt-get update
sudo apt-get install -y git nano
cd ~
git clone https://github.com/Bantila/cyberx-promo-hunter.git
cd cyberx-promo-hunter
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

## 3. Заполните .env

В отдельном боте, созданном через /newbot у BotFather, скопируйте токен. Для аккаунта чтения получите api_id и api_hash в разделе **API development tools** на my.telegram.org. Подпишитесь этим аккаунтом на канал CyberX. [Получение API ID](https://core.telegram.org/api/obtaining_api_id) · [Создание бота](https://core.telegram.org/bots/features#creating-a-new-bot)

```bash
umask 077
mkdir -p data secrets
chmod 700 data secrets
cp -n .env.example .env
grep -q '^HUNTER_UID=' .env || echo "HUNTER_UID=$(id -u)" >> .env
grep -q '^HUNTER_GID=' .env || echo "HUNTER_GID=$(id -g)" >> .env
nano .env
```

Вставьте значения в API_ID, API_HASH и BOT_TOKEN. Оставьте CHANNEL_USERNAME=cyberxcommunity для канала сети. Для испытания можно указать имя собственного публичного канала без @. При первом входе оставьте CHANNEL_ID пустым, а ALLOWED_USERS=1 замените своим числовым ID после шага 4. HUNTER_UID и HUNTER_GID уже заполнены командами выше. В nano нажмите Ctrl+O, Enter и Ctrl+X.

Если обновляете старую установку с secrets/config.json, сервис продолжит читать настройки Telegram из этого файла. Для нового развёртывания достаточно .env.

## 4. Войдите в Telegram и закрепите канал

```bash
sudo docker compose config --quiet
sudo docker compose build
sudo docker compose run --rm hunter login
```

Введите телефон аккаунта чтения, код Telegram и пароль двухэтапной проверки, если он включён. Программа выведет имя канала, его положительный channel_id и отдельно Telegram ID аккаунта чтения.

Откройте `nano .env`. В CHANNEL_ID впишите ID **канала**. В ALLOWED_USERS впишите ID **своего пользователя**, если хотите получать карточки этим аккаунтом. Дополнительных получателей укажите через запятую. Сохраните файл. Сессия входа хранится в data/reader.session; защищайте её вместе с .env. [Сессии Telethon](https://docs.telethon.dev/en/stable/concepts/sessions.html)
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

Из каталога проекта выполните `git pull --ff-only origin main`, затем `sudo docker compose up -d --build` и повторите проверку /start. После редактирования .env выполните `sudo docker compose up -d --force-recreate`, чтобы контейнер открыл сохранённый файл заново. Для обычного перезапуска достаточно `sudo docker compose restart hunter`. Чтобы выключить сервис до ручного запуска, используйте `sudo docker compose stop`. После перезагрузки VPS ранее работавший контейнер запускается по политике unless-stopped. [Политики перезапуска Docker](https://docs.docker.com/engine/containers/start-containers-automatically/)

При восстановлении разверните ту же версию исходников в отдельной папке, остановите старый экземпляр, распакуйте сохранённый архив в новую папку. Если изменился Linux-пользователь, обновите в восстановленном .env только HUNTER_UID и HUNTER_GID и передайте ему права на data и secrets. Запустите один экземпляр и проверьте /start и следующую карточку.

## Если сервис не работает

| Симптом | Что проверить |
|---|---|
| Контейнер постоянно перезапускается | Посмотрите `sudo docker compose logs --tail=50 hunter`. При сообщении о первичном входе остановите сервис и повторите шаг 4. |
| «Проверьте channel_id» | Сверьте имя канала и положительный ID, который напечатал login. Для режима run аккаунт чтения должен состоять в канале. |
| Ошибка PermissionError | Сравните `id -u`, `id -g`, значения HUNTER_UID и HUNTER_GID в .env и `ls -ldn data secrets`. Команды создания каталогов выполняются от того же обычного пользователя, чей UID передан контейнеру. |
| Бот молчит на /start | Используйте личный чат, проверьте свой числовой ID в allowed_users, токен нужного бота и отсутствие другого polling-процесса или webhook для этого токена. После изменения настроек выполните `sudo docker compose up -d --force-recreate`. |
| /start работает, но карточек нет | Проверьте имя канала, подписку аккаунта чтения и публикацию после запуска. При восстановлении сервис дочитывает новые посты и сверяет последние 50 сообщений на пропущенные правки. |
