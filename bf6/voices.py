"""Removing voices from a cut's sound: the friends in Discord, when a recorder mixed them with the game. All on this PC.

Off until someone ticks Remove voices (a cut on the review page, or every cut in the home page's settings): only then are
the model and the program that runs it downloaded, to work/voices/ (PARTS, each checked by its SHA-256). The model is
Bandit v2 (Watcharasupat, Wu, Orife; CC BY-SA 4.0), only its part for speech, the program ONNX Runtime (MIT; on Windows
with DirectML, for any graphics card). It runs in a process of its own (`run.py unvoice`, `unvoice` below), as the
subtitles' does: a graphics driver that fails takes only that with it, and it's done again on the processor.

The model says what is speech; that is taken off the sound, so what isn't speech stays exactly as it was. It can't tell
friends from soldiers: shouts and the announcer go too.

  config.yaml   remove_voices: true                 the default for every cut
  cutlist.csv   voices column: remove, keep         one cut (set on the review page); the column is only there when a cut has it

The cleaned sound of a moment is kept in work/mix/, for as much as its cut can be trimmed to: the review page plays it
and the build takes it from there, so both sound the same and it's made once.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np

from . import audio as A
from . import download as DL
from . import shorts as R
from . import speech as SP
from .util import APP, FROZEN, WORK, CommandFailed, atomic_write_json, find_tool, load_config, log, making, run

HOME = Path(os.environ["BF6_VOICES"]).resolve() if os.environ.get("BF6_VOICES") else WORK / "voices"      # (dev: one download for all sandboxes)
NOW = WORK / "voices-now"               # the sound that is being worked on
MIXES = WORK / "mix"                    # what is ready (review.mix_audio keeps its mixes there too)
VERSION = "1.24.4"
MODEL = "bandit-v2-speech.onnx"
MADE_BY = "bandit-v2"                   # in the name of a cut without voices: another model makes other cuts
_PYPI = "https://files.pythonhosted.org/packages"
_NATIVE = {
    "win32": ("88/ea/33814eb0ec96775eda4c1d30b0d86e91d7d2cd0d84c66d3915aef0e06fa3", f"onnxruntime_directml-{VERSION}-cp312-cp312-win_amd64.whl", 25111930,
              "f2ecb68b7b7b259d2ef3112ae760149f9b5a1e7c0fbb73d539da6250a648a614"),
    "linux": ("6d/ab/5b68110e0460d73fad814d5bd11c7b1ddcce5c37b10177eb264d6a36e331",
              f"onnxruntime-{VERSION}-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl", 17244912,
              "0d640eb9f3782689b55cfa715094474cd5662f2f137be6a6f847a594b6e9705c")}


def _parts() -> list[dict]:
    """What is downloaded (download.get), the model last; [] where the program doesn't run."""
    if sys.platform not in _NATIVE or sys.version_info[:2] != (3, 12):
        return []
    where, name, size, sha = _NATIVE[sys.platform]
    return [{"url": f"{_PYPI}/{where}/{name}", "name": f"onnxruntime-{VERSION}.whl", "size": size, "sha256": sha, "zip": True},
            {"url": "https://huggingface.co/gagni/bandit-v2-speech-onnx/resolve/e20707d50b9f673834dd9454c632b52ccdbd98f5/bandit_v2_speech.onnx",
             "name": MODEL, "size": 80780627, "sha256": "33a0c717281c33d582a6d958da12c7e50aa2a91281f0e8e525784b236bf509fb"}]


PARTS = _parts()
_lock = threading.Lock()                # one at a time: each takes 2 GB of the graphics card


# ---------------------------------------------------------------- the download
def engine() -> Path:
    return HOME / f"engine-{VERSION}"


def installed() -> bool:
    return bool(PARTS) and (engine() / "onnxruntime").exists() and (HOME / MODEL).is_file()       # (each is there once all of it is)


