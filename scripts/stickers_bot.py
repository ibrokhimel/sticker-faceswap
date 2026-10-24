"""Talk to the @Stickers bot through the local Telegram MCP server, one step at a time.

usage: python stickers_bot.py say <text>     # send a message, print the bot's reply
       python stickers_bot.py last [n]       # print the last n messages

Sticker files go through send_sticker_file.py: the MCP server's file tools are
disabled over its stateless HTTP transport.
"""
import json
import sys
import time
import urllib.request

URL = "http://127.0.0.1:8765/mcp"
BOT = "Stickers"
REPLY_WAIT_S = 3


def post(body):
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    resp = urllib.request.urlopen(urllib.request.Request(URL, json.dumps(body).encode(), headers), timeout=60)
    raw = resp.read().decode("utf-8", "replace")
    for line in raw.splitlines():
        if line.startswith("data:"):
            return json.loads(line[5:])
    return json.loads(raw) if raw.strip() else None


def call(tool, args):
    res = post({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}})
    if res is None:
        return "ERROR: no response"
    if "error" in res:
        return "ERROR: " + json.dumps(res["error"])
    return "\n".join(c.get("text", f"<{c.get('type')}>") for c in res["result"].get("content", []))


def last(n=2):
    return call("get_messages", {"chat_id": BOT, "page_size": n})


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    mode = sys.argv[1]
    if mode == "say":
        print(">>", call("send_message", {"chat_id": BOT, "message": sys.argv[2]}))
        time.sleep(REPLY_WAIT_S)
    print(last(int(sys.argv[2]) if mode == "last" and len(sys.argv) > 2 else 1))
