"""Title ideas for a short, written by a language model on this PC: the dice beside the title in the review page's upload help.

Off until someone switches it on there: only then are the model and the program that runs it downloaded, to work/titles/
(PARTS). The model is Google's Gemma 4 12B (Apache 2.0), the program llama.cpp (MIT). It's started for each batch of ideas and
ends by itself, so it holds the graphics card's memory for some seconds only; what doesn't fit there runs on the processor.

The model gets what happens in the short (`facts`: kills, seconds, weapons and what they are, your own names and texts, the
subtitles), titles you posted before for the tone (`learned`), and for each title another idea of what it could be (ANGLES, drawn
anew each time): asked for "ten titles" it writes the same one ten times. What it makes up is thrown away: a title with a number
or weapon that isn't in the short (`holds`).

A short's ideas are in its titles.json: {"ideas", "at" (the one shown), "mine" (titles of your own that a new idea took the place
of)}. The one shown is the short's suggested title (upload.suggested) for as long as it's true: a title that you write yourself goes before it,
as ever, and the standard one is there when no idea is. Nothing else in the short changes, so an automatic short stays untouched.
"""
from __future__ import annotations

import os
import random
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

from . import download as DL
from . import shorts as R
from . import speech as SP
from . import upload as UP
from . import weapons as W
from .moments import NOT_KILLS, used_weapons, with_streaks
from .util import (ICONS, SHORTS, TITLES_TXT, WORK, CommandFailed, atomic_write_json, atomic_write_text, log, read_file, read_made, run)

HOME = Path(os.environ["BF6_TITLES"]).resolve() if os.environ.get("BF6_TITLES") else WORK / "titles"      # (dev: one download for all sandboxes)
NOW = WORK / "titles-now"               # the question, while it's answered
VERSION = "b13735"
MODEL = "gemma-4-12b-it-qat-q4_0.gguf"
PARTS = [{"url": f"https://github.com/ggml-org/llama.cpp/releases/download/{VERSION}/llama-{VERSION}-bin-win-vulkan-x64.zip",
          "name": f"llama-{VERSION}.zip", "size": 31199813, "sha256": "846bee5b71f06f9b371939bba1d1abcda13944891eb5d7abe24ca66ba386514e", "zip": True},
         {"url": f"https://huggingface.co/google/gemma-4-12B-it-qat-q4_0-gguf/resolve/29d097773436b69ff9feafd636ab4cf873786537/{MODEL}",
          "name": MODEL, "size": 6975879296, "sha256": "93567e57a8fe10b23569b9d9ec38cd005deedf71e29477c421a4b83f418a538b"}] if sys.platform == "win32" else []
# How this model is spoken to, with its thinking left out: that takes a minute and more, and the titles weren't better.
ASK = "<|turn>system\n{system}<turn|>\n<|turn>user\n{user}<turn|>\n<|turn>model\n<|channel>thought\n<channel|>"
IDEAS, IDEAS_CPU = 12, 8                # titles in one go
KEEP = 60                               # ideas kept for a short
LEARN, LEARN_MAX = 24, 10_000           # titles of yours that the model gets; characters of titles.txt

# What a weapon is, and what players call it: the model doesn't know the game's names. Only those that are certain.
_AR, _CARBINE, _SMG, _LMG, _DMR, _SNIPER, _SHOTGUN, _PISTOL = ("assault rifle", "carbine", "submachine gun", "light machine gun", "marksman rifle",
                                                               "sniper rifle", "shotgun", "pistol")
