"""Find stickers that look the same across the chosen packs.

usage: python dedupe.py

Writes data/duplicates.json: {"pack/012.webp": "otherpack/003.webp", ...}, mapping
each repeat to the first sticker with that picture (packs in data/selection.json
order). swap.py and publish.py skip the repeats.
"""
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "duplicates.json"
HASH_SIDE = 16
# Bits (of 256) two pictures may differ by and still count as the same: enough for
# recompression and resizing, too few for the same photo with a different caption.
MAX_DISTANCE = 8


def dhash(path):
    """Difference hash of the sticker flattened onto a black 512x512 square."""
    graph = ("color=black:s=512x512[bg];[bg][0:v]overlay=(W-w)/2:(H-h)/2:format=auto,"
             f"scale={HASH_SIDE + 1}:{HASH_SIDE}:flags=area,format=gray")
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-filter_complex", graph,
                          "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    bits = 0
    for row in range(HASH_SIDE):
        line = raw[row * (HASH_SIDE + 1):(row + 1) * (HASH_SIDE + 1)]
        for x in range(HASH_SIDE):
            bits = (bits << 1) | (line[x] > line[x + 1])
    return bits


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    packs = json.loads((ROOT / "data" / "selection.json").read_text(encoding="utf-8"))
    files = [p for pack in packs for p in sorted((ROOT / "data" / "stickers" / pack).glob("*.webp"))]
    with ThreadPoolExecutor(8) as pool:
        hashes = list(pool.map(dhash, files))

    firsts, duplicates = [], {}
    for path, h in zip(files, hashes):
        key = f"{path.parent.name}/{path.name}"
        match = next((k for k, other in firsts if (h ^ other).bit_count() <= MAX_DISTANCE), None)
        if match:
            duplicates[key] = match
        else:
            firsts.append((key, h))
    OUT.write_text(json.dumps(duplicates, indent=1), encoding="utf-8")
    print(f"{len(files)} stickers, {len(duplicates)} look the same as an earlier one -> {OUT}")


if __name__ == "__main__":
    main()
