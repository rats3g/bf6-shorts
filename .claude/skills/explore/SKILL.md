---
name: explore
description: Explore bf6-shorts for bugs, usability problems and feature ideas by using its real pages in a browser on test clips - fixes every bug it can reproduce (failing test first), writes checked ideas with pictures in ROADMAP.md, and ends with a top 10 plus prompts for the chats that will build them. Use only when the user asks to explore the tool or to look for bugs or ideas in general, e.g. before a release. Not for one known bug, and not for finding something in the code.
argument-hint: "[since the last release | <page or part>] [bugs only | ideas only]"
---

# Explore the tool

Asked for: $ARGUMENTS

| Asked | Explore |
|---|---|
| nothing | the whole tool |
| `since the last release`, `since v1.2.3` | what changed (`git log --oneline <tag>..HEAD`), and where that meets what was there |
| a page or part (`kill page`, `builds`) | only that |
| `bugs only`, `ideas only` | skip the other half |

Do it in this chat: no subagents unless the user asks for them. Decide what has a sensible default.

## 1. Before looking

- Start from the current `main`, on a branch. All tests must pass before you begin.
- Read ROADMAP.md to the end. Skip what is planned, done or under *Decided against*; *Known issues*
  are known. Read *Things that bite* in CLAUDE.md: many bugs were a rule there, broken somewhere else.
- Start on a test copy, never on the user's data:

```python
# build/explore/<name>.py
import sys; sys.path.insert(0, "<the repo>")
from dev.explore import CHANNEL, copy, picture, watch
from playwright.sync_api import sync_playwright

with copy("held-keys") as c, sync_playwright() as p:       # setup=fn(root) changes the copy first; phone=True
    page = p.chromium.launch(channel=CHANNEL).new_page(viewport={"width": 1240, "height": 800})
    seen = watch(page)                                     # errors that nothing on the page shows
    page.goto(c.url + "short/demo/")                       # kills/ presets/ weapons/ stats/ disk/
```

`python dev/explore.py serve [name] [--phone]` starts a copy to go through by hand. How a test signs a
phone in: tests/test_phone_page.py. More data: `unnamed_kills`, `two_spellings` and `feed_clip` in dev/synthetic.py.

Each script tries several things, prints one short line per result, and takes about a minute at most.
Look at screenshots at normal size (scale 1): they fill the context.

## 2. Look for bugs

1. **The checklist**: go through [checklist.md](checklist.md) for the part you explore. It is the least
   to try, not all there is.
2. **Then explore freely**, which finds what no list has. Use the tool as its user does, from new
   clips to a posted short, and follow up everything odd: a number that differs between two pages, a slow
   answer, a line in `watch` or `c.log`, a test that fails once.
3. Stop when the checklist is done and several new things in a row turned up nothing.

A bug is something you reproduced. What you only read in the code is a suspicion: try it.

## 3. Fix the bugs

One at a time, one commit each (`fix: ...`, in words the user would use):

1. Write the test and the fix. Look for the same mistake in other places, and fix it there too.
2. `python dev/explore.py prove tests/test_x.py::test_name`: the test must fail on the last commit, for
   the reason you expect, and pass now. (A fix in `dev/` itself can't be proved this way.)
3. Commit. A bug that is risky or large to fix, or where it's unclear what is right, goes in ROADMAP.md
   instead, with how to reproduce it.

Windows is where the tool runs. Ask of each fix and each finding what Windows does differently (files
that are open, paths, code pages): run the Tests workflow on the branch halfway too, not only at the
end. A test that fails there once is a finding, not bad luck.

## 4. Collect ideas

An idea goes in only after a quick check. Don't build it, and leave no code for it behind.

- **Is the problem real today?** Always: do it in the page, or measure it (clicks, seconds, pixels). Write
  down what you measured, not a guess. If it turns out to be a bug, go to step 3.
- **Would it work?** Only when that's in doubt: the smallest try that tells, such as one ffmpeg command.
- **A picture**, when there is something to see: change the real page with `page.evaluate`, take
  screenshots at `device_scale_factor=2` and join them with `picture(browser, [("Now", a), ("Proposed", b)],
  Path("docs/ideas/<name>.jpg"))`. Look at each one. The clips are test patterns: say so.

Few good ideas are better than many: leave out what you wouldn't want yourself.

In ROADMAP.md, in a new section `## Proposed (<date>, not decided yet)` before *Decided against*, most
useful first. Numbers go on from the highest `P` there and are never used twice. For each: what is
wrong today and what would change, **Where** (file and function), **Size** (S/M/L), **Complexity**,
**Risk** (what it could break), **Value**, what the check showed, and the picture.

## 5. Finish

1. Add a line to checklist.md for each new *kind* of bug, and commit it.
2. Run all tests, push the branch, run the Tests workflow on it (CLAUDE.md, *In the cloud*).
3. Report, for someone who doesn't read code:
   - the bugs fixed, worst first, in a sentence each, and what you couldn't check;
   - the **top 10** ideas (fewer is fine) in a table: number, what it gives, size, risk. Send their pictures;
   - **how to build them**: which ideas go together in one chat (same files) and which chats can run at
     the same time, what must be merged first, and a complete prompt to copy for each chat. A prompt
     names the P-numbers, settles the open choices, and ends with "Mark them done in ROADMAP.md and
     show me screenshots."
4. Ask to approve the merge of the fixes and ROADMAP.md into `main`.
