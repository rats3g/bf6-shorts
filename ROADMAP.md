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
2. ~~**First-run setup.**~~ Done 2026-12-23 (`bf6/settings.py`, `web/settings.js`): until a name is set the
   home page starts with a form: clip folders (one named after the game is there already, others are
   offered, a picker on the page) and the name, read after the "▸" marker in the newest clips
   (`names.suggest`) and shown with a picture of the feed, to pick, correct or type. *Change…* in the Clips
   panel opens it later. On the regression clips (`dev/eval_names.py`) both players' names come first; of
   24 clips alone 21 give the right one, 2 show no name and 1, with the name still drawn green, a
   misspelled one that is marked as unsure. Not done: subfolders of a folder (a `**` pattern in `config.yaml`).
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
- **Check for updates** (2026-12-23): a link beside the home page's version number asks GitHub right
  away (`home.check_update_now`); an open home page repeats the daily check (`home.keep_checking`).
- **Release notes on the home page** (2026-12-23): click the version number; every release's notes from
  GitHub, newest first, your version marked, commits folded away (`home.release_notes`, `notesHtml`).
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
- **New weapons in text kill feeds** (2026-12-23): a name you confirm by hand is known from then on
  (`weapon_text.Known`, from kills.csv), and names the other kills with that text. A name close to a listed
  one that is read the same twice, and never as the listed one, is kept as written and flagged instead of
  silently becoming the listed weapon. No kill in the regression set's text clips is flagged by it.

## Later

4. ~~**Analyze new clips automatically, without disturbing games.**~~ Done 2026-12-23 (`bf6/watch.py`,
   `bf6/notify.py`): while the home page's window is open, new recordings are analyzed by themselves
   (`auto_analyze`). Nothing starts while the game runs (`game_process: bf6.exe`, looked for every 5 s); an
   analysis that runs then is paused, without an ffmpeg left on the graphics card, and goes on a minute after
   the game was closed, or with *Continue now*. Low priority. The page and a Windows notification (`notify`)
   say what was found ("28 kills in 8 new clips: 1 quad, 3 triples"). CPU-only decoding was there already
   (`hwaccel: none`). Not done: starting the tool with Windows; a set time (it starts after the game, so there is
   no need); opening the page by clicking the notification; builds, which you start yourself, don't wait for the game.
5. ~~**Automatic shorts.**~~ Done 2026-12-24 (`bf6/auto.py`, `/auto/`): automations, each a name, a recipe, "at least" and
   "at most" (a length or a number of clips) and a style, make and build a short from the last play session's best clips, 20
   minutes after the game was closed. Decided with the owner: the best clip last; a clip in another short isn't used again unless
   you allow it, so automations run in the order of their list, and a streak that one took is used with everything in it; when
   there isn't enough, nothing is made (saving up for the next session is a choice); shorts are called after the automation and
   the session's day. The page tries an automation on the last 8 sessions while you change it. Playing on in the same session
   makes a short again only if you haven't touched it. Two examples come with it, switched off (`auto.EXAMPLES`).
   Not done: only the last session runs by itself after the tool was closed for longer (the page makes the others with a click);
   a length for *New short* (the picker, `auto.pick`, could fill in its cut list too); titles that say it's a series.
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

11. **Kill pop-ups at the top of a vertical short** (added 2026-12-23). Besides the kill feed at the
   top right, the game shows a second kill area just below and left of the screen's center, with
   "triple kill", "marauder" and the like. A framing option that crops to the center and pastes that
   area back in near the top, as `crop-feed` does for the kill feed (`build.FEED_BOX`,
   `framing_filters`): in a style's form, for one short, on the phone, and in the live preview
   (`web/style.js`, `drawStyled`). To settle when building it: the area's box, measured on real
   recordings; showing it only while a pop-up is up, or the whole cut (gameplay shows in the box
   the rest of the time); whether it can be on together with the kill feed; whether the center crop
   underneath still shows part of the original pop-up.

## Proposed (2026-12-23, not decided yet)

