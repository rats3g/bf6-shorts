---
name: eval-detection
description: Check bf6-shorts kill detection against the regression clips (24 feed-only copies of real recordings with known kills) - after any change to bf6/detect.py, bf6/weapon_text.py, bf6/names.py, bf6/weapons.py or the trackers, or when the user asks how well detection works. Reports missed kills, extra lines and changed weapons.
---

# Check detection against the regression clips

```powershell
.venv\Scripts\python dev\eval_detection.py                          # all clips, ~1 min (downloads ~140 MB once)
.venv\Scripts\python dev\eval_detection.py --player rats3g --clip KORD   # some of them
```

- The clips are feed-only copies (only the kill-feed corner, 3 samples per second) of real
  recordings by rats3g (steady HUD, weapon icons, 720p and 1080p, AV1) and Fluffalufugas
  (swaying HUD, weapon names as text; a January clip from when his name was drawn green).
  Why each clip is in the set: `tests/eval/clips.csv`. They are the GitHub pre-release
  `eval-data-v1`; `tests/eval/data.json` has the URL and SHA-256.
- Expected kills: `tests/eval/expected.csv` (kind kill / not-a-kill, true weapon, the weapon
  detection gave, whether a person checked it). Expected deaths and spawns (black screens;
  they split kill streaks): `tests/eval/lives.csv`. Exit code 0: no differences in either.

## When it reports differences

| Report | Meaning | What to do |
|---|---|---|
| MISSED | an expected kill wasn't reported | a regression unless the row is wrong: look at the video |
| EXTRA | a line was reported that isn't expected | a new false positive, or a kill found for the first time |
| WEAPON | the weapon changed, not to the true one | compare with the true weapon (shown) |
| BETTER | the weapon changed to the true one | fine (borderline icon matches can differ between machines) |
| FIXED | a known non-kill line isn't reported any more | good |

Look before deciding: the sandbox is `build\eval-run\<player>\` (its `kills.csv`, and
`work\snaps\`, `work\lines\` per clip id from its `clips.json`). For frames around a time,
read the clip with `bf6.detect.iter_feed` (the copies are 3 samples per second) or open the
original recording if you have it. Never relax expected.csv to make a change pass.

When a difference is right (checked in the video), accept it:

```powershell
.venv\Scripts\python dev\eval_detection.py --update     # then review and commit the diff of expected.csv
```

`--update` keeps checked kills that are now missed (they stay failures); set `checked` to
`yes` by hand for rows you verified. Fixes that change detection should also pass the unit
tests (tests/test_tracking.py, tests/test_detect_text.py) and, for big changes, a re-run of
the owner's library in a sandbox compared with their kills.csv.

## Adding clips

Maintainers with the original recordings: add rows to `tests/eval/clips.csv`, run
`.venv\Scripts\python dev\make_eval_data.py --find <folder> --version <N+1>`, upload the zip
as pre-release `eval-data-v<N+1>` (`gh release create eval-data-v<N+1> <zip> --prerelease`;
never a `v*` tag, which would build a program release), update `tests/eval/data.json`, run
the check with `--update` and check the new rows.
