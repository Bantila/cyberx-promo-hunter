"""Extraction and durable delivery state for a single monitored channel."""
import json
import re
import sqlite3
import time

from telethon.tl.types import MessageEntitySpoiler


TOKEN = r"[\w]+(?:[-][\w]+)*"
LABEL = re.compile(
    rf"\b(?:промо[ -]?код|promo[ -]?code)\b\s*[:=—–-]\s*[«\"“`]?({TOKEN})",
    re.IGNORECASE,
)
PROMO_CONTEXT = re.compile(r"\b(?:промо[ -]?код\w*|promo[ -]?codes?)\b", re.I)


def extract(message):
    text = message.message or ""
    candidates = []
    for _, fragment in message.get_entities_text(MessageEntitySpoiler):
        candidate = fragment.strip().strip("«»\"“”`")
        if re.fullmatch(TOKEN, candidate) and len(candidate) <= 128:
            candidates.append(candidate)
    candidates.extend(match[1] for match in LABEL.finditer(text) if len(match[1]) <= 128)
    return list(dict.fromkeys(candidates))


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS source(
                channel INTEGER PRIMARY KEY, floor INTEGER NOT NULL,
                started INTEGER NOT NULL, cursor INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS subscriber(chat INTEGER PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS post(
                channel INTEGER, msg INTEGER, version INTEGER, body TEXT, codes TEXT,
                PRIMARY KEY(channel,msg)
            );
            CREATE TABLE IF NOT EXISTS outbox(
                id INTEGER PRIMARY KEY AUTOINCREMENT, channel INTEGER, msg INTEGER, chat INTEGER,
                body TEXT NOT NULL, due REAL DEFAULT 0, attempts INTEGER DEFAULT 0
            );
        """)

    def subscribe(self, chat):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO subscriber VALUES (?)", (chat,))

    def unsubscribe(self, chat):
        with self.db:
            self.db.execute("DELETE FROM subscriber WHERE chat=?", (chat,))
            self.db.execute("DELETE FROM outbox WHERE chat=?", (chat,))

    def record(self, channel, message, username=None):
        codes = extract(message)
        encoded = json.dumps(codes, ensure_ascii=False)
        body = message.message or ""
        version = int((message.edit_date or message.date).timestamp())
        key = (channel, message.id)
        with self.db:
            old = self.db.execute("SELECT * FROM post WHERE channel=? AND msg=?", key).fetchone()
            if old and (version < old["version"] or
                        (old["body"] == body and old["codes"] == encoded and version == old["version"])):
                return
            self.db.execute("INSERT OR REPLACE INTO post VALUES (?,?,?,?,?)",
                            (*key, version, body, encoded))
            if old and old["body"] == body and old["codes"] == encoded:
                return
            review = not codes and PROMO_CONTEXT.search(body)
            if not codes and not review and (not old or
                    (old["codes"] == "[]" and not PROMO_CONTEXT.search(old["body"]))):
                return
            self.db.execute("DELETE FROM outbox WHERE channel=? AND msg=?", key)
            heading = "Обновление публикации" if message.edit_date or old else "Новая публикация"
            address = username or f"c/{channel}"
            link = f"https://t.me/{address}/{message.id}"
            if codes:
                summary = "Кандидаты в промокоды: " + ", ".join(codes)
            elif review:
                summary = "Проверьте публикацию вручную: точный код не распознан."
            else:
                summary = "Ранее опубликованное предложение изменено, код не найден."
            card = f"{heading}\n{summary[:1200]}\n\n{body[:550]}\n\nУсловия и полный текст: {link}\nАктивация вручную в CYBERX."
            self.db.execute("""INSERT INTO outbox(channel,msg,chat,body)
                               SELECT ?,?,chat,? FROM subscriber""", (*key, card))

    def next_delivery(self):
        return self.db.execute("SELECT * FROM outbox WHERE due<=? ORDER BY id LIMIT 1",
                               (time.time(),)).fetchone()

    def finish(self, item):
        with self.db:
            self.db.execute("DELETE FROM outbox WHERE id=?", (item["id"],))

    def retry(self, item, delay):
        with self.db:
            self.db.execute("UPDATE outbox SET due=?, attempts=attempts+1 WHERE id=?",
                            (time.time() + delay, item["id"]))
