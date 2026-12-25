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
   More than one short from a session, up to a number you set, while there are enough clips left (`auto.pick_all`): done the same day, asked
   for by the owner for evenings with several great streaks. Its shorts never share a clip, so it doesn't need "used before".
   *Run on all sessions…* (`auto.run_all`), asked for by the owner for those who start with the tool: every session the automation has
   made nothing from yet, after saying how many shorts that makes.
   Not done: only the last session runs by itself after the tool was closed for longer (the page makes the others with a click);
   a length for *New short* (the picker, `auto.pick`, could fill in its cut list too); titles that say it's a series.
6. **Upload help.** ~~A suggested title, description and tags from the short (kill counts,
   weapons, date) and a thumbnail frame, to copy into YouTube.~~ First part done 2026-12-18
   (`bf6/upload.py`; the Video tab's Upload help panel: Copy buttons, counters against
   YouTube's limits, the frame from the built video via the build's `timeline.json`).
   Text on the thumbnail (font, size, colors, position; drawn by the page; seven
   fonts included, and the PC's own) added 2026-12-22.

   **Uploading straight to YouTube: built 2026-12-24, hidden, waiting for Google.** *Upload to YouTube* in the
   Video tab (`bf6/youtube.py`, `web/youtube.js`) shows only with a `google-client.json` next to `run.py`, and no
   release has one. Tested against a stand-in for Google (`dev/fake_google.py`), not yet against Google itself.

   Done:
   - Signing in once, in your own browser (PKCE, 127.0.0.1), for two permissions: to upload, and to see which
     channel is yours. The token is encrypted for the Windows account (DPAPI) and is in no backup, log or update.
     *Sign out* withdraws and deletes it.
   - Before each upload a dialog: channel, title, private/unlisted/public, made for kids. Nothing else starts one:
     not an automation, not the phone.
   - In pieces, with progress and *Cancel*; goes on after a lost connection, also after a restart. The same build
     again only after a warning. Public and unlisted mark the short as posted; private keeps the link.
   - The thumbnail goes along, once YouTube has processed the video (the API takes them for Shorts since
     2026-11-03). If YouTube doesn't take it, the page says to set it by hand.
   - For Google's reviews: the website (`docs/`: homepage, privacy policy, terms) and `google-review/`: the owner's
     steps, answers for both forms, the script of the demo video. Nothing is published or sent.

   Waits for the owner, then Google (the steps are in `google-review/README.md`):
   1. The Google project and its client file: then it works for the owner, and up to 100 listed test users, who
      sign in again every 7 days.
   2. The app verification, for everyone else. Without it: a warning, and 100 new users in all. It needs a homepage
      on a domain of one's own, proven by DNS: `bf6.rats3g.net` (decided 2026-12-24; the owner's domain, at Cloudflare), which
      GitHub Pages serves. Google says up to 10 days.
   3. The compliance audit, only for more than the default quota.

   Then, for the release: the client file from a GitHub Actions secret into the program itself (`_internal`; not
   next to it, where an update leaves such a file alone and it would never reach those who update), `build.ps1`'s
   check for it changed to match, the note taken off the homepage, a section in the README.

   What Google's documentation says (read 2026-12-24; this section was out of date):
   - [The private-only lock is gone](https://developers.google.com/youtube/v3/revision_history) since 2026-11-02:
     a project without the audit can upload public and unlisted videos. A video sent without a visibility is
     public now, so the tool always sends one.
   - [Quota](https://developers.google.com/youtube/v3/determine_quota_cost): 100 uploads a day for each project,
     counted by themselves, and 10,000 units for everything else (a thumbnail costs 50). Not 1,600 units an upload
     and 6 a day, as it was until December 2025. All users share it. Channels have a daily limit of their own too.
   - [The audit](https://developers.google.com/youtube/v3/guides/quota_and_compliance_audits) is only how to get more quota.
   - [Verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification):
     first the branding (domain, homepage, privacy policy), then the two "sensitive" permissions, with a video.
   Not done: choosing a playlist, a time to publish or another category than Gaming; seeing later whether a video
   was made public in YouTube Studio (a private one is marked as posted by hand).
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

## Picked (2026-12-24)

The owner kept six of seventeen proposed features for now, and asked for text to speech (P51). P36 was asked for later that day.
What is crossed out is done. Size, complexity and risk as in the section above. Pictures are mock-ups on the real pages, with test patterns for clips, unless they say otherwise. "Real clips"
are the 24 regression recordings (`tests/eval/expected.csv`: 46 multi-kills). Times were measured on a 4-core cloud machine, on test patterns.

- ~~**P34. Leave out the quiet parts.**~~ Done 2026-12-24 (`shorts.without_quiet`, `web/quiet.js`): a button in the cut
  editor takes out what is more than 1 s after a kill and more than 1.5 s before the next one in the cut (a gap that saves less than
  0.5 s stays), and puts it back. Stored as the rows of a split cut with a mark (`quiet` in `cutlist.csv`), so that the pages show
  them as one card, with its real length. The kill counter stays on over what is left out. A recipe's *Leave out quiet parts*
  (`leave_out_quiet`, off) does it for every cut accepted from then on, on the PC, on the phone and in automatic shorts.
  On the 24 real recordings a multi-kill goes from 13.1 to 9.5 s on average. An export of one video per cut has it as one
  video; the timeline for DaVinci Resolve has a clip per part. Not done: a button for it on the phone, or for all the cuts of a
  short at once; other seconds than these.
  ![Five kills in 25 seconds, and in 15](docs/ideas/leave-out-quiet-parts.jpg)

~~**P41. Recordings you're done with.**~~ Done 2026-12-24 (`bf6/recordings.py`, `bf6/recycle.py`): the *Disk use* page says what the
recordings take and lists those without kills, and those with only moments that are posted or skipped, to watch, tick and move to the
Recycle Bin. What keeps one off the list is `recordings.KEPT`; all of it is checked again just before each file.
**Found on Windows:** asked to recycle, it deletes for good, without a word, what is too big for the bin, on a network drive, or with the bin
switched off; and a bin that is too full drops its oldest files later. All four are refused. Should Windows delete a file all the same,
a hard link made just before brings it back. A short's folder that the bin can't take now goes to `shorts/.deleted/`: it was lost too.
Not done: emptying the bin (the space is only free then); drives without hard links (exFAT) are refused; copies of a recording aren't counted.

~~**P42. Quick draft, and cancel a build.**~~ Done 2026-12-24. *Cancel* on the home page's card and the review page stops a build
that runs (`Jobs.stop_build`, as the phone does), or says that it's too late. *Quick draft* (`build.draft_short`; beside *Build* on the review
page) makes the short with a short side of 540 pixels, to check transitions, music, intro and outro. It waits in line with the builds and plays in
the Video tab, marked "Draft". Decided with the owner: one per short; it and its cuts are in `work/drafts/` only, all of which *Clean up*
may delete; it never counts as the built video. Its cuts keep the style's frame rate, or motion couldn't be judged.
**Measured:** a short of 5 s (two cuts from 1440p60 test patterns, slide transition, title card, kill counter, watermark, music, intro): draft
6 to 7 s, `vertical-1080p` 46 to 54 s, `vertical-4k` 162 s; a second draft with one cut trimmed 3 to 4 s.
Not done: a draft from the phone.

![Quick draft beside Build](docs/ideas/quick-draft.jpg)

**P45. Subtitles from what is said, a color per track.** Speech to text for one or more of a recording's audio tracks, drawn on the video:
your microphone in yellow, the voice chat in blue, say. All on the PC: nothing is sent anywhere.

- **Tracks.** Tick which tracks get subtitles, by their name as `audio_tracks` does ("Mic", "Discord"), each with a color and a place of its
  own, so two people talking at once are two lines that don't jump. The owner will record the voice on a track of its own, so a mixed
  track isn't a goal. Everyone in a voice chat is on one track and gets one color: telling them apart isn't part of this.
- **Correcting.** *Make subtitles* on the review page, for a cut or the whole short; then a list beside the cut with time, color and text, to
  correct, move or remove. Corrections are kept with the short, also after a new build. A switch in the style makes them in automatic shorts.
- **Look.** Font, size and position in the style's form, above what YouTube puts at the bottom, live in the preview. Long lines wrap.

**Which model.** Suggested: Parakeet Ultra, Moondream's further training of an NVIDIA Parakeet. The owner knows Parakeet Unified and Whisper Turbo.
Both users have a 16 GB NVIDIA card; without a card the Parakeets are still quick. Measured on 325 s of real people talking in meetings on
headsets (AMI, 890 words), on 4 processor cores and no graphics card, all in the same program (8-bit models):

| | Download | Wrong words | 25 s of talk took | Languages |
|---|---|---|---|---|
| Whisper base (60 MB in ffmpeg's format) | 85 MB | 17.0% | 1.5 s | 99 |
| Whisper Turbo | 886 MB | 12.8% | 16.9 s | 99 |
| Parakeet Unified | 731 MB | 11.1% | 2.9 s | English |
| **[Parakeet Ultra](https://huggingface.co/moondream/parakeet-ultra)** (CC BY 4.0: name its makers) | 740 MB | **9.3%** | **2.6 s** | 25, European |

With 890 words, a point or two between models can be chance. For all the talk in a 3:00 short that is about 20 s with a Parakeet and 2 minutes
with Whisper Turbo, without a graphics card.

The [Open ASR Leaderboard](https://huggingface.co/spaces/hf-audio/open_asr_leaderboard) has them in the same order: on average
Whisper Turbo 7.8% and Parakeet Ultra 5.3%, and NVIDIA [gives 5.9%](https://huggingface.co/nvidia/parakeet-unified-en-0.6b) for Parakeet
Unified on its tests. Not measured: a graphics card, and real voice chat with game words. A short list of game words given to Whisper base
turned "God him" into "Got him": worth trying with the weapon names. ffmpeg's filter has no option for one; transcribe.cpp has, not tried with Parakeet.

**When a line is said** matters as much. On made-up squad talk with silence in between, Parakeet Ultra began each line 0.1 to 0.4 s early
and Unified 0.3 to 0.6 s late; both Whisper models put lines up to 5 s early or let them stand
for 11 s too long. So take the start from the sound's level, or cut the track into its spoken pieces first, whichever model it is.

**How:** ffmpeg's own [`whisper` filter](https://ffmpeg.org/ffmpeg-filters.html#whisper-1) runs any Whisper model, Turbo too, and the build
that ships can use the graphics card for it (Vulkan), but it can't run Parakeet. [transcribe.cpp](https://github.com/handy-computer/transcribe.cpp)
(MIT) runs both: its Windows library is 18 MB, with Vulkan, and gives a time for every word. Try it first, on the owner's PC. The model is
downloaded at first use, with its checksum. Whisper Turbo stays the choice for a language Parakeet lacks.
Draw with `drawtext`, as the other texts: fonts, colors and the preview are there (P27). ffmpeg's subtitle filter (`ass`) could light up each
word as it's said, but it takes another font without a word when the name is off (our Montserrat calls
itself "Montserrat Thin"), and reads every file in a font folder, the `.woff2` ones that crash the Windows ffmpeg too: it needs a folder with
only the font used. Drawing added about 0.1 s per second of video.
YouTube [asks no AI label](https://support.google.com/youtube/answer/14328491) for making captions. What friends say in a voice chat ends up in a
public video: the page should say so once.
**Where:** a new `bf6/speech.py` (tracks from `audio.py`, results in `work/`; never while the game runs), a file in the short's folder
(`backup.SHORT_HAND`, `auto.untouched`), `build.cut_filters` and `cut_file` (only when there are subtitles), `web/style.js`, `review.html`,
`disk.py`. **Size** L. **Complexity** high. **Risk** low: an option, off by default. **Value** high with a voice on a track of its own, else little.

![Two subtitles at once, a color per track](docs/ideas/subtitles-by-track.jpg)

**P48. Build with the graphics card.** A setting that makes the video with the card's own encoder where there is one. **Checked:**
the shipped ffmpeg has those of NVIDIA, AMD and Intel. The gain and the picture quality can't be measured without a card: try both on
the owner's PC first. **Where:** `build.render_segment`, `join_batch`; never while the game runs. **Size** M. **Complexity** medium. **Risk**
medium: cuts from both kinds are joined without rendering again. **Value** high with the 4K style, else low now that P42 is there.

**P49. Start with Windows.** A tick on the home page: the tool starts minimized, without opening the browser. **Checked:** automatic
shorts and analysis only run while the window is open, and after it was closed for longer only the last session gets its short.
Can't be tried here, only on Windows. **Where:** a shortcut in the Startup folder, `home.html`, `update.py` (its restart). **Size** S.
**Complexity** medium. **Risk** low. **Value** high with automatic shorts.

**P51. Text to speech.** A generated voice reads a text you type on a cut ("wait for the grenade"), over the game, which goes down while it
speaks. *Read aloud* beside the cut's own text (P8), or a text that is only heard; voice and speed in the style, and a button to listen
before building. Made on the PC, and only again when the text or the voice changes.

**Still open: which voice.** The owner found Kokoro too robotic, so it is out, and has a clip with the same lines by Qwen3-TTS and Chatterbox
Turbo to choose from. Both users have a 16 GB NVIDIA card:

| | Good at | Graphics memory | License | |
|---|---|---|---|---|
| [Qwen3-TTS 1.7B](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice) | told in words how to say it ("excited, shouting to friends") | about 6 GB, others say | Apache 2.0 | **suggested**; 9 voices |
| [Chatterbox Turbo](https://huggingface.co/ResembleAI/chatterbox-turbo) | `[laugh]`, `[chuckle]` in the text | less | MIT | quickest here; marks its sound as generated, not audibly |
| [VoxCPM2](https://huggingface.co/openbmb/VoxCPM2) | a voice made from a description | about 8 GB | Apache 2.0 | not tried |
| [Higgs TTS 3](https://huggingface.co/bosonai/higgs-tts-3-4b) | many emotions | not looked up | free for creators who credit it, not in a product | not tried |
| [Fish Audio Drama 3](https://huggingface.co/fishaudio/drama-3) | first in blind listening tests | about 24 GB at its smallest | its own | doesn't fit the cards |

**Checked:** on 4 processor cores without a graphics card, Qwen3-TTS took 6 to 7 s per second of speech (20 s for a line of 3 s) and
Chatterbox Turbo 2 to 3 s once warm (7 s). A graphics card wasn't tried. ffmpeg lowered the game while a voice spoke (`sidechaincompress`), by 16
dB with the first settings tried; less will sound better.
Blind tests ([Artificial Analysis](https://artificialanalysis.ai/text-to-speech/leaderboard/provider-voice/open-weights))
put the older Chatterbox below Kokoro and don't list Qwen3-TTS: go by ear.
**How:** both come as Python packages of 1.5 GB: far too much to ship. [audio.cpp](https://github.com/0xShug0/audio.cpp) (Apache 2.0) runs both on
Windows, with NVIDIA cards, from a 2.8 GB file for Qwen3-TTS. Not tried yet. It runs Whisper Turbo and an older Parakeet too, so it could serve P45.
**To watch:** a text that takes longer to say than the cut lasts: say so while typing. The voice goes in before the loudness is
set. YouTube [wants a label](https://support.google.com/youtube/answer/14328491) for realistic AI content, such as a real person appearing to
say what they didn't; it names neither game videos with a generated voice nor general voices, except that your own cloned voice and game
footage need none. So no cloning of other people's voices, and a line about it in the upload help.
**Where:** a new `bf6/voice.py` (the download and the separate program shared with P45), `shorts.CUT_FIELDS`, `build.render_segment` and `cut_file`
(only when a cut has a voice), `presets.py`, `web/style.js`, `review.html`, `disk.py`. **Size** L; M once P45 is there. **Complexity** medium.
**Risk** low: an option, off by default. **Value** medium: to tell a story without speaking, or without a microphone.

- ~~**P36. Pick the thumbnail's frame.**~~ Done 2026-12-24 (`upload.own_frame`, `frames_view` and `strip`; `Thumb.strip` in
  `web/thumb.js`, for the PC and the phone): a strip of the short under the thumbnail, the kills marked, to drag along. It was always
  0.3 s after the biggest moment's last kill. Kept in `thumbnail.json` as a moment and a time in its clip, so moving, trimming and
  building again keep the frame. Tested in Chrome, also at phone sizes; not yet on a real phone. Not done: frames of an intro or outro.

  ![The strip on the PC and on the phone](docs/ideas/pick-the-thumbnail-frame.jpg)

### Left out for now

Proposed with the ones above and not picked, but not turned down either. What was measured for each, and the pictures: `git show e958b30`.

- **P35** Make it fit: trim all cuts at once to 3:00 or 1:00. **P37** Undo every change to the cut list.
- **P38** A short from the last session. **P39** Music: where it starts, and hear it before building. **P40** Your own lines under every description.
- **P43** Slow motion on the last kill. **P44** Save one moment to share. **P46** A moment without a kill. **P47** Put the cut list in order.
- **P50** HDR recordings in the right colors.

## Proposed (2026-12-25, not decided yet)

Four big ideas were tried out and shown to the owner the same day. Two were turned down (P52 and P54, see *Decided against*), P53 became another feature,
and P55 waits. Nothing here is agreed to be built yet.

**P53. Squad edit: a whole game from four views, for DaVinci Resolve.** The owner made such a video by hand ("Do tanks need a buff? - RedSec Quad POV", 19:50).
This is to take the slow part out of the next one: the tool makes the first version of the edit, the owner finishes it in Resolve. Long videos, not shorts: showing
several views at once in a highlight clip was turned down.

**By hand it goes like this, and all three take long** (the owner, 2026-12-25): find every kill of all four and put a marker on it, in a color per player, to decide more easily; decide
which view to show; cut all four clips at that point and switch off all but the view of who gets the kills. The steps below do the same, in the same way.

1. **Pick the game**: a folder with one recording per player, and each player's name in the feed. Their kills never get into the owner's moments, stats or
   automatic shorts.
2. **Lined up by itself**: the recordings show the same feed lines, and those say by how much each one starts later. The frames around a line make it exact.
3. **A first cut**: the view of who gets a down or a kill next, from a few seconds before it. Never someone who is dead while another one is alive, no view shorter than a few
   seconds, and back to the owner's own view when nothing happens. Long stretches in which nobody in the squad is in a fight are marked, and left out if you want. Where two
   players score at the same time it picks one, and marks the place in a color of its own: those are the ones to look at, the rest is clear.
4. **Into Resolve** as two timelines. *First cut*: all four views on tracks of their own, in line, cut at every change, with only the picked view switched on. Another view
   is then a matter of switching clips on and off. *All four*: the same without cuts, to make a multicam clip of. Both have markers for downs, kills, deaths and squad wipes, with the
   player's name in a color per player.
5. **Sound**: every recording has several audio tracks (game, microphone, Discord, everything mixed). You pick the useful ones for each player, by name and by listening; only those get into the timeline, each on a
   track of its own, named by player and kind. For each you say how it goes: *with the view* (cut with the picture, on only while that player's view is shown: the game) or *always on* (the voices). To start with: the game with the
   view, every player's own microphone always on, and Discord off, as it has the other voices once more and they would echo. Without microphones, one player's Discord is on, yours if it's there.
   The choice is remembered per player for the next game.

**Checked:** in a battle royale recording a second one was made out of the first (smaller, compressed again, started later), and lined up by the feed alone: 14.66 s found for 14.55 s, and
52.36 for 52.30. Three recordings of other modes: 0.09 to 0.13 s off. That's from 3 looks a second, so the step to the exact frame is still to be made. The timeline file is of the kind
`bf6/export.py` writes now, with one video track. In a search no tool was found that picks the view by who is in a fight; GameSloth and Game Viewer line up recordings of a squad.
**Kills:** `detect.py` finds the recording player's own kills, so four recordings with four names give everybody's. It already finds all kills on the list in the regression clips of two players.
In battle royale it counts a down and the kill after it as two (the clip of 2026-12-16, 84.83 and 86.17 s: the same victim): here they must be told apart, by the icon before the victim's name.
**Colors:** [a developer reports](https://github.com/yusufipk/OpenFrame/pull/112) that Resolve 20.3 shows every marker of a timeline file in blue, whatever the file says. Markers in colors go in a file of their own (in the Media Pool, right-click the
timeline, *Timelines > Import > Timeline Markers from EDL*). How it writes a color isn't in its manual as far as found: export the markers of a timeline that has some in colors, and look.
**Not checked:** four real recordings of one game; whether all four feeds show the same lines when the squad is far apart (the voice chat in the recordings could help then); how Resolve takes
clips that are switched off. A live multicam clip can't be counted on to come through a timeline file: guides say it arrives flattened or not at all. Forum posts say that Resolve can
make one of a timeline (*Convert timeline to multicam clip*), not what happens to its cuts. Hence two timelines.
**First, before building:** try it on that game, on the owner's PC. The owner still has the original recordings, and many versions of the Resolve project, saved at each major change (2026-12-25). Only read those,
and work in `build/` with a sandbox for `BF6_ROOT`.
1. Line up the recordings, and check it by frames of the same kill in all four. Find everybody's downs, kills and deaths, and check a sample in the video. The owner's own markers are the measure, from the last
   version that still has them (they were deleted on the way): which are missing, which are extra? In Resolve: right-click the timeline in the Media Pool, *Timelines > Export > Timeline Markers to EDL*. It leaves out markers that are on clips.
   That file also shows how Resolve writes a marker's color.
2. Make the first cut, and compare it with the last version of the project (*File > Export > Timeline*, FCP 7 XML): how often does it show the view the owner picked, how much of what it leaves out did the owner
   leave out, and which audio tracks were on? Without that the rules of steps 3 and 5 are a guess. Adjust them to what the owner did.
3. Make a timeline of about 2 minutes to open in Resolve, as `dev/resolve_test.py` makes: four views cut at each change with only the picked one on, the picked audio tracks, and a file with markers in a color per player.
**How the throwaway reader read everybody's lines:** average a line over the time it stands there: the text stays, the background goes. Read all names of a recording as one picture: 6 s for 2 minutes
instead of 25, just as good. A game has few players, seen many times: the reading seen most is the name. To line up: every pair of lines with the same two names (80% alike) gives a
difference in time, and the difference that most pairs agree on is the right one.
**Where:** a new `bf6/squad.py` (the game, lining up, the first cut) with a page of its own, `detect.py` (`player_name` per recording; downs apart from kills, by the icon in the line), a feed reader that keeps
everybody's lines (a throwaway one was good enough to line up, but found only 129 of the 175 kills of the player who recorded), `export.py` (`timeline_xml` with several video tracks; it already links every audio track of a recording and switches off those not used), `audio.py` (tracks by name), `recordings.Facts` (a game being edited
keeps its recordings). **Size** L. **Complexity** high. **Risk** low for what exists, medium for the first cut being one you'd rather start over. **Value** high for each such video.

![Four recordings in line, the view picked at each moment, and the timeline for Resolve](docs/ideas/squad-edit.jpg)

**P55. What viewers watched** (waits). YouTube's line of who still watches, over the cuts and kills of a posted short: "Cut 3 lost the most. 4 s pass before its first kill."
The owner found it interesting, but not clear what to do with it. Fair: a posted short can't be cut again, so it only helps the next one, and only with three things that the tool can change: how long
before the first kill a cut starts, how long a short is, and which kinds of moments go first. That takes many shorts with many views each. Take it up again once shorts are posted regularly,
and then as a suggestion for a recipe ("start cuts 1.5 s before the first kill"), not as a page of graphs.
**Good to know then:** Google gives [100 points for each video](https://developers.google.com/youtube/analytics/dimensions), with [how many still watch and how many stop there](https://developers.google.com/youtube/analytics/channel_reports)
(not checked for Shorts). It needs a third permission (`yt-analytics.readonly`), another review by Google, and other words in `docs/privacy.html` and `google-review/verification-answers.md`, which can stay as they are until then.
`youtube.json` would have to keep the timeline of the video that was sent, as a later build replaces it.

## Proposed (2026-12-25, second round, not decided yet)

Three big ones, asked for by the owner: few, worked out, and in a search not found in another tool. Each was tried out first. Nothing here is agreed. Size,
complexity and risk as above. The regression recordings show only the kill feed, so the scenery in the pictures, and the footage that P57 was measured on, is from
[a public recording of Counter-Strike](https://huggingface.co/datasets/TeaPearce/CounterStrike_Deathmatch) with every kill marked (MIT license): 15 minutes, 16 frames a second, 280 pixels wide.

**P56. Every gun.** A challenge that runs by itself and makes a series: "a triple with every gun in Battlefield 6". The tool knows which gun made each kill, so it can keep the score, and it has the video that proves it.

- **The wall**: a page with every gun by class. Lit up with its number and its best moment (plays on hover) once you've done it, else how close you were ("2 of 3"). Another goal is another challenge: 5 kills in one
  moment, a streak of 10, only sidearms, or one magazine (P58). From all your recordings, or from today on.
- **After you play** it ticks off by itself: "New: KORD 6P67, gun 10 of 58", on the home page and in Windows' notification. If you want, it also makes and builds that gun's short, as automatic shorts do.
- **The episode**: the moment, with the gun's picture, its name, "Gun 10 of 58" and a bar on the video, and the title "A TRIPLE with every gun: KORD 6P67 (10/58) | Battlefield 6". A number never changes once its short is posted. A better moment
  later on replaces the one on the wall, not the posted short.
- **For tonight**: the guns that are left, the closest first, also on the phone page, for when you pick a loadout.
- **The end**: one video with every gun. At 3 s each, 58 guns are 2:54, so just a Short; or a long one in 16:9 with YouTube chapters per gun.
- **Decided unless you say otherwise**: only kills with that gun count, all in one moment, with other kills allowed in between. A gun whose name isn't sure waits for the kill check page. A gun that a season adds counts from then on ("of 59").

**Today** you'd do it by hand: 58 recipes, as an automation names no weapons, and your own list of numbers. The *Records* tab can't keep the score: a gun's best moment counts the kills of the other guns in it. In the regression recordings it
says 5 for the SGX, where 1 of the 5 is the SGX's, and 6 for the grenade, also with 1.
**Checked** on the owner's 18 regression recordings (133 kills): 14 guns, 13 with a double, 10 with a triple, 6 with five; three are one kill short of a triple. `assets/weapons.txt` lists 58 guns, 32 of which have icons; a gun without one is named
once on the kill check page. Those saved icons give a clean silhouette of 31 of the 32 guns, good enough for the page and the video. In the search: lists to tick by hand (camos, mastery levels), none that look at your videos.
**Where:** a new `bf6/challenges.py` and `web/challenges.html`, `auto.py` (`Runner`, after the automations: which one gets a moment that both want is to be settled), `upload._title`, `build.cut_filters` and `cut_file` (the picture and the bar, only when there are), `stats.html` (the
numbers of *Records*), `phone.py`. Its file next to run.py goes in `backup._sources`, `restore`, `update.PROTECTED` and .gitignore, and in `rename.py`, as it holds weapon names. **Size** L. **Complexity** medium. **Risk** low: a page of its own. **Value** high: a reason for
the next video, and for viewers to come back.

![The wall with what 18 recordings hold, and an episode](docs/ideas/every-gun.jpg)

**P57. Cuts hidden in your turns.** A short that looks like one take. In a shooter you turn all the time. Where one clip ends in a turn to the left and the next begins in one, just as fast, the eye takes it for one movement. Editors look for such places by
hand (a whip pan); the tool can find them, as it has 10 s around every moment.

- **On the review page**: *in your turn*, among the transitions of a cut, or for the whole short at once. It moves the Out of one cut and the In of the next, at most 5 s from the kills, and says "4 of 5 cuts hidden". Where there is no turn that fits it stays a normal cut. One *Undo*
  takes it all back, and you can still drag.
- **Order**: "another order gives 5 of 5", with the best still last.
- **Loop**: the end runs into the start in the same way, so a Short that plays again shows no seam.
- **A short blur** along the turn, about 0.1 s on each side. A style can have it all switched on, so automatic shorts can too.

**Today**, at a join of a short with the usual 3 s before and 2 s after, the picture changes 3.4 times as much as between two frames around it.
**Checked:** cut in a turn that is 1.8 times, and the blur takes another fifth off the jump. Without the blur the movement goes on, but you still see the place change. The turning speed is read from the picture; it agrees with the recorded mouse (correlation 0.5 to 0.7). Of all pairs of the 49 moments in the
footage 31% had a fast turn that fits (1.5 screen widths a second or more), 46% with 1 or more. Of 8 clips that hides 2 to 3 of the 7 joins as they come, and 4 to 5 in the best order. Shorts don't get longer: 2.5 s after the last kill and 2.6 s before the first, in the middle case.
The tool as it is built such a short, by only setting In and Out: the joins were on the right frames. Finding the turns takes 2 s for a preview of 20 s, the blur next to nothing (5.0 instead of 4.8 s for a cut of 6 s).
**Not checked:** Battlefield 6 itself. With another gun in hand after the cut, or while aiming through a scope, it will show more: prefer the same gun. The sound still jumps, and needs a short crossfade. **First, before building:** make one from the owner's own recordings, with a
script, and look at it on a phone.
**Where:** a new `bf6/turns.py` (from the 360p previews, kept in `work/`), `shorts.parse_transition` (a kind that is as long as a hard cut), `build.cut_filters` (`avgblur`, sideways only) and `cut_file` (only when there is a blur), `auto._cuts`, `review.html` (`trOptions`), `web/style.js`
(`drawStyled`). **Size** L. **Complexity** medium to high. **Risk** low: without it nothing changes, but quiet parts left out and *End before I die* set In and Out too. **Value** high, if it looks on your recordings as it does here.

![Two joins now and proposed, and the review page](docs/ideas/cuts-in-your-turns.jpg)

**P58. Count the bullets.** The game shows how many bullets are left, in the corner at the bottom right. A vertical short cuts that corner off, and the tool never looked at it. Read, it gives moments that a list of kills can't: 5 kills with one magazine, or the last one with the last bullet.

- **On the video**: the magazine drawn large, with a number and a bullet for each, emptying as you shoot and red for the last five. It's what makes people watch to the end: will it be enough?
- **Found for you**: "one magazine" and "last bullet" on the cards, as a filter and in a recipe, so an automation can make "One magazine" shorts. With P56, one magazine with every gun.
- **In words**: "PENTA kill, ONE MAGAZINE with the M4A1", in the title, the title card and the thumbnail's text.
- **In the stats**: bullets per kill for each gun, and whether that gets better.

**Today** the titles of single multi-kills are all alike: "PENTA kill with the M60 | Battlefield 6" and so on, for 35 of the 36 in the owner's regression recordings.
**Checked** on three pictures of the game in [an article about its icons](https://techwiser.com/battlefield-6-icons-symbols-meaning/): the number is large, at the same place in both multiplayer ones, in one plain font, and was read right in all three at 60% of the size it has in a 1080p recording. Then the digits from
those pictures were put over scenery from the regression recordings and saved as video: 240 of 240 numbers right. That is with 4 of the 10 digits (1, 2, 3, 9) and a guess at how see-through the box is.
**Not checked:** a real recording, a swaying HUD, how often one magazine happens. The usual sizes of a magazine differ (a machine gun's 100 are no feat), so a moment should count by how rare it is for that gun. A number that goes up is a reload, unless another gun is in hand: the gun's picture beside the number tells. Health is
a thin bar at the bottom left, and was cut off in those pictures: "won with almost no health left" would be the next thing to look at.
**First, before building:** read it in five of the owner's recordings and look at 100 numbers. If reading fails, the corner itself can still be pasted into the short, as `crop-feed` does with the kill feed.
**Where:** a new `bf6/ammo.py` (after detection, around the kills only; old recordings once, as for deaths), `moments.FIELDS`, `presets.py` and `web/recipe.js`, `build.cut_filters` and `cut_file` (only when it's on), `web/style.js`, `upload.py`, `stats.py`, `review.html`, a regression list with full-screen
recordings (those there now show only the feed). **Size** L. **Complexity** high. **Risk** low: another reader beside the ones for kills, which stay as they are. **Value** high: a new kind of moment, and something to watch in every short.

![The magazine in a vertical short, and the review page](docs/ideas/count-the-bullets.jpg)

**Looked at and left out**, as others have it: moments your squad laughed or shouted at ([Discord](https://www.dexerto.com/entertainment/discord-can-now-automatically-save-gaming-clips-when-your-friends-start-laughing-3430835/) saves those by itself since November 2026), and saving a clip at your kills while you
play ([SteelSeries Moments](https://steelseries.com/blog/how-to-capture-battlefield-6-clips) does it for this game).

## Decided against

- **Stories from the kill feed** (P52, 2026-12-25): paybacks, avenged squadmates, duels and squad pushes, found by reading everybody's lines in the feed. Could be made, but
  too weak to carry a short. The one the owner could see working is the same player killed 10 times in one game. A rough count in the 24 regression recordings, of about 2 minutes each, had 5 at most
  in one of them. It would need a count over all recordings of a game, and victims' names are read roughly.
- **Race** (P54, 2026-12-25): two moments one above the other, to see which weapon gets 5 kills first. It proves nothing about the weapons, only how well two clips went.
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
- An automation with little room between *at least* and *at most* (1:00 to 1:00, say) may find no clips that fit it
  exactly, and with *Save them up* waits for good. Its preview shows it ("0:54 of the 1:00 it needs").
- A cut whose Out is exactly on a kill (to 0.01 s) counts it, while the counter doesn't show it: the next part of
  a split cut, or the next cut when it counts across the short, goes from x1 to x3. *Split here* avoids it. Counting it
  right (`t < out` in `build.plan_short` and the review page's `offset`) gives such cuts another file name, so one
  whose recording is gone needs its old name looked up too.
- A title card still says what the whole moment was when the cut is trimmed: accept a triple, move its Out before the
  third kill, switch title cards on, and it says "Triple" (`{label}`, `{kills}` and `{weapons}` alike), while the counter
  stops at x2 and the suggested title says "DOUBLE kill". Your own text on the cut avoids it. Right would be
  `build.plan_short`'s `label` and `kills` by what the cut shows, as `upload._cuts` does, and the same in the live preview;
  the text is in the cut's file name, so here too the old name must still be found for a cut whose recording is gone.
