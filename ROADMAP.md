# Roadmap

Ideas for future work, agreed with the owner on 2026-12-17 (after v0.4.1). Most useful first.
Pick one per work session; update this file when something is done or decided.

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