Found by going through every page in a browser with test clips. Nothing here is agreed, except what
is crossed out: that is done. Pick, drop or move to *Decided against*. Most useful first. Size: S (one
or two files), M (several files), L (a part of its own). Complexity: how hard it is to get right.
Risk: what it could break that works now. Pictures are mock-ups made on the real pages, unless they
say "Now".

### Top 10

~~**P1. Show which moments other shorts already use.**~~ Done 2026-12-23: a candidate
that is in another short's cut list is dimmed and says "used in friday" with a link (also in the
player); *Hide used* beside the size and weapon filters, remembered like them. A whole streak taken
as one cut counts for each of its moments (`shorts.used_elsewhere`); skipped moments and deleted
shorts don't count.

![A candidate marked "used in friday", and a Hide used button](docs/ideas/used-in-another-short.jpg)

~~**P2. Undo for *Remove* in the cut list.**~~ Done 2026-12-23: the same note as for the
candidates, with *Undo* (`U`) until the next change; the cut comes back in its place, with its trims,
transition and audio, and selected.

![Undo message after Remove](docs/ideas/undo-remove.jpg)

~~**P3. Automatic backups of what you did by hand.**~~ Done 2026-12-23 (`bf6/backup.py`; *Your
corrections* on the disk page). `kills.csv`, `config.yaml`, recipes, styles and the shorts' small
files are copied to `work/backup-<date>-<time>/` before an analysis that finds or redoes kills
(`pipeline.run_all`, once it has planned what to do), else by the first analysis of a day; not when
nothing changed. The last 10 stay; backup folders made by hand are never touched. *Go back to this…*
first backs up how things are now. Clips analyzed since keep their kills, and shorts, recipes and
styles made since stay. Not included: `icons/`, kill images and videos.

![Backups on the disk page](docs/ideas/backups.jpg)

~~**P4. Split a cut.**~~ Done 2026-12-23: *Split here* (`X`) at the playhead makes two
cuts of one and selects the second, so moving on and pressing `I` leaves the middle out; *Undo* joins
them again. Each part has its own trims, transition and audio, and opens at its own In; the timeline
shows the other parts and what is left out. Parts next to each other get one title card and a kill
counter that counts on, in the preview and the build; the upload help counts the moment once.

![A cut split in two, with the middle left out](docs/ideas/split-a-cut.jpg)

~~**P5. Change what an existing short picks.**~~ Done 2026-12-23 (`presets.save_picks`): a *Change…*
button beside the filter text at the top of the review page, which now always shows ("All moments" when
nothing is left out). A panel for kills, streak, weapons, dates and the time around the kills, with how
many moments would match. The cut list and skips stay as they are, and a built short doesn't count as
changed. Only the changed lines of the short's `recipe.yaml` are rewritten. The form is shared with the
recipes page (`web/recipe.js`).

![A panel to change the short's filter](docs/ideas/change-what-a-short-picks.jpg)

~~**P6. Punch-in on each kill.**~~ Done 2026-12-23: *Punch-in on kills* in a style's form (`punch_in`:
zoom 12%, back in 0.35 s; `build.punch_filters`), for a style or one short, live in the preview. Off by
default; cuts rendered without it keep their files. It zooms the framed picture, not the texts, and
costs no noticeable time (6 s at 1080x1920: 4.8 s with and without). Only at the kills of the cut's own moment.

![The same frame without and with the zoom](docs/ideas/punch-in-on-kills.jpg)

~~**P7. Builds wait in line.**~~ Done 2026-12-23 (`home.Jobs.waiting`): *Build* on several shorts, on
their cards or review pages, runs them one after the other; *Don't build* takes one out. The card says
"Next in line" or its place, and a build that fails keeps its message while the next one runs. A short
in line can still be edited (it builds as it is when its turn comes), but not deleted or renamed. The
line isn't saved: closing the tool forgets it.

![Two shorts waiting for their turn](docs/ideas/builds-in-line.jpg)

