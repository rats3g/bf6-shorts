"""Record a captioned video of the pages at work, to show a feature to someone who isn't at the PC.

    python dev/record_demo.py                     # every scene
    python dev/record_demo.py style-live          # one or more scenes
    options: --list  --out DIR (default build/demo/videos)  --channel chrome|msedge

Each scene plays on its own fresh synthetic library (dev/synthetic.py) in build/demo/, never on
real data. The browser's frames are saved over DevTools and joined by the tool's own ffmpeg, so
Playwright's recorder (another download, and blurrier) isn't needed.

A new scene: a function taking a Demo, added to SCENES. Lists of a <select> don't show in the
frames (the system draws them), so say what is picked in the caption.
"""
from __future__ import annotations

import argparse
import base64
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dev.synthetic import REPO, SHORT, ffmpeg, play_sessions, sandbox, slow_kills, unnamed_kills  # noqa: E402

SIZE = {"width": 1440, "height": 810}
FPS = 30
# The caption (bottom right: the pages' notes with Undo are bottom center) and a pointer, which
# frames don't include.
OVERLAY = """() => {
  if (document.getElementById('demo-caption')) return;
  const p = document.createElement('div'), c = document.createElement('div');
  p.style.cssText = 'position:fixed;z-index:9999;width:20px;height:20px;margin:-10px;border-radius:50%;background:#ffd54acc;border:2px solid #000;pointer-events:none;left:50%;top:50%';
  c.id = 'demo-caption'; c.hidden = true;
  c.style.cssText = 'position:fixed;z-index:9998;right:30px;bottom:14px;background:#ffd54a;color:#111;font:600 19px system-ui;padding:8px 18px;border-radius:8px;pointer-events:none;white-space:nowrap';
  document.body.append(p, c);
  addEventListener('mousemove', e => { p.style.left = e.clientX + 'px'; p.style.top = e.clientY + 'px'; }, true);
}"""


class Demo:
    """Drives a page slowly enough to follow, and records it: start(), the steps, save(file)."""

    def __init__(self, page, url: str = ""):
        self.page, self.url = page, url
        self.frames: list[tuple[float, Path]] = []      # (time, file); one per change of the page
        self.skipped: list[tuple[float, float]] = []
        self.done = False
        self.dir = Path(tempfile.mkdtemp(prefix="bf6-demo-"))

    # -- recording
    def start(self):
        self.page.evaluate(OVERLAY)
        self.cdp = self.page.context.new_cdp_session(self.page)
        self.cdp.on("Page.screencastFrame", self._frame)
        self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 90, "maxWidth": SIZE["width"],
                                               "maxHeight": SIZE["height"]})

    def _frame(self, e: dict):
        if self.done:        # one still on its way when the recording stopped
            return
        f = self.dir / f"{len(self.frames):06d}.jpg"
        f.write_bytes(base64.b64decode(e["data"]))
        self.frames.append((e["metadata"]["timestamp"], f))
        self.cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})

    @contextmanager
    def skip(self):
        """Leaves what happens inside (waiting for a build) out of the video."""
        a = time.time()
        yield
        self.skipped.append((a, time.time()))

    def save(self, out: Path) -> Path:
        self.cdp.send("Page.stopScreencast")
        self.done, end = True, time.time()

        def at(t: float) -> float:      # the time in the video
            return t - sum(min(t, b) - a for a, b in self.skipped if t > a)
        kept = [(at(t), f) for t, f in self.frames if not any(a < t < b for a, b in self.skipped)]
        if not kept:
            raise RuntimeError("nothing was recorded")
        ends = [t for t, _ in kept[1:]] + [at(end)]
        lst = self.dir / "frames.txt"
        lst.write_text("".join(f"file '{f.name}'\nduration {max(0.001, b - a):.4f}\n" for (a, f), b in zip(kept, ends))
                       + f"file '{kept[-1][1].name}'\n", encoding="utf-8")     # the last duration needs a file after it
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "concat", "-i", str(lst), "-vf", f"fps={FPS},scale=trunc(iw/2)*2:-2",
                        "-t", f"{at(end) - kept[0][0]:.3f}", "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p",
                        "-movflags", "+faststart", str(out)], check=True)
        self.close()
        return out

    def close(self):
        self.done = True
        shutil.rmtree(self.dir, ignore_errors=True)

    # -- steps
    def wait(self, seconds: float):
        self.page.wait_for_timeout(int(seconds * 1000))

    def caption(self, text: str, wait: float = 0):
        self.page.evaluate("t => { const c = document.getElementById('demo-caption'); c.hidden = !t; c.textContent = t; }", text)
        self.wait(wait)

    def point(self, selector: str):
        """Scrolls to an element if it's near an edge and moves the pointer to it."""
        el = self.page.locator(selector).first
        el.evaluate("""e => { const r = e.getBoundingClientRect(), h = innerHeight;
            if (!e.closest('header') && (r.top < h * .3 || r.bottom > h * .9)) scrollBy({top: r.top - h / 2, behavior: 'smooth'}); }""")
        self.wait(0.6)
        b = el.bounding_box()
        self.page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, steps=14)
        return el

    def click(self, selector: str, wait: float = 0.7):
        self.point(selector)
        self.page.mouse.down()
        self.page.mouse.up()
        self.wait(wait)

    def choose(self, selector: str, value: str, wait: float = 1.6):
        self.point(selector).select_option(value)
        self.wait(wait)

    def type(self, selector: str, text: str, wait: float = 0.8):
        el = self.point(selector)
        el.fill("")
        el.press_sequentially(text, delay=90)
        self.wait(wait)

    def sweep(self, selector: str, values, wait: float = 0.7):
        """Steps a number field through values, so what it changes moves."""
        el = self.point(selector)
        for v in values:
            el.fill(str(v))
            self.wait(0.12)
        self.wait(wait)