KINDS = {
    "AK4D": (_AR, ""), "B36A4": (_AR, "B36"), "EF88": (_AR, ""), "KORD 6P67": (_AR, "KORD"), "L85A3": (_AR, "L85"), "M16A4": (_AR, "M16"),
    "M433": (_AR, ""), "NVO-228E": (_AR, "NVO"), "SOR-556 Mk2": (_AR, "SOR-556"), "TR-7": (_AR, ""),
    "AK-205": (_CARBINE, ""), "GRT-BC": (_CARBINE, ""), "M277": (_CARBINE, ""), "M417 A2": (_CARBINE, "M417"), "M4A1": (_CARBINE, "M4"),
    "QBZ-192": (_CARBINE, ""), "SG 553R": (_CARBINE, "SG 553"),
    "KV9": (_SMG, ""), "PW5A3": (_SMG, "MP5"), "PW7A2": (_SMG, "MP7"), "SCW-10": (_SMG, ""), "SGX": (_SMG, ""), "SL9": (_SMG, ""),
    "UMG-40": (_SMG, "UMG"), "USG-90": (_SMG, "P90"),
    "DRS-IAR": (_LMG, ""), "KTS100 MK8": (_LMG, "KTS"), "L110": (_LMG, ""), "M123K": (_LMG, ""), "M240L": (_LMG, "M240"), "M250": (_LMG, ""),
    "M60": (_LMG, ""), "RPKM": (_LMG, ""),
    "LMR27": (_DMR, ""), "M39 EMR": (_DMR, "M39"), "SVDM": (_DMR, ""), "SVK-8.6": (_DMR, "SVK"),
    "M2010 ESR": (_SNIPER, "M2010"), "Mini Scout": (_SNIPER, ""), "PSR": (_SNIPER, ""), "SV-98": (_SNIPER, ""),
    "18.5KS-K": (_SHOTGUN, ""), "M1014": (_SHOTGUN, ""), "M87A1": (_SHOTGUN, "M87"),
    "ES 5.7": (_PISTOL, ""), "GGH-22": (_PISTOL, ""), "M44": ("revolver", ""), "M45A1": (_PISTOL, ""), "P18": (_PISTOL, ""),
    "C4": ("explosive", ""), "Claymore": ("mine", ""), "Grenade": ("", ""), "Tank": ("the player drives it", "")}

# What a title can be, each with examples of the tone on another subject: examples about guns come back word for word.
ANGLES = [
    ("the other team's side: what they believed right before it went wrong", ["He Thought the Bread Was Safe", "They Were Told It Was a Quiet Beach"]),
    ("the gun as a person with a bad character", ["My Toaster Has Chosen Violence", "This Blender Holds Grudges"]),
    ("an innocent confession: you were only doing something boring", ["I Only Came In to Buy Milk", "All I Wanted Was a Seat"]),
    ("a hot take that starts an argument in the comments", ["Pineapple Was Never the Problem", "Everyone Is Wrong About Decaf"]),
    ("a story that stops right before the good part", ["So the Oven Made a Noise...", "Then the Second Goose Showed Up"]),
    ("a deadpan understatement of what happened", ["That Could Have Been an Email", "A Slightly Busy Tuesday"]),
    ("a fake complaint or a report to customer support", ["I'd Like to Return This Ladder", "Who Do I Call About This Horse"]),
    ("a fake job, business or service that you run with this gun", ["Free Haircuts, No Appointment", "Now Hiring: One Brave Plumber"]),
    ("a question that people can't leave unanswered", ["Is It Still Soup at This Point?", "Why Was the Door Open?"]),
    ("an apology that isn't sincere", ["Sorry to Whoever Owned That Boat", "My Bad, That Was Your Lunch"]),
    ("advice or a warning to those who come next", ["Do Not Stand Near the Piñata", "Stop Trusting That Staircase"]),
    ("a brag that sounds like a complaint", ["My Dog Is Too Good at Chess", "I'm Tired of Winning at Bingo"]),
    ("what the last one of them must have thought", ["The Last Penguin Knew", "Guy Number Four Had Regrets"]),
    ("the gun described as if it were something from daily life", ["This Lawnmower Is Basically a Jet", "It's a Leaf Blower With Opinions"]),
    ("disbelief: it shouldn't have worked, and it did", ["That Pancake Had No Right to Flip", "I Still Don't Know How It Parked"]),
    ("a rule or a law that was broken", ["This Has to Be Illegal in Ohio", "The Library Has Rules About This"]),
]
WORN = ("insane", "epic", "unstoppable", "unleashed", "dominate", "domination", "carnage", "rampage", "chaos", "beast", "god", "lobby", "meta", "broken",
        "built different", "zero chill")
