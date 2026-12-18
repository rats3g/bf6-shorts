---
name: demo-review
description: Start the bf6-shorts review page in a sandbox for the user to try by hand (synthetic clips, a copy of their library, or chosen clips analyzed from scratch), without touching their real shorts or data. Use when the user wants to try, test or see the review page or a review feature.
---

# Demo the review page

`dev/demo_review.py` makes a sandbox in `build/demo/<mode>/` and runs the review server
there with `BF6_ROOT`, so nothing the user does in the demo changes their real data.

## Pick the mode

| The user wants | Command |
|---|---|
| to try the page or a UI change, any data | `.venv\Scripts\python dev\demo_review.py` (synthetic, ~5 s) |
| their own moments | `... dev\demo_review.py --library [--recipe multi-kills] [--since 30d]` |
| particular clips (e.g. another player's) | `... dev\demo_review.py --clips "C:\path\a.mp4" "C:\path\folder" --player NAME` |

- The synthetic library: clip A has four named audio tracks (Full Mix, Battlefield, Discord, Mic;
  config default Battlefield) with a triple and a single; clip B has one track and a quad.
- `--clips` runs the full analysis in the sandbox: about half a minute per clip. Pick clips
  with the moments the user wants to see (e.g. from their kills.csv or moments.csv).
- `--recipe` picks which moments become candidates (recipes/: all, multi-kills, kill-streaks, marauders, kill-streaks-10).
- `--keep` reuses the last sandbox of that mode as it is (e.g. after a restart).

## Run it

Start it in the background (it serves until stopped) with `--no-browser` and a free port
(default 8780), wait for the line `bf6-shorts is open at http://127.0.0.1:<port>/short/demo/`,
then give the user that link and what to try. The page's Build button builds the short and
plays it on its Video tab; its Home link leads to the home page (which doesn't analyze in the
demo). To build from the terminal instead:

```powershell
$env:BF6_ROOT = "build\demo\<mode>"; .venv\Scripts\python run.py build demo; Remove-Item Env:BF6_ROOT
```

The video lands in `build\demo\<mode>\shorts\demo\demo.mp4`.

Stop the server (by its task id) when the user is done or asks.