# ---------------------------------------------------------------- scenes
def open_cut_list(d: Demo):
    """The cut list with every candidate accepted, on the first cut; starts recording."""
    d.page.goto(d.url)
    d.page.evaluate("""async () => { for (const m of (await (await fetch('api/state')).json()).candidates)
        await fetch('api/accept', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id: m.id})}); }""")
    d.page.goto("about:blank")      # a new hash alone wouldn't load the page again
    d.page.goto(d.url + "#cut/0")
    d.page.wait_for_function("() => window.ev && ev.readyState >= 2 && !ev.seeking")
    d.start()


def style_live(d: Demo):
    """The live preview following a short's own style changes"""
    open_cut_list(d)
    d.caption("Cut list: the clip, and beside it how the short will look", 2)
    d.caption("Customize the style for this short")
    d.click("#bchg", 1.2)
    d.caption("Framing updates right away")
    for v in ("blur", "crop-feed", "crop-medals", "fit", "blur"):
        d.choose("#s-framing", v)
    d.caption("Title card: turn on, edit the text")
    d.click("#s-tc")
    d.type("#s-tct", "{label} with {weapons}")
    d.caption("Move and resize it")
    d.sweep("#s-tcy", range(48, 361, 24))
    d.sweep("#s-tcs", range(48, 73, 4))
    d.caption("Kill counter: jumps to where it shows")
    d.click("#s-kc")
    d.sweep("#s-kcs", range(64, 161, 12))
    d.sweep("#s-kcy", range(48, 361, 24))
    d.caption("Watermark")
    d.click("#s-wm")
    d.type("#s-wmt", "your name")
    d.sweep("#s-wmy", range(36, 301, 24))
    d.caption("Playing the cut in its style")
    d.page.evaluate("playCut()")
    d.wait(3.5)
    d.caption("...and changing it while it plays")
    d.choose("#s-kcp", "top", 2)
    d.caption("On to the next cut")
    d.click("#stnext", 2)


def style_flow(d: Demo):
    """Resetting style changes, saving them as a new style, building"""
    open_cut_list(d)
    d.caption("Customize the style for this short")
    d.click("#bchg", 1.2)
    d.caption("A few changes")
    d.choose("#s-framing", "blur")
    d.click("#s-tc")
    d.sweep("#s-tcy", range(48, 301, 28))
    d.click("#s-kc")
    d.sweep("#s-kcy", range(48, 301, 28))
    d.caption("Changed settings are blue: click the arrow to undo one")
    d.click('label[for="s-framing"] .rst', 1.5)
    d.caption("Reset all...")
    d.click("#streset", 1.5)
    d.caption("...and Undo brings them back")
    d.click("#toast button", 1.8)
    d.caption("Save as a new style for other shorts")
    d.click("#stsave", 0.8)
    d.page.locator("dialog.ask input").fill("my-look")
    d.click("dialog.ask .accept", 2.2)
    d.caption("Build the short")
    d.click("#buildbtn", 3)
    with d.skip():
        d.page.wait_for_function("() => S.job && S.job.state !== 'running'", timeout=300000)
    if d.page.evaluate("S.job.state") != "done":
        raise RuntimeError("the build failed: " + d.page.evaluate("S.job.error"))
    d.caption("The built video")
    d.page.evaluate("() => { const v = document.getElementById('bv'); v.muted = true; v.play(); }")
    d.wait(7)