~~**P8. Your own text on a cut.**~~ Done 2026-12-23: a field on each cut in the cut list (`text` in
`cutlist.csv`), shown live and built in place of the title card, also with title cards off, with the
title card's position, size and time (*Title cards* in the *Style* tab shows them once a cut has a text).
On a split cut the text stays on the first part, and every part can have its own. Not done: text on more
than one line (the page says when one is too wide), other fonts and colors (since then: P27).

![A text field on the cut, shown in the preview](docs/ideas/text-on-a-cut.jpg)

~~**P9. The review page in half a screen.**~~ Done 2026-12-23: the header wraps where it
doesn't fit on one line, *Build* and what goes with it on the second; the filter text and its *Restore
skipped* stay in view (on a line of their own in a very narrow window). What sticks under the header
follows its height.

![Build out of view now, and the header on two lines](docs/ideas/half-a-screen.jpg)

~~**P10. Clips that can't be read, on the home page.**~~ Done 2026-12-23
(`inventory.why_unreadable`, kept as `unreadable` in `clips.json`): the Clips panel names each empty,
cut-off or damaged recording and why, with *Show in folder*. They're skipped until their size or time
changes, not counted as clips, and forgotten once the file is gone. Only what the file itself shows
counts: a file ffprobe can't open (a drive that went away, a lock), or whose picture fails to decode
later on, is still tried again by every analysis.

  ![Two unreadable clips named on the home page](docs/ideas/unreadable-clips.jpg)


### Smaller improvements

- ~~**P11. Undo on the kill page.**~~ Done 2026-12-23 (`kill_review.undo`): a note with *Undo* (`U`)
  after each decision, until the next one or a reload; it goes back to that kill. The kill, the icons,
  the kills those icons named (also ones an analysis named since), the icon groups and the moments are
  as they were before it, an earlier decision on the same kill included. Kills decided by hand since
  (another tab, the command line, `kills.csv`) stay; if that is the kill itself, nothing is undone.

  ![Undo on the kill page](docs/ideas/undo-on-the-kill-page.jpg)

- ~~**P12. Build errors in plain words.**~~ Done 2026-12-23 (`build.NotBuilt`, `build.explained`): a bar
  under the review page's header names the cut, the cause and what to do, with *Go to cut 3* and
  *Details* (what ffmpeg said, and how it was called); the home page card says it too. Also a full disk,
  music without sound, a short that is open in another program. A cut that comes out empty (a recording
  cut off after it was analyzed) fails there, not when joining, and isn't kept in `work/cuts/`.

  ![Now and proposed](docs/ideas/plain-build-errors.jpg)

- ~~**P13. Tab titles that say what's in them.**~~ Done 2026-12-23 (`renderTitle` in each page): "45% ·
  demo", then "✓ demo built" (or "✗ demo not built"), "Waiting · demo", else the short's name; the home
  page says the same of the build or analysis that runs, and how a build ended until you look at that
  tab; the kill page "12 kills to name", then "to check". Not for all kills of a weapon or clip: there
  it's the list's name.

  ![Tab titles](docs/ideas/tab-titles.jpg)

- ~~**P14. New short from the stats page.**~~ Done 2026-12-23 (`/#new&weapon=…&from=…&to=…`): a button in
  a weapon's or session's detail (*Tables*) opens New short with the recipe `all`, that weapon and the
  days counted there (none for a weapon over all time), or the session's days. New short takes whole
  days, so another session on the same day comes along.

  ![Button in a weapon's detail](docs/ideas/short-from-stats.jpg)

- ~~**P15. Mark a short as posted.**~~ Done 2026-12-23 (`posted.json` in the short's folder, backed
  up like the rest): *Mark as posted…* on a built short's card asks for the date (today) and a link
  (optional); the home page is then split in *To do*, *Posted* and *All*. *Undo* right after, or
  *Not posted* later on, takes it back. Candidates say "posted in friday" for posted shorts.

  ![To do and Posted](docs/ideas/mark-as-posted.jpg)

- ~~**P16. Say when a recipe, style or short can't be read.**~~ Done 2026-12-23 (`shorts.read_recipes`,
  `read_styles`, `read_shorts`): the home page names each file with a mistake in it and what's wrong,
  with the line; a recipe or style opens on its page to be corrected there, a short in its folder. A
  short whose style can't be read stays listed and says that it can't be built.
