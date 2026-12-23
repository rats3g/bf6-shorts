"""How the tool's two servers answer: the home page's (bf6/home.py, this PC only) and the phone
page's (bf6/phone.py). Only the answers are shared: what there is to ask for, and who may, is each
server's own.
"""
from __future__ import annotations

import json
import mimetypes
import os
import re
from http.server import BaseHTTPRequestHandler
from pathlib import Path


class Refused(Exception):
    """A request that can't be done now (shown on the page as it is)."""


class Replies(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _allowed(self) -> bool:
        """Asked before each piece of a file: False ends it there."""
        return True

    def _json(self, obj, code=200):
        self._bytes(json.dumps(obj).encode(), "application/json", code)

    def _bytes(self, body: bytes, ctype: str, code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, to: str):
        self.send_response(302)
        self.send_header("Location", to)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _file(self, f: Path, ctype: str | None = None, headers: dict | None = None):
        if not f.is_file():
            return self.send_error(404)
        was = f.stat()
        size = was.st_size
        ctype = ctype or mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        m = re.match(r"bytes=(\d*)-(\d*)", rng or "")
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(max(0, end - start + 1)))
        self.send_header("Cache-Control", "no-cache")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        # Opened for each piece, not while the browser takes its time (it leaves a paused video
        # half read): Windows can't replace, rename or delete a file that is open.
        while start <= end:
            if not self._allowed():
                self.close_connection = True
                return
            try:
                with open(f, "rb") as fh:
                    st = os.fstat(fh.fileno())
                    if (st.st_size, st.st_mtime_ns) != (was.st_size, was.st_mtime_ns):
                        raise OSError("another file by now")
                    fh.seek(start)
                    chunk = fh.read(min(1 << 18, end - start + 1))
            except OSError:         # built again or deleted since: the browser asks again if it wants the rest
                self.close_connection = True
                return
            self.wfile.write(chunk)
            start += len(chunk)
