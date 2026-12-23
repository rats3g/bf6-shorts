# What to try

The least to try on every page and command in scope. Everything here has found a bug in this tool, or
is close to one that did (in brackets). Add a line for each new kind of bug: what to do, in general,
not the one place where it was.

## Unusual names, files and settings
- `'`, `%`, `[ ]`, `&`, `#`, `~`, spaces and other alphabets in: the tool's folder (`copy` has some), clip and folder
  names, names of shorts, recipes, styles and weapons, every text that is drawn on a video [% in a watermark,
  brackets in a clip folder]
- Clips without sound, with one track, damaged, empty, cut off, gone, still being recorded, very short
- Kills at the very start and end of a clip, two at the same moment, none at all [no picture at the end]
- Hand-written YAML: one value instead of a list, a wrong type, a misspelled key, an empty file. One bad file must not
  take the others with it [one bad recipe emptied the home page]
- A damaged or half-written file in `work/`: made again, never an error that comes back each run

## Mouse and keys
- Double-click every button, and click again while the first click is being handled [moment added twice]
- Hold every key of `Keys.list` down [N decided many kills]
- The keys with Ctrl, Alt and Shift; while typing in a field, while a dialog is open, while the video has focus
- Esc in every dialog; Enter in every field; Back and Reload on every page and tab: is what you were doing still there?
- Drag things where they don't belong: files, links, pictures, a row onto itself
- The whole way with the keyboard only; the page at 640, 960 and 1240 px wide, and zoomed to 150%

## One change, seen everywhere
- After each change, look at every other place that shows it: other pages, open tabs, counts, *changed* and
  *used in* marks, a built short, the phone [a weapon renamed, the moments not]
- The same fact on two pages: same number, same words?
- What the preview shows against a frame of the built video
- Every Undo: is all of it back, also after a second change, and after a reload?

## Two things at once
- Change, rename or delete a short while it builds, waits in line or exports; build again while its video plays
- The same short open in two tabs, and on the PC and the phone
- Close the tool while a page is open, then change something there: does it say so? Start it again: does it go on?
- Analysis running while kills are named, a weapon renamed, or a backup restored
- A file held open by another program while the tool saves it (Windows)
- Stop a build, an analysis or an export halfway: is a half-written file ever taken for a finished one?

## Numbers, dates and words
- 0, 1 and many: "1 kill", "no moments"; just under a minute, an hour, a day [0:60.0]
- Ranges include both ends; sessions past midnight; clips from another year; a clip dated in the future
- Splits, trims and removed cuts: do counts, lengths and times still add up? [the kill counter counted trimmed kills]
- Long names and texts: do they push buttons out of view?
- Error messages: do they say what to do, without code words?

## The servers
- Every address of the PC's server from another Host, and a POST that isn't JSON: refused
- Every address of the phone's server without signing in, and signed in with what it must not do (file paths, other
  shorts' names with `..`, the PC's actions): refused by the server, not just hidden
- Video ranges: the end, past the end, none

## The command line
- Each command with a wrong name, nothing to do, and twice in a row; after it, does the page show the same?
