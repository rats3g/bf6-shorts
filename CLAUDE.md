# bf6-shorts

Finds a player's kills in Battlefield 6 clips (kill-feed template matching, OCR), names the
weapons, groups kills into moments and builds YouTube Shorts from moments picked on a local
review page. Python 3.12, ffmpeg, Tesseract. Shipped as a Windows exe (PyInstaller) that
updates itself from GitHub Releases. README.md documents the tool for users.

## Working here

- Planned and declined features: ROADMAP.md (keep it current when something is done or decided).

- Python: always the `.venv` in this folder (`.venv\Scripts\python`). Dev packages:
  `.venv\Scripts\python -m pip install -r requirements-dev.txt`.
- Commits: conventional commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`), one topic each.
- Ask before pushing, tagging or releasing. Releases: the `release` skill.
- The owner wants to be involved as little as possible: decide what has a sensible default,
  then report what you decided.
- The owner's real data lives next to run.py: `config.yaml`, `voice-tracks.json`, `kills.csv` (with hand
  corrections, manual=true), `moments.csv`, `stars.txt`, `titles.txt`, `automations.json`, `clips.json`, `work/`, `shorts/`. Don't
  overwrite it to test something. Use a sandbox (below), or back up first
  (`work/backup-<date>/`) when the real data must change, e.g. re-running detection.
- Clips: the owner's in their configured `clip_sources`; another player's
  (Fluffalufugas: swaying HUD, weapon names as text, name drawn green before mid-2026) in
  `C:\Users\rats3\Videos\Fluffalufugas`.

## Commands

```powershell
.venv\Scripts\python run.py home                  # home page: analyzes on start; serves every page
.venv\Scripts\python run.py                       # analyze (stages 1-6, resumable)
.venv\Scripts\python -m pytest -n 4 --dist worksteal   # all tests, in parallel; without -n: one by one
.venv\Scripts\python -m pytest -n 4 --dist worksteal -m "not browser and not media"   # unit tests only (about a minute)
.venv\Scripts\python dev\demo_review.py           # review page on synthetic clips (demo-review skill)
.venv\Scripts\python dev\phone_here.py          # home page whose phone page stays on this PC (BF6_ROOT=<sandbox>)
.venv\Scripts\python dev\fake_google.py          # a stand-in for Google, to try uploading: says which BF6_GOOGLE to set
.venv\Scripts\python dev\record_demo.py --list     # captioned videos of a feature (record-demo skill)
.venv\Scripts\python dev\explore.py prove tests/test_x.py::test_y   # fails without the uncommitted fix, passes with it? (explore skill)
.venv\Scripts\python dev\eval_detection.py        # detection on 24 regression clips (eval-detection skill)
.venv\Scripts\python dev\eval_weapons.py          # weapon naming on kills with a known weapon (tests/eval/weapons)
.venv\Scripts\python dev\eval_names.py            # the name the first-run setup suggests, on the regression clips
.venv\Scripts\python dev\resolve_test.py          # a zip to check the DaVinci Resolve export by hand, in Resolve
pwsh packaging/build.ps1                          # Windows build -> build/dist/bf6-shorts
.venv\Scripts\python packaging\test_update_exe.py build\dist\bf6-shorts   # the built exe updating itself
```

Updating the published releases can be tried without a Windows PC: the *Published update* workflow
(packaging/test_published_update.py; it also runs on a push that changes that script).

## In the cloud (Linux)

When not on the owner's PC (Claude Code on the web, or a Claude chat), this replaces the
Windows paths and Edge above and below:

- Python: `/opt/bf6-venv/bin/python`, made by the cloud environment's setup script (kept in
  the environment's settings, not here). If it's missing, make it with Python 3.12 and
  `requirements-dev.txt`. Don't commit a `.venv` link.
- Tests: `/opt/bf6-venv/bin/python -m pytest -n 4 --dist worksteal --browser-channel chrome` (~2 min;
  no Edge here; Playwright's own Chromium can't play H.264). If `-n` is unknown, the environment is
  older than pytest-xdist: `uv pip install --python /opt/bf6-venv/bin/python -r requirements-dev.txt`.
- No test should fail here; Windows-only ones are skipped. The setup script installs ffmpeg 9.1
  (as the Windows app ships): Ubuntu's 6.1 drops audio track titles, which fails three tests.
- The owner may be on a phone: show UI changes as screenshots or a short recording of the demo
  (the record-demo skill; or dev/demo_review.py driven with Playwright
  in Chrome), and send built shorts as files.
- Work on a branch and push it (no need to ask for that). The owner doesn't use pull requests.
- When the tests pass here, run the Tests workflow on the branch (`workflow_dispatch`: everything
  on Windows). If it can't be started from the session, ask the owner to run it.
- Once that is green, ask the owner to approve the merge into `main`, with a short summary of
  what changed. Never merge into or push to `main` without their yes.

## Sandboxes and tests

- `BF6_ROOT=<folder>` points the tool at another folder for all its data (bf6/util.py).
  tests/conftest.py sets it to an empty temp folder before bf6 is imported.
- `dev/synthetic.py` makes a small library from test-pattern clips with named audio tracks
  (kills written directly; moments, previews and a short made by the tool). Used by the
  browser tests and the synthetic demo.
- `dev/synthetic.py feed_clip` draws a kill feed on a video, for testing detection from start to end
  (tests/test_detect_feed.py). It says nothing of how well the game's own feed is read: that's dev/eval_detection.py.
- Browser tests (tests/test_review_page.py) use Playwright with the installed Microsoft
  Edge (`--browser-channel msedge` in pytest.ini): Playwright's Chromium can't play H.264.
- Tests run in parallel, each process with its own `BF6_ROOT`: use free ports and `tmp_path`, never a
  fixed port or a file in the repo. Poll for a file the tool saves with conftest's `wait_until`.
  Answer late with conftest's `late`, not with `page.unroute`, which breaks an answer on its way; delete files with its `delete`.
  .github/actions/setup installs what CI needs; its ffmpeg is the one packaging/build.ps1 pins:
  update both together.
- `dev/explore.py` (the explore skill, which the owner runs to look for bugs and ideas): test copies of the tool for
  scripts, in a folder with an awkward name; proof that a test fails without its fix; now/proposed pictures.
- Add a test with every fix or feature. CI (.github/workflows/tests.yml) runs everything on a
  push to `main`, unless that same commit already passed on its branch: so merge by fast-forward when you can. It splits
  the tests over four computers (`--shard`, conftest.py) and tries a failed one once more. "Failed the first time" is a warning on
  the run's page: look at it, as it can be a real bug that only shows on a busy PC. The release workflow also runs the unit
  tests and the exe update test.
- A check on a page waits 15 s (conftest.py): don't give one a shorter time. Take a place on the page (`bounding_box`) with `wait_until`:
  there is none while the page draws itself again.

## Things that bite

- The updater (bf6/update.py) that runs is the installed release's, so a release can't fix
  its own updater. Change it carefully and keep packaging/test_update_exe.py passing. After
  it swaps the program files, the old process must not import anything (PyInstaller reads
  modules from the exe): import what you need up front. The page that is open then is the old release's
  too: `home.reload_old_page` makes it load again. Keep that, and what those pages read of `api/home`.
- One server (bf6/home.py) serves the home page, `/short/<name>/` (review.html), `/kills/`
  (kills.html), `/presets/` (presets.html, recipes and styles), `/weapons/` (weapons.html, bf6/rename.py), `/auto/` (auto.html, bf6/auto.py) and `/disk/` (disk.html, bf6/disk.py); `review` and `review-kills` start it at their page. Page JS uses relative
  `api/...` paths. Analysis and builds run in its threads: data writes that read-modify-write
  kills.csv, moments.csv or clips.json hold `util.DATA_LOCK`. home.py imports everything up
  front: after its Update button swaps the program it must not import (see the updater).
- The first-run form (bf6/settings.py, `web/settings.js`) changes config.yaml only through `with_setting`, which
  keeps its comments. Its `api/settings...` are POST only: a GET with a path could be sent by any web page.
  `BF6_VIDEOS` is where it looks for folders to suggest (tests/conftest.py: an empty place).
- Analysis can start at any moment and can be paused for hours (bf6/watch.py: the game). Its threads carry
  `util.working` (`.pause`, `.low`): a new thread pool in it needs `initializer=util.as_here()`, a program it starts
  `creationflags=util.program_flags()`, a long step `util.wait_while_paused()`, never while holding `DATA_LOCK`; time it
  with `util.busy_clock`. A setting `BF6_NOTIFY=0` (the tests) keeps Windows' notifications away.
- Start with Windows (bf6/autostart.py) is a shortcut that runs `home --no-browser` in a minimized window: nothing on that way may wait for an
  answer (`input`), as nobody sees it. `BF6_STARTUP` (the tests) is used instead of the owner's Startup folder; without it a test copy (`BF6_ROOT`) has no tick.
- The exe starts itself without a window (`hear`, `unvoice`). Such a process is alone in its console, as one that was double-clicked, so
  `run.own_console` has to know its name, or it waits for Enter where nobody sees it (v0.16.0 to v0.18.1: subtitles never ended). It only
  shows in the exe, not from source: packaging/test_update_exe.py checks it. Another one goes in both.
- Automatic shorts (bf6/auto.py) run in a thread of their own (`auto.Runner`, ticks like `watch.Watch`), after the analysis and
  20 minutes after the game. A run replaces a short only while it is `untouched`: a new file that the tool itself writes in a short's
  folder goes in `untouched`'s list, one of yours in `backup.SHORT_HAND`, or a short would never, or wrongly, count as untouched.
  `work/automations.json` says what has run; without it the last session runs again. Automations name recipes and styles, never weapons.
- The phone page is another server (bf6/phone.py), on a home network address, plain http. It has only the
  actions in its `Handler.GET` and `Handler.POST` and gets five functions of home.py (`H.PHONE`): never hand it
  home's `Handler` or `/media/`. Everything but the sign-in page needs the cookie; tests/test_phone.py tries every
  address of both servers. No clipboard, share or other https-only functions in `web/phone.js`; no inline
  handlers (CSP). Tests and tries use `dev/phone_here.py` (127.0.0.1): a server on the real address
  makes Windows ask about its firewall.
- The review page saves its whole cut list: a change made to it elsewhere (the phone, a backup) must call
  `RV.changed` (the phone: `changed_by_phone`), or an open page undoes it. The same goes for its style changes
  (`api/style_changes`). Each page has an id (`X-Page`), so that the same short in two tabs is told apart too.
  Titles, descriptions, the thumbnail's settings and stars are saved one by one: those only count (`RV.text_by_phone`, `starred_by_phone`).
- The phone's *New short* and look screens (`web/phone-new.js`, `phone.make` and `phone.set_look`) write only in the
  short's folder. A recipe or style is taken by its listed name (`phone._listed`), never by path, and a setting in
  `presets.FILES` is refused: the phone only switches such a file off, and the short's `switched-off.json` keeps
  which one it was. A new style setting that names a file goes in `presets.FILES`.
- Uploading to YouTube (bf6/youtube.py, `web/youtube.js`) is hidden without a `google-client.json` next to run.py, and no release has one
  yet (ROADMAP.md, item 6; the owner's steps: google-review/README.md). The repository is public: never commit that file or a token.
  Never call the real Google in a test or a try: `BF6_GOOGLE=http://127.0.0.1:<port>` sends everything to `dev/fake_google.py`.
  Only the dialog's button uploads: no automation, no phone action. Never show or log an answer of Google or an address that was asked
  as they are: both can hold a secret. The sign-in (`google-token.dat`, `work/youtube-sessions.dat`) goes in no backup. `youtube.json` in a short's
  folder is in `backup.AS_IT_IS`, not in `SHORT_HAND`. A scheduled video is private with a `publish_at`; the short counts as posted only
  once YouTube says that it is public (`Account.went_public`, in a thread of its own). A thumbnail
  counts as set only when YouTube shows it (`_has_thumbnail`): its 200 to thumbnails.set says nothing. What it stores or asks of Google is promised in `docs/privacy.html`: change them together.
