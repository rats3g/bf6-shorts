# What to try

The least to try on every page and command in scope. Everything here has found a bug in this tool, or
is close to one that did (in brackets). Add a line for each new kind of bug: what to do, in general,
not the one place where it was.

## Unusual names, files and settings
- `'`, `%`, `[ ]`, `&`, `#`, `~`, spaces and other alphabets in: the tool's folder (`copy` has some), clip and folder
  names, names of shorts, recipes, styles and weapons, every text that is drawn on a video [% in a watermark,
  brackets in a clip folder]
- Characters that a font lacks (emoji, Chinese) in every text that is drawn: in the preview and in the built video [boxes, while the preview showed them]
- Clips without sound, with one track, damaged, empty, cut off, gone, still being recorded, very short
- Kills at the very start and end of a clip, two at the same moment, none at all [no picture at the end]
- Hand-written YAML: one value instead of a list, a wrong type, a misspelled key, an empty file. One bad file must not
  take the others with it [one bad recipe emptied the home page]
- A damaged or half-written file in `work/`: made again, never an error that comes back each run
- Every data file damaged (zeros, cut in half, empty) and as another program saves it (Excel's `;`, UTF-16, dates; Notepad's
  mark in front): does every page say what is wrong, is the file left alone, can a backup be gone back to, and does
  it all go on once it's mended? [kills.csv saved by Excel stopped every page]
- A name typed at every place that takes one (page, command line, phone, a YAML file): the same rules everywhere, also
  for upper and lower case and the names Windows keeps for itself [a weapon that was there twice, `con.yaml`]
- A setting that one page refuses, set on another page or by hand: refused there too, with the same words? [dates in the wrong order]

## Mouse and keys
- Double-click every button, and click again while the first click is being handled [moment added twice]
- Double-click as slowly as people do (a quarter of a second between the clicks) where the row goes or moves: by the second
  click the next one is under the mouse [two kills decided, two cuts removed]
- A list that is made again under a pressed mouse button, or under the keyboard's focus, on every page [a click on the home page, just when a build ended]
- Press every button and key before the page has its data (hold back `api/...`), and *Save* while a picture is still coming [New left the page at *Loading*]
- Tab past the last field of every dialog: does it stay in the dialog? [it pressed buttons of the page behind]
- Hold every key of `Keys.list` down [N decided many kills]
- The keys with Ctrl, Alt and Shift; while typing in a field, while a dialog is open, while the video has focus
- Esc in every dialog; Enter in every field; Back and Reload on every page and tab: is what you were doing still there?
- Drag things where they don't belong: files, links, pictures, a row onto itself
- Type on while what you typed is being saved, or while the page loads something again [a title went back]
- The whole way with the keyboard only; the page at 640, 960 and 1240 px wide, and zoomed to 150%

## One change, seen everywhere
- After each change, look at every other place that shows it: other pages, open tabs, counts, *changed* and
  *used in* marks, a built short, the phone [a weapon renamed, the moments not]
- The same fact on two pages: same number, same words?
- What the preview shows against a frame of the built video
- Every Undo: is all of it back, also after a second change, and after a reload?

## Two things at once
- Change, rename or delete a short while it builds, waits in line or exports; build again while its video plays
- The same short open in two tabs, and on the PC and the phone; and restored, deleted or made again under an open page
- Pick one thing, then another, with the first answer coming in last (delay `fetch`): which one shows?
- Esc in a dialog that is at work, then the same dialog for something else: what does the end of the first do to it?
  [it closed the question about another short, or gave it the first one's error]
- Open every page while an analysis or a build runs, and leave it open: can it be used once that is done? [Disk use stayed grey]
- Something new made in the background while a page is open, with its list a second late: what does the page say of it until then?
  [the short an automation had just made was "renamed or deleted since"]
- Back, or a link to another part of the page, just as it draws itself again: does it go there? [the review page put the old address back]
- Slow down what the browser or the PC does for a page (fonts, a folder dialog): does the page say so, and go on meanwhile?
- Close the tool while a page is open, then press every button there: does each say so? Start it again: does it go on?
- Change every field that saves itself while the tool is closed, start it again and reload: is it all saved? [only the cut list was]
- A change that the tool refuses (a moment that is gone, a damaged file): does the page say why, or that it worked? [it offered an undo]
- The same file saved twice in the same moment [the second of two clicks on Save failed]
- Kill the tool in the middle of a build or an analysis: ffmpeg goes on by itself. Do the same again at once [a damaged
  cut, kept for good]
- Clips deleted, moved or locked by another program while the folders are looked through
- A file that is open just when it is deleted, not only when it is replaced (Windows refuses both) [a short stayed posted]
- A clip that goes away after something was made of it (a video, an export, its sound), then do that again: what can't be made any
  more must stay, and a page that is open must say why [an export took away the last copy of a cut]
- Analysis running while kills are named, a weapon renamed, or a backup restored
- A file held open by another program while the tool saves it (Windows)
- Stop a build, an analysis or an export halfway: is a half-written file ever taken for a finished one?

## Numbers, dates and words
- 0, 1 and many: "1 kill", "no moments"; just under a minute, an hour, a day [0:60.0]
- Limits at their very ends: can what they ask for be reached? [an automation of at least 3:00]
- Ranges include both ends, a day all of its hours; sessions past midnight; clips from another year; a clip dated in the future
- A multi-kill in two recordings wherever the biggest one is picked [the thumbnail was of a smaller one]
- Splits, trims and removed cuts: do counts, lengths and times still add up? [the kill counter counted trimmed kills]
  And the words? [a title said TRIPLE with one kill left]
- Long names and texts: do they push buttons out of view?
- Error messages: do they say what to do, without code words?

## The servers
- Every address of the PC's server from another Host, and a POST that isn't JSON: refused
- Every address of the phone's server without signing in, and signed in with what it must not do (file paths, other
  shorts' names with `..`, the PC's actions): refused by the server, not just hidden
- Video ranges: the end, past the end, none

## At random
- Random clicks, keys and texts on a page for a minute (with a seed): no script errors, and does it still show what is saved?
- Random settings on random kills: does what is made keep to them, and is it what the preview showed?

## The command line
- Each command with a wrong name, nothing to do, and twice in a row; after it, does the page show the same?