STALE = ("They Thought They Were Safe", "He Thought He Was Safe", "I Was Just Trying to Reload")      # comes up for every short
SYSTEM = f"""You name YouTube Shorts for someone who plays Battlefield 6. The titles read as if a funny gamer typed them to friends, not as if a marketing team did. Someone who scrolls past has to get curious or smile.

You get what happens in the video and a numbered list of ideas. Write one title for each idea, in that order, each on a line of its own with its number. The examples beside an idea show its tone on another subject: never use their words.

Rules:
- 3 to 9 words, at most 60 characters. Natural spoken English, With Capitals Like This.
- It must make sense at once to someone who hasn't read the idea.
- Name a gun in about half of the titles, by its nickname when it has one.
- Everything in it is true: no other number, gun, place or event than in the facts. Most titles need no number.
- No hashtags, emoji, quotation marks or asterisks, and not the name of the game.
- Never these worn-out words: {", ".join(WORN)}.
- The player's own titles show how they talk. Don't repeat them."""

NUMBERS = {w: i for i, w in enumerate("two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen "
                                      "nineteen twenty".split(), 2)}
MULTI = {"double": 2, "triple": 3, "quad": 4, "quadra": 4, "penta": 5, "hexa": 6}


# ---------------------------------------------------------------- the download
def engine() -> Path:
    return HOME / f"engine-{VERSION}"


def _program() -> list[str]:
    own = engine() / "llama-completion.py"            # the tests' stand-in (dev/synthetic.py fake_titles)
    return [sys.executable, str(own)] if own.is_file() else [str(engine() / "llama-completion.exe")]


def installed() -> bool:
    return Path(_program()[-1]).is_file() and (HOME / MODEL).is_file()       # (each is there once all of it is)


def install(tell=lambda done, total, left: None):
    if not PARTS:
        raise SystemExit("Title ideas can't be written on this system: there is no program for it")
    log(f"Downloading the language model and its program ({sum(p['size'] for p in PARTS) / 2**30:.1f} GB) ...")
    DL.get("Title ideas", HOME, PARTS, engine(), tell)
    log("Title ideas can be written now")


def remove() -> int:
    """Deletes the download again (the ideas that shorts have stay); returns how much that was."""
    size = DL.remove(HOME)
    if size:
        log("Deleted the language model and its program")
    return size


# ---------------------------------------------------------------- what the model gets
def _plain(text, most: int = 200) -> str:
    """Your own words, safe to put in the question: one line, and nothing the model takes for its own marks."""
    return " ".join(re.sub(r"<\|?|\|?>", " ", str(text or "")).split())[:most]


def called(weapon: str) -> str:
    """"SVK-8.6 (marksman rifle, players say SVK)"."""
    kind, nick = _kind(weapon)
    more = ", ".join(x for x in (kind, f"players say {nick}" if nick else "") if x)
    return f"{weapon} ({more})" if more else weapon


def _kind(weapon: str) -> tuple[str, str]:
    return next((v for k, v in KINDS.items() if k.lower() == weapon.lower()), ("", ""))


def _own_name(clip_name: str) -> str:
    """What you called a recording, "" for a name that the recorder gave it (they all have the date in it)."""
    stem = Path(str(clip_name or "")).stem
    return "" if re.search(r"\d{4}\D?\d{2}\D?\d{2}", stem) or not re.search(r"[A-Za-z]{3}", stem) else _plain(stem.replace("_", " "), 80)


def _said(name: str, rows: list[dict], by_id: dict) -> list[str]:
    """What is said in the short, when it has subtitles: a few lines are enough."""
    try:
        clips = SP.load(name)["clips"]
    except SystemExit:
        return []
    out = []
    for r in rows:
        lines = (clips.get((by_id.get(r.get("moment_id")) or {}).get("clip")) or {}).get("lines") or []
        out += [_plain(x["text"], 80) for x in SP.shown(lines, float(r["in"]), float(r["out"]))]
    return [x for x in dict.fromkeys(out) if len(x) > 6][:12]