- ~~**P17. New short form checks.**~~ Done 2026-12-23 (`shorts.make_recipe`, `shorts.check_name`): the
  form says when "from" is after "to" and makes no such short, and names Windows keeps for itself
  (`aux`, `con`, `nul.x`, `com1`, …) are refused, for *Rename* and the command line too.
- ~~**P18. The card's length as it will be.**~~ Done 2026-12-23 (`shorts.length`): the home card takes
  off what transitions overlap, leaves out moments that are gone, and warns over 3:00, as the review
  page does. Intro and outro aren't counted, there or here.
- ~~**P19. `?` lists the keys of the page.**~~ Done 2026-12-23 (`web/keys.js`): `?`, or the round button
  in the header, on every page; each page gives its own list (`Keys.list`), and a test compares it with
  the keys the page handles. While it's open the page gets no keys. *Esc* now also closes the question on
  the disk page, as on the others.
- ~~**P20. Keyboard in the cut list.**~~ Done 2026-12-23: Space presses a button you went to with Tab
  (*Remove*, say); after a mouse click on a button it still plays the cut. The arrow keys step one frame
  of the recording, whatever its frame rate (`fps` in `clips.json`; it was always 1/30 s).
- ~~**P21. Keep my upload text.**~~ Done 2026-12-23 (`upload.json` in the short's folder, backed up like
  the rest): a title, description or tags you changed stay, also after a new build, until *Suggest
  again*. The ones you didn't change follow the new video.
- ~~**P22. "Changed" after the style itself changes.**~~ Done 2026-12-23 (`shorts.fingerprint`,
  `presets.build_settings`): editing a style marks every built short that uses it, unless the edit
  changes no setting (a comment, defaults written out) or is taken back. A video built before this only
  follows its own files until it's built again: what its style was then isn't known.