def install(tell=lambda done, total, left: None):
    """Downloads what is missing. One that was stopped goes on where it was. tell: (bytes, of how many, "")."""
    if not PARTS:
        raise SystemExit("Voices can't be removed on this system: there is no program for it")
    if not installed():
        log(f"Downloading the voice remover ({sum(p['size'] for p in PARTS) / 2**20:.0f} MB) ...")
    DL.get("The files that remove voices", HOME, PARTS, engine(), tell)
    log("Voices can be removed now")


def remove() -> int:
    """Deletes the download again; returns how much that was."""
    size = DL.remove(HOME)
    if size:
        log("Deleted the voice remover")
    return size


def view() -> dict:
    """What the pages need to offer it."""
    return {"able": bool(PARTS), "installed": installed(), "size": sum(p["size"] for p in PARTS)}


# ---------------------------------------------------------------- which cuts
def by_default(cfg: dict | None = None) -> bool:
    return (load_config() if cfg is None else cfg).get("remove_voices") is True


def off(row: dict, default: bool) -> bool:
    """Are the voices of this cut (a row or card of the cut list) removed?"""
    own = R.voices_choice(row)
    return own == R.REMOVE if own else default


# ---------------------------------------------------------------- the model, in a process of its own
RATE = 48000
FFT, HOP = 2048, 512                    # as the model was trained
PIECE, STEP = 8 * RATE, 4 * RATE        # it hears 8 s at a time, every 4 s; every 2 s or 1 s gives the same sound (0.1 dB) and takes longer
WINDOW = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(FFT) / FFT)).astype(np.float32)
SCALE = np.float32(np.sqrt((WINDOW ** 2).sum()))