def kill_undo(d: Demo):
    """Undo on the kill page: a weapon given by mistake, and a kill marked not a kill"""
    d.page.goto(d.url.split("/short/")[0] + "/kills/")
    d.page.wait_for_function("() => document.querySelectorAll('.cand').length === 3")
    d.start()
    d.caption("Kill page: the first three kills have look-alike icons", 2.5)
    d.caption("Naming the first one... with the wrong weapon")
    d.type("#wpn", "KV9", 0.6)
    d.page.keyboard.press("Enter")
    d.page.wait_for_function("() => undo")
    d.caption("Its icon names two look-alikes too", 3)
    d.caption("U takes it all back: the kill, the icon and the look-alikes")
    d.wait(1)
    d.page.keyboard.press("u")
    d.page.wait_for_function("() => !undo")
    d.wait(3)
    d.caption("Now the right one", 0.5)
    d.type("#wpn", "B36A4", 0.6)
    d.page.keyboard.press("Enter")
    d.page.wait_for_function("() => undo")
    d.wait(2.5)
    d.caption("N by mistake: not a kill", 0.8)
    d.page.keyboard.press("n")
    d.page.wait_for_function("() => undo && undo.html.includes('not a kill')")
    d.wait(1.8)
    d.caption("The Undo button does the same")
    d.click("#toast button", 1)
    d.caption("Back on that kill, as it was. The B36A4 kills stay named", 3)


def automations(d: Demo):
    """The example automations, one of your own, their order, and a run on the last session"""
    def slide(selector: str, values):
        el = d.point(selector)
        for v in values:
            el.evaluate("(e, v) => { e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})); }", v)
            d.wait(0.12)
        d.wait(1)

    def saved():
        d.page.wait_for_function("() => document.getElementById('stat').textContent === 'Saved'")
        d.wait(1)
    home = d.url.split("/short/")[0]
    d.page.goto(home + "/auto/")
    d.page.wait_for_selector(".s")
    d.start()
    d.caption("Automatic shorts: two examples to start with, switched off", 2.5)
    d.caption("Streak of the night: the longest streak, if it has 10 kills or more")
    d.page.mouse.wheel(0, 400)
    d.wait(1)
    d.point(".s.made i")
    d.wait(2)
    d.caption("Marauders: at least 45 seconds, or saved up for the next session")
    d.click('#list a:has-text("Marauders")', 2)
    d.caption("Below: what it makes of your last sessions, as you change it")
    slide("#least", range(45, 91, 5))
    slide("#least", range(90, 44, -5))
    d.caption("Switch it on, and save")
    d.click("#on")
    d.click("#bsave", 0)
    saved()
    d.caption("One of your own: only the best clip")
    d.click("#bnew")
    d.type("#name", "Marauder of the night")
    d.click("#by-clips", 1.2)
    d.click("#bsave", 0)
    saved()
    d.caption("It runs last, so Marauders takes clips first", 2.5)
    d.caption("Moved up: it picks first")
    d.click('[aria-label="Move Marauder of the night up"]', 2.5)
    d.caption("Run on the last session: the short is made and built")
    d.click("#brun", 0)
    d.page.wait_for_function("() => document.getElementById('stat').textContent.includes('being built')")
    d.wait(2.5)
    with d.skip():
        d.page.goto(home + "/")
        d.page.wait_for_selector(".short .tag:text-is('built')", timeout=300000)
        d.page.evaluate(OVERLAY)
    d.caption("Ready to upload, or to open and change like any other short", 1.5)
    d.click("#stabs button:nth-child(2)", 3)


