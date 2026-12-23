---
name: record-demo
description: Record a captioned screen video (mp4) of a bf6-shorts page or feature at work, on synthetic clips. Use when the user asks for a video, recording, screencast or GIF of a feature, wants to see a UI change in action (above all when they're on a phone or in a cloud session), or after building a UI feature that moves or updates live. For trying a page by hand use demo-review.
---

# Record a demo video

`dev/record_demo.py` plays a scene in the installed browser (Edge on Windows, Chrome elsewhere)
and writes `build/demo/videos/<scene>.mp4`. Each scene gets its own fresh synthetic library, so
nothing touches the user's real data.

```powershell
.venv\Scripts\python dev\record_demo.py --list              # the scenes there are
.venv\Scripts\python dev\record_demo.py style-live          # record one (about 1-2 minutes)
```

In the cloud: `/opt/bf6-venv/bin/python dev/record_demo.py ...`. It doesn't need Playwright's own
recorder or `playwright install`.

## A scene for another feature

Add a function taking a `Demo` to the script, with a docstring saying what it shows, and list it
in `SCENES`. `open_cut_list(d)` starts on the cut list; for another page, `d.page.goto(...)`, wait
until it has loaded, then `d.start()`. A scene that needs more than the synthetic library sets
`scene.setup = fn`, called with the library's folder before the server starts (`kill-undo`: kills
without a name). Steps:

| Step | What it does |
|---|---|
| `d.caption(text, wait)` | says what happens; one short line per step |
| `d.click`, `d.choose` (a `<select>`), `d.type` | move the pointer there and do it |
| `d.sweep(field, values)` | steps a number field, so what it changes moves |
| `with d.skip():` | leaves a wait (a build) out of the video |
| `d.page` | the Playwright page, for anything else |

- Keep it under a minute: one feature per scene.
- An open `<select>` list isn't in the video: say what is picked in the caption.
- The clips are test patterns. Say so, and don't draw conclusions about real footage from them.

## Before sending it

Look at it: make a contact sheet and read the picture, checking that captions cover nothing and
no step flashed or failed. A recording also shows glitches that tests miss: fix those first.

```
ffmpeg -y -i build/demo/videos/<scene>.mp4 -vf "fps=1/4,scale=640:-1,tile=4x4" -frames:v 1 sheet.png
```

Then send the mp4 to the user as a file.