- `docs/` becomes a public website (GitHub Pages, https://bf6.rats3g.net) once the owner switches it on: put nothing there that isn't meant for it.
  Its address is in `docs/CNAME`, `youtube.SITE` and google-review/: change them together. Google reviews that address: another one means a new review.
- The first line of a sequel's `used.txt` says whose sequel it is: `shorts.sequels` reads it, `shorts.rename` changes it
  (`USED_ABOUT`). Changing that text loses the link for sequels that exist.
- What every page has is in one place: the colors, buttons, fields and dialogs in `web/base.css`, icons in `web/icons.css` (`<i class="i i-play"></i>`, never a
  character), and in `web/common.js` the links between the pages (`Nav`; a page that can lose changes sets `Nav.unsaved`), questions (`Ask.yes`, `.say`, `.text`: never
  `confirm`, `alert` or `prompt`), dates (`When`) and a card's menu (`Menu`). Green (`.accept`) is the next step, blue is where you are, red (`.danger`) takes something away.
  The phone page has `common.js` and `icons.css`, but styles and colors of its own. tests/test_design.py checks this; answer a question in a test with
  conftest's `answer`, and press a card's menu with `from_menu`.
- `Ask` answers later, as `confirm` never did: take what the question is about (`cur`, `shown`) in a variable before you ask, or see that it closes
  (going back does: `hashchange` and `popstate`).
- `web/keys.js` also keeps the volume of the videos: one for all pages and every `<video controls>` (localStorage `bf6-volume`), so no page sets a volume itself.
- A list that is made again between a mouse press and its release loses the click: the review page's `load` waits for the release (`released`).
- `web/keys.js` shows a page's keys (`?`). A key added to a page goes in its `Keys.list` too
  (tests/test_keys_page.py compares them). A button that takes its row away or moves it gets `data-once` (also in keys.js), or the
  second click of a double-click lands on the row that takes its place.
- `web/style.js` (the style form of the presets, review and phone pages: no inline handlers, and no global names
  that one of those pages has) also draws the live preview of the last two: `drawStyled` mirrors build.py's
  `framing_filters` and `cut_filters`. Change them together, and compare the preview with a built frame. Fonts, colors and the watermark's picture:
  `bf6/looks.py`, for both. A font is there twice: `.woff2` for the pages, and the same unpacked to
  `.ttf` (fontTools, `flavor = None`) for ffmpeg, whose Windows build crashes on a `.woff2`.
- `web/thumb.js` draws the thumbnail for the review page and the phone page (`web/phone-thumb.js`): laid out on 1080 wide,
  shown at that, saved at YouTube's recommended size (`Thumb.size`). No inline handlers and one global name, as style.js.
  Its `Thumb.strip` picks the frame on both pages; the frame is a moment and a time in its clip (`upload.own_frame`), never a time in the video.
- A setting added to the title card, counter or watermark goes in `looks.ADDED` with its default, or every
  cut rendered in a style that has it written out gets another name (tests/test_looks.py pins the names).
  One in a style's `output` is left out of the name where it does nothing (`cut_file`, as the medals' settings).