def _spectrum(x: np.ndarray) -> np.ndarray:
    """(channels, samples) -> (channels, frames, bins)"""
    x = np.pad(x, ((0, 0), (FFT // 2, FFT // 2)), mode="reflect")
    at = np.arange(FFT)[None] + HOP * np.arange(1 + (x.shape[1] - FFT) // HOP)[:, None]
    return np.fft.rfft(x[:, at] * WINDOW, axis=-1) / SCALE


def _sound(s: np.ndarray, length: int) -> np.ndarray:
    """The way back from _spectrum."""
    frames = np.fft.irfft(s * SCALE, FFT, axis=-1) * WINDOW
    out, weight = np.zeros((s.shape[0], FFT + HOP * (s.shape[1] - 1))), np.zeros(FFT + HOP * (s.shape[1] - 1))
    for k in range(s.shape[1]):
        out[:, k * HOP:k * HOP + FFT] += frames[:, k]
        weight[k * HOP:k * HOP + FFT] += WINDOW ** 2
    return (out / np.maximum(weight, 1e-8))[:, FFT // 2:FFT // 2 + length]


def speech_in(x: np.ndarray, model) -> np.ndarray:
    """The speech in a sound (channels, samples at RATE). model: a piece's spectrum -> that of its speech, both
    (channels, frames, bins). The pieces overlap, faded into each other."""
    n, before = x.shape[1], PIECE - STEP
    x = np.pad(x, ((0, 0), (before, PIECE)))
    fade = np.hanning(PIECE + 2)[1:-1] + 1e-4
    out, weight = np.zeros(x.shape), np.zeros(x.shape[1])
    for at in range(0, n + before, STEP):
        piece = x[:, at:at + PIECE]
        if np.abs(piece).max(initial=0) > 1e-4:
            out[:, at:at + PIECE] += _sound(model(_spectrum(piece)), PIECE) * fade
        weight[at:at + PIECE] += fade
    return (out / weight.clip(1e-6))[:, before:before + n].astype(np.float32)


def unvoice(job_file: str):
    """`run.py unvoice <job.json>`: a sound (32-bit float, stereo, RATE) without its speech. Not for people."""
    job = json.loads(Path(job_file).read_text(encoding="utf-8"))
    sys.path.insert(0, job["engine"])
    import onnxruntime as ort
    ort.disable_telemetry_events()          # (Microsoft's builds for Windows tell it how they are used)
    how = ort.SessionOptions()
    how.log_severity_level = 3
    how.enable_mem_pattern = False          # (DirectML can't)
    card = [("DmlExecutionProvider", {"performance_preference": "high_performance", "device_filter": "gpu"})]
    use = card if not job["cpu"] and "DmlExecutionProvider" in ort.get_available_providers() else []
    session = ort.InferenceSession(job["model"], how, providers=[*use, "CPUExecutionProvider"])
    name = session.get_inputs()[0].name

    def model(s: np.ndarray) -> np.ndarray:
        got = session.run(None, {name: np.stack([s.real, s.imag], -1).astype(np.float32)})[0]        # (channels, bins, frames, 2)
        return (got[..., 0] + 1j * got[..., 1]).transpose(0, 2, 1)
    x = np.fromfile(job["sound"], dtype="<f4").reshape(-1, 2).T
    clean = x - speech_in(x, model)
    if not np.isfinite(clean).all():
        raise SystemExit("the result isn't a sound")
    clean.T.astype("<f4").tofile(job["clean"])


def _run(here: Path, cpu: bool):
    program = [sys.executable] if FROZEN else [sys.executable, str(APP / "run.py")]
    for on_cpu in ([True] if cpu else [False, True]):
        atomic_write_json(here / "job.json", {"engine": str(engine()), "model": str(HOME / MODEL), "cpu": on_cpu,
                                              "sound": str(here / "sound.raw"), "clean": str(here / "clean.raw")})
        try:
            run([*program, "unvoice", here / "job.json"], stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | (getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) if cpu else 0))
            return
        except CommandFailed as e:
            if on_cpu:
                why = next((x.strip() for x in reversed(e.stderr.splitlines()) if x.strip()), f"it stopped with code {e.code}")
                raise SystemExit(f"The voices couldn't be removed: {why}") from e
            log("  the graphics card couldn't be used to remove voices; again on the processor")


# ---------------------------------------------------------------- a moment's sound
def around(m: dict, a: float, b: float) -> tuple[float, float]:
    """What is cleaned for a cut from a to b of moment m: as much as it can be trimmed to, so that trimming needs nothing new."""
    return min(float(m["preview_start"]), a), max(float(m["preview_end"]), b)


def cleaned(moment_id: str, clip: str, path: str, picked: list[int], a: float, b: float) -> Path:
    """The picked tracks of a recording from a to b, mixed, without voices: a sound file of that length. Made once."""
    # (its name begins with the moment's id, then the last "_": disk.py reads it)
    key = json.dumps([MADE_BY, clip, round(a, 2), round(b, 2), picked])
    out = MIXES / f"{moment_id}_clean-{hashlib.sha1(key.encode()).hexdigest()[:10]}.wav"
    with _lock:
        if out.exists():
            return out
        if not installed():
            raise SystemExit("Voices can't be removed yet: the voice remover has to be downloaded first. "
                             "Do that under the cut on the short's review page, or untick Remove voices")
        cpu = SP.busy_card()
        log(f"  removing voices from {b - a:.0f} s of {moment_id}" + (" (on the processor, as the game runs)" if cpu else ""))
        here = NOW / secrets.token_hex(4)
        here.mkdir(parents=True)
        MIXES.mkdir(parents=True, exist_ok=True)
        raw = ["-f", "f32le", "-ar", str(RATE), "-ac", "2"]
        try:
            # As long as asked for, with silence where the recording has no sound: it has to stay in step with the picture.
            run([find_tool("ffmpeg"), "-v", "error", "-y", "-nostdin", "-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-i", path, "-filter_complex",
                 f"{A.mix_filter(picked)};[a]aresample={RATE}:async=1:first_pts=0,aformat=sample_fmts=flt:channel_layouts=stereo,apad[s]",
                 "-map", "[s]", "-t", f"{b - a:.3f}", *raw, here / "sound.raw"])
            _run(here, cpu)
            with making(out, by_content=True) as tmp:
                run([find_tool("ffmpeg"), "-v", "error", "-y", "-nostdin", *raw, "-i", here / "clean.raw", "-c:a", "pcm_f32le", tmp])
        finally:
            shutil.rmtree(here, ignore_errors=True)
    return out
