"""Face-swap downloaded stickers with Codex's image generation tool.

usage: python swap.py <pack_short_name> [--limit N] [--only 003,010] [--workers 3] [--max-new N]

Reads  data/stickers/<pack>/*.webp, writes out/<pack>/*.webp plus out/<pack>/state.json.
Resumable: stickers already marked done or noface are skipped, and so are the
look-alikes listed in data/duplicates.json (see dedupe.py). Stops after
MAX_CONSECUTIVE_FAILURES failures in a row (usually a Codex usage limit).
"""
import argparse
import json
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FACES = [ROOT / "faces" / n for n in ("front.jpg", "left.jpg", "right.jpg")]
CODEX = shutil.which("codex.cmd") or shutil.which("codex")
SIDE = 512
MAX_BYTES = 512 * 1024
MAX_CONSECUTIVE_FAILURES = 5
CODEX_TIMEOUT_S = 600

PROMPT = """Image 1 (sticker.png) is a meme sticker. Images 2-4 are photos of me, the user: front, left profile, right profile.

First look at image 1. If it does not show a real, photographic human face that is clearly visible (for example it is a cartoon, drawing, animal, object, text only, or the face is hidden or turned away), do not generate anything and reply with exactly: NOFACE

Otherwise use your built-in image generation tool to edit image 1 so the most prominent person has MY head and face from images 2-4 (facial features, skin tone, hair), keeping everything else the same: pose, head angle, facial expression, clothing, background, all text and graphics, framing and the square aspect ratio. Black areas around the subject are empty background: keep them black and keep the subject's outline exactly where it is. Save the result as out.png in the current directory. Do not write code or install anything to do the swap; only use the image generation tool. If you cannot do it, say why in one sentence.
"""

state_lock = threading.Lock()
stop = threading.Event()
full = threading.Event()
consecutive_failures = 0
new_done = 0


def run(cmd, **kwargs):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **kwargs)


def probe_size(path):
    out = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
               "stream=width,height", "-of", "csv=p=0", str(path)]).stdout.strip()
    w, h = out.split(",")[:2]
    return int(w), int(h)


def prepare(src, dst):
    """Flatten the sticker onto a black 512x512 square so the model always gets a square."""
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-filter_complex",
         f"color=black:s={SIDE}x{SIDE}[bg];[bg][0:v]overlay=(W-w)/2:(H-h)/2:format=auto",
         "-frames:v", "1", str(dst)], check=True)


def finish(generated, src, dst, size):
    """Scale the generated square back, crop to the original size and restore its transparency."""
    w, h = size
    graph = (f"[0:v]scale={SIDE}:{SIDE}:flags=lanczos,crop={w}:{h}[rgb];"
             "[1:v]format=rgba,alphaextract[a];[rgb][a]alphamerge")
    for quality in (90, 75, 60):
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(generated), "-i", str(src),
             "-filter_complex", graph, "-c:v", "libwebp", "-quality", str(quality),
             "-frames:v", "1", str(dst)], check=True)
        if dst.stat().st_size <= MAX_BYTES:
            return


def swap_one(src, out_dir):
    job = ROOT / "work" / f"{out_dir.name}_{src.stem}"
    shutil.rmtree(job, ignore_errors=True)
    job.mkdir(parents=True)
    try:
        prepare(src, job / "sticker.png")
        cmd = [CODEX, "exec", "-", "-i", str(job / "sticker.png")]
        for face in FACES:
            cmd += ["-i", str(face)]
        cmd += ["--skip-git-repo-check", "-C", str(job), "-s", "workspace-write", "-o", str(job / "last.txt")]
        try:
            run(cmd, input=PROMPT, timeout=CODEX_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            return {"status": "failed", "reason": "codex timed out"}
        last = (job / "last.txt").read_text(encoding="utf-8", errors="replace").strip() \
            if (job / "last.txt").exists() else ""
        generated = job / "out.png"
        if not generated.exists():
            if "NOFACE" in last:
                return {"status": "noface"}
            return {"status": "failed", "reason": last[:300] or "no output"}
        gw, gh = probe_size(generated)
        if abs(gw - gh) > 0.02 * gw:
            return {"status": "failed", "reason": f"generated image is not square ({gw}x{gh})"}
        finish(generated, src, out_dir / src.name, probe_size(src))
        return {"status": "done"}
    except subprocess.CalledProcessError as e:
        return {"status": "failed", "reason": f"ffmpeg: {(e.stderr or '').strip()[:200]}"}
    finally:
        shutil.rmtree(job, ignore_errors=True)


def main():
    global consecutive_failures
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("pack")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--only", help="comma-separated sticker numbers, e.g. 003,010")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--max-new", type=int, help="stop once this many stickers have been swapped in this run")
    args = ap.parse_args()

    src_dir = ROOT / "data" / "stickers" / args.pack
    out_dir = ROOT / "out" / args.pack
    if not src_dir.is_dir():
        sys.exit(f"no such pack: {src_dir}")
    if not CODEX:
        sys.exit("codex is not on PATH")
    out_dir.mkdir(parents=True, exist_ok=True)
    state_path = out_dir / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}

    todo = sorted(src_dir.glob("*.webp"))
    if args.only:
        wanted = set(args.only.split(","))
        todo = [p for p in todo if p.stem in wanted]
    duplicates_path = ROOT / "data" / "duplicates.json"
    duplicates = json.loads(duplicates_path.read_text(encoding="utf-8")) if duplicates_path.exists() else {}
    for p in todo:
        original = duplicates.get(f"{args.pack}/{p.name}")
        if original and state.get(p.name, {}).get("status") != "done":
            state[p.name] = {"status": "duplicate", "of": original}
    state_path.write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")
    todo = [p for p in todo if state.get(p.name, {}).get("status") not in ("done", "noface", "duplicate")]
    if args.limit:
        todo = todo[:args.limit]
    print(f"{args.pack}: {len(todo)} to process", flush=True)

    def work(src):
        global consecutive_failures, new_done
        if stop.is_set() or full.is_set():
            return
        started = time.time()
        result = swap_one(src, out_dir)
        result["seconds"] = round(time.time() - started)
        with state_lock:
            state[src.name] = result
            state_path.write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")
            consecutive_failures = consecutive_failures + 1 if result["status"] == "failed" else 0
            if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                stop.set()
            new_done += result["status"] == "done"
            if args.max_new and new_done >= args.max_new:
                full.set()
        print(f"{src.name} {result['status']} {result['seconds']}s {result.get('reason', '')}", flush=True)

    with ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(work, todo))

    counts = {}
    for r in state.values():
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    note = " (stopped early: repeated failures)" if stop.is_set() else " (reached --max-new)" if full.is_set() else ""
    print(f"summary: {counts}{note}", flush=True)


if __name__ == "__main__":
    main()