- `web/recipe.js` has the recipe fields that the presets page and the review page's *Change…* panel
  share. A new recipe setting goes there, in `presets.PICKS` if a short can change it, and in
  `presets.RECIPE_DEFAULTS`.
- A short builds with `shorts.short_style` (its style plus its own `style.yaml`), not `find_style`.
- The Resolve export (`bf6/export.py`) can't be tested here: after a change to the timeline file, send
  the owner the zip of `dev/resolve_test.py` to open in Resolve.
- A rendered cut (`work/cuts/`) can be the only copy of a clip that's gone, and is found by its name:
  raising `RENDER_VERSION` or changing what `build.cut_file` hashes loses it, unless `plan_short` also
  looks for the old name (see `before_v012`, and `last_build` for corrected weapons).
- Building with the graphics card (bf6/encode.py, `build_on_card`, off at first): its cuts have a name of their own (`cut_file(card=True)`),
  so look a rendered cut up with `build.cut_to_use`, and encode a short's picture through `build.encoded` (it knows when the processor
  must do it). Quality is matched to x264's `crf` by `encode.EXTRA`, measured: measure again after a change to `card_args`.
- A quick draft (`build.draft_short`) must never be taken for the built short: it writes in `work/drafts/` only, its jobs are in
  `JOBS.drafts`, not `builds`, and its style has `output.draft_of`, which makes `cut_file` keep its cuts there. A setting that is a fixed number
  of pixels in any size of video goes through `build.pixels`, or a draft shows it too big (tests/test_draft.py).
