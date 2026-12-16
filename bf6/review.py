"""`run.py review <short>`: a local web page to pick and trim a short's moments.

Standard library only. Every change is written straight to the short folder.
"""
from __future__ import annotations

import json
import mimetypes
import re
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import shorts as R
from .inventory import load_clips
from .moments import load as load_moments
from .util import ROOT, log

WEB = Path(__file__).parent / "web"
XFADE_TYPES = ["fade", "fadeblack", "fadewhite", "dissolve", "wipeleft", "wiperight", "wipeup", "wipedown",
               "slideleft", "slideright", "slideup", "slidedown", "smoothleft", "smoothright", "circleopen",
               "circleclose", "circlecrop", "rectcrop", "radial", "pixelize", "hblur", "zoomin", "distance",
               "diagtl", "diagtr", "diagbl", "diagbr", "squeezeh", "squeezev"]
_lock = threading.Lock()


def state(name: str) -> dict:
    short = R.load_short(name)
    recipe = short["recipe"]
    moments = {m["id"]: m for m in load_moments()}
    clips = load_clips()
    style = {}
    try:
        style = R.find_style(recipe.get("style", "clean"))
    except SystemExit:
        pass
    tr = style.get("transition") or {}

    def view(m):
        a, b = R.default_in_out(recipe, m, clips)
        return {"id": m["id"], "clip_name": m.get("clip_name", ""), "recorded_at": m["recorded_at"],
                "kills": int(m["kills"]), "label": m["label"], "weapons": m["weapons"],
                "min_confidence": float(m["min_confidence"] or 0),
                "kill_times": [float(t) for t in m["kill_times"].split(";")],
                "preview_start": float(m["preview_start"]), "preview_end": float(m["preview_end"]),
                "default_in": a, "default_out": b,
                "thumb": f"/media/{m['thumbnail']}", "preview": f"/media/{m['preview']}"}

    in_cut = {r["moment_id"] for r in short["cutlist"]}
    skipped = set(short["skipped"])
    cands = [view(m) for m in R.select(recipe, list(moments.values()))
             if m["id"] not in in_cut and m["id"] not in skipped]
    cut = []
    for r in short["cutlist"]:
        m = moments.get(r["moment_id"])
        item = {"moment_id": r["moment_id"], "in": float(r["in"]), "out": float(r["out"]),
                "transition": r.get("transition") or "", "missing": m is None}
        if m:
            item.update(view(m))
        cut.append(item)
    default_tr = "cut" if (tr.get("type") or "cut") == "cut" else f"{tr.get('type')}:{tr.get('duration', 0.5)}"
    return {"short": name, "recipe": recipe, "candidates": cands, "cutlist": cut,
            "skipped": len(skipped), "default_transition": default_tr, "xfade_types": XFADE_TYPES}


class Handler(BaseHTTPRequestHandler):
    short = ""

    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = unquote(urlparse(self.path).path)
        try:
            if path in ("/", "/index.html"):
                return self._file(WEB / "review.html")
            if path == "/api/state":
                return self._json(state(self.short))
            if path.startswith("/media/work/"):
                rel = path[len("/media/"):]
                f = (ROOT / rel).resolve()
                if not str(f).startswith(str((ROOT / "work").resolve())):
                    return self.send_error(403)
                return self._file(f)
            self.send_error(404)
        except (ConnectionError, BrokenPipeError):
            pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        data = json.loads(self.rfile.read(n) or b"{}")
        path = urlparse(self.path).path
        with _lock:
            short = R.load_short(self.short)
            if path == "/api/accept":
                m = next((m for m in load_moments() if m["id"] == data["id"]), None)
                if not m:
                    return self._json({"error": "unknown moment"}, 404)
                a, b = R.default_in_out(short["recipe"], m)
                items = [dict(r) for r in short["cutlist"]] + [{"moment_id": m["id"], "in": a, "out": b, "transition": ""}]
                R.save_cutlist(self.short, items)
            elif path == "/api/skip":
                if data["id"] not in short["skipped"]:
                    R.save_skipped(self.short, short["skipped"] + [data["id"]])
            elif path == "/api/unskip_all":
                R.save_skipped(self.short, [])
            elif path == "/api/cutlist":
                R.save_cutlist(self.short, data["items"])
            else:
                return self._json({"error": "not found"}, 404)
        return self._json({"ok": True})

    def _file(self, f: Path):
        if not f.is_file():
            return self.send_error(404)
        size = f.stat().st_size
        ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start = size - int(m.group(2))
            end = min(end, size - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        with open(f, "rb") as fh:
            fh.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = fh.read(min(1 << 16, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)


def serve(name: str, port: int = 8765, open_browser: bool = True):
    R.load_short(name)   # fail early if the short doesn't exist
    Handler.short = name
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    log(f"Reviewing short {name!r} at {url}  (Ctrl+C to stop)")
    if open_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
