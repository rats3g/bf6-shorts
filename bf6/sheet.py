"""Contact sheets of detected kills (snapshot + kill-feed line + icon) for checking by eye.

  python -m bf6.sheet [clip-id-or-name ...] [--low] [--out DIR]
"""
from __future__ import annotations

import argparse

import cv2
import numpy as np

from . import kills as K
from .inventory import load_clips
from .util import WORK, atomic_imwrite, imread


def tile(row: dict, clip_name: str, width: int = 640) -> np.ndarray:
    snap = imread(K.snap_path(row["clip"], row["timestamp"]))
    line = imread(K.line_path(row["clip"], row["timestamp"]))
    icon = imread(K.crop_path(row["clip"], row["timestamp"]))
    parts = []
    head = np.full((26, width, 3), 25, np.uint8)
    txt = (f"{clip_name[:34]} @ {float(row['timestamp']):.1f}s  {row.get('weapon') or '?'}  "
           f"conf {row.get('confidence')}  v:{row.get('victim', '')[:16]}")
    cv2.putText(head, txt, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
    parts.append(head)
    if snap is not None:
        parts.append(cv2.resize(snap, (width, int(snap.shape[0] * width / snap.shape[1]))))
    strip = np.full((60, width, 3), 40, np.uint8)
    x = 4
    for im in (line, icon):
        if im is None:
            continue
        h = 52 if im is line else 40
        r = cv2.resize(im, (max(1, int(im.shape[1] * h / im.shape[0])), h), interpolation=cv2.INTER_CUBIC)
        r = r[:, : max(1, width - x - 4)]
        strip[4:4 + r.shape[0], x:x + r.shape[1]] = r
        x += r.shape[1] + 12
        if x >= width - 10:
            break
    parts.append(strip)
    return np.vstack(parts)


def sheets(rows: list[dict], out_dir, prefix="kills", cols=3, per_sheet=12) -> list:
    clips = load_clips()
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob(f"{prefix}_*.jpg"):
        old.unlink()
    paths = []
    for s in range(0, len(rows), per_sheet):
        tiles = [tile(r, clips.get(r["clip"], {}).get("name", r["clip"])) for r in rows[s:s + per_sheet]]
        h = max(t.shape[0] for t in tiles)
        tiles = [np.vstack([t, np.zeros((h - t.shape[0], t.shape[1], 3), np.uint8)]) for t in tiles]
        while len(tiles) % cols:
            tiles.append(np.zeros_like(tiles[0]))
        grid = np.vstack([np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)])
        p = out_dir / f"{prefix}_{s // per_sheet + 1:02d}.jpg"
        atomic_imwrite(p, grid, [cv2.IMWRITE_JPEG_QUALITY, 85])
        paths.append(p)
    return paths


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", nargs="*")
    ap.add_argument("--low", type=float, help="only kills with confidence below this")
    ap.add_argument("--out", default=str(WORK / "sheets"))
    a = ap.parse_args()
    from pathlib import Path
    clips = load_clips()
    rows = K.load()
    if a.clips:
        ids = {c for c in clips for q in a.clips if c.startswith(q) or q.lower() in clips[c]["name"].lower()}
        rows = [r for r in rows if r["clip"] in ids]
    if a.low is not None:
        rows = [r for r in rows if float(r["confidence"] or 0) < a.low]
    rows.sort(key=lambda r: (r["clip"], float(r["timestamp"])))
    for p in sheets(rows, Path(a.out)):
        print(p)


if __name__ == "__main__":
    main()