- Subtitles (`bf6/speech.py`): nothing of it ships. The model and its program are downloaded to `work/speech/` (or `BF6_SPEECH`) when someone enables them, and
  run in a process of their own (`run.py hear`): the exe has to hold every module of Python's own that the downloaded package imports (listed in `hear`; after another
  `VERSION`, compare, and run the built exe with it). Never download in a test: `dev/synthetic.py fake_speech` stands in. A cut's name has subtitles in it only when it shows lines.
  The rows and places are worked out three times the same: `looks.wrap` / `speech.shown` / `build.subtitle_filters`, and in `web/style.js` for the preview
  (`wrapRows`, `subtitlesAt`): change them together (tests/test_subtitles_page.py compares them). Fluffalufugas's January recording has wrong track names.
- Removing voices (`bf6/voices.py`, `web/voices.js`): the same kind of download, to `work/voices/` (or `BF6_VOICES`), run by `run.py unvoice`. Never download in a test:
  `dev/synthetic.py fake_voices` (to it 500 to 600 Hz is a voice). After another `VERSION`, run the built exe with it: it has to hold every module of Python's own that
  onnxruntime imports. Another model gets another `MADE_BY`, which is in the cuts' names. A cut's choice is the column `voices`, only there when a row has one (as `quiet`).
  A build that can't remove them stops: never build with the voices still in it. Measure a change on Fluffalufugas's tracks (game + Discord mixed, against the game).
