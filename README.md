# bf6-shorts

Finds your kills in Battlefield 6 clips, names the weapon for each one, groups them into
moments (double, triple, …) and kill streaks (kills in one life), and builds YouTube Shorts
from the ones you pick.

## Quick start

### Windows download (no Python or Git needed)

1. Download `bf6-shorts-<version>-win64.zip` from
   [Releases](https://github.com/rats3g/bf6-shorts/releases) and unzip it anywhere you can
   write to (not `Program Files`). ffmpeg and Tesseract are included.
2. Double-click `bf6-shorts.exe`. It opens the [home page](#home-page) in your browser and
   asks for two things: your clip folders and your name. It suggests both, reading the name from
   the kill feed in your newest clips; pick or type them and press *Save and find my kills* (see
   [Clip folders and your name](#clip-folders-and-your-name)).
3. Everything else is on the home page: naming kills, starting a short, picking its moments,
   building it. Keep the console window open while you use the page; it shows the same
   progress.

Every command below also works from a terminal in the folder (in Explorer: right-click >
*Open in Terminal*), with `.\bf6-shorts.exe` in place of `python run.py`, e.g.:

```powershell
.\bf6-shorts.exe                                        # analyze your clips
.\bf6-shorts.exe new friday --from multi-kills --since 18h
.\bf6-shorts.exe review friday
.\bf6-shorts.exe build friday
```

Your data (`config.yaml`, `kills.csv`, `work/`, `shorts/`, icons you name) is kept in the same
folder.

#### Updating

When a new release is out, the tool says so when it starts (it asks GitHub at most once a day).
The home page shows an *Update* button: it installs the release, restarts the tool and reloads
the page. While it stays open it looks again each day, and *Check for updates* beside the version
number asks right away. Click the version number for the release notes, newest first. A command started by double-clicking asks *Update now?* in its window instead: press
Enter and it updates, then continues with the new version. From a terminal, run:

```powershell
.\bf6-shorts.exe update           # download and install the newest release
.\bf6-shorts.exe update --check   # only say whether there is one
.\bf6-shorts.exe --version
```

Updating replaces the program in place and keeps everything of yours: `config.yaml`,
`kills.csv`, `stars.txt`, `work/`, `shorts/`, and the icons, recipes and styles you added, edited, renamed or
deleted. Close review pages and other bf6-shorts windows first. Set `update_check: false` in
`config.yaml` to stop the daily check (*Check for updates* still works). Releases before v0.3.0 can't update themselves:
unzip the new version, copy your files over once (`config.yaml`, `kills.csv`, `moments.csv`,
`clips.json`, `work/`, `shorts/`, `icons/`, and `recipes/` and `styles/` if you changed them),
and use `update` from then on.

Windows may say "Windows protected your PC" because the exe isn't code-signed: click
*More info* > *Run anyway*.

### From source

1. Install the tools (Windows):
   ```powershell
   winget install Gyan.FFmpeg UB-Mannheim.TesseractOCR Python.Python.3.12
   ```
2. Clone the repo and create the venv:
   ```powershell
   git clone https://github.com/rats3g/bf6-shorts
   cd bf6-shorts
   py -3.12 -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```
3. Open the home page: `.venv\Scripts\python run.py home`. It asks for your clip folders and your
   name (see [Clip folders and your name](#clip-folders-and-your-name)); or copy
   `config.example.yaml` to `config.yaml` and set `clip_sources` and `player_name` there. Analysis
   waits until the name is set.
4. It then analyzes your clips. The
   first run builds an image of your name from your clips (check
   `work/names/<name>_<height>_check.png`, see
   [Your name in the kill feed](#your-name-in-the-kill-feed)). Kills whose weapon icon
   matches nothing in `icons/` are left unnamed; the page offers to name them on the kill
   check page (see [Naming weapons](#naming-weapons)).
5. Make a short on the page, or from the terminal:
   ```powershell
   .venv\Scripts\python run.py                # analyze only
   .venv\Scripts\python run.py new friday --from multi-kills --since 18h
   .venv\Scripts\python run.py review friday
   .venv\Scripts\python run.py build friday
   ```

The sections below cover each step in detail.

## Home page

```powershell
python run.py home          # the Windows release opens it when you double-click bf6-shorts.exe
```

A local page at `http://127.0.0.1:8765/` (the next free port if that one is taken; starting
it again while it runs just opens the page). It analyzes new clips as soon as it starts and
shows how far it is: the stage, a progress bar and the time left, with the log underneath.
The links at the top are the same on every page: *Shorts* (this page), *Kills*, *Weapons*, *Recipes and styles*,
*Automatic*, *Stats* and *Disk use*. A short's review page has *Home*, which leads back here.
While it stays open, it also analyzes new recordings by itself, but
[never while you play](#while-you-play).
The console window prints the same lines, so you can also follow it there.

- **Clips** (below the shorts): *Check for new clips* (also makes previews that are missing),
  *Re-identify weapons* (stage 3 for every clip, then moments and previews) and
  *Re-detect all kills* (as long as the first analysis). Weapon names you corrected are kept.
  Recordings that can't be read (empty, cut off before they finished, damaged) are listed with the
  reason and a link to the file, and left alone until the file's size or time changes.
  Recordings still being written are named too, and left until they're finished.
  Below that: what was found in the last new recordings ("28 kills in 8 new clips: 1 quad, 3 triples"), and the tick
  to [start with Windows](#start-with-windows).
  At the bottom: your name and clip folders, with *Change…*
  (see [Clip folders and your name](#clip-folders-and-your-name)).
- **Kills**: when analysis leaves kills without a weapon name (icons it hasn't seen before),
  the page offers the kill check page. *Later* waits until there are more. The Kills panel
  opens it any time, or lists every kill of one weapon, and leads to
  [renaming and merging weapons](#renaming-and-merging-weapons).
- **Shorts**: each short with its recipe, its length as it will be built (in yellow over 3:00, the
  YouTube Shorts limit) and build state. *New short* picks
  a recipe, a time range, weapons and a style (each but the recipe defaulting to the
  recipe's), shows how many moments match, and opens the new
  short's review page. Review, build and play the video from its card; the rest is in its **⋯** menu:
  *Open folder* and the ones below.
  *Rename…* changes a short's name, its folder's and its video's (also at the top of its review
  page); not while that short builds or waits to.
  *Build* on several shorts puts them in line: they build one after the other, each as it is when
  its turn comes, and *Don't build* takes one out again. *Cancel* stops the one that is building: an
  earlier video of that short stays as it was, and the next in line starts. Closing the tool forgets the line.
  *Make a sequel*, once a short is built, starts a new short from the moments it left over (also
  under the video on its review page): see [Sequels](#sequels).
  *Delete…* (after asking) moves the short's folder (cut list, built video) to the Recycle
  Bin, where you can restore it; your clips, kills and moments stay, and a new short can pick
  the same moments again. Not while that short builds or waits to.
  *Mark as posted…*, once a short is built, notes the date (today, unless you change it) and the
  link if you give one, and splits the list in *To do* and *Posted*. *Undo* right after, or
  *Posted…* > *Not posted* in its menu, takes it back.
  *Edit* and *New* beside the recipe and the style open them on the recipes and styles
  page; *Back to New short* returns with what you saved picked.
- **Recipes and styles**: a page to change them or make new ones with a form (see
  [Recipes](#recipes) and [Styles](#styles)). *Build shorts with the graphics card* is a tick here too, see
  [Building with the graphics card](#building-with-the-graphics-card).
- A recipe, style or short with a mistake in its file (after editing it by hand) is left out of the
  lists and named, with what's wrong and on which line.
- **Stats** (`/stats/`): kills by weapon, multi-kills, sessions over time, kills per
  death and kill streaks, as a dashboard, sortable tables or a page of records with your best
  moments; for all time or the last 90 or 30 days of clips. Counted in your clips, which are
  highlights rather than whole matches, so kills per death and streaks are what the clips show.
  In *Tables*, click a weapon or a session, then *New short with these kills…* or *New short from
  this session…*: New short opens with that weapon and those days filled in.
- **Automatic** (`/auto/`): shorts made and built by themselves after you play, see
  [Automatic shorts](#automatic-shorts). What they made of your last session, and why not when they made
  nothing, is at the top of the home page until you *Hide* it; the shorts are also under *Made for you*.
- **Use my phone** (top of the page): pick moments and build from the couch, see
  [On your phone](#on-your-phone).
- **Disk use** (`/disk/`): what the tool's files take, and cleaning up (see [Disk use](#disk-use)). The corner of the home page
  says so when there is something to clean up. It also lists the [backups](#backups) of your
  weapon names, shorts and settings.
- **Update**: a button in the corner when a newer release is out, and *Check for updates* beside the version number
  to look right away (Windows release).

Analysis and a build can run at the same time; the kill check page can be used while
analysis runs. `--no-analyze` skips the analysis on start and of new recordings, `--port` picks another port,
`--no-browser` doesn't open the browser. `review` and `review-kills` open the same server at
their page.

## While you play

Leave the tool open while you play: it does nothing until you close the game.

- While Battlefield 6 runs, no analysis starts and your clip folders aren't read. An analysis that runs when you
  start the game pauses within seconds and lets go of the graphics card.
- A minute after you close the game it goes on where it was, or analyzes what you recorded. At other
  times it looks for new recordings once a minute.
- When it found kills, Windows shows a notification: "28 kills in 8 new clips: 1 quad, 3 triples".
- *Check for new clips*, *Re-detect all kills* and *Continue now* do work during a game, when you press them. So does
  building a short you press *Build* for. [Automatic shorts](#automatic-shorts) do wait: a build of one stops when
  you start the game, and is done after you close it.
- Analysis runs at a lower priority than your other programs. To keep it off the graphics card altogether,
  set `hwaccel: none` (slower).

The tool sees the game by its name in Windows' list of running programs (as Task Manager does) and doesn't touch
the game itself. In `config.yaml`: `game_process` for other games (a name or a list; `[]` to never wait),
`auto_analyze: false` to only analyze when the tool starts or you ask for it, and `notify: false` for no notifications.
This is for the home page: `python run.py` in a terminal analyzes right away.

### Start with Windows

New recordings are analyzed and [automatic shorts](#automatic-shorts) made only while the tool is open. Tick *Start with
Windows* under *Clips* on the home page, and it opens by itself when you sign in: in a minimized window, without opening
your browser. To see the home page, double-click `bf6-shorts.exe` as always: that opens the page of the one that runs.
To stop it, close its window; it starts again the next time you sign in.

The tick puts a shortcut (`bf6-shorts.lnk`) in your Startup folder, and takes it out again. Nothing else in Windows is changed.
If you switch the tool off under Windows' *Settings > Apps > Startup*, it stays off until you switch it on there; the home page
says so. When you move the tool's folder, tick it again in the new place. Before you delete the folder, untick it.

## Automatic shorts

An automation makes a short (or several) from a play session's best clips and builds it, ready to upload. To change something,
open the short like any other and build it again. Make automations on the *Automatic* page (one of the links at
the top of every page). Two examples are there to start with, switched off: tick *Run after each session* and save to use one, change
it, or delete it.

| Example | What it makes |
|---|---|
| Streak of the night | The longest kill streak of the session, if it has 10 kills or more |
| Marauders | The multi-kills of 5 or more, 0:45 to 3:00 of them. Saves them up for the next session until there are 45 seconds |

- **Name**: its shorts are called after it, with the day the session began: "Marauder montage 2026-12-23" (and "… 2"
  when there is one already). A new name is for the next shorts; those already made keep theirs.
- **Recipe**: which moments match, for example `marauders`. Its own dates don't count: the session does.
- **Cut off by** length (at least, up to 2:50, and at most so many seconds) or by number of clips. Never longer than 3:00, intro
  and outro included.
- **What it picks**: the best that match, up to "at most". The best has the most kills, then the fastest, then the
  longest streak. One that doesn't fit is passed over for the next. With a recipe for kill streaks (`streak_min`), a
  whole streak is one clip: its moments, one after the other, without the quiet time between them (more than
  `moment_gap`, 8 s, from one kill to the next). A fight that is in two recordings counts once, and a multi-kill that goes on in the next recording is one clip. If the recipe leaves out
  quiet parts, the clips come without them, and their length counts so.
- **Order**: the best last, unless you pick another.
- **Shorts**: one from each session, or up to 20. After the first it makes another from the clips that are left, as long as
  there are enough for "at least". For a short of every great streak of the evening: a recipe for streaks, at most 1 clip, and
  *Shorts* at 5, say. The best is in the first; the others are called "… 2", "… 3". They never share a clip, also when *Used before* is unticked.
- **Not enough** clips for "at least": it makes nothing. Or it saves them up for the next session, until there is enough.
- **Used before**: it leaves out clips that are in another short, also one you made yourself. Untick it to allow them.
- **Style**: the recipe's, or another.

**The order of the list is the order they run in**, from top to bottom (▲ and ▼ change it). It matters because a clip that
one has used isn't used again: with "Streaks of 10" above "Marauders", the marauders inside the streak it took are left out below.
A streak is left out as a whole when a part of it is used.

Below the form, the page tries the automation on your last 8 sessions as you change it: which clips, how long, or why
it would have made nothing. *Make* makes that short now; *Run on last session now* does so for the last one.

**Your earlier sessions**: *Run on all sessions…* runs the automation on every session that it has made nothing from yet, the
oldest first, also those from before you had it. It first says how many shorts that makes, and does nothing until you agree. The
builds go one after the other: they stop while you play, and go on the next time the tool starts. A session is left alone once it
has given a short, also when you have deleted that. With several automations, start with the top one: a clip that one takes isn't used again.

**When they run**: 20 minutes after you closed the game and your last recording ended, once the new clips are analyzed, as long as the tool is
open ([Start with Windows](#start-with-windows) sees to that). If it was closed, they run the next time it starts, for the last session only. A session is clips less than 3 hours
apart, as on the *Stats* page. *Run after each session* switches one off. A recipe with certain weapons waits until the
session's kills have their weapon names; those below it don't wait for it.

**When you play on** in the same session, they run again, and a short is made again if there is something better. The one
it replaces goes to the Recycle Bin. With several shorts, those whose clips are still among the best stay as they are. One that
you changed, renamed, exported, marked as posted or started a sequel from stays too, and you may get one more.

## On your phone

A page made for the phone, for at home: iPhone (Safari) and Android (Chrome). bf6-shorts keeps running
on the PC, and the phone must be on the same Wi-Fi or router.

1. On the home page, press *Use my phone*. Windows may ask about its firewall: see below.
2. Point the phone's camera at the code and open the link.

- **New short**: first what to pick: one of your recipes, from when, how many kills at least and which
  weapons (type to add one, × takes it out), with a live count of the moments that match. Then how it looks:
  one of your styles, with a preview, switches for the title card, kill counter and punch-in, and every other
  setting under *All options*.
  Change the name if you like; then you go straight to picking.
- **Pick**: watch a moment (tap it), then *Accept* or *Skip*, or swipe right or left. ☆ stars it, for any
  short, as on the PC. The card says when a moment is part of a longer streak, and which shorts it was posted or used in.
- **Cuts**: tap a cut to watch it, drag it by its handle (or use *Move up* and *Move down*), remove it with ×. One whose
  [quiet parts](#reviewing) are left out is one cut here too, and plays without them.
- The pencil beside a short's name renames it: its folder and video on the PC too, so not while it builds.
- *Undo* takes back what you did on that phone, one step at a time.
- **Video**: build, with progress and *Cancel*; then watch it, save it to the phone (the page says where
  to tap on yours) and copy the title and description. Tap either to change it: that is kept with the short, also
  after a new build, and *Use the suggested title* (or *description*) goes back. The dice
  gives [another title](#reviewing), written on the PC, and **‹** the one before; it's there once title ideas are switched on on the PC. *Change how it looks* opens the look of this short again.
  Below that is the thumbnail, with the PC's options (of the fonts, the included ones) and the strip to pick its frame on. *Save thumbnail*, or *Make the
  picture* on an iPhone, puts it on the phone, and the page says how to set it in the YouTube Studio app.
- **Sequel**, under the built video: a new short from the moments this one left over, as [on the PC](#sequels), but it
  keeps this short's look. Once there is one, it's *Open friday 2* there. In the list, hold a short for the same.

What you choose on the phone is saved with that short only: your recipes and styles stay as they are. Music, an
intro, an outro and a watermark picture are files on the PC, so they're picked there. If the style has one, the
phone can switch it off, and on again, for that short.

Deleting shorts, trimming, changing recipes and styles, backups and updates stay on the PC. A review page
left open there follows what you do on the phone when you go back to it.

Phone access is off until you press *Use my phone*, and stays on until you press *Turn off* there or close
bf6-shorts. Each code signs in one phone, once: it stops working when it's used, when you close
the dialog, or after 10 minutes. *Add another phone* shows the next one. The dialog lists the phones that are
signed in. Next time you start bf6-shorts, scan a new code.

### When Windows Firewall asks

The first time, Windows asks whether bf6-shorts (or *Python*, when run from source) may be reached from
your network. The wording differs per version of Windows:

- With tick boxes: tick **Private networks**, leave **Public networks** unticked, press **Allow access**.
- Without: press **Allow**. bf6-shorts itself only answers home network addresses.

Windows wants an administrator's yes for this. If you pressed *Cancel*, it doesn't ask again:

1. Open **Windows Security** from the Start menu, then **Firewall & network protection** and
   **Allow an app through firewall**.
2. Press **Change settings**, find **bf6-shorts** (or *Python*), tick the box before its name and the one
   under **Private**, and press **OK**. If it isn't in the list: **Allow another app…** and pick `bf6-shorts.exe`.

Windows 11 treats a new Wi-Fi as *public*, and then a yes for private networks isn't enough. At home, open
**Settings > Network & internet > Wi-Fi > (your network's) properties** (or **Ethernet**) and choose
**Private network**. Leave it on public for Wi-Fi that isn't yours.

Still nothing on the phone? It must be on that Wi-Fi, not on mobile data or a guest network, with any VPN off,
there and on the PC. If the phone asks whether the browser may find devices on your local network, allow it.
*It doesn't open on my phone* in the dialog offers the PC's other addresses, if it has more than one.

### Is it safe?

The phone gets a small server of its own, which has only the actions above. The full tool answers only on
the PC itself, phone access on or not. Without a code, a visitor sees a page that says how to sign in, and nothing else.

It uses plain http, as a page on a home network can't easily have https. So use it at home, not on Wi-Fi you share with
strangers. Someone on your Wi-Fi who knows how to listen in on other devices could see what your phone
sees, and with more effort pose as your phone while access is on: look at your shorts and moments, accept, skip,
star, reorder, remove cuts, build, start new shorts, change a title, description or thumbnail and how a short looks. They could not delete shorts, change
your recipes and styles, point the tool at a file, or reach your other files, settings or the rest of the tool. *Turn off* ends it for everyone.

## Setup

Needs Windows with ffmpeg, Tesseract and Python 3.12 (`winget install Gyan.FFmpeg UB-Mannheim.TesseractOCR Python.Python.3.12`).

```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

Run everything with `.venv\Scripts\python run.py …` (or activate the venv first).

## Clip sources

`config.yaml` says where clips come from. It is yours and not committed: the first run copies
[config.example.yaml](config.example.yaml) to it (or copy it yourself), then edit it:

```yaml
clip_sources:
  - "C:/Users/<you>/Videos/NVIDIA/Battlefield 6"         # a folder: the video files directly inside it
  - "D:/Captures/Battlefield 6/**/*.mp4"                 # a glob; ** searches subfolders
exclude:
  - "**/*_trimmed.mp4"
extensions: [mp4, mkv, mov]                              # used for plain folder entries
player_name: YourName
```

The home page sets `clip_sources` and `player_name` (next section); the rest is edited here.

- Relative paths are relative to this folder; `~` and `%VARS%`/`$VARS` are expanded.
- A source that is missing or matches nothing only gives a warning.
- The same file found through two sources is used once.
- `--source <folder-or-glob>` (repeatable) on `run.py` replaces the configured sources for that run.

`player_name` is your name exactly as the kill feed shows it, next to the "▸" marker. See
[Your name in the kill feed](#your-name-in-the-kill-feed).

Optional settings: `moment_gap` (8 s, the BF6 multi-kill window), `pad_before` (3 s), `pad_after` (2 s),
`preview_margin` (10 s), `sample_fps` (3), `low_confidence` (0.7), `hwaccel` (auto), `hud_sway` (auto),
`auto_analyze` (true), `game_process` (bf6.exe) and `notify` (true; all three: see [While you play](#while-you-play)),
`update_check` (true; Windows release only, see [Updating](#updating)), `build_on_card` (false; see
[Building with the graphics card](#building-with-the-graphics-card)).

`hud_sway`: some players' HUD sways with their movement, so kill-feed lines wobble by a few
pixels. Detection measures that for each clip and follows lines differently when they sway.
Set `true` or `false` only if the automatic check gets it wrong for you.

### Clip folders and your name

Until your name is set, the home page starts with a form for these two. Later on, *Change…* in its
Clips panel opens it (not while an analysis runs). Nothing changes before you press *Save*, which
writes them to `config.yaml`, keeps the rest of that file and its comments, and analyzes.

- **Clip folders**: a folder in your Videos named after Battlefield 6 is there already, and other
  folders with videos are offered. *Add a folder…* clicks through the folders of this PC, or takes a
  pasted path. Only the videos right in a folder count, not those in its subfolders (a `**` pattern in
  `config.yaml` does that). The clips of a folder you take out count as missing; their kills stay.
- **Your name**: the tool reads what stands after the "▸" marker in up to 12 of your newest clips (30 while
  it finds none) and stops when it is sure, usually after three. It shows the name with a picture
  of the kill feed to compare it with. Correct it or type another: what is in the field counts.
- **Default sound** (only under *Change…*): which [audio tracks](#audio-tracks) are used. Previews are made again with
  them; shorts built before keep their sound until you build them again.
  Capital letters and a wrong letter or two don't matter to the analysis. A name without any letter from
  a to z or digit can't be found.

A new name is looked for in new clips. Clips analyzed before keep their kills until you press
*Re-detect all kills*.

## Adding clips

Drop new clips into a source folder with the [home page](#home-page) open (or start it), or run:

```powershell
python run.py
```

This runs the analysis stages and only does slow work for clips it hasn't finished:

1. **Inventory**: `clips.json`. Each clip is identified by a fingerprint (size + hash of
   its first 4 MB), so renamed or moved clips aren't reprocessed. Clips that vanish are
   marked `missing`, and their data is kept. A recording that is still being written (open in
   another program, or changed less than a minute ago) is left for a later run. One that has
   grown since it was analyzed stays the same clip and is analyzed again: weapon names you
   corrected, and its cuts in your shorts, are kept.
2. **Kill detection**: samples the kill feed 3 times a second and records each new feed
   line that starts with "▸ " plus your `player_name` (you as the killer). Squad-wipe
   notices are ignored. Lines that end in your name are your deaths (`deaths.csv`). Spawning
   fades the screen to black for about half a second; each of those starts a new life (the
   times are in `clips.json`). Being revived doesn't, so the life goes on. Clips analysed
   before deaths and spawns were detected are searched for them once (their kills stay as
   they are).
3. **Weapons**: each kill's weapon icon is matched against `icons/` (weapons written as text
   were already read in stage 2). Icons that don't match are grouped by look and left
   unnamed for the kill check page (see below).
4. **Moments**: `moments.csv`, rebuilt from `kills.csv` and `deaths.csv` every run. A
   moment is a multi-kill: kills at most `moment_gap` seconds apart (double, triple, …).
   Its `streak` is the kill streak it belongs to: all your kills in that life, within the
   clip (a life that began before the clip started counts from the clip's start).
   A multi-kill can go on in the next recording: you saved a replay too soon, and another one
   right after it. When a recording begins where the one before it ended, and the kills on both
   sides are at most `moment_gap` apart, their moments are the parts of one multi-kill: a quad,
   a double and a penta in three recordings are an 11-kill. It needs recordings with the time in
   their name (as NVIDIA and OBS give them) that weren't changed since. Recordings that overlap
   aren't joined: the later one has the same kills again.
5. **Low-confidence review**: kills below 0.7 confidence are listed in `work/lowconf/`.
6. **Previews**: a thumbnail and a 360p preview per moment, in `work/`.

The run ends with a count of new, skipped and redone clips.

- `python run.py --stage N` runs one stage.
- `python run.py --redo <clip|all> [--stage 2|3]` reprocesses deliberately. Weapon
  names you corrected are kept.
- `python run.py --no-input` never prompts.

### Naming weapons

Battlefield 6 shows only an icon by the ammo counter, so weapons are recognized from the
kill-feed icon. Icons that match nothing in `icons/` are grouped by look and left unnamed.
The run ends with how many kills need a name. Name them on the kill check page (the home
page offers it, or `python run.py review-kills`; see
[Checking and fixing kills](#checking-and-fixing-kills)):
it lists them first, look-alike icons together, and when you confirm one, its icon is saved
and the other kills that match it are named too. That is usually one decision per weapon.

From the command line instead (several groups at once; group ids don't change while you name):

```powershell
python run.py name --list                             # sample images: work/groups/overview.png
python run.py name group_02=M250 "group_05=not a kill"
python run.py rename "SCW" "SCW-10"                   # rename a weapon, or merge it into another
```

- Naming saves up to 12 example icons per weapon, so later kills match on their own. Only
  kills you named teach `icons/`, and only clear ones (not faint icons over a bright sky).
- Icons are files in `icons/` named after their weapon: `M4A1.png`, `M4A1 (2).png`, … Icons
  named `M4A1~2.png` (versions up to 0.8.0) are renamed to that form when the tool next uses
  `icons/`.
- A kill is named from `icons/` only when one weapon clearly matches best. Look-alikes
  (similar rifles) that nearly tie, and faint icons, get the best match as a guess with low
  confidence, so the low-confidence review asks you about them.
- When only groups of one or two kills are left, they get a best guess with low confidence.
  They show up in the low-confidence review.
- `assets/weapons.txt` lists Battlefield 6 weapon names, checked against EA's roster and
  update notes. Its `alias = name` lines map short names to them; your clip prefixes
  (`P90`, `B36`, `MP7`, …) are already listed. When most kills in a group come from clips
  named like `M250_Something.mp4`, that name is proposed.
- `not a kill` removes an entry from moments.

### Renaming and merging weapons

*Rename or merge weapons* in the home page's Kills panel (`/weapons/`) lists every weapon with its
icons and kills. *Rename or merge…* takes a new name, or another weapon, to make two spellings of one
weapon one. Before you confirm it shows both weapons' icons side by side, how many kills change (and how
many of them you named by hand), and the recipes and shorts that pick the weapon: those change too.

A [backup](#backups) is made first. *Undo* takes the last rename back, also after closing the tool:
its kills, icons, recipes and shorts have their old name again, and kills you named by hand since stay
as you left them. Not while analysis or a build runs.

A weapon on the tool's own list (`assets/weapons.txt`) can be renamed too, but names written out in the
kill feed are still read as the list has them, and so are icons a later release adds.

Squad wipes, pings, battle royale circle deaths and downed-player eliminations are
already left out.

### Weapon names in the kill feed

Battlefield 6 has a HUD option to show the weapon's name instead of its icon:
"▸ Fluffalufugas [M67] 0HTL". Detection reads the bracketed name with OCR, so these kills
get their weapon in stage 2, without grouping or naming. This is checked line by line:
icon clips, text clips and clips with both work as they are, with nothing to configure.

- The name is matched to `assets/weapons.txt`, aliases included, allowing small OCR
  errors. A name that isn't listed is kept as the game wrote it, with low confidence, so
  the low-confidence review shows it.
- A new weapon is known once you confirm one kill with it: the other kills with that text are
  named right away, and later clips read it like a listed name. There's no need to edit the list
  (an edited list stays yours, so updates no longer add weapons to it).
- A new weapon whose name is close to a listed one (`AK-203`, with `AK-205` listed) is told from an
  OCR error by being read the same at least twice and never as the listed name. It's kept as
  written, for review, where both names are offered. Kills analyzed by an older version may still
  have the listed name: they are corrected when you confirm a kill with that text, or by *Re-detect
  all kills*.
- `kills.csv` keeps what was read in `weapon_text`. It is `?` when a line in a text clip
  couldn't be read (its weapon is `unknown`, for review) and empty for icon lines.
- Text lines never add images to `icons/`.
- Grenades show as `M67` in text mode, where the icon mode has `Grenade`.

### Checking and fixing kills

Kills below 0.7 confidence (stage 5) stay in moments but are flagged. The usual causes are
a guessed weapon, two lookalike icons, or a faded or overlapping feed line. To check them
one by one:

```powershell
python run.py review-kills                    # kills without a weapon name, and low-confidence ones
python run.py review-kills --weapon PW7A2     # every kill labeled PW7A2
python run.py review-kills --clip KORD_       # every kill in matching clips
```

Each kill shows the frame just after it, the enlarged kill-feed line, its icon, and the three
closest saved icons (worked out when the kill is shown, so an icon you confirmed a moment ago
counts). You can also play the moment.

| Key | Action |
|---|---|
| `1`–`3` | pick a suggested weapon (or type any weapon) |
| `Enter` | confirm |
| `N` | not a kill |
| `←`/`→` | move between kills |
| `P` | play |
| `U` | undo the last decision |
| `/` | search the list (`Esc` clears it, `Enter` shows the first match) |

The search box above the list finds kills by clip name, weapon, moment (`penta`) or time
(`0:41`); every word must match. *Not checked* hides kills you have already decided. The
search stays in the page address, so a reload keeps it.

Every decision is saved as a manual correction and moments are rebuilt. A confirmed icon is
added to `icons/` when it would help later matching, and unnamed kills on the list that then
match it are named right away (an open green dot; they stay on the list to look at, and
changing the confirmed kill's weapon unnames them again). For a weapon written in the feed, the kills
with the same text are named instead (see [above](#weapon-names-in-the-kill-feed)). *Check for new clips* on the home page
(or `python run.py`) afterward refreshes previews.

After each decision a note with **Undo** shows for a few seconds (`U` works after it too, until the
next decision or a reload). It puts the kill back exactly as it was and takes back the icon it
saved and the kills that icon (or weapon text) named. Kills you decided by hand since stay as you left them.

From the command line, `python run.py fix <clip> <time> --weapon NAME | --not-a-kill` does
the same. Editing the `weapon` column in `kills.csv` by hand works too, in Excel as well (save it as a CSV,
of any kind): the row becomes `manual=true`. Manual corrections are kept when a clip is re-analyzed.

`python -m bf6.sheet [clip ...] [--low 0.7]` writes contact sheets to `work/sheets/`.

## Starting a short

```powershell
python run.py new friday --from multi-kills --since 18h
python run.py new december --from all --from-date 2026-12-01 --to-date 2026-12-31
python run.py new month --from marauders --since 30d --style vertical-4k    # use another style
python run.py new smgs --from multi-kills --weapon P90 --weapon SCW-10     # only these weapons
```

The home page's *New short* does the same with a form. This creates `shorts/<name>/`
containing:

- `recipe.yaml`: its own copy of the recipe.
- `cutlist.csv`: `order, moment_id, in, out, transition, audio, text`. A cut whose quiet parts are left out has a row
  for each part that stays, with `left out` in a column `quiet` from its second row on. A column `voices` is there once a cut says `remove` or `keep`
  (see [Removing voices](#removing-voices)).
- `skipped.txt`: rejected moment ids.
- `used.txt`: only in a [sequel](#sequels), the moments the shorts before it used.
- `style.yaml`: this short's own changes to its style, once you make any (see [Reviewing](#reviewing)).
- `thumbnail.json`, `upload.json`: the text on its thumbnail and the frame you picked, and the title, description and tags you
  changed, once you do.
- `posted.json`: once you mark it as posted, the date and the link.
- `auto.json`: in an [automatic short](#automatic-shorts), which automation made it, from which session.
- `<name>-thumbnail.jpg`: the thumbnail, once you save it on the review page.
- `<name>.mp4`: written later by `build`.

## Reviewing

```powershell
python run.py review friday
```

This opens the short's page (the home page's *Review* does too). Every change is saved
straight to the short folder. Press `?` on this page, or any other of the tool's, for its keys.

The text at the top says what the short picks ("2+ kills · M4A1", or "All moments"). **Change…**
beside it changes that for this short only, without starting over: kills and streak at least, weapons,
dates, the seconds around the kills and *End the cut just before it* (see [Recipes](#recipes)). It says
how many moments would match before you press *Save*. Your cut list and skipped moments stay as they
are, and so does the built video; the seconds are for the moments you accept from then on.

- **Candidates**: moments that match the recipe and are neither accepted nor skipped.
  Hover a card to preview it, click it to watch with sound, then press Accept or Skip.
  The player that opens shows the moment (size, weapons, date, clip, streak) and where it
  is among the cards shown ("12 / 274"), and has **Accept** (`A`), **Accept streak**,
  **Skip** (`S`), **Previous** (`←`), **Next** (`→` or `N`) and **Close** (`Esc`): Accept
  and Skip go on to the next card and play it, so you can go through the whole list
  without leaving it (Undo works there too).
  After Accept, Skip or Accept streak a note with **Undo** shows for a few seconds (`U` or
  `Ctrl+Z` undo the last one too, until the next change). **Restore N skipped** in the
  header brings every skipped moment back.
  With the keyboard: the arrow keys (or `J`/`K`) move a ring over the cards, `A` accepts,
  `S` skips (the ring stays put, on the next card), `Space` or `Enter` opens the player
  and `Esc` closes it.
  **Sort** changes their order (oldest or newest first, most or fewest kills, least
  confident first, weapon, longest streaks). It starts at the recipe's `order`; a different
  choice is remembered for that short in this browser and doesn't change the recipe.
  The **size** chips (Single … Penta+, each with its count; pick several) and the **Weapon**
  field (any weapon of the moment, part of a name is enough; its list shows the weapons
  there are) narrow the cards shown, "Showing N of M"; **Clear** shows them all again. The
  keys only go over the cards shown, and the filter is remembered like the sort.
  A moment that is already in another short's cut list is dimmed and says "used in friday"
  (with a link to that short), or "posted in friday" once you marked that short as posted; also
  when that short has its whole streak as one cut. You can
  still accept it; **Hide used**, beside the filters, leaves those moments out.
  **All sessions** shows one session's moments only, when there is more than one: a session is
  clips with no gap of 3 hours, as on the *Stats* page.
  The star on a card (`F`, also in the player) marks a moment to find again; **Starred**, beside
  the filters, shows only those. Stars are for all your shorts (`stars.txt`), and stay when you
  accept or skip the moment. Detecting a clip's kills again can give a moment a new id, which
  loses its star.
  A multi-kill that goes on in the next recording has a card for each recording, side by side:
  "11-kill · 1/3". It counts as all of its kills for the recipe, the sort and the size chips.
  **Accept all 11**, on any of them, adds its parts, joined where one recording ends and the
  next begins, except those you skipped. Together they get one title card, one count of kills
  and one line in the suggested title and description.
  A moment that is part of a longer kill streak also has **Accept streak**: it adds all the
  streak's moments, each as its own cut, in order, also those the recipe leaves out (fewer
  kills than `kills_min`, say), but not those already accepted or skipped. Its menu (▾)
  can instead add the whole streak as **one cut**, from the first kill to the last with the
  quiet parts in between, unless the recipe leaves those out (taking the place of any of its
  moments already accepted); its preview is made right then, which takes a few seconds.
  A cut that would start inside the cut before it (same clip, with padding longer than the
  gap between the moments) starts where that one ends instead, joined with a plain cut, so
  nothing is shown twice. With the default padding (3 s + 2 s) moments never overlap: they
  are more than `moment_gap` (8 s) apart.
- **Cut list**: drag items to reorder, or use ▲/▼. Its top shows the number of cuts and the
  short's length (each transition overlaps two cuts), in yellow when it's over 3:00, the
  YouTube Shorts limit. **Play all**, beside it, plays every cut from its In to its Out in
  order, with each cut's audio pick, to watch the short before building it (transitions,
  music, intro and outro are only in the build and the quick draft); Stop, Esc or clicking a cut ends it.
  Click an item to trim it, or go through them with the keyboard: `J` picks the next cut, `K` the one before.
  - Drag the handles at either end of the blue range on the timeline to move In and Out; the
    video shows the frame under the handle while you drag. Or Set In (`I`) and Set Out (`O`)
    at the playhead.
  - ±0.5 s nudges, and Reset back to the default padding.
  - **Leave out quiet parts** takes out what is more than 1 second after a kill and more than
    1.5 seconds before the next one in the cut, where that saves half a second or more. The button
    says how much it saves; the same button puts it back. It stays one cut: one item in the list,
    with its length without those parts and how many are left out, that moves, goes and comes back as
    a whole. The timeline shows them hatched, *Play cut*, *Play all* and *Play from here* go past them, and the kill
    counter stays on. Its transition is at its ends; between the parts are plain cuts.
    To change what is left out: drag the thin handles beside a hatched part, which move where the
    part before it ends and the one after it starts. Click a hatched part to pick it, and `Del` (or
    *Put this one back*) plays that one again; so does dragging it shut. `U` undoes that.
    Trim the cut, and what you set stays; what is quiet between kills that the trim brings in is
    left out too, and what you had already trimmed or split off stays out. To have it done for
    every cut you accept, switch on *Leave out quiet parts* in the [recipe](#recipes).
  - **Split here** (`X`) makes two cuts of one at the playhead, to leave out other seconds: split,
    move on to where it gets interesting again and press `I`. The
    parts ("1 of 2", "2 of 2") are cuts like any other, with their own trims, transition and
    audio, and can be split again; the timeline shows the other parts and what is left out.
    Next to each other they still count as one: one title card, a kill counter that counts on.
  - **Your own text** on a cut ("wait for the grenade") shows at its start, in place of the title
    card there, and also when the short has no title cards. It has the title card's position, size
    and time: set them under *Title cards* in the *Style* tab. The picture beside the recording
    shows it as you type, and the page says so when it's too wide. Each part of a split cut can
    have its own; splitting a cut leaves its text on the first part. No emoji: the build can't
    draw them.
  - **Play from here** (`H`) plays from the playhead on as the short will be: past what is left out,
    and on into the next cuts, like *Play all*. Drag the playhead (by the grip on top, or from
    anywhere on the timeline) to just before what you changed, and press `H`; `H` again stops there.
    Dragged while something plays, it plays on from where you let go.
  - Play cut (`P`) plays this cut alone, from its In. Space plays and pauses the recording as it is (on a button you went to with Tab it presses that
    button); ←/→ step one frame of the recording, Shift+←/→ step one second.
  - Per cut, you can override the transition into it or remove the cut. **Undo** (`U`, in the
    note that shows, until the next change) puts a removed cut back where it was, with its
    trims, transition, audio pick and text.
  - Audio, for a recording with several audio tracks: check the tracks to mix for this cut.
    Solo plays the cut with one track only, Default goes back to `audio_tracks` from
    `config.yaml`, and Play cut plays the chosen mix.
  - **Remove voices** takes your friends out of the cut's sound: see [Removing voices](#removing-voices).

Red marks on the timeline are kills: click one to play from 1 s before it. Click anywhere
else on the timeline to jump there. The gray bar shows the default padding.

**Build** (top right) renders the cut list with a progress bar (see [Building](#building)). *Cancel*
beside it stops that; a video built before stays as it was, and cuts that were finished are used by the next build.
When it's done, the **Video** tab plays the short, with a button to open its folder. After a
later change to the cut list or its style (also on the *Recipes and styles* page) the page says the
video is out of date; *Build again* renders it
again, reusing the cuts that didn't change.
When a build fails, a red bar under the header says why ("Cut 3 (quad · B36A4) couldn't be made:
its recording is cut off at 0:41. Remove that cut to build the rest."), with *Go to cut 3* and *Details*,
what ffmpeg said. It stays until the next build, or until you close it.

**Quick draft**, beside *Build*, makes a small video of the whole short in a fraction of the time (540 pixels on the short side,
so 540 x 960 for vertical), to check the transitions, texts, music, intro and outro before you build. It waits in line like a build; a line
under the header follows it, with *Cancel*. It plays in the **Video** tab, marked *Draft*, which says so when the
cut list or style changed since; with a built video there too, the buttons above it switch between the two. A short has one draft: a new one replaces it.
A draft never counts as the built video, and a build never uses anything of it. It isn't in the short's folder but in
`work/drafts/`, which *Clean up* on the [Disk use](#disk-use) page empties.

**Export**, beside *Build*, is for going on in a video editor. Exports wait in line like builds, and a
line under the header follows them. Two choices:

- **For DaVinci Resolve**: a timeline file, `<name>.xml` in the short's folder. In Resolve, *File >
  Import > Timeline* opens it: your cuts in order and trimmed, linked to the original recordings, with
  a marker at each kill. Every audio track is there; those a cut doesn't use are switched off (select
  the clip and press D to switch one on). The timeline has the recordings' size and frame rate. Keep
  the recordings where they are, or Resolve asks where they went. A cut without its quiet parts is several clips there.
- **One video per cut**: the recording's full picture with your trims and every audio track, in the
  folder `cuts` inside the short's, named like `01 triple M4A1.mp4`. The number is the cut's place in
  the cut list. Exporting again replaces them, and takes away those of cuts that are gone.

Neither has texts, transitions, music or the style's framing. A cut whose recording is missing is left
out, and the page says so.

**Upload help**, on the Video tab beside the short, suggests what to type into YouTube: a
title (the biggest moment, or the multi-kills and weapons, within YouTube's 100 characters), a
description (a line per cut, total kills, when it was recorded, `#Shorts` and the weapons as
hashtags) and tags (within 500 characters), each with a *Copy* button and a counter that turns
red past YouTube's limit. They follow the cuts of the built video: a triple trimmed to two kills is
called a double. What you change is kept with
the short (`upload.json` in its folder), also after a new build, until *Reset to default* (there once you
changed something) brings the suggestions back; what you left alone follows the new video. Below them is
the thumbnail, and *Open YouTube Studio* to upload. The tool doesn't upload for you.

**Title ideas**: the dice beside the title has an AI model write one that is meant to be clicked on, from what happens in the short: its
kills and seconds, the weapons, what you called the short and the recordings, texts on the cuts and its subtitles. Press it
again for another one; **‹** goes back, also to a title you had written yourself. It runs on your PC and sends nothing anywhere.
The first press offers the one-time download (6.5 GB: Google's Gemma 4 12B, Apache 2.0, and llama.cpp, which runs it). From then on a built
short without a title of your own gets one when you open its Video tab. With a graphics card of 8 GB or more a dozen
titles take about 6 to 10 seconds, on the processor alone about half a minute; the dice first goes through those it has. While
the game runs it leaves the graphics card alone.

New titles go by the tone of those you uploaded from here or wrote yourself. *Titles you posted before…* under the title takes older ones, one a line
(`titles.txt`). A title with a number or weapon that isn't in the short is thrown away, but read what you post: a joke can still
be off. The dice and **‹** are on [the phone](#on-your-phone) too, once the model has been downloaded here.

**Thumbnail**: the biggest moment's last kill in the built video, with text over it. For another frame, drag along
the strip under it, where red marks are the kills; ◀ and ▶ (or the arrow keys) move a little at a time, and *Suggested
frame* goes back. The frame you pick stays the same one after a new build, also when you move or trim cuts; if its
part is cut out, the thumbnail is the suggested one again. An intro and outro aren't on the strip. The text
starts as the short's name; change it (Enter starts a new line, long lines wrap), or empty it
for no text. Pick its font (*More fonts from this PC…*, at the end of the list, adds the ones
installed on your PC, in Edge and Chrome, after the browser asks once), size, color, background color and opacity (all the way left: no
background), and position: top, middle or bottom. *Save thumbnail* puts what you see in the
short's folder, next to its video, as `<name>-thumbnail.jpg` (over the one you saved before; *Show it* opens the folder): a
JPEG in the size YouTube recommends: 2160 x 3840 for a Short, 3840 x 2160 for a video on its side (a square one
stays square). It's enlarged to that when the video is smaller, so it's no sharper than the video. The text, look and frame are kept with the short (`thumbnail.json` in its
folder), and a new short starts with the look you used last on the PC. The text is only on the thumbnail,
not in the video.

**Style**, beside *Build*, changes the style the short builds with (another resolution, or a
style of your own), at any time after the short was made. It's written to the short's
`recipe.yaml`; the page then says the video is out of date until you build again.

**Customize**, beside it (or the *Style* tab over the cut list), changes that style for this
short only: framing, size, punch-in on kills, title cards, kill counter, watermark, transitions, music and the
rest, with the same form as the *Recipes and styles* page.

- Beside the recording, the cut editor shows the cut in the short's style, live: framing, punch-in,
  title card, kill counter and watermark change as you edit, also while it plays. Editing the
  punch-in, a title card or the kill counter while paused jumps to where it shows; ◀ ▶ go to another cut. Transitions,
  sound settings, intro and outro are only in the build and the quick draft.
- Changes are saved as you make them. Changed settings are blue, with ↺ to go back to the
  style's; *Reset all* drops every change (*Undo* brings them back).
- *Save as new style…* makes the result a style in `styles/` for other shorts too, and this
  short uses it.

Only the changed settings are written, to the short's `style.yaml`; the style itself and other
shorts stay as they are. The rest keeps following the style, and picking another style keeps the
changes on top of it.

### Subtitles

What you and your friends say, as text on the video: your microphone in one color, the voice chat in another. It's made on
your PC, and no sound or text leaves it. It needs a recording with your voice or the voice chat on an audio track of its
own (OBS can do that; see [Audio tracks](#audio-tracks)).

1. In the **Subtitles** tab over the cut list, press **Enable subtitles**, once. That downloads the speech model
   [Parakeet Ultra](https://huggingface.co/moondream/parakeet-ultra) by Moondream (CC BY 4.0) and
   [the program](https://github.com/handy-computer/transcribe.cpp) that runs it, 724 MB together, to `work/speech/`. *Disk use*
   can delete them again; the subtitles you have stay.
2. **Make for this cut**, or for all of them. That takes a second or two per cut with a graphics card. Without one, or while
   the game runs, the processor does it, more slowly. It knows 25 European languages, and expects the names of weapons.
3. Correct what's wrong: names and shouting often are. The lines are in the list, and as blocks under the cut's timeline.
   - Click a line to go to it, and change its text or its times (arrow up and down: 0.1 s). *Start here* and *End here* take
     the time of the playhead, *Play* plays just that line.
   - Drag a block to move it, or its ends to make it longer or shorter.
   - The colored dot gives a line to the other voice, × removes it (*Undo* brings it back), *Add line* adds one of your own.

**Font, colors, position…** goes to the style's *Subtitles*: text size, font, and for each of the two voices the track (picked from
those your recordings have), color and place, live in the preview. Making subtitles switches them on for this short. Switched on in a style (*Recipes and
styles*), they are also made for each new cut when a short is built, those of [automatic shorts](#automatic-shorts) too.

- **Wrong track?** Some recorders give their tracks the wrong names, so that "Discord" is really the game. Then pick the right track
  for the voice in the *Subtitles* tab (*Solo* under the timeline plays one track). All recordings with the same track names use it from then on.
- What you correct stays, also after another build. Only *Make again* replaces it, and asks first. The lines belong to the
  recording: trimming or splitting a cut doesn't move them.
- Everyone in a voice chat is on one track, so they share a color. A song in the voice chat gives lines too.
- What your friends say ends up as text in a public video: make sure they're fine with that.

### Sequels

A recipe often matches many more moments than fit in one short. **Sequel**, on a built short's
home page card (*Make a sequel*, in its **⋯** menu) and under the video on its review page, starts another short from the rest: the
same recipe (time range and weapons too) and the style the short has now, with an empty cut
list. The short's own *Customize* changes stay with it: the sequel starts from the plain style (one
started on the phone keeps them).
It's named after the short (`friday 2`, then `friday 3`; *Rename…* changes it).

Moments in the first short's cut list are not offered again, nor are those of the shorts before
it when it is a sequel itself. What you skipped stays skipped; *Restore N skipped* brings it
back. The list of used moments is made when you press Sequel: changing the first short later
doesn't change the sequel, and two sequels of the same short start from the same moments, so
press it on the latest one to keep going.

### Audio tracks

Recorders such as OBS can save several audio tracks per recording, one per source (for
example Full Mix, Battlefield, Discord, Mic). Tick the default ones on the home page: *Change…* in its
Clips panel, under *Default sound* (there once a recording with several tracks is analyzed). Or write them in
`config.yaml` by the names the recorder gave them, or by number for unnamed tracks (1 = first):

```yaml
audio_tracks: [Battlefield, Mic]
```

Names keep working if the recorder numbers the tracks differently between recordings. A
name a recording doesn't have is skipped; if none match, the first track is used, which is
also the default when `audio_tracks` isn't set. Previews use this default too. The picked
tracks are mixed at their own levels before the short's loudness is set. A per-cut pick on
the review page is saved in the cut list's `audio` column (`Battlefield+Discord`, empty for
the default), with the number of a track whose name has a `+` in it or that another track has too.

### Removing voices

Some recorders mix Discord with the game on one audio track (NVIDIA's Instant Replay does). **Remove voices**, under a cut on the review
page, takes the voices out again. For every cut that doesn't say otherwise: *Remove voices from every cut* on the home page,
under *Change…* in the Clips panel (`remove_voices: true` in `config.yaml`).

- The first time it downloads 101 MB, once, to `work/voices/`: the speech part of the model
  [Bandit v2](https://github.com/kwatcharasupat/bandit-v2) by Karn N. Watcharasupat, Chih-Wei Wu and Iroro Orife (CC BY-SA 4.0,
  [as converted](https://huggingface.co/gagni/bandit-v2-speech-onnx)) and [ONNX Runtime](https://onnxruntime.ai), which runs it. It runs on your PC, and
  no sound leaves it. *Disk use* can delete the download again.
- It can't tell your friends from the game's own voices: soldiers' shouts and the announcer go too. The rest of the game stays as it was. A trace of
  a voice can be left where the game is quiet.
- What you hear on the review page is what the build uses. It takes some seconds per cut with a graphics card (about 2 GB of its memory), and minutes for a long one
  without, or while the game runs. That's once per moment: trimming a cut needs nothing new.
- Your own microphone goes too, if its track is one of the cut's. With Discord on a track of its own, untick that track instead: that takes nothing from the game.
- An export for an editor has the recordings' own sound, with the voices.

## Recipes

Included (all use the `vertical-1080p` style):

- `all`: every moment, oldest first.
- `multi-kills`: moments with 2 or more kills close together, oldest first.
- `kill-streaks`: every moment of a life with 2 or more kills, oldest first.
- `marauders`: multi-kills of 5 or more, biggest first.
- `kill-streaks-10`: every moment of a life with 10 or more kills, longest streaks first.

For example, `python run.py new week --from marauders --since 7d`.

`recipes/*.yaml` are reusable selection templates. Make and change them on the home page's
*Recipes and styles* page, or edit the files:

```yaml
recorded: {since: 18h}          # or {from: 2026-12-01T18:00, to: 2026-12-02} (a day as "to": all of it)
kills_min: 3                    # kills in the moment (the multi-kill)
streak_min: 0                   # kills in the same life (the kill streak); 0 = any
weapons: any                    # or [P90, M250]
confidence_min: 0
order: kills_desc               # chronological | newest | kills_desc | kills_asc | confidence | weapon | streak_desc
padding: {before: 3, after: 2}
end_before_death: false         # true: a cut ends just before I die, when that is in those seconds
leave_out_quiet: false          # true: cuts leave out what is over 1 s after a kill and over 1.5 s before the next
style: vertical-1080p
```

`kills_min` and `streak_min` work together: `kills_min: 3` with `streak_min: 8` picks the
triples (or more) from lives with 8 or more kills. `streak_min` alone picks every moment of
those lives, singles included, so a long streak can be cut together without the quiet parts.
`order: streak_desc` puts the longest streaks first and keeps each streak's moments together,
in order. Moments of clips not yet searched for spawns have no streak and don't match a
`streak_min`.

With `end_before_death: true` (*End the cut just before it* in the form), a cut whose moment you die right after ends 0.2 seconds before that
death instead of `after` seconds after the last kill, but always shows at least half a second after
that kill. It is about the cuts you accept (and *Reset*), not about ones already in a cut list.
Deaths come from the kill feed (`deaths.csv`).

With `leave_out_quiet: true` (*Leave out quiet parts* in the form), every cut you accept from then on, on the PC or
the phone, and every cut of an [automatic short](#automatic-shorts), comes without the quiet seconds between its kills, as with
the button in the [cut editor](#reviewing), which also puts them back. Cuts already in a cut list don't change.

A short keeps its own copy of the recipe it was made from (`recipe.yaml` in its folder), so
changing a recipe changes only the shorts you make after. To change what a short picks, use *Change…*
on its page.

## Styles

`styles/*.yaml` control how a short looks and sounds. Three come with the project, all
vertical at 60 fps with hard cuts, center-cropped, and nothing added on top of the game:

- `vertical-1080p`: 1080×1920 (the default).
- `vertical-2k`: 1440×2560.
- `vertical-4k`: 2160×3840.

A punch-in on kills, title cards, a kill counter, a watermark, transitions or music: make a style of your own on
the *Recipes and styles* page, starting from one of these. Shorts made with the styles of
earlier versions (`shorts`, `shorts-plain`, `montage`, `clean`) build with `vertical-1080p`
once an update has removed them; one of those you edited is kept and still used.

Settings:

- **output**: resolution, fps, x264 crf/preset, and `framing`. Framing controls how 16:9
  gameplay fills a frame of another shape:
  - `crop`: center crop that fills the frame; the corners of the HUD are cut off. This is
    the Shorts default.
  - `blur`: the whole frame, centered over a blurred, zoomed copy of itself.
  - `crop-feed`: center crop with the kill feed pasted back in near the top
    (`feed_width`, `feed_top`).
  - `crop-medals`: center crop with the game's medals (Triple Kill, Quad Kill, Marauder and the
    rest, with the skulls, points and victim under them) pasted in near the top (`medals_width`,
    `medals_top`). The game shows them left of the middle, where a center crop cuts through their
    names. They're there for about 3.5 s after each kill, with several medals one after another:
    to see them all, let a cut run on that long after its last kill (a recipe's `padding`, or *Out*
    on the review page).
  - `fit`: the whole frame with black bars.
- **transition**: any ffmpeg xfade type (`fade`, `wipeleft`, `slideup`, `circleopen`, …)
  with a duration, or `cut`.
- **punch_in**: a quick zoom at every kill (`zoom: 12` is 12% closer) that eases back within
  `duration` seconds. Off unless you turn it on; texts on top don't zoom.
- **intro / outro**: optional clips added at the start and end.
- **title_cards**: text using `{label}`, `{kills}` and `{weapons}`, plus position, size,
  duration and `margin` (a number or `{x, y}`, in pixels at 1080p). On a vertical short,
  keep text clear of the YouTube overlay (top bar, and caption and channel at the bottom).
  A cut's own text, typed on the review page, uses these settings too, also with `enabled: false`.
- **overlays**: `kill_counter` (`mode: cut` counts within each cut, `mode: short` keeps
  counting across the whole short), and a `watermark`: a text, or a `picture` in its place (a PNG,
  JPG, WebP or BMP file; transparent parts stay transparent) that is `picture_size` pixels high at 1080p.
- **font** and **color**, for the title cards, the kill counter and a text watermark each: `Standard`
  (Segoe UI Bold) or one of the thumbnail's fonts (Roboto, Open Sans, Montserrat, Oswald, Anton, Bebas
  Neue, Bangers), and a color like `'#ffd54a'` (with the quotes). Those fonts have the Latin letters
  of Western Europe; a text with other characters (Привет, Łódź) is drawn in the standard font.
- **audio**: `game_volume`; an optional `music` track, which lowers the game audio to
  `duck` while it plays; and `loudnorm` to `target_lufs`.

The *Recipes and styles* page edits all of these with a form and sketches where the title
card, kill counter and watermark land. Saving a style changes every short that uses it the
next time it's built; the page lists them. A style in use can't be deleted. A file saved
there gets every setting written out with a comment on what it does; settings it doesn't
know are kept.

## Building

```powershell
python run.py build friday
```

Renders `shorts/friday/friday.mp4` (the review page's *Build* button does the same):

1. Each cut is rendered once to `work/cuts/` with its overlays and its audio tracks (see
   [Audio tracks](#audio-tracks)). Unchanged cuts are reused.
2. Cuts are joined by stream copy if every transition is a hard cut. Otherwise they are
   joined with xfade a few at a time, and the intro/outro are added.
3. Music is mixed in and loudness is normalized.

You get a warning if a transition is longer than the lead-in before the incoming cut's first kill.
For vertical output you also get a warning if the short runs over 3 minutes, YouTube's limit
for a Short.

Audio is normalized to −14 LUFS, the level YouTube (Shorts included) plays everything at:
louder uploads are only turned down, and quieter ones are left quiet. The mix is measured,
given one gain and peak-limited, then encoded, and the encoded audio is measured again (AAC
encoding adds peaks of its own). Gain and limiter are adjusted until the encoded audio is
within 0.3 LU of the target with true peaks at or below −1 dBTP, YouTube's recommended
maximum. Very dynamic game audio can end slightly under −14 LUFS to keep peaks there; the
build says so.

### Building with the graphics card

The processor makes the video, unless you tick *Build shorts with the graphics card* under *Recipes and styles* on the
home page (`build_on_card: true` in `config.yaml`). The tool then tries the encoder of your NVIDIA, Intel or AMD card, and
says so when there is none that beats the processor. On a PC with an RTX 5070 Ti and a Ryzen 7 9800X3D, a 4K short of 35 s
took 19 s instead of 87 s.

- The picture is about as good (a style's `crf` counts for both), but the files are bigger: 5 to 25 % at 1080p, about half in 4K.
  A style's `preset` is only for the processor.
- The processor still does it while the game runs, for quick drafts, and when the card fails.
- Cuts that were rendered before are used as they are, whichever made them. After you take the tick away, the
  processor renders the card's cuts again at the next build.

## Disk use

```powershell
python run.py disk            # what work/ and the short videos take
python run.py disk --clean    # delete what nothing needs any more
```

The *Disk use* page (`/disk/`) shows the same and has the buttons.
The speech model for [subtitles](#subtitles) and the language model for title ideas and what [removes voices](#removing-voices) are there too, each with a button to delete it. Most of `work/` is caches the tool makes again when they're needed: moment previews,
rendered cuts, quick drafts, audio mixes, upload thumbnails and kill images. *Clean up* deletes the files
of these that nothing uses now:

- previews of moments that no longer exist, of whole streaks no cut list holds, and of
  moments of missing clips that no cut list holds (made again if the clip comes back);
- rendered cuts no short's cut list uses as it is now (old trims, old styles, deleted
  shorts); a short going back to an old version renders them again;
- quick drafts and their cuts, all of them (a new one is soon made);
- audio mixes of moments in no cut list, upload thumbnails of deleted shorts, what an
  unfinished build left, and kill images of clips with no kills.

What a short that still exists needs and can't be made again is always kept: when a clip is
missing, the previews and rendered cuts of its moments in cut lists are the only copy, and
*Build* uses the rendered cut in place of the clip. While a short can't be read or built (a
typing mistake in its recipe or style, for example), nobody can tell which rendered cuts are
its own, so all that no other short uses are kept too; the page names the short and what's
wrong. The same goes for a short whose last build had a cut of a missing clip in another
style or length than it has now. Backups, name templates and everything
else in `work/` are never deleted. The page refuses to clean up while analysis or a build
runs.

A short's built video can be deleted on its own (*Delete video*) while the short can be built
again: every cut's clip is there or its cut is rendered. The short stays, and its page builds
the video again when you want it, for example after uploading one you won't change.

### Recordings you're done with

The page also says what your recordings take, and lists those that can go: the ones without kills, and the
ones whose moments are all in a short you marked as posted, or skipped in a short. Nothing is ticked for
you. *Watch* plays one (or shows it in its folder, when the browser can't play it), and *Move to the
Recycle Bin…* asks first.

Never listed: a recording with a starred moment, with kills still to name or check, with a moment that is
still to pick, or that a short which isn't posted has in its cut list; one that isn't fully analyzed, can't
be read, is still being written, or is used by a style (as an intro, say). While a short that isn't posted
can't be read, nothing is listed. Everything is checked again when you move them, and not while analysis or
a build runs.

They only go to the Recycle Bin. Windows deletes a file for good, without asking, on a network drive or USB
stick, when it's bigger than the bin can hold, or when the bin is switched off. The page refuses those and says why,
and so it does when the bin hasn't enough room left: Windows would then delete the oldest things in it. The
space is free once you empty the bin.

Kills, stats, corrections, stars and shorts stay. A posted short may not build again without its
recordings, for example in another style. A recording you put back from the Recycle Bin is the same clip
again, with everything it had.

## Backups

What you did by hand (weapon names, icons, stars, cut lists, posted marks, recipes, styles, automations, `config.yaml`) is
copied to `work/backup-<date>-<time>/` before an analysis that finds or redoes kills, before a weapon is
renamed, and otherwise by the first analysis of a day, unless nothing changed since the last copy. The
last 10 are kept (about 2 MB each, mostly icons); folders you made yourself in `work/` are never touched.

*Your corrections* on the *Disk use* page lists them. *Go back to this…* puts the weapon names, icons,
stars, shorts and settings of then back, for example after a mistake with *Re-detect all kills* or an
edit that broke `kills.csv`. Clips analyzed since keep their kills, shorts made since stay, and
a short you deleted comes back without its video. How everything was before is backed up first,
so going back can be undone the same way. Not while analysis or a build runs.

## Files

| File | What |
|---|---|
| `clips.json` | Each clip by fingerprint: path, source, duration, resolution, fps, `recorded_at`, finished stages |
| `kills.csv` | One row per kill: `clip, timestamp, recorded_at, weapon, method, confidence, manual, victim, detect_conf, weapon_text` |
| `deaths.csv` | One row per death: `clip, timestamp, recorded_at, respawn, detect_conf`; `respawn` is when you spawned after it, empty when you were revived (or the clip ended first) |
| `moments.csv` | Rebuilt every run; never holds review decisions. `streak`: kills in the moment's life; `streak_id`: that life (the id of its first moment). `multi`, `multi_id`, `multi_part`, `multi_at`: of a multi-kill that goes on in the next recording, all its kills, the id of its first moment, which part this is ("2/3") and how many seconds after the first kill it starts |
| `stars.txt` | The moments you starred, by id, one a line |
| `titles.txt` | Titles you posted before, one a line: new title ideas go by their tone |
| `automations.json` | Your [automations](#automatic-shorts), in the order they run; not there while you have only the examples |
| `voice-tracks.json` | The tracks you picked for [subtitles](#subtitles), for each set of track names |
| `icons/` | Named weapon icon templates (`<weapon>.png`, variants `<weapon> (2).png`) |
| `work/` | Crops, snapshots, previews, cut cache (see [Disk use](#disk-use)), name templates, [backups](#backups) |
| `shorts/<name>/` | A short: `recipe.yaml`, `cutlist.csv`, `skipped.txt`, `used.txt` (a sequel), `subtitles.json` (what is said, with your corrections), `thumbnail.json` and `upload.json` (your texts for YouTube), `titles.json` (title ideas), `posted.json` (once marked as posted), the built `<name>.mp4` and its `timeline.json` (where each cut starts in it, and what it was made from); `<name>-thumbnail.jpg` once you save the thumbnail; once exported, `<name>.xml`, `cuts/` and `export.json` (what was exported last) |

`victim` is read by OCR on a best-effort basis and is often garbled on bright backgrounds.

## Your name in the kill feed

Detection looks for an image of "▸ <player_name>" in the kill feed. The image is matched
by the shape of the text, not its color. That matters because until about mid-2026 the
game drew your own name bright green, like a squadmate's, and now draws it near-white. Green
and blue lines count as squadmates' or teammates' only when they lack the "▸" marker, which
only your own name gets. The first time detection runs for a name, it builds the image from
your own clips, once for each video height (1080p, 720p, ...):

1. It samples the kill feed of up to 12 clips once a second and finds the "▸" marker, which
   the game draws only next to your own name.
2. It reads the text after the marker and keeps it if it matches `player_name`.
3. It combines the matches (24 at most, 8 at least) into one image in `work/names/`.

This takes about 10 seconds per video height. Check the result in
`work/names/<name>_<height>_check.png`: the combined image comes first, then the kill-feed
crops it was built from. Every crop should show your name.

```powershell
python run.py find-name              # build now, without running detection
python run.py find-name --rebuild    # build again, e.g. after adding more clips
```

If your name isn't found, press *Change…* in the home page's Clips panel and *Find it in my clips*, or
check `player_name` is spelled as the kill feed shows it (capital
letters don't matter), and that the clips include some of your kills. A height with too few
matches uses the image from the nearest other height, scaled. The images are yours and stay
in `work/names/`; only the "▸" marker images in `assets/` ship with the project.

## Development

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt   # pytest and Playwright
.venv\Scripts\python -m pytest -n 4 --dist worksteal          # all tests, four at a time
.venv\Scripts\python -m pytest -n 4 --dist worksteal -m "not browser and not media" # unit tests only
```

- Tests never touch your data: they set `BF6_ROOT` (the folder the tool keeps its data in) to
  an empty temporary folder and make what they need with [dev/synthetic.py](dev/synthetic.py),
  a small library of test-pattern clips with named audio tracks.
- `browser` tests drive the pages in Microsoft Edge with Playwright, `media` tests make
  and measure video with ffmpeg (e.g. the shorts' loudness and true peaks).
- [Tests](.github/workflows/tests.yml) run on every push to `main` and pull request, on four computers that each take a
  quarter (`--shard 1/4`). A test that fails gets one more try there: if it passes then, the run is green with a warning.
  A commit that already passed on its branch isn't tested again on `main`.

### Detection regression check

```powershell
.venv\Scripts\python dev\eval_detection.py     # about a minute; downloads ~140 MB of clips once
```

It runs detection on 24 real recordings (both players' HUD styles, 720p and 1080p) and
compares the kills with [tests/eval/expected.csv](tests/eval/expected.csv): 176 kill-feed
lines, most checked by hand in the video. The recordings would be 25 GB; detection only reads
the kill-feed corner 3 times a second, so the clips are "feed-only" copies with everything
else blacked out, 2-9 MB each, published as the pre-release
[eval-data-v1](https://github.com/rats3g/bf6-shorts/releases/tag/eval-data-v1). It reports
missed kills, extra lines and changed weapons; `--update` accepts results checked in the
video. [dev/make_eval_data.py](dev/make_eval_data.py) builds the clips from the originals;
[tests/eval/clips.csv](tests/eval/clips.csv) says why each is in the set. It runs on every
push too.

### Trying the phone page

`dev/phone_here.py` starts the home page with phone access that stays on this PC (127.0.0.1), for the tests
and for a browser window made as small as a phone. Set `BF6_ROOT` to a sandbox first.

### Trying the review page

To try the review page (and the home page around it) by hand without touching your shorts:

```powershell
.venv\Scripts\python dev\demo_review.py              # synthetic clips (works anywhere)
.venv\Scripts\python dev\demo_review.py --library    # a copy of your analyzed library
.venv\Scripts\python dev\demo_review.py --clips D:\Clips\Some --player NAME   # analyze clips from scratch
```

The sandbox is kept in `build/demo/<mode>/`; build its short with
`$env:BF6_ROOT = "build\demo\<mode>"; .venv\Scripts\python run.py build demo`.

## Building the Windows release

`packaging/build.ps1` (PowerShell 7) builds `bf6-shorts.exe` with PyInstaller and bundles pinned,
SHA-256-checked builds of ffmpeg and Tesseract in `tools/`:

```powershell
pwsh packaging/build.ps1            # -> build/dist/bf6-shorts/ and build/bf6-shorts-dev-win64.zip
```

The [Windows release](.github/workflows/windows-release.yml) workflow runs the same script on
GitHub. Pushing a tag publishes a release with the zip attached:

```powershell
git tag v0.1.0
git push origin v0.1.0
```

The workflow runs the unit tests first and, after building,
[packaging/test_update_exe.py](packaging/test_update_exe.py): the built exe updates itself to a
newer test release (keeping data and edits, swapping program folders, putting everything back
when the swap fails). Then every published release since v0.3.0 updates itself to the build, from a
terminal and with the *Update* button in Edge, each on a machine of its own
([packaging/test_published_update.py](packaging/test_published_update.py)). Nothing is published unless both pass.
The *Published update* workflow (Actions tab) does the same with the newest published release, for when an
update seems broken. Running the workflow by hand
(Actions tab) builds without releasing; the result is a workflow artifact.

`bf6-shorts update` installs the newest release (GitHub's *latest*, so not drafts or
pre-releases): it checks the zip's SHA-256 against the one GitHub lists for it, and uses
`_internal/bf6-release.json` to know what to replace. The build writes it: the version, the SHA-256
of each shipped icon, recipe, style and asset (so only files the user hasn't changed are updated),
and the program items, every other top-level item (`bf6-shorts.exe`, `_internal/`, `tools/`),
which are swapped as a whole. The new release's list says what to install and the installed
one's what to retire, so a release can add or drop top-level folders. The zip's name must end in `-win64.zip`
and its tag must look like `v1.2.3`. To try an update locally, point `BF6_UPDATE_API` at your own
copy of the release JSON (`tag_name`, `html_url`, `assets[].name/size/digest/browser_download_url`). Licenses of the bundled software are in
[packaging/THIRD-PARTY-LICENSES.md](packaging/THIRD-PARTY-LICENSES.md).

## License and disclaimer

The code is under the [MIT License](LICENSE).

bf6-shorts is an unofficial fan tool. It is not affiliated with, endorsed by or sponsored by
Electronic Arts Inc. or DICE. Battlefield and Battlefield 6 are trademarks of Electronic Arts
Inc. The weapon icons in `icons/` and the kill-feed images in `assets/` are captured from the
game and belong to Electronic Arts; the MIT License covers only this project's own code and
documentation.