def facts(name: str) -> dict:
    """What there is to say about a short: {"text" (for the model), "weapons", "numbers" (that a title may have), "most" (kills in
    one cut), "cuts" (how many)}. No names of victims: they are roughly read, and people."""
    rows, by_id = UP._rows(name)[0], with_streaks()
    cuts = UP._as_one(UP._cuts(rows, by_id, UP._weapon_of())[0])
    total, numbers, lines = sum(len(c["shown"]) for c in cuts), set(), []
    yours = []                       # your own words: a number in them may be in a title too
    for i, c in enumerate(cuts, 1):
        n, t = c["kills"], c["times"]
        secs = max(1, round(t[-1] - t[0])) if len(t) > 1 else 0
        numbers |= {n, secs}
        line = f"{n} kill{'' if n == 1 else 's'}" + (f" in {secs} second{'' if secs == 1 else 's'}" if secs else "") + (" without dying once" if c["streak"] else "")
        if c["weapons"]:
            line += " with " + " and ".join(called(w) for w in c["weapons"])
        if any(b - a < 0.05 for a, b in zip(t, t[1:])):
            numbers.add(2)
            line += "; two of them died at the very same instant"
        own = _own_name(c["moment"].get("clip_name"))
        if own:
            line += f"; the player named this recording: {own}"
            yours.append(own)
        said = _plain(" / ".join(dict.fromkeys(str(r.get("text") or "") for r in c["rows"])).strip(" /"), 120)
        if said:
            line += f"; text on the video: {said}"
            yours.append(said)
        lines.append(f"Clip {i}: {line}.")
    if len(cuts) > 1:
        lines = lines[:10] + ([f"And {len(lines) - 10} more like these."] if len(lines) > 10 else [])
        lines.insert(0, f"{total} kills in all, in {len(cuts)} clips.")
        numbers |= {total, len(cuts)}
    if not (R.short_dir(name) / "auto.json").is_file():       # else it's the automation's name and a day
        lines.append(f"The player's working name for the video: {_plain(name, 80)}")
        yours.append(name)
    talk = _said(name, rows, by_id)
    if talk:
        lines.append("Said in voice chat meanwhile: " + " / ".join(talk))
    return {"text": "\n".join(lines), "weapons": list(dict.fromkeys(w for c in cuts for w in c["weapons"])), "most": max((c["kills"] for c in cuts), default=0),
            "numbers": numbers | {int(x) for x in re.findall(r"\d{1,6}", " ".join(yours))}, "cuts": len(cuts)}


def pasted() -> str:
    """titles.txt: titles you posted before, one a line."""
    try:
        return read_file(TITLES_TXT, "utf-8-sig") if TITLES_TXT.is_file() else ""
    except (OSError, ValueError):
        return ""


def save_pasted(text):
    lines = [" ".join(x.split()) for x in str(text or "")[:LEARN_MAX].splitlines()]
    atomic_write_text(TITLES_TXT, "".join(f"{x[:200]}\n" for x in dict.fromkeys(lines) if x))        # (empty: none, also for a backup)