- Title ideas (`bf6/titles.py`, `web/titles.js`): the same kind of download, to `work/titles/` (or `BF6_TITLES`); `bf6/download.py` is for both. Never download
  in a test: `dev/synthetic.py fake_titles`. An idea is only the suggested title (`upload.suggested`), in `titles.json`: never write it to `upload.json`, which is what you
  typed. Gemma is spoken to with its own marks (`ASK`): another model or `VERSION` means other ones, and looking at what it writes for real shorts.
  Its examples (`ANGLES`) are never about guns: it repeats those. A weapon in `KINDS` only when it's certain what it is.
- A split cut is several cut list rows with one moment id (the review page's *Split here*): never
  look a cut up by moment id alone, and count its kills once (`upload._cuts`). In `review.html`
  `edCut` tells the parts apart, which share a player.
- A cut whose quiet parts are left out is several rows too, but one *card*: rows that go on from the one above have `left out` in the
  column `quiet`. `shorts.cards` makes cards of the rows, `rows_of` rows of cards, `numbered` gives each row its card's number: the
  pages, orders, counts and messages go by card, builds and lengths by row. `save_cutlist` writes that column only when a row has
  it: an extra column in the others would make every built short count as changed. Which parts are quiet is in `shorts.without_quiet` and, for the
  pages, in `web/quiet.js`: change them together (tests/test_quiet_page.py compares them). The parts can be changed by hand: never work
  them out anew for a cut that has them (`refit` only does so between kills that a trim brought in).
- Moving recordings to the Recycle Bin (`bf6/recordings.py`) is the only thing that deletes what can't be made again. When in
  doubt a recording stays off the list: a new way to need one (a list of moments, a setting that names a file) goes in
  `recordings.Facts`, with a test in tests/test_recordings.py. Only by clip id, and never on the phone page.
- Only `recycle.recycle` puts things in the Recycle Bin. Windows deletes for good, without a word, what the bin can't take: never call the
  shell yourself. `BF6_RECYCLE=0` (tests, test copies) moves files to `recycled/`; the real bin is tested in CI only (tests/test_recycle.py).
- Backups (`bf6/backup.py`) hold what was done by hand. A new file of that kind in a short's folder
  goes in its `SHORT_HAND`, or going back won't restore it; one next to run.py goes in `_sources`,
  `restore`, `update.PROTECTED` and .gitignore (see `stars.txt` and `automations.json`).
- A weapon's name is in kills.csv, its icons' file names, `weapons:` of recipes and shorts, and the hash
  that names a rendered cut. bf6/rename.py changes them together and can undo it: a new place that
  stores weapon names goes in there too.
- A clip id is the fingerprint its file had when first seen; a clip that grew keeps it and has its
  file's own in `clips.json` as `fingerprint` (bf6/inventory.py). Files changed in the last minute are
  left for the next run: a test or script that makes clips sets their time back (`make_clip` does).
- Moment ids are `<clip>_<first kill in centiseconds>`: re-detection that moves a first
  kill changes the id, and cut lists that use it show "missing moment".
- A multi-kill can be several moments, one per recording (`multi_id`, `multi_part` in moments.csv, `moments.one_after_another`): count, sort or
  match multi-kills with `moments.wholes` / `by_multi`, not `m["kills"]`, and cut parts that are accepted together with `shorts.ends_of`.
  `build.plan_short` (one title card, the counter counts on) and the review page's `follows` / `wholeTitle` do the same: change them together
  (tests/test_multi_page.py). The time in a recording's name is its begin or its end: only `inventory.recorded_span` says which.
- detect.py runs two trackers side by side (steady and swaying HUD) and picks per clip.
  Every detection change: run dev/eval_detection.py (the eval-detection skill); for bigger
  ones also re-run the owner's library in a sandbox (BF6_ROOT=build/eval-lib, copies of
  config.yaml, clips.json, kills.csv, work/names, assets, icons; `run.py --redo all --stage 2`)
  and check every changed kill in the video before applying it to their data.
