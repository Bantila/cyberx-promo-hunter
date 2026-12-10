# Локальный запуск без Docker

Понадобятся Git, Python 3.12 и терминал. Монитор работает, пока компьютер включён и процесс запущен. Для фоновой работы на сервере есть [отдельная инструкция](vps.md).

## Windows · PowerShell

Для новой установки на диске D выполните следующие команды. Если проект уже открыт в своей папке, начните со второго блока.

```powershell
git clone https://github.com/Bantila/cyberx-promo-hunter.git "D:\Cyberx Promo Hunter"
cd "D:\Cyberx Promo Hunter"
```

```powershell
$env:TEMP = $env:TMP = (New-Item -ItemType Directory -Force .tmp).FullName
$env:PIP_CACHE_DIR = Join-Path $PWD '.cache/pip'
$env:PIP_DISABLE_PIP_VERSION_CHECK = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONNOUSERSITE = '1'
$env:PIP_CONFIG_FILE = 'NUL'
py -3.12 -B -m venv .venv
.\.venv\Scripts\python -B -m pip install --no-compile -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

Заполните поля по разделу ниже. Затем запустите вход, сохраните выведенные идентификаторы в .env и запустите монитор.

```powershell
.\.venv\Scripts\python -B hunter.py login
notepad .env
.\.venv\Scripts\python -B hunter.py run
```

## Linux · Bash

На Ubuntu 24.04 установите инструменты и склонируйте проект.

```bash
sudo apt-get update
sudo apt-get install -y git python3.12-venv nano
git clone https://github.com/Bantila/cyberx-promo-hunter.git
cd cyberx-promo-hunter
umask 077
mkdir -p .tmp .cache/pip
export TMPDIR="$PWD/.tmp" PIP_CACHE_DIR="$PWD/.cache/pip"
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp -n .env.example .env
nano .env
```

После заполнения .env выполните вход, внесите ID и запустите монитор.

```bash
.venv/bin/python hunter.py login
nano .env
.venv/bin/python hunter.py run
```

## Что указать в .env

1. Введите API_ID и API_HASH своего приложения Telegram и BOT_TOKEN своего бота. Аккаунтом чтения подпишитесь на канал из CHANNEL_USERNAME. [Получение API ID](https://core.telegram.org/api/obtaining_api_id) · [Создание бота](https://core.telegram.org/bots/features#creating-a-new-bot)
2. При первом запуске login оставьте CHANNEL_ID пустым и ALLOWED_USERS=1. Введите телефон, код входа и пароль двухэтапной проверки, если он включён.
3. Сверьте выведенное имя канала. Впишите положительный ID канала в CHANNEL_ID. Замените 1 в ALLOWED_USERS числовым ID получателя. Для уведомлений на аккаунт чтения используйте второй ID, выведенный командой login. Несколько получателей перечисляются через запятую.
4. После запуска run отправьте боту /start в личном чате. Ожидаемый ответ — «Уведомления CyberX включены». Для сквозной проверки укажите собственный публичный тестовый канал перед login, опубликуйте код под спойлером и отредактируйте его. Бот должен прислать код и затем исправление.

Для остановки нажмите Ctrl+C. При следующем запуске достаточно команды run из той же папки. После изменения .env перезапустите процесс. Если сохранился secrets/config.json от предыдущей установки, он имеет приоритет. Запускайте один экземпляр с одним токеном и каталогом data.
