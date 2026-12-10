import argparse
import asyncio
import contextlib
import logging
import os
import time
from pathlib import Path
from typing import Annotated

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramForbiddenError, TelegramNetworkError, TelegramRetryAfter, TelegramServerError
from aiogram.filters import Command
from aiogram.types import Message
from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, SecretStr, ValidationError
from telethon import TelegramClient, events
from telethon.errors import FloodWaitError
from telethon.tl.types import Channel

from promo import Store

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    api_id: PositiveInt
    api_hash: SecretStr
    bot_token: SecretStr
    channel_username: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_]+$")]
    channel_id: PositiveInt | None = None
    allowed_users: Annotated[set[PositiveInt], Field(min_length=1)]


def load_settings(root):
    legacy = root / "secrets/config.json"
    if legacy.is_file():
        return Settings.model_validate_json(legacy.read_bytes())
    values = dotenv_values(root / ".env", interpolate=False, encoding="utf-8-sig")
    return Settings(
        api_id=values.get("API_ID"),
        api_hash=values.get("API_HASH") or None,
        bot_token=values.get("BOT_TOKEN") or None,
        channel_username=values.get("CHANNEL_USERNAME"),
        channel_id=values.get("CHANNEL_ID") or None,
        allowed_users=(values.get("ALLOWED_USERS") or "").split(","),
    )


def dispatcher(allowed, store):
    dp = Dispatcher()

    @dp.message(Command("start", "stop"))
    async def subscription(message: Message):
        if message.chat.type != "private" or message.chat.id not in allowed:
            return
        if message.text.split()[0].split("@")[0] == "/start":
            store.subscribe(message.chat.id)
            await message.answer("Уведомления CyberX включены. Отключить: /stop")
        else:
            store.unsubscribe(message.chat.id)
            await message.answer("Уведомления отключены.")

    return dp


async def deliver(bot, store, allowed):
    while True:
        item = store.next_delivery()
        if item is None:
            await asyncio.sleep(0.5)
            continue
        if item["chat"] not in allowed:
            store.unsubscribe(item["chat"])
            continue
        try:
            await bot.send_message(item["chat"], item["body"])
        except TelegramRetryAfter as exc:
            store.retry(item, exc.retry_after)
            await asyncio.sleep(exc.retry_after)
        except TelegramForbiddenError:
            store.unsubscribe(item["chat"])
        except (TelegramNetworkError, TelegramServerError):
            store.retry(item, min(300, 2 ** min(9, item["attempts"])))
        else:
            store.finish(item)


async def monitor(client, channel, store):
    # One consumer reads current server state for both live signals and history.
    # Replayed, simultaneous or out-of-order signals cannot apply an old payload.
    dirty = set()
    wake = asyncio.Event()

    async def signal(event):
        dirty.add(event.id)
        wake.set()

    client.add_event_handler(signal, events.NewMessage(chats=channel))
    client.add_event_handler(signal, events.MessageEdited(chats=channel))
    db = store.db
    try:
        state = db.execute("SELECT * FROM source WHERE channel=?", (channel.id,)).fetchone()
        if state is None:
            started = int(time.time())
            latest = await client.get_messages(channel, limit=1)
            floor = latest[0].id if latest else 0
            with db:
                db.execute("INSERT INTO source VALUES (?,?,?,?)", (channel.id, floor, started, floor))
            state = db.execute("SELECT * FROM source WHERE channel=?", (channel.id,)).fetchone()
        cursor = state["cursor"]

        def accept(msg, live=False):
            if msg and (live or msg.id > state["floor"] or
                        (msg.edit_date and msg.edit_date.timestamp() >= state["started"])):
                store.record(channel.id, msg, channel.username)

        reconcile_at = 0
        while True:
            try:
                if time.monotonic() >= reconcile_at:
                    async for msg in client.iter_messages(channel, min_id=cursor, reverse=True):
                        accept(msg)
                        with db:
                            db.execute("UPDATE source SET cursor=? WHERE channel=?", (msg.id, channel.id))
                        cursor = msg.id
                    async for msg in client.iter_messages(channel, limit=50):
                        accept(msg)
                    reconcile_at = time.monotonic() + 60
                while dirty:
                    ids = list(dirty)[:100]
                    dirty.difference_update(ids)
                    try:
                        for msg in await client.get_messages(channel, ids=ids):
                            accept(msg, live=True)
                    except Exception:
                        dirty.update(ids)
                        raise
                wake.clear()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(wake.wait(), max(0.01, reconcile_at - time.monotonic()))
            except FloodWaitError as exc:
                await asyncio.sleep(exc.seconds + 1)
            except (OSError, TimeoutError):
                await asyncio.sleep(5)
    finally:
        client.remove_event_handler(signal)


async def run(mode, cfg):
    DATA.mkdir(mode=0o700, exist_ok=True)
    client = TelegramClient(str(DATA / "reader"), cfg.api_id, cfg.api_hash.get_secret_value())
    try:
        if mode == "login":
            await client.start()
        else:
            await client.connect()
            if not await client.is_user_authorized():
                raise SystemExit("Требуется первичный вход: hunter.py login")
        channel = await client.get_entity(cfg.channel_username)
        if not isinstance(channel, Channel) or not channel.broadcast:
            raise SystemExit("Указанный источник не является каналом.")
        if mode == "login":
            print(f"Канал @{channel.username}, channel_id = {channel.id}")
            print(f"Telegram ID аккаунта чтения: {(await client.get_me()).id}")
            return
        if cfg.channel_id != channel.id:
            raise SystemExit("Проверьте CHANNEL_ID в .env или channel_id в secrets/config.json.")
        if channel.left:
            raise SystemExit("Подпишите аккаунт чтения на канал, затем повторите запуск.")
        store = Store(DATA / "hunter.sqlite")
        try:
            for row in store.db.execute("SELECT chat FROM subscriber").fetchall():
                if row["chat"] not in cfg.allowed_users:
                    store.unsubscribe(row["chat"])
            async with Bot(cfg.bot_token.get_secret_value()) as bot:
                tasks = [
                    asyncio.create_task(monitor(client, channel, store)),
                    asyncio.create_task(deliver(bot, store, cfg.allowed_users)),
                    asyncio.create_task(dispatcher(cfg.allowed_users, store).start_polling(
                        bot, handle_signals=False, close_bot_session=False, handle_as_tasks=False)),
                ]
                try:
                    done, _ = await asyncio.wait([*tasks, client.disconnected],
                                                 return_when=asyncio.FIRST_COMPLETED)
                    for task in done:
                        task.result()
                    raise SystemExit("Соединение или задача остановлены. Требуется перезапуск.")
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            store.db.close()
    finally:
        await client.disconnect()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Мониторинг промокодов CyberX")
    parser.add_argument("mode", choices=["login", "run"])
    args = parser.parse_args()
    os.umask(0o077)
    # Third-party exception logs can include Telegram identifiers and tokens.
    logging.disable(logging.CRITICAL)
    try:
        cfg = load_settings(ROOT)
    except (OSError, ValidationError):
        raise SystemExit("Проверьте .env по образцу .env.example или настройки в secrets/config.json.")
    try:
        asyncio.run(run(args.mode, cfg))
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        raise SystemExit(f"Остановка сервиса: {type(exc).__name__}") from None