def draft_and_cancel(d: Demo):
    """A quick draft of a short, and a build that is cancelled, on the review page and the home page"""
    def draft():
        d.click("#draftbtn", 0)
        d.page.wait_for_selector("#drline:not([hidden])")

    def drafted():
        d.page.wait_for_function("() => S.draft.job && S.draft.job.state === 'done' && S.draft.made && !S.draft.made.stale", timeout=120000)
    open_cut_list(d)
    d.caption("A short with slides between its cuts, titles and a kill counter", 2.5)
    d.caption("Quick draft: the whole short, small, to check it before you build")
    draft()
    d.wait(3)
    d.caption("It shows how far it is, and can be cancelled")
    drafted()
    d.caption("Done: it plays in the Video tab, marked Draft")
    d.click("#tab-v", 0.5)
    d.page.evaluate("() => { const v = document.getElementById('bv'); v.muted = true; v.play(); }")
    d.wait(8)
    d.page.evaluate("document.getElementById('bv').pause()")
    d.caption("Another change: blurred sides instead of a crop")
    d.click("#tab-l", 0.5)
    d.click("#bchg", 1)
    d.choose("#s-framing", "blur", 2)
    d.click("#tab-v", 0.3)
    d.caption("The draft says that it's from before the change", 3)
    d.caption("New draft replaces it")
    d.click("#redraft", 1.5)
    with d.skip():
        drafted()
    d.page.evaluate("() => { const v = document.getElementById('bv'); v.muted = true; v.play(); }")
    d.wait(4)
    d.caption("Now the real build")
    d.click("#buildbtn", 3.5)
    d.caption("Changed your mind? Cancel")
    d.click("#bcancel", 0)
    d.page.wait_for_function("() => document.getElementById('said').textContent === 'Build cancelled'")
    d.caption("Cancelled: nothing was built, and the draft is still there", 3)
    home = d.url.split("/short/")[0]
    with d.skip():
        d.page.goto(home + "/")
        d.page.wait_for_selector(".short [data-act=build]")
        d.page.evaluate(OVERLAY)
    d.caption("The same on the home page")
    d.click(".short [data-act=build]", 3)
    d.click(".short [data-act=cancel]", 0)
    d.page.wait_for_selector(".short [data-act=cancel]", state="hidden")
    d.caption("Stopped: the card is as it was before", 3)


def slides(root: Path):
    """What draft-cancel needs: the short has a look of its own."""
    (root / "shorts" / SHORT / "style.yaml").write_text("""transition: {type: slideleft, duration: 0.5}
title_cards: {enabled: true}
overlays: {kill_counter: {enabled: true}}
""", encoding="utf-8")


def slow_multikill(root: Path):
    """Kills with quiet time between them, and a kill counter to see them by."""
    slow_kills(root)
    (root / "shorts" / SHORT / "style.yaml").write_text("overlays: {kill_counter: {enabled: true, position: top, size: 160, margin: {y: 220}}}\n",
                                                        encoding="utf-8")


def quiet_edit(d: Demo):
    """Changing what is left out of a cut by hand: the ends of its parts, and one quiet part put back"""
    def drag(selector: str, seconds: float, wait: float = 1.8):
        d.point(selector)
        b = d.page.locator(selector).first.bounding_box()
        x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        px = d.page.evaluate("$('tl').clientWidth / (S.cutlist[sel].preview_end - S.cutlist[sel].preview_start)")
        d.page.mouse.down()
        d.wait(0.3)
        for i in range(1, 31):
            d.page.mouse.move(x + seconds * px * i / 30, y)
            d.wait(0.04)
        d.wait(0.5)
        d.page.mouse.up()
        d.wait(wait)
    open_cut_list(d)
    d.caption("A penta with quiet time between its kills (red marks)", 2)
    d.caption("Leave out quiet parts, as before")
    d.click("#qbtn", 2)
    d.caption("New: every part has handles. This one ends later...")
    drag("#tl .hdl.edge >> nth=0", 1.2)
    d.caption("...and the next one starts sooner. The video shows the frame")
    drag("#tl .hdl.edge >> nth=3", -1)
    d.caption("New: click a quiet part to pick it")
    d.click("#tl .quiet .gap >> nth=2", 2.2)
    d.caption("Delete puts it back: that stretch plays again")
    d.page.keyboard.press("Delete")
    d.wait(2.8)
    d.caption("Undo leaves it out again")
    d.click("#toast button", 2)
    d.caption("Or pick it and use the button")
    d.click("#tl .quiet .gap >> nth=2", 1)
    d.click("#gbtn", 2.2)
    d.caption("Trimming the whole cut keeps what you set")
    drag("#tl .hout", -1.2)
    d.caption("Play cut (here twice as fast) goes past what is still left out")
    d.page.evaluate("() => { vid.playbackRate = 2; playCut(); }")
    d.page.wait_for_function("() => vid.paused && abs() > S.cutlist[sel].out - 0.5", timeout=60000)
    d.wait(1.5)


