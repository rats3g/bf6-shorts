# Roadmap

Ideas for future work, agreed with the owner on 2026-12-17 (after v0.4.1). Most useful first.
Pick one per work session; update this file when something is done or decided.
Ideas under *Proposed* are not agreed yet.

## Next: use it without a terminal

1. ~~**Home page.**~~ Done 2026-12-17 (`run.py home`, `bf6/home.py`; double-clicking the exe
   opens it): analysis on start with stage, progress and log; offers the kill page when
   kills need a name; re-identify weapons, re-detect all; new short from a recipe, time range,
   weapons (added 2026-12-18) and style; build, play, open folder; Update button. One server for all pages
   (`/short/<name>/`, `/kills/`, `/presets/`). Not done: stopping a running analysis from the page
   (close the window; it resumes next time).
2. **First-run setup.** Choose clip folders with a folder picker instead of editing
   `config.yaml` in Notepad, and find the player's name automatically: `bf6/names.py`
   already finds the "▸" marker and reads the name after it, so it can list the most common
   names in the clips for the player to confirm. The home page shows a notice until
   `player_name` is set; this would replace it.
3. ~~**Build from the review page.**~~ Done 2026-12-17: Build button with progress; the
   Video tab plays the short and opens its folder; says when the cut list changed since.
- ~~**Recipes and styles from the page.**~~ Done 2026-12-18 (`/presets/`, `bf6/presets.py`):
  a page to edit or make recipes and styles with a form (from scratch or from another), a
  sketch of the style's framing and text, delete (not a style in use); *Edit*/*New* beside
  New short's recipe and style. Files are rewritten with every setting and standard comments.

## Done outside the list

- **Deaths and kill streaks** (2026-12-18): deaths from the kill feed (`deaths.csv`), spawns
  from the black screen of spawning (`clips.json`), a `streak` per moment (kills in one life;
  a revive continues it), `streak_min` and `order: streak_desc` in recipes, a `streaks`
  recipe. Lives are only known within a clip.
- **Fewer, vertical presets** (2026-12-18): recipes `all`, `multi-kills` (2+), `kill-streaks`
  (2+), `marauders` (5+) and `kill-streaks-10`; styles `vertical-1080p`, `vertical-2k` and
  `vertical-4k` with nothing added on. The 16:9 and overlay styles were dropped; shorts that
  name a dropped style build with `vertical-1080p` (`shorts.RETIRED_STYLES`).

- **Change a short's style** (2026-12-18): a Style menu beside *Build* on the review page
  rewrites the short's `recipe.yaml` style line (comments kept); not while that short builds.
  A short with a retired style shows the style it builds with.
- **A style of its own for a short** (2026-12-22): *Customize* on the review page, a Style panel
  over the cut list. The short's `style.yaml` holds only what differs from its style
  (`presets.save_for_short`, `shorts.short_style`); the form is shared with the presets page and
  the cut shows live in the style beside the recording (`web/style.js`, `drawStyled`, which
  mirrors `build.cut_filters`). *Save as new style…* keeps it for other shorts. Not done:
  dragging the texts on the preview, previewing transitions and music, a style per cut.
- **Rename a short** (2026-12-22): *Rename* on a home page card and at the top of the review
  page; the folder and built video move together (`shorts.rename`). On the home page the shorts
  now come first, and *Analyze new clips* became *Check for new clips* (not green): new users
  took it for the button that starts a short.
- **Sequel** (2026-12-22): a button on a built short's card and review page starts a new short
  from the moments it left over: same recipe and style, skips kept, moments used so far listed
  in the new short's `used.txt`. Not "Clone": the candidates differ.
- **Delete a short** (2026-12-18): *Delete* on a home page card, after a dialog that says what
  happens: the folder goes to the Recycle Bin (shell `SHFileOperationW`, no new packages;
  elsewhere than Windows and with `BF6_RECYCLE=0`, the tests, to `shorts/.deleted/`); clips,
  kills and moments stay. Not while that short builds. A review page still open for it says
  it was deleted. A first step of item 8 (*Disk use*): the short's own folder, not `work/`.

