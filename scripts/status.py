"""Show how far the face-swap batch and the uploads have got.

usage: python status.py [--watch]     # --watch refreshes every 5 seconds, Ctrl+C to quit
"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACK_SIZE = 120
BAR_WIDTH = 30
REFRESH_S = 5
ACTIVE_WITHIN_S = 5 * 60


def load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def bar(part, whole):
    filled = round(BAR_WIDTH * part / whole) if whole else 0
    return "#" * filled + "-" * (BAR_WIDTH - filled)


def ago(path):
    if not path.exists():
        return None
    return time.time() - path.stat().st_mtime


def fmt_duration(seconds):
    minutes = int(seconds // 60)
    return f"{minutes // 60}h {minutes % 60:02d}m" if minutes >= 60 else f"{minutes}m"


def activity(label, seconds):
    if seconds is None:
        return f"{label}: not started"
    state = "running" if seconds < ACTIVE_WITHIN_S else "idle"
    return f"{label}: {state}, last activity {fmt_duration(seconds)} ago"


def report():
    lines = []
    counts, handled, total, newest = {}, 0, 0, None
    pack_lines = []
    for pack in load(ROOT / "data" / "selection.json", []):
        state_path = ROOT / "out" / pack / "state.json"
        state = load(state_path, {})
        size = len(list((ROOT / "data" / "stickers" / pack).glob("*.webp")))
        for entry in state.values():
            counts[entry["status"]] = counts.get(entry["status"], 0) + 1
        handled += len(state)
        total += size
        seconds = ago(state_path)
        if seconds is not None and (newest is None or seconds < newest):
            newest = seconds
        pack_lines.append(f"  {pack[:28]:<28} [{bar(len(state), size)}] {len(state):>3}/{size}")

    percent = 100 * handled / total if total else 0
    lines.append(f"SWAP BATCH  [{bar(handled, total)}] {percent:.1f}%  ({handled} of {total} stickers)")
    lines.append(f"  swapped {counts.get('done', 0)}   no face {counts.get('noface', 0)}   "
                 f"look-alike {counts.get('duplicate', 0)}   failed {counts.get('failed', 0)}")
    log = ROOT / "out" / "batch.log"
    if log.exists() and 0 < handled < total:
        elapsed = time.time() - log.stat().st_ctime
        if elapsed > 60:
            lines.append(f"  about {fmt_duration((total - handled) * elapsed / handled)} left at the current pace")
    lines.append("  swapping: finished" if total and handled >= total else "  " + activity("swapping", newest))
    lines.append("")
    lines.extend(pack_lines)

    lines.append("")
    published = load(ROOT / "out" / "published.json", {})
    uploaded = sum(len(v) for v in published.values())
    lines.append(f"UPLOADED    {uploaded} stickers")
    for pack in load(ROOT / "config" / "packs.json", []):
        count = len(published.get(pack["title"], []))
        link = f"t.me/addstickers/{pack['short_name']}" if pack["created"] else "not created yet"
        lines.append(f"  {pack['title']:<16} [{bar(count, PACK_SIZE)}] {count:>3}/{PACK_SIZE}  {link}")
    all_up = total and handled >= total and uploaded >= counts.get("done", 0)
    lines.append("  uploading: finished" if all_up else "  " + activity("uploading", ago(ROOT / "out" / "published.json")))
    return "\n".join(lines)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--watch" not in sys.argv:
        print(report())
        sys.exit()
    try:
        while True:
            text = report()
            os.system("cls")
            print(text + f"\n\n(refreshes every {REFRESH_S}s, Ctrl+C to quit)")
            time.sleep(REFRESH_S)
    except KeyboardInterrupt:
        pass