def play_here(d: Demo):
    """Dragging the playhead, and playing from there as the short will be, after changes to a cut"""
    def drag(x: float, y: float, to: float, wait: float = 1):
        d.page.mouse.move(x, y, steps=14)
        d.wait(0.3)
        d.page.mouse.down()
        for i in range(1, 41):
            d.page.mouse.move(x + (to - x) * i / 40, y)
            d.wait(0.03)
        d.wait(0.3)
        d.page.mouse.up()
        d.wait(wait)

    def at(t: float) -> float:
        return d.page.evaluate("t => { const r = $('tl').getBoundingClientRect(), c = S.cutlist[sel]; return r.left + (t - c.preview_start) / (c.preview_end - c.preview_start) * r.width; }", t)

    def top() -> float:
        return d.page.evaluate("$('tl').getBoundingClientRect().top")
    open_cut_list(d)
    d.click("#qbtn", 1)
    d.caption("A cut with its quiet parts left out. Change where a part ends...", 0.5)
    b = d.page.locator("#tl .hdl.edge").nth(4).bounding_box()
    drag(b["x"] + 3, b["y"] + 17, b["x"] + 3 + at(22) - at(21))
    d.caption("New: drag the playhead by its grip, to just before the change", 0.5)
    drag(at(22), top() - 7, at(19.5))
    d.caption("New: Play from here (H) plays it as the short will be, past the gap")
    d.click("#herebtn", 6)
    d.caption("Drag anywhere on the timeline: it plays on from where you let go")
    drag(at(24.5), top() + 17, at(30), 2)
    d.caption("...and on into the next cut")
    d.page.wait_for_function("() => sel === 1")
    d.wait(3)
    d.caption("H again stops there")
    d.page.keyboard.press("h")
    d.wait(2)


def quiet_parts(d: Demo):
    """A penta before and after its quiet parts are left out"""
    def play():
        d.page.evaluate("() => { vid.playbackRate = 2; playCut(); }")
        d.page.wait_for_function("() => vid.paused && abs() > S.cutlist[sel].out - 0.5", timeout=60000)
        d.wait(1)
    open_cut_list(d)
    d.caption("A penta: five kills in 25 seconds (played here twice as fast)", 0.5)
    play()
    d.caption("Leave out the quiet parts between them")
    d.click("#qbtn", 3)
    d.caption("Still one cut, now 15 seconds", 0.5)
    play()
    d.caption("The same button puts them back")
    d.click("#qbtn", 2)
    d.click("#toast button", 2)
    d.caption("For every cut you accept from now on: a switch in the recipe")
    d.click("#pickbtn", 1)
    d.click("#r-quiet", 2.5)


kill_undo.setup = unnamed_kills       # what the scene needs in its library
automations.setup = play_sessions
draft_and_cancel.setup = slides
quiet_parts.setup = quiet_edit.setup = play_here.setup = slow_multikill
SCENES = {"style-live": style_live, "style-flow": style_flow, "kill-undo": kill_undo, "automations": automations,
          "draft-cancel": draft_and_cancel, "quiet-parts": quiet_parts, "quiet-edit": quiet_edit, "play-here": play_here}


# ---------------------------------------------------------------- running
@contextmanager
def server(root: Path):
    """The review page of the sandbox's short, on a free port."""
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, str(REPO / "run.py"), "review", SHORT, "--no-browser", "--port", str(port)],
                            env={**os.environ, "BF6_ROOT": str(root), "BF6_RECYCLE": "0"}, stdout=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}/short/{SHORT}/"
    try:
        for _ in range(300):
            if proc.poll() is not None:
                raise RuntimeError("the review server stopped")
            try:
                urllib.request.urlopen(url + "api/state", timeout=2).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("the review server didn't start")
        yield url
    finally:
        proc.terminate()
        proc.wait(10)


def record(name: str, out: Path, channel: str) -> Path:
    from playwright.sync_api import sync_playwright
    root = sandbox(REPO / "build" / "demo" / f"record-{name}")
    getattr(SCENES[name], "setup", lambda root: None)(root)
    with server(root) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel=channel)
        page = browser.new_page(viewport=SIZE)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        demo = Demo(page, url)
        try:
            SCENES[name](demo)
            made = demo.save(out / f"{name}.mp4")
        finally:
            demo.close()
            browser.close()
    for e in errors:
        print(f"  {name}: error on the page: {e}")
    return made


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("scenes", nargs="*", metavar="scene", help=f"{', '.join(SCENES)} (default: all)")
    ap.add_argument("--list", action="store_true", help="list the scenes")
    ap.add_argument("--out", type=Path, default=REPO / "build" / "demo" / "videos")
    ap.add_argument("--channel", default="msedge" if sys.platform == "win32" else "chrome",
                    help="the installed browser to use (Playwright's own can't play the previews)")
    a = ap.parse_args()
    if a.list:
        for n, f in SCENES.items():
            print(f"{n:<14}{f.__doc__}")
        return
    unknown = [s for s in a.scenes if s not in SCENES]
    if unknown:
        ap.error(f"no scene {', '.join(unknown)}; there are: {', '.join(SCENES)}")
    for name in a.scenes or SCENES:
        print(f"Recording {name} ...", flush=True)
        print(f"  {record(name, a.out, a.channel)}", flush=True)


if __name__ == "__main__":
    main()