- ~~**P24. The kill page's "low" color**~~ Done 2026-12-23: it follows `low_confidence` in
  `config.yaml`, as the list of kills to check does (it was always 0.7, and
  another rule in the page's CSS kept it from showing at all).
- ~~**P25. Recordings still being written.**~~ Done 2026-12-23 (`inventory.being_written`, `grown`): a
  growing .mkv analyzed three times became three clips with the same kill three times. Files changed in
  the last minute, or open for writing in another program (Windows), are left for the next run; the
  Clips panel names them. A clip that has grown since it was analyzed keeps its id, corrections and
  cuts, and is analyzed again. Another recording under the same file name is still a clip of its own.
  Not done: joining clips that were counted double before this.

### More features

- ~~**P26. End a cut before I die.**~~ Done 2026-12-23 (`end_before_death` in a recipe,
  `shorts.default_in_out`): *End the cut* in the recipe form, off by default. A cut accepted (or
  *Reset*) from then on ends 0.2 s before a death that falls in the seconds after its last kill, but
  not sooner than half a second after that kill. In the regression clips that is 13 of 105 moments
  with the usual 2 s.
- ~~**P27. Fonts, colors and a logo for the texts.**~~ Done 2026-12-23 (`bf6/looks.py`): a font (the
  thumbnail's seven, or the standard one) and a color for the title card, the kill counter and the
  watermark each, and a picture as the watermark, in the style form, the live preview and the build. A
  text with a character the font lacks is drawn in the standard font, and the page says so. Cuts of styles
  without these settings keep their names. Not done: the PC's own fonts, picking the picture with a dialog
  (it's a path, like music), a color for the title card's box.

  ![Font, color and a logo in the Style panel and the preview](docs/ideas/fonts-colors-and-a-logo.jpg)

- ~~**P28. Filter candidates by session, and star the good ones.**~~ Done 2026-12-23: a session menu
  beside the size and weapon filters, with the sessions of the stats page (`stats.session_spans`); a
  star on each card and in the player (`F`), and *Starred* to show only those. Stars are for every
  short (`stars.txt`, `bf6/stars.py`) and in the backups. A moment that gets another id by
  re-detection loses its star.
- ~~**P29. Rename or merge a weapon everywhere.**~~ Done 2026-12-23 (`/weapons/`, `bf6/rename.py`;
  *Rename or merge weapons* in the home page's Kills panel): every weapon with its icons; a new name, or
  another weapon to merge into, shows both weapons' icons side by side and how many kills change (and how
  many of those you named) before you confirm. The recipes and shorts that pick the weapon follow. A
  backup comes first, and backups now hold `icons/`. *Undo* takes back the last rename, also after a
  restart, and leaves what you did by hand since. Not while analysis or a build runs. `run.py rename`
  does the same. Not done: renaming on the tool's own weapon list (`assets/weapons.txt`): names written
  in the kill feed, and icons a later release brings, keep the name listed there (the page says so).
- ~~**P30. Continue in a real editor.**~~ Done 2026-12-23 (`bf6/export.py`), checked by the owner in
  DaVinci Resolve with the zip `dev/resolve_test.py` makes: *Export* beside *Build*, a timeline file or
  one video per cut. Final Cut Pro 7 XML: Resolve can merge the audio tracks of FCPXML, and an EDL has
  no file paths. Not done: the short's texts, transitions, music and vertical framing in the timeline.
- ~~**P32. Review on your phone.**~~ Done 2026-12-23 (`bf6/phone.py`, `web/phone.html`; *Use my
  phone* on the home page): a page of its own for iPhone and Android, for at home: the shorts, picking by
  button or swipe, order and removal of cuts, undo, building with *Cancel* (also of a build that runs:
  `Jobs.stop_build`), watching, saving, copying title and description. A second server on a home network
  address with only those actions; off by default; a QR code per phone that works once. Not on the PC's
  pages: they stay as they are, on 127.0.0.1.
  *New short* there, in two screens (`web/phone-new.js`): what to pick (any recipe, when, kills at least,
  weapons, a live count) and how it looks (any style with a preview, and every option of the PC's style form).
  *Change how it looks* opens the second one for a short that exists. All of it is saved with that short: the
  phone can't change recipes or styles, and its server refuses paths of files (music, intro, outro, watermark
  picture), which it can only switch off and on for a short whose style has them.
  The title and description under the built video can be changed there too, one at a time back to the suggested
  one (`phone.set_text`, the same `upload.json` as on the PC). Tags are only on the PC.
  The pencil beside a short's name renames it (`phone.rename`, the PC's own `home.rename_short`).
  The card you pick from also shows and sets the star, and says "streak of 7" and "posted in friday".
  *Sequel* there too, under the built video and by holding a short in the list (`phone.sequel`). It keeps the short's look,
  other than on the PC: a look made on a phone is only in that short. `shorts.sequels` finds a short's sequels
  by the first line of their `used.txt`, so the phone offers *Open friday 2* before starting another.
  Tested in Chrome at common phone sizes; not yet on a real iPhone or Android phone.
  Not done: https (the phone's own share sheet needs it, and it would stop listening in); a review of whole
  streaks, filters (also of stars) and sort on the phone; trimming; *Cancel* for a running
  build on the PC's pages. Left out on purpose: deleting shorts, backups, updates, settings.
- ~~**P33. Make the thumbnail on the phone.**~~ Done 2026-12-23 (`web/phone-thumb.js`; drawn by `web/thumb.js`, as on
  the PC): a panel under the built video with the PC's options, saved with the short. The YouTube Studio app takes
  an image file as a Short's thumbnail, during the upload or later. Both pages now save it in the size YouTube
  recommends, 2160 x 3840 (3840 x 2160 for a video on its side); it was 1080 wide.
  Tested in Chrome at common phone sizes; saving it (holding the picture on an iPhone, the download on Android)
  not yet on a real phone. Not done: the PC's own fonts there; a frame from the recording where that is sharper than the video.

## Proposed (2026-12-24, not decided yet)

Only ideas for new features, found by using the pages on test clips; nothing here is agreed. Most useful first. Size, complexity
and risk as in the section above. Pictures are mock-ups on the real pages, with test patterns for clips. "Real clips" are the 24
regression recordings (`tests/eval/expected.csv`: 46 multi-kills). Times were measured on a 4-core cloud machine, on test patterns.

### Top 10

**P34. Leave out the quiet parts.** A button in the cut editor takes out what is more than 1 s after a kill and 1.5 s before the
next, and puts it back. A switch in a recipe does it for every cut you accept, and so for automatic shorts. Today that is *Split
here*, move, `I`, for every gap.
**Checked:** 27% of the seconds of the real clips' multi-kills are such quiet time, in 28 of the 46. Without it a multi-kill goes
from 13.1 to 9.5 s on average, one of 5 kills or more from 24.6 to 15.4 s, and 19 fit in 3:00 instead of 14.
**How:** the parts are a split cut's, which already build, preview and count as one. They should show as one row in the cut list: a
penta in five parts would be five cards, and four fit on the screen.
**Where:** `shorts.default_in_out` (gives one In and Out now), `review.post` (accept), `auto._cuts` and `auto.pick` (lengths),
`review.html` (`splitCut`, `renderCut`, `drawTimeline`), `web/recipe.js`, the phone's cuts. **Size** M. **Complexity** medium.
**Risk** medium: everything that takes a cut for one row with a moment's id. **Value** high.

![Five kills in 25 seconds, and in 15](docs/ideas/leave-out-quiet-parts.jpg)

**P35. Make it fit.** Beside the length of the cut list: pick 3:00, 1:00 or another length, see what it takes, and trim every cut at
once. First the quiet parts (P34), then the seconds before the first and after the last kill, evenly, to no less than 1 s before and
0.5 s after; if that isn't enough it names the smallest moments to drop. One *Undo*.
**Checked:** accepting the first 14 test moments gave 3:59, "over the 3:00 Shorts limit", and the only way down is cut by cut. With
this all 14 stay, at 2:59. In the real clips 38% of a multi-kill's seconds are those before and after the kills.
**Where:** `review.html` (`renderTotal`), a function beside `shorts.length`. **Size** M. **Complexity** medium. **Risk** low.
**Value** high. After P34.

![14 cuts of 3:59 made to fit in 2:59](docs/ideas/make-it-fit.jpg)

**P36. Pick the thumbnail's frame.** A strip of the short under the thumbnail, the kills marked, to drag along; on the phone too.
**Checked:** it is always 0.3 s after the biggest moment's last kill (`upload.thumbnail_source`), and neither page can change that. A
muzzle flash or a menu there means no usable thumbnail from the tool.
**Where:** `upload.thumbnail_source`, `checked_look` and `thumbnail.json` (kept as a moment and a time, so a new build keeps the
frame), `review.html`, `web/phone-thumb.js`. **Size** S. **Complexity** low. **Risk** low. **Value** high.

![A strip of frames under the thumbnail](docs/ideas/pick-the-thumbnail-frame.jpg)

**P37. Undo every change to the cut list.** `Ctrl+Z` also takes back trims, order, transitions, audio and texts, one step at a time,
as the phone's *Undo* does.
**Checked:** after moving In by 7 s and after moving a cut down, `Ctrl+Z` changed nothing. A handle dragged by mistake is only fixed
by *Reset*, which also drops the trim you had.
**Where:** `review.html` (`offerUndo`, `undoLast`, `saveCut`: keep the cut lists as they were), its `Keys.list`. **Size** S.
**Complexity** medium. **Risk** low; a change made on the phone meanwhile must end the steps. **Value** high.

**P38. A short from the last session.** *New short from these* beside "28 kills in 8 new clips", and *Last play session* first in New
short's *When*.
**Checked:** nothing on the home page leads from what was found to those moments. *When* has only "Last 24 hours" and longer, or
whole days, so two sessions on a day come together and one past midnight takes two dates.
**Where:** `home.range_args`, `home.html` (`#new…`), `stats.session_spans`; recipes already take exact times. **Size** S.
**Complexity** low. **Risk** low. **Value** high.

![A button beside what was found](docs/ideas/short-from-last-session.jpg)

**P39. Music: where it starts, and hear it before building.** Drag to the part of the track to use, and *Play all* plays it under the
cuts at the style's levels. A button to pick the file in place of typing its path.
**Checked:** `build.finish_audio` always starts a track at 0:00, so a drop at 0:45 can't be used without cutting the file in another
program first. How music fits is only heard after a full build.
**Where:** `build.finish_audio`, `presets.py` (a setting `music_start`), `web/style.js`, `review.html` (`playFrom`), a picker like
`web/settings.js` has for folders. **Size** M. **Complexity** medium. **Risk** low; the phone must not get the picker. **Value** medium
to high, for shorts with music.

**P40. Your own lines under every description.** A text (your channel, links, hashtags) and tags of your own, once, that every short's
suggestion ends with.
**Checked:** the suggestion has fixed hashtags and tags (`upload.HASHTAGS`, `BASE_TAGS`). What you add is kept per short, so it is
pasted again for each, automatic ones too.
**Where:** `upload.suggest`, a small file next to run.py (with what CLAUDE.md asks of one: `backup._sources`, `restore`,
`update.PROTECTED`, .gitignore), `review.html`. **Size** S. **Complexity** low. **Risk** low. **Value** medium to high.

**P41. Recordings you're done with.** On the *Disk use* page: how much the recordings take, and which have no kill in them, or only
moments that are posted or skipped, to look at and move to the Recycle Bin.
**Checked:** the page only counts the tool's own files (4.7 MB in the test copy), while 24 real recordings are 25 GB. Stats keep the
kills of recordings that are gone (all 111, with 17 of 19 files deleted).
**Where:** `disk.py`, `disk.html`, `util.recycle`. A recording that a short not yet built needs never shows up. **Size** M.
**Complexity** medium. **Risk** high: it is the only thing here that deletes what can't be made again; so only by hand, after a list,
only to the Recycle Bin, and never on a drive that has none. **Value** high once the drive fills up.

![Recordings by whether they can go](docs/ideas/recordings-you-are-done-with.jpg)

**P42. Quick draft, and cancel a build.** *Quick draft* builds at 540 x 960 to check transitions, music, intro and outro; it never
counts as the built video. And a build that runs can be cancelled on the PC's pages, as on the phone.
**Checked:** a draft took 0.3 s per second of video, `vertical-1080p` 2.9 s and `vertical-4k` 16 s: for a 3:00 short about 1, 9 and
48 minutes. While one builds, the review page and the short's card offer no way to stop it; `Jobs.stop_build` is there.
**Where:** `build.build_short` (smaller output, a file in `work/`), `disk.py` (a draft's cuts are unused), `home.py`, `home.html`,
`review.html`. **Size** M. **Complexity** medium. **Risk** low to medium: a draft must never be taken for the short. **Value** medium;
high with the 4K style.

![Quick draft beside Build](docs/ideas/quick-draft.jpg)

**P43. Slow motion on the last kill.** In a style's form: the last kill of each cut, or only of the short, at 40% speed for a second,
sound included.
**Checked:** ffmpeg makes it in one go, with picture and sound equally long; a 60 fps recording still has 24 real frames a second
then. A 30 fps one has 12, which stutters.
**Where:** `build.cut_filters`, `render_segment` and `cut_file`, `shorts.length`, `timeline.json` (upload help's times), `web/style.js`
(`drawStyled` and the video's own speed). **Size** L. **Complexity** high: every time inside a cut shifts, for the kill counter,
punch-in, texts and the split parts of P34. **Risk** medium: cuts without it must keep their names. **Value** medium to high.

### More ideas

- **P44. Save one moment to share.** *Save video…* in the player: the full picture, small enough for Discord (20 MB for free accounts
  since August 2026). **Checked:** now it takes a short, an accept and *Export > One video per cut*, in full quality. The real clips'
  average multi-kill, 13 s, can have 12 Mbps in 20 MB; making 720p at half that took 0.7 s per second of video.
  **Where:** `export.py`, `review.html`, `phone.js`. **Size** S to M. **Complexity** low. **Risk** low. **Value** medium.
- **P45. Subtitles from your microphone.** What you say, on the video, to correct per cut. **Checked:** the ffmpeg in v0.14.0 has
  the speech model's filter (`whisper`) built in; the model is a download of 60 MB. With the same model, 10 s of clear speech took 1.5 s
  and came out right; with loud gunfire over it several words were wrong, so it needs a recording with the microphone on its own
  track. Not tried: real voice chat, and the filter itself. **Where:** a new module, `build.cut_filters`, `web/style.js`, `review.html`. **Size** L.
  **Complexity** high. **Risk** low, as an option. **Value** high for those who talk while playing, none for others.
- **P46. A moment without a kill.** Pick a recording, set In and Out, and it's a candidate: a fail, a stunt, a vehicle going up.
  **Checked:** a recording without kills is nowhere to be found on the review page. **Where:** `moments.py` (rebuilt from the kills each
  time: these need a file of their own, in the backups), a page to look through recordings, `upload.py`. **Size** L. **Complexity** high.
  **Risk** medium: much takes a moment's first kill for granted, its id too. **Value** medium.
- **P47. Put the cut list in order.** A menu above it: best last, best first, as they happened, the choices automations have. **Checked:**
  14 cuts with the biggest last took 8 drags, with 4 cuts in view at a time. **Where:** `review.html`, `auto._in_order`. **Size** S.
  **Complexity** low. **Risk** low; the parts of a split cut stay together. **Value** medium.
- **P48. Build with the graphics card.** A setting that makes the video with the card's own encoder where there is one. **Checked:**
  the shipped ffmpeg has those of NVIDIA, AMD and Intel. The gain and the picture quality can't be measured without a card: try both on
  the owner's PC first. **Where:** `build.render_segment`, `join_batch`; never while the game runs. **Size** M. **Complexity** medium. **Risk**
  medium: cuts from both kinds are joined without rendering again. **Value** high with the 4K style, else low once P42 is there.
- **P49. Start with Windows.** A tick on the home page: the tool starts minimized, without opening the browser. **Checked:** automatic
  shorts and analysis only run while the window is open, and after it was closed for longer only the last session gets its short.
  Can't be tried here, only on Windows. **Where:** a shortcut in the Startup folder, `home.html`, `update.py` (its restart). **Size** S.
  **Complexity** medium. **Risk** low. **Value** high with automatic shorts.
- **P50. HDR recordings in the right colors.** **Checked:** in a short made from a test HDR recording, white came out at 58%
  brightness and light gray (75%) at 51%: washed out. Nothing in the tool looks for HDR. Only worth it if someone records in HDR. **Where:** `build.framing_filters`,
  `previews.py`, `upload._thumbnail`; the shipped ffmpeg has the filter for it (`zscale`), the cloud's hasn't. **Size** M. **Complexity**
  medium. **Risk** low: other recordings don't change. **Value** high with HDR, else none.

## Decided against

- **Blur names** (P31, 2026-12-23), the kill feed and chat areas blurred as a style option: not needed.
- **Correct a weapon without rendering again** (P23, 2026-12-23): `build.cut_file` names a cut after its
  label and weapons even when the style shows neither, so a corrected weapon renders it again. Leaving
  them out would save about 4 seconds per corrected cut, and could lose the only copy of cuts whose
  recording is gone (they are found by that name).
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
