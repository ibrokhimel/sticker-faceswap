"""Throwaway probe: local page for choosing sticker packs.

usage: python picker.py <data_dir> [output_name]

Serves on 127.0.0.1 only, with the packs in <data_dir>/selection.json already ticked.
Writes <data_dir>/<output_name> (default selection.json) when the choice is submitted, then exits.
"""
import functools
import json
import sys
import threading
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 8777
DATA = Path(sys.argv[1]).resolve()
OUT_NAME = sys.argv[2] if len(sys.argv) > 2 else "selection.json"

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pick sticker packs</title>
<style>
  :root { --bg:#0f1115; --card:#181b22; --line:#272c37; --text:#e8eaf0; --dim:#8b93a5; --accent:#4f9cff; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--text); font:15px/1.4 system-ui, "Segoe UI", sans-serif; padding:24px 16px 110px; }
  header { max-width:1280px; margin:0 auto 20px; }
  h1 { font-size:22px; margin:0 0 4px; }
  header p { margin:0; color:var(--dim); }
  .tools { display:flex; gap:10px; margin-top:14px; flex-wrap:wrap; }
  input[type=search] { flex:1 1 240px; background:var(--card); border:1px solid var(--line); color:var(--text); padding:9px 12px; border-radius:8px; font:inherit; }
  button { font:inherit; cursor:pointer; border-radius:8px; border:1px solid var(--line); background:var(--card); color:var(--text); padding:9px 14px; }
  #grid { max-width:1280px; margin:0 auto; display:grid; grid-template-columns:repeat(auto-fill, minmax(300px, 1fr)); gap:14px; }
  .pack { background:var(--card); border:2px solid var(--line); border-radius:12px; padding:12px; cursor:pointer; text-align:left; display:block; width:100%; }
  .pack[aria-pressed=true] { border-color:var(--accent); background:#162338; }
  .pack:focus-visible { outline:2px solid var(--accent); outline-offset:2px; }
  .top { display:flex; align-items:baseline; gap:8px; margin-bottom:10px; }
  .title { font-weight:600; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; flex:1; }
  .count { color:var(--dim); font-size:13px; white-space:nowrap; }
  .mine { font-size:11px; background:var(--accent); color:#06121f; border-radius:999px; padding:1px 8px; font-weight:700; }
  .thumbs { display:grid; grid-template-columns:repeat(4, 1fr); gap:6px; }
  .thumbs img { width:100%; aspect-ratio:1; object-fit:contain; background:#0b0d11; border-radius:6px; }
  footer { position:fixed; left:0; right:0; bottom:0; background:#12151bf2; border-top:1px solid var(--line); padding:14px 16px; }
  footer div { max-width:1280px; margin:0 auto; display:flex; align-items:center; gap:14px; }
  #summary { flex:1; }
  #go { background:var(--accent); border-color:var(--accent); color:#06121f; font-weight:700; padding:10px 22px; }
  #go:disabled { opacity:.4; cursor:not-allowed; }
  #done { max-width:640px; margin:80px auto; text-align:center; font-size:18px; }
</style>
</head>
<body>
<header>
  <h1>Pick the packs to face-swap</h1>
  <p>Only packs with still-image stickers are shown. Click a pack to select it.</p>
  <div class="tools">
    <input id="q" type="search" placeholder="Filter by name" aria-label="Filter packs by name">
    <button id="mineBtn" type="button">Select my own packs</button>
    <button id="clear" type="button">Clear</button>
  </div>
</header>
<main id="grid"></main>
<footer><div><span id="summary">Nothing selected</span><button id="go" type="button" disabled>Use these packs</button></div></footer>
<script>
const chosen = new Set();
let packs = [];
const grid = document.getElementById('grid'), summary = document.getElementById('summary'), go = document.getElementById('go');

function refresh() {
  let stickers = 0;
  for (const el of grid.children) {
    const on = chosen.has(el.dataset.name);
    el.setAttribute('aria-pressed', on);
    if (on) stickers += Number(el.dataset.count);
  }
  summary.textContent = chosen.size ? chosen.size + ' pack(s), ' + stickers + ' stickers selected' : 'Nothing selected';
  go.disabled = !chosen.size;
}

function card(p) {
  const el = document.createElement('button');
  el.type = 'button'; el.className = 'pack'; el.dataset.name = p.short_name; el.dataset.count = p.static;
  el.dataset.search = (p.title + ' ' + p.short_name).toLowerCase();
  const top = document.createElement('div'); top.className = 'top';
  const title = document.createElement('span'); title.className = 'title'; title.textContent = p.title; title.title = p.title;
  top.append(title);
  if (p.mine) { const m = document.createElement('span'); m.className = 'mine'; m.textContent = 'yours'; top.append(m); }
  const count = document.createElement('span'); count.className = 'count'; count.textContent = p.static + ' stickers';
  top.append(count);
  const thumbs = document.createElement('div'); thumbs.className = 'thumbs';
  for (const src of p.previews) { const img = document.createElement('img'); img.loading = 'lazy'; img.alt = ''; img.src = src; thumbs.append(img); }
  el.append(top, thumbs);
  el.onclick = () => { chosen.has(p.short_name) ? chosen.delete(p.short_name) : chosen.add(p.short_name); refresh(); };
  return el;
}

Promise.all([
  fetch('packs.json').then(r => r.json()),
  fetch('selection.json').then(r => r.ok ? r.json() : []).catch(() => []),
]).then(([all, selected]) => {
  selected.forEach(n => chosen.add(n));
  packs = all.filter(p => p.static > 0).sort((a, b) => chosen.has(b.short_name) - chosen.has(a.short_name));
  grid.append(...packs.map(card));
  refresh();
});
document.getElementById('q').oninput = e => {
  const q = e.target.value.trim().toLowerCase();
  for (const el of grid.children) el.hidden = q && !el.dataset.search.includes(q);
};
document.getElementById('mineBtn').onclick = () => { packs.filter(p => p.mine).forEach(p => chosen.add(p.short_name)); refresh(); };
document.getElementById('clear').onclick = () => { chosen.clear(); refresh(); };
go.onclick = async () => {
  go.disabled = true;
  const r = await fetch('choose', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify([...chosen]) });
  if (r.ok) document.body.innerHTML = '<p id="done">Saved. You can close this tab and go back to Claude Code.</p>';
  else { go.disabled = false; alert('Could not save the selection.'); }
};
</script>
</body>
</html>
"""


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/", "/index.html"):
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            super().do_GET()

    def do_POST(self):
        if self.path != "/choose":
            self.send_error(404)
            return
        known = {p["short_name"] for p in json.loads((DATA / "packs.json").read_text(encoding="utf-8"))}
        try:
            names = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            picked = [n for n in names if n in known]
        except (ValueError, TypeError):
            picked = []
        if not picked:
            self.send_error(400)
            return
        (DATA / OUT_NAME).write_text(json.dumps(picked), encoding="utf-8")
        self.send_response(204)
        self.end_headers()
        threading.Thread(target=self.server.shutdown, daemon=True).start()

    def log_message(self, *args):
        pass


server = ThreadingHTTPServer(("127.0.0.1", PORT), functools.partial(Handler, directory=str(DATA)))
webbrowser.open(f"http://127.0.0.1:{PORT}/")
server.serve_forever()
print("selection:", (DATA / OUT_NAME).read_text(encoding="utf-8"))