def learned() -> list[str]:
    """Titles you posted, for the tone: what was uploaded from here, titles you wrote for other shorts, and titles.txt. The tool's
    standard ones teach nothing."""
    ours = []
    for d in SHORTS.iterdir() if SHORTS.is_dir() else ():
        rec, own = read_made(d / "youtube.json", {}), read_made(d / "upload.json", {})
        for u in (rec.get("uploads") if isinstance(rec, dict) else None) or []:
            if isinstance(u, dict) and isinstance(u.get("title"), str):
                ours.append((str(u.get("when") or ""), u["title"]))
        if isinstance(own, dict) and isinstance(own.get("title"), str):
            ours.append(("", own["title"]))
    ours = _different(t for _, t in sorted(ours, reverse=True))[:LEARN]
    more = _different(pasted().splitlines(), ours)
    room = max(LEARN - len(ours), LEARN // 2)
    return ours + (random.sample(more, room) if len(more) > room else more)


def _different(titles, had=()) -> list[str]:
    seen, out = {_same(t) for t in had}, []
    for t in titles:
        t = _plain(re.sub(r"#\w+", "", t), 100)
        if t and _same(t) not in seen and not re.search(r"\| ?(Battlefield 6|BF6)$", t):
            seen.add(_same(t))
            out.append(t)
    return out


def _same(title: str) -> str:
    return re.sub(r"[\W_]+", "", title.casefold())


def question(got: dict, had: list[str], n: int) -> str:
    angles = random.sample(ANGLES, n)
    own = "The player's own titles:\n" + "\n".join(f"- {t}" for t in had) + "\n\n" if had else ""
    ideas = "\n".join(f"{i}. {what} (tone: {random.choice(tones)})" for i, (what, tones) in enumerate(angles, 1))
    return ASK.format(system=SYSTEM, user=f"{own}The new video:\n{got['text']}\n\nThe ideas:\n{ideas}\n\nThe {n} titles:")


# ---------------------------------------------------------------- what it answers
def _titles(said: str) -> list[str]:
    said, _, rest = said.partition("[end of text]")
    lines = said.replace("\r", "").split("\n")
    if not _ and len(lines) > 1:
        lines.pop()                                    # cut off
    out = []
    for x in lines:
        m = re.match(r"\s*\d+[.)]\s+(.+)", x)
        if m:
            t = re.sub(r"#\w+|[*_\"“”<>`]|[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", m[1])
            t = re.sub(r"\bA(?=delete\b)", "A ", " ".join(t.split()).strip(" -–—:"), flags=re.I)       # ("adelete button": this model's slip)
            out.append(t[:-1] if t.endswith(".") and not t.endswith("..") else t)
    return out


def _word(what: str) -> str:
    return rf"(?<!\w){re.escape(what)}(?!\w)"


def _known_weapons() -> set[str]:
    try:
        return {W.icon_name(p.stem)[0] for p in ICONS.glob("*.png")} | set(used_weapons()) | set(KINDS)
    except (Exception, SystemExit):
        return set(KINDS)


def holds(title: str, got: dict, others: set[str] | None = None) -> bool:
    """Whether a title is true of a short, as far as that can be told: its numbers and weapons are in it."""
    mine = {x for w in got["weapons"] for x in (w, _kind(w)[1]) if x}
    rest = title
    for w in sorted(mine, key=len, reverse=True):
        rest = re.sub(_word(w), " ", rest, flags=re.I)
    if others is None:
        others = _known_weapons()
    for w in others:
        if w.lower() not in {"", "?", "unknown"} | NOT_KILLS and any(x and re.search(_word(x), rest, re.I) for x in (w, _kind(w)[1])):
            return False
    if any(int(n) not in got["numbers"] for n in re.findall(r"\d{1,9}", rest)):
        return False
    words = re.findall(r"[a-z]+", rest.lower())
    return all(NUMBERS[w] in got["numbers"] for w in words if w in NUMBERS) and all(MULTI[w] <= got["most"] for w in words if w in MULTI)


def _good(titles: list[str], got: dict, had) -> list[str]:
    seen, others, out = {_same(t) for t in (*had, *STALE, *(x for _, tones in ANGLES for x in tones))}, _known_weapons(), []
    for t in titles:
        if not (8 <= len(t) <= 70 and " " in t) or _same(t) in seen or any(re.search(_word(w), t, re.I) for w in WORN) or not holds(t, got, others):
            continue
        seen.add(_same(t))
        out.append(t)
    return out


def write(name: str, cpu: bool = False) -> list[str]:
    """New titles for a short, by the model. cpu: leave the graphics card alone, and the processor mostly (a game runs)."""
    if not installed():
        raise SystemExit("Title ideas aren't switched on yet: the language model has to be downloaded first (beside the title of a short)")
    got = facts(name)
    if not got["cuts"]:
        raise SystemExit("There is nothing to write a title about: this short has no cuts")
    voice = learned()
    had = [*voice, *load(name)["ideas"]]
    log(f"Writing titles for {name}" + (", on the processor" if cpu else ""))
    for _ in range(2):
        out = _good(_titles(_answer(question(got, voice, IDEAS_CPU if cpu else IDEAS), cpu)), got, had)
        if out:
            log(f"  {len(out)} title{'' if len(out) == 1 else 's'}")
            return out
    raise SystemExit("The model wrote nothing that can be used. Try again")


def _answer(text: str, cpu: bool) -> str:
    here = NOW / secrets.token_hex(4)
    here.mkdir(parents=True)
    try:
        (here / "ask.txt").write_text(text, encoding="utf-8", newline="\n")
        # In that folder, so that the file has a plain name whatever the folders are called.
        cmd = [*_program(), "-m", HOME / MODEL, "-f", "ask.txt", "-no-cnv", "--no-jinja", "--no-display-prompt", "--simple-io", "--no-warmup",
               "-c", "4096", "-n", "400", "--temp", "1", "--top-p", "0.95", "--min-p", "0.03"]
        for on_cpu in ([True] if cpu else [False, True]):
            more = ["-dev", "none", "-t", str(4 if cpu else max(4, (os.cpu_count() or 8) // 2))] if on_cpu else []
            try:
                p = run([*cmd, *more], cwd=here, stdin=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | (getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) if cpu else 0))
                return p.stdout.decode("utf-8", "replace")
            except CommandFailed as e:
                if on_cpu:
                    raise SystemExit(f"The language model's program failed (it stopped with code {e.code}). It needs about 8 GB of free memory") from e
                log("  the graphics card couldn't be used for it; again on the processor")
        return ""
    finally:
        shutil.rmtree(here, ignore_errors=True)


# ---------------------------------------------------------------- a short's ideas
def _file(name: str) -> Path:
    return R.short_dir(name) / R.TITLES


def load(name: str) -> dict:
    got = read_made(_file(name), {})
    got = got if isinstance(got, dict) else {}
    texts = lambda k: [t for t in got.get(k) or [] if isinstance(t, str) and t] if isinstance(got.get(k), list) else []  # noqa: E731
    ideas, at = texts("ideas"), got.get("at")
    return {"ideas": ideas, "mine": texts("mine"), "at": at if isinstance(at, int) and -1 <= at < len(ideas) else -1}


def _save(name: str, d: dict):
    if not (R.short_dir(name) / "recipe.yaml").is_file():       # deleted meanwhile
        raise SystemExit(f"No short {name!r}")
    over = max(0, min(len(d["ideas"]) - KEEP, d["at"]))         # the oldest go
    ideas = d["ideas"][over:]
    atomic_write_json(_file(name), {"ideas": ideas, "at": d["at"] - over, "mine": [t for t in d["mine"] if t in ideas]})


def _near(name: str, d: dict, way: int) -> int | None:
    """The next idea (way 1) or the one before (-1) that is still true of the short; 0: the one shown, if it is."""
    if not d["ideas"]:
        return None
    got, others = facts(name), _known_weapons()
    where = [d["at"]] if not way else range(d["at"] + way, len(d["ideas"]) if way > 0 else -1, way)
    return next((i for i in where if i >= 0 and (d["ideas"][i] in d["mine"] or holds(d["ideas"][i], got, others))), None)


def current(name: str) -> str:
    """The idea that is the short's suggested title; "": none."""
    d = load(name)
    i = _near(name, d, 0)
    return "" if i is None else d["ideas"][i]


def add(name: str, titles: list[str]):
    d = load(name)
    _save(name, {**d, "ideas": d["ideas"] + [t for t in titles if t not in d["ideas"]]})


def step(name: str, way: int = 1) -> bool:
    """Shows the next idea, or the one before. A title of your own that is there becomes one of the ideas, so that you can go
    back to it. False, and nothing changed: there is none."""
    d, own = load(name), UP.own_text(name).get("title")
    i = _near(name, d, way if own is None or way > 0 else 0)       # back from your own title: to the idea that was there
    if i is None and way < 0:
        i = _near(name, d, way)
    if i is None:
        return False
    if own and own.strip() and own not in d["ideas"]:
        d["ideas"].insert(d["at"] + 1, own)
        d["mine"].append(own)
        i += i > d["at"]
    _save(name, {**d, "at": i})
    if own is not None:
        UP.save_text(name, {"again": "title"})
    return True


def view(name: str) -> dict:
    """What the review page shows beside the title. wanted: the page asks for ideas by itself, because there are none."""
    d, own = load(name), UP.own_text(name).get("title")
    shown = _near(name, d, 0)
    suggested = UP.suggested(name)["title"]
    return {"title": own if own is not None else suggested, "suggested": suggested, "able": bool(PARTS) or installed(), "installed": installed(), "size": sum(p["size"] for p in PARTS), "pasted": pasted(),
            "back": _near(name, d, -1) is not None or own is not None and shown is not None,
            "wanted": installed() and own is None and shown is None and facts(name)["cuts"] > 0}