## Later

4. **Analyze new clips automatically, without disturbing games.** Clips come from a replay
   buffer during play, so analysis must never compete with the game for the GPU (detection
   decodes on the GPU, previews encode with ffmpeg). Ideas:
   - only start while the game isn't running (check for its process; name in config), and
     pause or stop when it starts;
   - or run after a session: when the game exits, or at a set time;
   - run at low process priority; offer CPU-only decoding (`hwaccel: none`, slower);
   - tell the player when done ("3 new triples since yesterday").
5. **Automatic short.** One click picks the best moments that fit in a Short (for example the
   latest session's biggest multi-kills), ready for review. Mostly a recipe (`new --from
   marauders --since 1d` already selects these); missing: (a) pre-filling the cut list
   (today recipes only make candidates you accept one by one); (b) a `max_length` in recipes,
   adding moments by rank, with padding, until the next one won't fit; (c) `recorded:
   {session: latest}`, a session being clips with no gap of a few hours between recordings
   (`--since 1d` cuts late sessions and merges two in a day). The one click would be a button
   on the home page (1).
6. **Upload help.** ~~A suggested title, description and tags from the short (kill counts,
   weapons, date) and a thumbnail frame, to copy into YouTube.~~ First part done 2026-12-18
   (`bf6/upload.py`; the Video tab's Upload help panel: Copy buttons, counters against
   YouTube's limits, the frame from the built video via the build's `timeline.json`).
   Text on the thumbnail (font, size, colors, position; drawn by the page; seven
   fonts included, and the PC's own) added 2026-12-22.
   Left: uploading directly, below.
   Uploading straight to YouTube without a browser is possible with the YouTube Data API
   (`videos.insert`, OAuth sign-in once, then a stored token), but:
   - videos uploaded by an API project that hasn't passed YouTube's compliance audit stay
     private (and reportedly can't be made public later); the audit is a form plus review
     by Google, per project;
   - default quota is 10,000 units a day and an upload costs 1,600, so about 6 uploads a day
     per project (plenty for one player; shared by everyone if the tool ships one project);
   - the upload scope is "sensitive": an unverified app shows a warning on sign-in and is
     limited to 100 users.
   So: first the copy-paste help; direct upload only after the audit, if wanted.

   What it would take (the way DaVinci Resolve, OBS and Premiere do it: their API project
   passed Google's reviews, and each user signs in once in a normal Google window):
   - one Google Cloud project for bf6-shorts with the YouTube Data API enabled;
   - YouTube's API compliance audit (form plus Google's review, can take weeks): lifts the
     private-only lock, and is also how to get more than the default quota;
   - Google's OAuth app verification for the sensitive upload scope: a public homepage and
     privacy policy (GitHub Pages would likely do) and a short video of the sign-in and
     upload; removes the unverified-app warning and the 100-user limit;
   - the code, the small part: the installed-app OAuth flow, storing the refresh token
     next to the user's data, `videos.insert` with the short's title, description and tags.
7. ~~**Stats page.**~~ Done 2026-12-18 (`/stats/`, `bf6/stats.py`; *Stats* in the home page
   header): three views as tabs, Dashboard (the default: headline numbers, kills per session,
   kills by weapon, moments by kills, streak lengths, longest streaks), Tables (sortable
   weapons and sessions with a row's detail, streaks, moments) and Records (personal bests,
   biggest moments and a card per weapon, thumbnails that play on hover). All time or the
   90/30 days up to the latest clip. A session is clips less than 3 hours apart. Counted in
   the clips, which are highlights: kills per death (6.2 on the owner's library) and streaks
   are what the clips show, and the page says so.
8. ~~**Disk use.**~~ Done 2026-12-18 (`bf6/disk.py`, `/disk/`, `run.py disk [--clean]`): what
   `work/` and the short videos take, by cache, with *Clean up* for cache files nothing uses
   (old cuts, previews of gone moments or of missing clips no cut list holds, mixes, upload
   thumbnails, unfinished builds, kill images of clips with no kills) and *Delete video* for a
   short that can be built again. What an existing short needs and can't be made again (its
   clip is missing) is kept, and the build uses a missing clip's rendered cut
   (`build.plan_short`; the audio tracks come from `timeline.json`). The home page's corner
   shows the total. Not done: deleting clips themselves, or previews of current moments
   (analysis would make them again).
9. **Fewer kills to name by hand.** Weapon icons over fire or explosions are tinted orange and
   don't match the saved icons. Tried and dropped on 2026-12-17, see below.

10. ~~**Clean weapon icons.**~~ Done 2026-12-18: icons/ had mislabeled icons (M4A1 and
   NSW-4 saved as B36A4) and fed the tool's own guesses back in. New: `dev/eval_weapons.py`
   (346 kills with a known weapon); icons slid along the line instead of compared in place;
   named only with a clear lead (MARGIN_MIN 0.03) and a clear crop; only your decisions teach
   icons/, typical clear examples. Fresh start: 179 named, 0 wrong (was ~191 named, 9 wrong).
   icons/ started over the same day (`dev/rebuild_icons.py`), then cleaned after looking at
   every icon: crops showing my name or little icon are never icons (`icon_quality`), and
   mislabeled crops are left out of the examples. 118 icons of 31 weapons, all checked by the
   owner on 2026-12-18 (`work/icons-review.png`); the library then:
   538 kills named, 367 to name on the kill check page, all named by the owner the same day.
   The skeleton-stock rifle once saved as MK 1 Mod 0 is the Mk 24 (MK 1 Mod 0 has a solid
   stock); the NVO_ clip was an SVK-8.6 one, renamed SVK_Marauder_7.mp4.

## Proposed (2026-12-23, not decided yet)

Found by going through every page in a browser with test clips. Nothing here is agreed: pick, drop
or move to *Decided against*. Most useful first. Size: S (one or two files), M (several files),
L (a part of its own). Complexity: how hard it is to get right. Risk: what it could break that
works now. Pictures are mock-ups made on the real pages, unless they say "Now".

### Top 10

**P1. Show which moments other shorts already use.** A new short offers every moment that is
already in another short's cut list, with nothing to tell them apart; only a sequel leaves its
own out. A line "used in friday" on the candidate, and a *Hide used* filter.
- Where: `review.state` (the other shorts' cut lists, whole streaks through `shorts.taken_ids`),
  `review.html` `renderGrid`, `renderFilters`.
- Size S, complexity low, risk low. Value high: no accidental repeats on the channel, and it grows
  with every short made.

![A candidate marked "used in friday", and a Hide used button](docs/ideas/used-in-another-short.jpg)

**P2. Undo for *Remove* in the cut list.** *Remove* takes a cut out at once; its trims, transition
and audio choice are lost, and accepting the moment again starts from the default. The candidates
already have an Undo message (`U`): use it here too.
- Where: `review.html` `removeCut`, `offerUndo`, `undoLast` (restore `itemsForSave()` from before).
- Size S, complexity low, risk low. Value high: the only one-click loss of handwork in the editor.

![Undo message after Remove](docs/ideas/undo-remove.jpg)

**P3. Automatic backups of what you did by hand.** `kills.csv` holds hundreds of weapon names given
by hand, and nothing copies it: a disk error, a bad edit or a mistake with *Re-detect all* can't
be taken back. Before an analysis that changes data (and once a day), copy `kills.csv`,
`config.yaml`, recipes, styles and the shorts' small files to `work/backup-<date>/`; keep the
last 10; list them on the disk page with *Go back to this…*.
- Where: new `bf6/backup.py`; called from `home.analyse` and `run.cmd_analyse`; `disk.classify`
  already keeps `backup*`; `disk.html`.
- Size M, complexity medium (going back must hold `DATA_LOCK` and rebuild `moments.csv`), risk low
  for the copies, medium for going back. Value high: that work can't be made again.

![Backups on the disk page](docs/ideas/backups.jpg)

**P4. Split a cut.** *Split here* (`X`) at the playhead makes two cuts of one, so the quiet seconds
between two kills can go. The build already takes the same moment twice (tried); the editor
doesn't: it reuses the player by moment id, so the second cut opens at the first one's position.
- Where: `review.html` `renderEditor`, `select`, `playFrom`; `join_overlap` (`shorts.py`) must leave
  the two parts alone; the upload help must count each kill once (`upload.py`).
- Size M, complexity medium, risk medium (the editor's state). Value high: tighter shorts, and
  long multi-kills that fit.

![A cut split in two, with the middle left out](docs/ideas/split-a-cut.jpg)

**P5. Change what an existing short picks.** Kills at least, streak, weapons, dates and padding can
only be chosen when a short is made; after that it means editing `recipe.yaml`. A *Change…* link
beside the filter text at the top of the review page.
- Where: `review.html` header (`#filter`), `review.post`, a sibling of `shorts.set_style` that
  keeps the file's comments; the fields exist in `presets.html` and New short.
- Size M, complexity medium, risk low (cut list and skips stay as they are). Value high: no
  starting over when the first filter was too wide or too narrow.

![A panel to change the short's filter](docs/ideas/change-what-a-short-picks.jpg)

**P6. Punch-in on each kill.** A style option: a quick zoom (say 12%) at every kill that eases back
in a third of a second. Tried with ffmpeg on one 6 s cut at 1080x1920: 4.6 s to render, 4.0 s without.
- Where: `build.cut_filters` and its twin `drawStyled` in `web/style.js`; `presets.py` for the
  setting and its form. Off by default, and out of `cut_file`'s key while off, so nothing already
  rendered is lost.
- Size M, complexity medium (preview and build must match), risk low while off. Value high: the
  usual look of kill shorts, now only possible in another editor.

![The same frame without and with the zoom](docs/ideas/punch-in-on-kills.jpg)

**P7. Builds wait in line.** A second *Build* is refused while one runs ("Building demo; wait until
it's done"). Put it in line instead, with *Don't build* to take it out.
- Where: `home.Jobs`, `home.start_build`; `renderBuilds` in `home.html`, `renderBuild` in
  `review.html`; the guards in `delete_short` and `rename_short` must cover waiting shorts.
- Size M, complexity medium, risk low. Value medium to high: press Build on three shorts and leave.

![Two shorts waiting for their turn](docs/ideas/builds-in-line.jpg)

**P8. Your own text on a cut.** The title card is one template for the whole short ("Triple").
A text field on each cut that replaces it there ("wait for the grenade").
- Where: a `text` column in `cutlist.csv` (`shorts.CUT_FIELDS`, `save_cutlist`), `build.cut_filters`,
  `cut_file`'s key only when there is a text, `drawStyled`, `review.html` `renderCut`.
- Size M, complexity low to medium, risk low. Value high: a hook in the first seconds, without
  another editor.

![A text field on the cut, shown in the preview](docs/ideas/text-on-a-cut.jpg)

**P9. The review page in half a screen.** In a window 900 px wide the header needs 1084 px: *Build*
is cut off on the right, and the tabs stack up. Let the header wrap.
- Where: `review.html`, the `header` styles.
- Size S, complexity low, risk low. Value medium: works beside a video or a chat, and on small
  laptops.

![Build out of view now, and the header on two lines](docs/ideas/half-a-screen.jpg)

**P10. Clips that can't be read, on the home page.** An empty or cut-off recording only leaves an
OpenCV or ffprobe message in the log, and every analysis tries it again. Say which clips and why,
and leave them alone until the file changes.
- Where: `inventory.probe_info` and `run_inventory` (keep the reason in `clips.json`),
  `pipeline.py` (skip them), `home.counts`, `home.html` `renderAnalysis`.
- Size S to M, complexity low, risk low (a clip still being recorded must be tried again: compare
  size and time). Value medium: "where is my clip?" gets an answer.

  ![Two unreadable clips named on the home page](docs/ideas/unreadable-clips.jpg)


### Smaller improvements

- **P11. Undo on the kill page.** `N` and `Enter` decide a kill and move on; taking it back means
  finding the kill again. An Undo message with `U`. Where: `kill_review.decide` (remember the row as it
  was; the icon it added and the kills that icon named are already taken back when you change
  your mind), `kills.html` `save`. Size S to M, complexity medium (icons), risk low. Value medium
  to high: hundreds of quick decisions are made here.

  ![Undo on the kill page](docs/ideas/undo-on-the-kill-page.jpg)

- **P12. Build errors in plain words.** "Build failed: command failed (234): …/ffmpeg -v error …" is
  cut off before the cause. Name the cut and the cause, with the rest under *Details*. Where:
  `util.run` and its callers in `build.py` (`render_segment`, `join_batch`, `finish_audio`),
  `renderBuild`. Size S, complexity low, risk low. Value medium.

  ![Now and proposed](docs/ideas/plain-build-errors.jpg)

- **P13. Tab titles that say what's in them.** Every short's tab is called "Short review". The short's
  name, the build's percentage, a check mark when it's done, the number of kills to name. Where:
  `document.title` in `review.html`, `home.html`, `kills.html`. Size S, complexity low, risk none.
  Value medium: a build is followed from another tab.

  ![Tab titles](docs/ideas/tab-titles.jpg)

- **P14. New short from the stats page.** A button in a weapon's or session's detail that opens New
  short with that weapon and those days filled in. `/#new&recipe=…&style=…` already does it for recipe
  and style. Where: `stats.html` `weaponDetail`, `sessionDetail`; `home.html` `openFromHash`. Size S,
  complexity low, risk low. Value medium.

  ![Button in a weapon's detail](docs/ideas/short-from-stats.jpg)

- **P15. Mark a short as posted.** Date and link, and the home page split in *To do* and *Posted*.
  Where: a small `posted.json` in the short's folder, `shorts.list_shorts`, `home.html`
  `renderShorts`. Size S, complexity low, risk low. Value medium, more with every short; it also
  makes P1 more useful ("posted in friday").

  ![To do and Posted](docs/ideas/mark-as-posted.jpg)

- **P16. Say when a recipe, style or short can't be read.** One with a mistake in its file is left
  out of the lists without a word. Show its name and the reason. Where: `shorts.recipes`, `styles`,
  `list_shorts` (their `except: continue`), `home.html`, `presets.html`. Size S, complexity low,
  risk low. Value medium for who edits the files.
- **P17. New short form checks.** Say so when "from" is after "to" (now: just 0 moments), and refuse
  names Windows can't use as a folder (`aux`, `con`, `nul`; `aux` was accepted on Linux). Where:
  `home.range_args`, `shorts.check_name`, `home.html` `countMatches`. Size S, complexity low, risk
  none. Value low to medium.
- **P18. The card's length as it will be.** The home card adds up the cuts, without the time that
  transitions take off, and doesn't warn over 3:00 as the review page does. Where:
  `shorts.list_shorts`, `renderShorts`. Size S, complexity low, risk none. Value low.
- **P19. `?` lists the keys of the page.** Each page has its own keys, shown in different places or
  only on buttons. Where: a shared `web/keys.js`. Size S, complexity low, risk low. Value low to medium.
- **P20. Keyboard in the cut list.** Space plays the cut even when a button has the focus (so Tab
  and Space can't press *Remove*), and the arrow keys step 1/30 s in 60 fps recordings. Where:
  the last `keydown` handler of `review.html`; the frame rate from `clips.json`. Size S, complexity
  low, risk low. Value low.
- **P21. Keep my upload text.** Changes to the suggested title, description and tags are gone on
  reload. Where: `loadUpload` in `review.html`, a file beside `timeline.json`. Size S, complexity low,
  risk low (a rebuilt short must offer the new suggestion). Value low to medium.
- **P22. "Changed" after the style itself changes.** A built short shows "changed" for its own files,
  not when the style it uses was edited on the presets page. Where: `shorts.fingerprint` (add the
  merged style). Size S, complexity low, risk low (one edit marks many shorts). Value low.
- **P23. Correct a weapon without rendering again.** `build.cut_file` names a cut after its label
  and weapons even when the style shows neither, so a corrected weapon renders it again. Size S,
  complexity medium (old names must still be found, see `before_v012` and `last_build`), risk medium
  (the only copies of gone clips). Value low: some seconds per cut.
- **P24. The kill page's "low" color** uses 0.7 whatever `low_confidence` is. Where: `kills.html`
  `show`, `kill_review.payload`. Size S, complexity low, risk none. Value low.
- **P25. Recordings still being written.** A clip found while it is being written gets an id from its
  size, so once it's complete it counts as another clip (read in the code, not seen). Leave files
  changed in the last minute for the next run. Where: `inventory.run_inventory`. Size S, complexity low,
  risk low. Value low now, needed for item 4 (automatic analysis).

### More features

- **P26. End a cut before I die.** A recipe option that ends the cut just before a death that falls in the
  seconds after the last kill (`deaths.csv` has the times). In the regression clips that is 13 of
  105 moments with the usual 2 s. Where: `shorts.default_in_out`, recipe form. Size S to M,
  complexity low, risk low while off. Value medium.
- **P27. Fonts, colors and a logo for the texts.** Title card, counter and watermark are white in one
  font; the thumbnail fonts are already shipped. A picture as a watermark. Where: `build.cut_filters`,
  `font_path`, `drawStyled`, `presets.py`. Size M, complexity medium (preview must match the build),
  risk low. Value medium: a look of your own.
- **P28. Filter candidates by session, and star the good ones.** Where: `review.html` `renderFilters`,
  `review.state`; stars in a file of their own, by moment id. Size M, complexity low, risk low
  (ids can change with re-detection). Value medium for big libraries.
- **P29. Rename or merge a weapon everywhere.** Two spellings of one weapon can only be joined with
  `run.py rename`. A page for it that shows both weapons' icons. Where: `run.cmd_rename`, a view on
  `/kills/`. Size M, complexity medium, risk medium (icons and hand corrections). Value low to medium.
- **P30. Continue in a real editor.** Export the cut list as FCPXML or EDL for DaVinci Resolve or
  Premiere. Where: new `bf6/export.py`, a button by *Build*. Size M, complexity medium (testing needs
  those programs), risk none. Value medium, only if you use one.
- **P31. Blur names.** Blur the kill feed and chat areas as a style option. Where:
  `build.framing_filters`, `drawStyled`. Size M, complexity medium (areas per HUD scale), risk low. Value
  low to medium.
- **P32. Review on your phone.** The server only listens on this PC. Listening on the home network with
  a code to sign in, and pages that fit 390 px (they scroll sideways now). Where: `home.bind`,
  `Handler`, all pages. Size L, complexity high, risk high (anyone on the network could reach it if
  done wrong). Value medium: pick moments from the couch.

## Decided against

- **Headshot moments** (the skull icon in the feed): not needed.
- **Code signing** to remove the "Windows protected your PC" warning: not worth the
  yearly cost.
- **Color-insensitive icon matching** (tried 2026-12-17). Cause of the misses: in
  `weapons.feature` the red-victim cut-off fires on the orange tint at the icon itself
  (column 8-10 of 150), so almost nothing of a tinted icon is compared. Variants measured
  leave-one-out on the library's 1120 icon crops (`work/crops`, truth from kills.csv):
  no red cut-off, stricter red, red only where it stands out like text, and the palest
  channel instead of gray, each at MATCH_OK 0.93-0.97. All were worse than the current
  feature at every threshold: at ~22 wrong names the current one names 976 right, the best
  variant 762-886; on the 177 kills checked by hand alone, at 8 wrong: 53 right vs 43. The
  tinted icons it recovers look too much like other weapons (PW7A2, KORD 6P67, SGX) to
  name safely, so they stay in review (`review-kills`), and each one named there adds an
  example icon that helps next time.

## Known issues

- The v0.3.0 updater doesn't notice another running copy when the tool was started from a
  short 8.3 path (fixed in v0.4.1; v0.3.0 users updating should close other bf6-shorts
  windows first).