- Weapon naming (bf6/weapons.py, icons/): run dev/eval_weapons.py after any change; it must name
  no kill wrongly. Its examples (tests/eval/weapons.csv) come from dev/make_weapon_eval.py:
  hand corrections minus a DOUBTFUL list, and kills in clips named after their weapon.
  dev/rebuild_icons.py starts icons/ over from them (icons/ ships to every user).
  Look-alike rifles (M4A1, NSW-4, B36A4, M433) score 0.90-0.95 against each other.
- Weapon text (bf6/weapon_text.py) also knows the names of kills named by hand (`known()`). Detection's
  threads read them, so it reads kills.csv itself: never `K.load()` there (it can write the file).
- Windows 8.3 short names: a name like `USG-90~2.png` is itself a valid 8.3 name and can be
  another file's alias (`USG-90~15.png` gets `USG-90~2.PNG`): writing it then overwrites that
  file (git writes a checkout in name order). So icon files never contain `~`: `<weapon>.png`,
  `<weapon> (2).png`, ... (weapons.icon_file; safe_file turns `~` into `_`). Releases up to
  v0.8.0 used `<weapon>~N.png`: weapons.icon_name reads both, and migrate_icon_names renames
  leftovers in place (by the folder's listing: a free `~N` name may open another file's alias;
  never over a file). tests/test_icon_names.py checks icons/. Don't bring `~` back into any
  shipped file name. NTFS name tunneling: a file created with the short name of one deleted
  in the last ~15 s gets that file's long name.
- Windows can't replace, rename or delete a file that anything has open. Save with `util.atomic_write_*` or
  `util.replace_file`, delete with `util.delete_file` (they wait a moment), and don't hold a file open while waiting for a browser
  (`home.Handler._file` opens it for each piece).
- What ffmpeg writes goes to a `util.making` file (`part_file`: another name each time), never to a fixed temporary name:
  it goes on by itself when the tool is stopped dead, and the next build would write to the same file.
- kills.csv is read with `kills.read()` (Excel's ways of saving it; SystemExit when it can't be used, so nothing is saved
  over it), a file that the tool can make again with `util.read_made` (a damaged one counts as none).
- Victim names are OCR'd roughly ("+5" is a real player's name): never decide much on them.
- Windows console code pages can't print every character: use `util.log`, not print.
- Tesseract runs with one thread (`OMP_THREAD_LIMIT`, bf6/ocr.py): several at once with a thread per core
  each took minutes for seconds of work.
- Joining with transitions: sound held to its picture's length, overlaps in whole frames (build.join_batch), or
  the sound drifts a few ms per cut (tests/test_join.py).
- Shorts audio: -14 LUFS, true peak <= -1 dBTP measured on the encoded AAC (bf6/build.py
  finish_audio; tests/test_build_audio.py).
