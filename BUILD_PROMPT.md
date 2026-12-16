Build a resumable Python tool in this folder that finds the kills in my Battlefield 6 gameplay clips, identifies the weapon used for each, and lets me review the moments and assemble highlight reels. Where clips are found is configurable (see Clip sources). Keep my involvement to a minimum: ask only where a step below says to.

## Setup
- Use ffmpeg/ffprobe, Python with opencv-python, and Tesseract. Install whatever is missing (I'm on Windows; winget is fine).
- Before writing any detection code, pull frames from 2–3 sample clips at moments with a kill on screen and look at them. Find: the kill feed; how my own kills are shown in it (my player name is <NAME>; check whether my lines are highlighted); whether the current weapon's name appears near the ammo counter; and whether the game shows its own multi-kill banner. Define crop regions as percentages of the frame, not pixels, so different resolutions work.

## Clip sources
- config.yaml in this folder lists where clips come from:
  ```yaml
  clip_sources:
    - clips/                                   # a folder: every video file directly inside it
    - "D:/Captures/Battlefield 6/**/*.mp4"     # a glob; ** searches subfolders
  exclude:
    - "**/*_trimmed.mp4"
  extensions: [mp4, mkv, mov]                  # used for plain folder entries
  ```
- Relative paths are relative to this folder. Expand ~ and environment variables. Use pathlib/glob so Windows paths with spaces work.
- If the same file matches more than one source, include it once (dedupe by fingerprint). A source that doesn't exist or matches nothing gives a warning, not an error.
- `--source <folder-or-glob>` (repeatable) on any analysis command replaces config.yaml's sources for that run.
- config.yaml is per-user and not committed. If it is missing, copy config.example.yaml to it.
- Everything downstream (kills, moments, cut lists) refers to clips by their fingerprint id, not by path. clips.json maps each id to its current path, so moving a clip between sources only updates the path.

## Data model
- clips.json: per clip, keyed by fingerprint id, include current path, the source it matched, duration, resolution, fps, and recorded_at. Take recorded_at from the timestamp in the file name if there is one, else ffprobe creation_time, else the file's modified time.
- kills.csv: one row per kill (clip, timestamp, recorded_at, weapon, method, confidence, manual). Detection writes it; I may hand-edit weapon names, and any edit by me or in the low-confidence review sets manual=true. Never overwrite rows for clips already processed.
- moments.csv: always regenerated from kills.csv. Kills in the same clip at most 5 s apart (a setting) form one moment: id (stable across rebuilds, e.g. clip fingerprint + first-kill time), clip, recorded_at, start (first kill − 3 s), end (last kill + 2 s), kill count, label (single/double/triple/…), weapons, lowest confidence, thumbnail, preview clip. Never store review decisions here.

## Incremental runs
- Kill detection and weapon identification are the slow stages and must never be redone for a clip that's already finished.
- Identify each clip by a fingerprint (file size + a hash of its first few MB), not by its name, so renamed or moved clips aren't reprocessed. A changed file with the same name is processed again.
- Record per clip, in clips.json, which stages have finished. Mark a clip done only after all its kills are written. Write files atomically (write to a temp file, then rename) so a crash never leaves partial results that look finished; a clip that was interrupted is redone from the start.
- Clips no longer found in any source keep their rows but are marked missing; don't delete their data.
- `python run.py --redo <clip|all> [--stage N]` deliberately reprocesses. When redoing, keep weapon names I corrected (rows with manual=true) by matching the new kills to the old ones within ±1 s.
- Cheap stages (moments, previews for new moments) may rebuild from kills.csv every run.
- At the end of each run, report how many clips were new, skipped, and redone.

## Analysis stages (each writes to disk and skips work already done)
1. Inventory: build clips.json.
2. Kill detection: sample frames from each clip (about 2–4 per second) and find the moments when a new line with my name as the killer appears in the kill feed. Detect my lines by highlight colour if there is one, otherwise by OCR of the killer name. Remove duplicates so each kill is recorded once.
3. Weapon identification, per kill (clips can include weapon switches, so never label a whole clip):
   - If the weapon name appears near the ammo counter, OCR it within ±2 s of the kill, take the most common reading, and fuzzy-match it against a list of BF6 weapon names.
   - Otherwise, crop the weapon icon from my kill-feed line. Resize crops to one standard size and compare them in grayscale/edge form, because the backgrounds are see-through. Group the crops by visual similarity. Show me one sample image per group and ask me to name it; if you're confident, propose a name for me to confirm. Save each named group as a template in icons/<weapon>.png. On later runs, match new crops against icons/ and ask me only about groups that match no saved icon.
4. Moments: build moments.csv.
5. Low-confidence review: list the kills with confidence below 0.7. Look at those frames yourself and fix the ones you can tell. Ask me only about the ones you still can't resolve.
6. Previews: for each moment, make a thumbnail and a low-res preview clip covering 10 s before the default start to 10 s after the default end (capped at the clip's edges), so trims can extend past the default padding.
Stop the automatic run here. Reel building happens only when I ask for it.

## Recipes, styles and reels
- recipes/*.yaml are reusable selection templates. Filter fields: recorded (from/to datetimes, or since: e.g. 18h), kills_min, weapons ("any" or a list), confidence_min. Plus: order (chronological or kills_desc), padding before/after, and style (the name of a style file).
- styles/*.yaml define presentation: output (resolution, fps, quality), default transition (any ffmpeg xfade type + duration, or "cut"), optional intro/outro clips, title cards (text template using {label}, {kills}, {weapons}; position; duration), overlays (kill counter, watermark), and audio (game volume, optional music track that lowers the game audio under it, loudness normalization).
- A reel is a folder reels/<name>/ containing recipe.yaml (its own copy), cutlist.csv, skipped.txt (rejected moment ids), and the rendered <name>.mp4.
- cutlist.csv columns: order, moment_id, in, out (absolute seconds in the source clip), transition (optional override of the style default).
- Create templates: recipes/triples-plus.yaml (kills_min: 3, any weapon), recipes/all.yaml (no filter), styles/montage.yaml (0.3 s fade, title cards on), styles/clean.yaml (hard cuts, no overlays).

## Commands
- `python run.py` runs analysis stages 1–6; `--stage N` reruns one stage.
- `python run.py new <name> --from <template> [--since 18h | --from-date ... --to-date ...]` creates a reel folder.
- `python run.py review <name>` starts a local web page (Python standard library is fine) with two views:
  - Candidates: moments matching the reel's filter that are in neither cutlist.csv nor skipped.txt, each with a thumbnail, preview playback, and Accept / Skip buttons.
  - Cut list: the accepted moments, with drag-to-reorder plus up/down buttons. Clicking an item opens a player with Set In (I) / Set Out (O) at the playhead, ±0.5 s nudge buttons, and Reset to the default padding. Also allow a per-item transition override and removal.
  Save every change straight to the reel folder.
- `python run.py build <name>` renders the cut list:
  1. Render each cut into a temporary file with identical resolution/fps/audio format, including its overlays. Cache by a hash of (source, in, out, style) so unchanged cuts aren't re-rendered.
  2. Join cuts in cut-list order with the transitions. Use concat with no re-encode when all transitions are hard cuts; otherwise apply xfade/acrossfade a few clips at a time. Add intro/outro.
  3. Mix music (lowering game audio under it), apply loudness normalization, and write reels/<name>/<name>.mp4.
  Warn if a transition is longer than the lead-in before the first kill of the incoming cut.

## Build order
Work in this order, testing each part on real clips before starting the next:
1. Stages 1–3 on 3 sample clips. Show me the kills found, with frame snapshots, so I can check that detection is right.
2. Stages 4–6 on all clips.
3. The review page.
4. Reel building.

## Finish
- Write a short README covering configuring clip sources, adding clips, starting a reel, reviewing, writing recipes and styles, and building.
- Run stages 1–6 on all my clips and report: number of clips and their date range, kills found, moments by label, kills per weapon, and how many were low-confidence.
