"""Throwaway probe: read-only sticker fetch using the Telegram MCP server's login.

usage: python fetch_stickers.py index <out_dir>               # list packs + a few previews each
       python fetch_stickers.py full <out_dir> <short_name>.. # every static sticker of the given packs

Only calls getAllStickers / getStickerSet and downloads documents. Sends nothing.
"""
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

from telethon import TelegramClient
from telethon.errors import FloodWaitError
from telethon.sessions import StringSession
from telethon.tl.functions.messages import GetAllStickersRequest, GetStickerSetRequest
from telethon.tl.types import InputStickerSetID

ENV_PATH = Path.home() / ".codex" / "mcp" / "telegram-mcp" / ".env"
PREVIEWS_PER_PACK = 8
KINDS = {"image/webp": "static", "application/x-tgsticker": "animated", "video/webm": "video"}


def load_env():
    env = {}
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def make_client():
    env = load_env()
    session = env.get("TELEGRAM_SESSION_STRING_PERSONAL") or env["TELEGRAM_SESSION_STRING"]
    identity = {}
    if env.get("TELEGRAM_DEVICE_MODEL"):
        identity["device_model"] = env["TELEGRAM_DEVICE_MODEL"]
    return TelegramClient(StringSession(session), int(env["TELEGRAM_API_ID"]), env["TELEGRAM_API_HASH"],
                          receive_updates=False, **identity)


async def request(client, req):
    while True:
        try:
            return await client(req)
        except FloodWaitError as e:
            print(f"flood wait {e.seconds}s", flush=True)
            await asyncio.sleep(e.seconds + 1)


async def get_set(client, s):
    return await request(client, GetStickerSetRequest(InputStickerSetID(s.id, s.access_hash), hash=0))


def emoji_by_doc(full):
    out = {}
    for pack in full.packs:
        for doc_id in pack.documents:
            out.setdefault(doc_id, pack.emoticon)
    return out


async def index(client, out_dir):
    all_sets = (await request(client, GetAllStickersRequest(hash=0))).sets
    packs = []
    for n, s in enumerate(all_sets):
        if getattr(s, "emojis", False) or getattr(s, "masks", False):
            continue
        full = await get_set(client, s)
        kinds = Counter(KINDS.get(d.mime_type, "other") for d in full.documents)
        static_docs = [d for d in full.documents if d.mime_type == "image/webp"]
        previews = []
        pack_dir = out_dir / "previews" / s.short_name
        for i, doc in enumerate(static_docs[:PREVIEWS_PER_PACK]):
            pack_dir.mkdir(parents=True, exist_ok=True)
            path = pack_dir / f"{i}.webp"
            if not path.exists():
                await client.download_media(doc, file=str(path))
            previews.append(f"previews/{s.short_name}/{i}.webp")
        packs.append({"title": s.title, "short_name": s.short_name, "count": len(full.documents),
                      "kinds": dict(kinds), "static": len(static_docs),
                      "mine": bool(getattr(s, "creator", False)), "previews": previews})
        print(f"{n + 1}/{len(all_sets)} {kinds}", flush=True)
        await asyncio.sleep(0.25)
    (out_dir / "packs.json").write_text(json.dumps(packs, ensure_ascii=False, indent=1), encoding="utf-8")
    with_static = [p for p in packs if p["static"]]
    print(f"done: {len(all_sets)} sets on account, {len(packs)} sticker packs, "
          f"{len(with_static)} with static images ({sum(p['static'] for p in with_static)} static stickers), "
          f"{sum(p['mine'] for p in packs)} created by this account")


async def full_download(client, out_dir, short_names):
    all_sets = {s.short_name: s for s in (await request(client, GetAllStickersRequest(hash=0))).sets}
    for name in short_names:
        s = all_sets[name]
        full = await get_set(client, s)
        emojis = emoji_by_doc(full)
        pack_dir = out_dir / "stickers" / name
        pack_dir.mkdir(parents=True, exist_ok=True)
        meta = []
        for i, doc in enumerate(full.documents):
            if doc.mime_type != "image/webp":
                continue
            path = pack_dir / f"{i:03d}.webp"
            if not path.exists():
                await client.download_media(doc, file=str(path))
            meta.append({"file": path.name, "emoji": emojis.get(doc.id, ""), "doc_id": str(doc.id)})
        (pack_dir / "meta.json").write_text(
            json.dumps({"title": s.title, "short_name": name, "stickers": meta}, ensure_ascii=False, indent=1),
            encoding="utf-8")
        print(f"{name}: {len(meta)} static stickers", flush=True)


async def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    mode, out_dir = sys.argv[1], Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)
    client = make_client()
    await client.connect()
    try:
        if not await client.is_user_authorized():
            sys.exit("session is not authorized")
        if mode == "index":
            await index(client, out_dir)
        else:
            await full_download(client, out_dir, sys.argv[3:])
    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
