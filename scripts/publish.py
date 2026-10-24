"""Publish swapped stickers into the packs listed in config/packs.json through the @Stickers bot.

usage: python publish.py [--dry-run] [--limit N] [--watch]

Packs are filled in config order, PACK_SIZE stickers each, taking swapped stickers
in the order of data/selection.json. out/published.json records what went where, so
a rerun continues instead of duplicating. Keys listed in out/excluded.json
(["pack/007.webp", ...]) are left out, as are look-alikes and stickers the bot
rejected. --watch keeps publishing while swap.py is still producing.
Run with the Telegram MCP server's venv python.
"""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from telethon.errors import FloodWaitError

from fetch_stickers import make_client

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "packs.json"
PUBLISHED = ROOT / "out" / "published.json"
EXCLUDED = ROOT / "out" / "excluded.json"
REJECTED = ROOT / "out" / "rejected.json"
WATCH_INTERVAL_S = 90
WATCH_STALL_S = 30 * 60
BOT = "Stickers"
PACK_SIZE = 120
DEFAULT_EMOJI = "\U0001F600"
SEND_GAP_S = 1.0
REPLY_TIMEOUT_S = 30
MAX_CONSECUTIVE_REJECTS = 3


class UnexpectedReply(Exception):
    pass


def load(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def pending(published):
    """Swapped stickers not yet published or excluded, as (key, path, emoji)."""
    taken = {key for keys in published.values() for key in keys} | set(load(EXCLUDED, []))
    taken |= set(load(ROOT / "data" / "duplicates.json", {})) | set(load(REJECTED, []))
    items = []
    for pack in load(ROOT / "data" / "selection.json", []):
        state = load(ROOT / "out" / pack / "state.json", {})
        meta = load(ROOT / "data" / "stickers" / pack / "meta.json", {"stickers": []})
        emojis = {s["file"]: s["emoji"] for s in meta["stickers"]}
        for name in sorted(state):
            key = f"{pack}/{name}"
            path = ROOT / "out" / pack / name
            if state[name]["status"] == "done" and key not in taken and path.exists():
                items.append((key, path, emojis.get(name) or DEFAULT_EMOJI))
    return items


def plan(packs, published, items):
    """Split the pending stickers across the packs that still have room."""
    out, rest = [], list(items)
    for pack in packs:
        room = PACK_SIZE - len(published.get(pack["title"], []))
        out.append((pack, rest[:max(room, 0)]))
        rest = rest[max(room, 0):]
    return out, rest


class Bot:
    def __init__(self, client):
        self.client = client

    async def ask(self, text=None, file=None):
        """Send one message to the bot and return the text of its reply."""
        while True:
            try:
                if file:
                    sent = await self.client.send_file(BOT, str(file), force_document=True)
                else:
                    sent = await self.client.send_message(BOT, text)
                break
            except FloodWaitError as e:
                print(f"flood wait {e.seconds}s", flush=True)
                await asyncio.sleep(e.seconds + 1)
        for _ in range(REPLY_TIMEOUT_S):
            await asyncio.sleep(SEND_GAP_S)
            replies = await self.client.get_messages(BOT, limit=1, min_id=sent.id)
            if replies:
                return replies[0].message or ""
        raise UnexpectedReply("no reply from the bot")

    async def expect(self, *needles, text=None, file=None):
        reply = await self.ask(text=text, file=file)
        if not any(n in reply.lower() for n in needles):
            raise UnexpectedReply(reply[:300])
        return reply


async def fill_pack(bot, pack, batch, published, packs):
    title = pack["title"]
    if pack["created"]:
        await bot.expect("choose", text="/addsticker")
        await bot.expect("send me the sticker", text=pack["short_name"])
    else:
        await bot.expect("choose a name", text="/newpack")
        await bot.expect("send me the sticker", text=title)

    added, rejects = 0, 0
    for key, path, emoji in batch:
        try:
            await bot.expect("emoji", file=path)
            try:
                await bot.expect("stickers in the set", "added your sticker", text=emoji)
            except UnexpectedReply:
                # The bot is still waiting for an emoji it accepts.
                await bot.expect("stickers in the set", "added your sticker", text=DEFAULT_EMOJI)
        except UnexpectedReply as e:
            rejects += 1
            save(REJECTED, load(REJECTED, []) + [key])
            print(f"  rejected {key}: {e}", flush=True)
            if rejects >= MAX_CONSECUTIVE_REJECTS:
                print("  stopping this pack: repeated rejections", flush=True)
                break
            continue
        rejects = 0
        added += 1
        published.setdefault(title, []).append(key)
        save(PUBLISHED, published)
        print(f"  {title}: +{key} ({len(published[title])}/{PACK_SIZE})", flush=True)

    if pack["created"]:
        await bot.ask(text="/done")
    elif added:
        await bot.expect("icon", text="/publish")
        await bot.expect("short name", text="/skip")
        for candidate in (pack["short_name"], pack["short_name"] + "_ibo", pack["short_name"] + "_by_ibo"):
            if "published" in (await bot.ask(text=candidate)).lower():
                pack["short_name"], pack["created"] = candidate, True
                save(CONFIG, packs)
                print(f"  published: https://t.me/addstickers/{candidate}", flush=True)
                break
        else:
            raise UnexpectedReply(f"could not get a link name for '{title}'")
    else:
        await bot.ask(text="/cancel")
    return rejects < MAX_CONSECUTIVE_REJECTS


def batch_progress():
    """(stickers the swap batch has dealt with, stickers in the chosen packs)."""
    handled = total = 0
    for pack in load(ROOT / "data" / "selection.json", []):
        handled += len(load(ROOT / "out" / pack / "state.json", {}))
        total += len(list((ROOT / "data" / "stickers" / pack).glob("*.webp")))
    return handled, total


async def publish_pending(limit=None, dry_run=False):
    """Publish everything swapped so far. Returns how many stickers were waiting."""
    packs = load(CONFIG, [])
    published = load(PUBLISHED, {})
    items = pending(published)
    if limit:
        items = items[:limit]
    batches, rest = plan(packs, published, items)
    if dry_run or items:
        for pack, batch in batches:
            print(f"{pack['title']}: has {len(published.get(pack['title'], []))}, adding {len(batch)}", flush=True)
    if rest:
        print(f"no room for {len(rest)} stickers: add another pack to {CONFIG.name}", flush=True)
    if dry_run or len(items) == len(rest):
        return len(items)

    client = make_client()
    await client.connect()
    try:
        if not await client.is_user_authorized():
            sys.exit("session is not authorized")
        bot = Bot(client)
        await bot.ask(text="/cancel")
        for pack, batch in batches:
            if batch and not await fill_pack(bot, pack, batch, published, packs):
                break
    finally:
        await client.disconnect()
    return len(items)


async def watch():
    """Keep publishing while the swap batch runs; stop when it is finished or stalled."""
    failures, last_handled, last_change = 0, -1, time.time()
    while True:
        try:
            await publish_pending()
            failures = 0
        except UnexpectedReply as e:
            failures += 1
            print(f"bot said something unexpected: {e}", flush=True)
            if failures >= MAX_CONSECUTIVE_REJECTS:
                print("stopping: the bot conversation keeps failing", flush=True)
                return
        handled, total = batch_progress()
        if handled != last_handled:
            last_handled, last_change = handled, time.time()
        if handled >= total:
            # One more pass for stickers that finished while the last one was running.
            await publish_pending()
            left = len(pending(load(PUBLISHED, {})))
            print(f"swap batch finished; {left} swapped stickers left unpublished", flush=True)
            return
        if time.time() - last_change > WATCH_STALL_S:
            print(f"stopping: the swap batch has not moved for {WATCH_STALL_S // 60} minutes "
                  f"({handled}/{total} handled)", flush=True)
            return
        await asyncio.sleep(WATCH_INTERVAL_S)


async def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, help="publish at most N stickers this run")
    ap.add_argument("--watch", action="store_true", help="keep publishing while swap.py is still producing")
    args = ap.parse_args()
    if args.watch:
        await watch()
    else:
        await publish_pending(args.limit, args.dry_run)


if __name__ == "__main__":
    asyncio.run(main())
