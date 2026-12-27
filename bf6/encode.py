"""What makes the picture of a built short: the processor (x264), or the graphics card's own encoder.

config.yaml's `build_on_card` (a tick on the home page, off at first) asks for the card. It's used when this PC has
one that works and is quicker than the processor (`find`, a race of a few seconds, once each time the tool runs),
and not while the game runs: the game needs the card, and so does the recorder. When it fails, the processor does it.

Quality: a style's `crf` is x264's. The card's encoders have scales of their own, so theirs is that number and a bit
(EXTRA), measured on the owner's recordings with VMAF and PSNR: on average as good as x264 at `crf` 14 to 24 or better,
for bigger files (at 1080p 5 to 25 %, in 4K about half). Intel's couldn't be measured: the same number as x264's, a guess
on the side of quality. A style's `preset` is x264's only.
"""
from __future__ import annotations

import threading
import time

from .util import CONFIG, CommandFailed, find_tool, load_config, log, run
from .watch import running_game

CARDS = {"h264_nvenc": "NVIDIA", "h264_qsv": "Intel", "h264_amf": "AMD"}      # tried in this order
EXTRA = {"h264_nvenc": 5, "h264_qsv": 0, "h264_amf": 6}
QUICKER = 1.2           # times as fast as the processor, or it isn't worth it
# Something as hard to encode as a game, in the size of a short.
RACE = ["-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=60:d=1,noise=alls=20:allf=t,format=yuv420p"]

_lock = threading.Lock()
_found: str | None = None       # what find() found


def x264(crf: int, preset: str) -> list[str]:
    return ["-c:v", "libx264", "-preset", str(preset), "-crf", str(crf)]


def card_args(encoder: str, crf: int) -> list[str]:
    """ffmpeg's options for a picture as good as x264's at this crf."""
    q = str(max(1, min(51, crf + EXTRA[encoder])))
    if encoder == "h264_nvenc":
        return ["-c:v", encoder, "-preset", "p4", "-tune", "hq", "-rc", "vbr", "-cq", q, "-b:v", "0", "-spatial-aq", "1",
                "-temporal-aq", "1", "-rc-lookahead", "32", "-bf", "3", "-b_ref_mode", "middle"]
    if encoder == "h264_qsv":
        return ["-c:v", encoder, "-preset", "medium", "-global_quality", q]
    # Not `-usage high_quality`: 20 times as slow on the graphics in a processor.
    return ["-c:v", encoder, "-quality", "quality", "-rc", "cqp", "-qp_i", q, "-qp_p", q, "-qp_b", q]


def _seconds(args: list[str]) -> float:
    t = time.monotonic()
    run([find_tool("ffmpeg"), "-v", "error", "-nostdin", *RACE, *args, "-pix_fmt", "yuv420p", "-f", "null", "-"])
    return time.monotonic() - t


def find() -> str:
    """The card's encoder to use on this PC, "" for none. Looked for once."""
    global _found
    with _lock:
        if _found is None:
            _found = _look()
        return _found


def _look() -> str:
    processor = 0.0
    for encoder, name in CARDS.items():
        try:
            took = _seconds(card_args(encoder, 18))
        except CommandFailed:         # there is no such card, or its driver is too old
            log(f"No {name} graphics here that can make video (or its driver is too old)")
            continue
        processor = processor or _seconds(x264(18, "medium"))
        if took * QUICKER <= processor:
            log(f"The {name} graphics makes video {processor / took:.1f} times as fast as the processor here")
            return encoder
        log(f"The {name} graphics is no quicker than the processor here ({took:.1f} s and {processor:.1f} s for the same)")
    return ""


def known() -> str:
    """Whose card find() found, "" for none or when it hasn't looked."""
    return CARDS.get(_found or "", "")


def wanted() -> bool:
    """config.yaml asks for the card. (Without that file: no. load_config would make it.)"""
    return CONFIG.exists() and load_config().get("build_on_card") is True


def card_now() -> str:
    """The card's encoder for what is made now, "" for the processor."""
    if not wanted():
        return ""
    try:
        if running_game(load_config()):
            return ""
    except OSError:         # can't tell: better not
        return ""
    return find()
