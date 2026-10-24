"""Send one sticker image to the @Stickers bot as a file and print the bot's reply.

usage: python send_sticker_file.py <path.webp>

Uses the Telegram MCP server's login directly, because that server's own file
tools are disabled when it runs over stateless HTTP (it cannot ask the client
for allowed folders). Text steps of the conversation go through stickers_bot.py.
"""
import asyncio
import sys
from pathlib import Path

from fetch_stickers import make_client

BOT = "Stickers"
REPLY_WAIT_S = 3
ROOT = Path(__file__).resolve().parent.parent


async def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    path = Path(sys.argv[1]).resolve()
    if ROOT not in path.parents or path.suffix.lower() != ".webp":
        sys.exit(f"refusing to send {path}: only .webp files inside {ROOT}")
    client = make_client()
    await client.connect()
    try:
        if not await client.is_user_authorized():
            sys.exit("session is not authorized")
        sent = await client.send_file(BOT, str(path), force_document=True)
        for _ in range(5):
            await asyncio.sleep(REPLY_WAIT_S)
            replies = await client.get_messages(BOT, limit=1, min_id=sent.id)
            if replies:
                print(replies[0].message)
                return
        print("no reply from the bot yet")
    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
