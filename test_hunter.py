import asyncio
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiogram import Bot
from aiogram.types import Update
from telethon.tl.custom.message import Message
from telethon.tl.types import MessageEntityBold, MessageEntitySpoiler, PeerChannel

from hunter import ROOT, deliver, dispatcher, monitor
from promo import Store, extract


def post(text, hidden=(), edited=0, msg_id=2):
    entities = []
    for token in hidden:
        start = text.index(token)
        offset = len(text[:start].encode("utf-16-le")) // 2
        length = len(token.encode("utf-16-le")) // 2
        entities.extend([MessageEntityBold(offset, length), MessageEntitySpoiler(offset, length)])
    date = datetime(2026, 1, 1, tzinfo=UTC)
    return Message(id=msg_id, peer_id=PeerChannel(71), date=date, message=text, entities=entities,
                   edit_date=date + timedelta(seconds=edited) if edited else None)


class PromoTests(unittest.TestCase):
    def test_entities(self):
        msg = post("🎮🔒 MiX-42 / Бонус / промокод: MiX-42", ["MiX-42", "Бонус"])
        self.assertEqual(extract(msg), ["MiX-42", "Бонус"])
        self.assertEqual(extract(post("обычная фраза", ["обычная фраза"])), [])
        self.assertEqual(extract(post("")), [])

    def test_restart_edit_and_delivery_race(self):
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as tmp:
            path = Path(tmp) / "test.sqlite"
            store = Store(path)
            store.subscribe(12)
            original = post("промокод: A")
            store.record(71, original)
            pending = store.next_delivery()
            store.db.close()
            store = Store(path)
            self.addCleanup(store.db.close)
            store.record(71, original)
            self.assertEqual(store.next_delivery()["id"], pending["id"])
            store.record(71, post("промокод: B", edited=1))
            store.finish(pending)
            store.record(71, original)
            self.assertIn("промокоды: B", store.next_delivery()["body"])
            store.record(71, post("Завершено", edited=2))
            self.assertIn("код не найден", store.next_delivery()["body"])
            store.unsubscribe(12)
            self.assertIsNone(store.next_delivery())
            store.db.close()


class FlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_offline_gap_and_recent_edit(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        store.subscribe(12)
        store.db.execute("INSERT INTO source VALUES (71,1,1,2)")
        store.record(71, post("промокод: OLD"))
        store.finish(store.next_delivery())
        recent = [post("промокод: NEW", edited=5), post("промокод: GAP", msg_id=3)]

        class Client:
            def add_event_handler(self, handler, event):
                pass

            def remove_event_handler(self, handler):
                pass

            async def iter_messages(self, channel, **kwargs):
                for msg in recent:
                    if msg.id > kwargs.get("min_id", 0):
                        yield msg

        reader = asyncio.create_task(monitor(Client(), SimpleNamespace(id=71, username="demo"), store))
        try:
            await asyncio.sleep(0)
            self.assertEqual(store.db.execute("SELECT cursor FROM source").fetchone()[0], 3)
            cards = [r[0] for r in store.db.execute("SELECT body FROM outbox ORDER BY msg")]
            self.assertEqual(len(cards), 2)
            self.assertIn("промокоды: NEW", cards[0])
            self.assertIn("промокоды: GAP", cards[1])
        finally:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)

    async def test_private_opt_in(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        dp = dispatcher({12}, store)
        async with Bot("1:local-test") as bot:
            bot.session.make_request = AsyncMock(return_value=True)
            for chat, kind, cmd, count in [(13, "private", "/start", 0), (12, "group", "/start", 0),
                                            (12, "private", "/start", 1), (12, "private", "/stop", 0)]:
                update = Update.model_validate({"update_id": 1, "message": {
                    "message_id": 1, "date": 1, "chat": {"id": chat, "type": kind}, "text": cmd}})
                await dp.feed_update(bot, update)
                self.assertEqual(store.db.execute("SELECT COUNT(*) FROM subscriber").fetchone()[0], count)

    async def test_monitor_edit_to_bot(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        store.subscribe(12)
        current = post("архив", msg_id=1)
        handlers = []

        class Client:
            def add_event_handler(self, handler, event):
                handlers.append(handler)

            def remove_event_handler(self, handler):
                pass

            async def get_messages(self, channel, **kwargs):
                return [current]

            async def iter_messages(self, channel, **kwargs):
                if current.id > kwargs.get("min_id", 0):
                    yield current

        bot = SimpleNamespace(send_message=AsyncMock())
        reader = asyncio.create_task(monitor(Client(), SimpleNamespace(id=71, username="demo"), store))
        sender = asyncio.create_task(deliver(bot, store, {12}))
        try:
            await asyncio.sleep(0)
            for idx, code in enumerate(["A", "B"]):
                current = post(f"🎁 {code}", [code], edited=idx)
                await handlers[idx](SimpleNamespace(id=2))
                async with asyncio.timeout(3):
                    while bot.send_message.await_count < idx + 1:
                        await asyncio.sleep(0.01)
                chat, body = bot.send_message.await_args.args
                self.assertEqual(chat, 12)
                self.assertIn("промокоды: " + code, body)
                self.assertIn("https://t.me/demo/2", body)
        finally:
            reader.cancel()
            sender.cancel()
            await asyncio.gather(reader, sender, return_exceptions=True)
