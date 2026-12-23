---
name: release
description: Publish a new bf6-shorts release - run the tests, pick the version, push main, tag it, wait for the Windows build (which tests the updater), check the published zip and report the download link. Only when the user asks for a release or a tag.
disable-model-invocation: true
---

# Release bf6-shorts

Pushing and tagging publish to GitHub and every user's updater sees the release within a
day, so only do this when the user asked for it. Stop and report at the first failure.

## 1. Check the state

```powershell
git fetch origin
git status -sb                      # on main, clean, not behind origin
git describe --tags --abbrev=0      # the last release
git log --oneline <last>..HEAD
```

If there are uncommitted changes, ask whether they belong in the release.

## 2. Run every test

```powershell
.venv\Scripts\python -m pytest -n 4 --dist worksteal
```

All must pass (browser tests need Microsoft Edge, media tests need ffmpeg).

## 3. Pick the version

Versions are `vMAJOR.MINOR.PATCH` (the updater only understands that form). While below 1.0:
any `feat:` commit (or a `!` breaking change) since the last tag means a new MINOR
(v0.3.0 -> v0.4.0); only `fix:`/`docs:`/`chore:` means a new PATCH (v0.3.0 -> v0.3.1).
If the user named a version, use it.

Check the commits for changes to user data: kills.csv columns (`bf6/kills.py` FIELDS),
cut lists (`bf6/shorts.py` CUT_FIELDS), clips.json, config keys, moment ids. Old files must
still load; anything users have to do goes in the release notes (step 6).

## 4. Push and tag

```powershell
git push origin main
git tag -a vX.Y.Z -m "vX.Y.Z: <one-line summary>"
git push origin vX.Y.Z
```

In a cloud session tags can't be pushed (403). There, with the release's commit on `main` and
its tests green, start the workflow with the version instead; it makes the tag once the build
and its tests pass (nothing is published if they fail, so the same version can be tried again):

```bash
gh api -X POST repos/rats3g/bf6-shorts/actions/workflows/windows-release.yml/dispatches -f ref=main -f 'inputs[version]=vX.Y.Z' \
  -f 'inputs[summary]=<one-line summary>'
```

Never make the release on GitHub's Releases page: users would be offered one without a zip.

## 5. Wait for the build

```powershell
gh run list --workflow "Windows release" --limit 1      # the run for the tag
gh run watch <id> --exit-status                         # takes about 12 minutes
```

The workflow runs the unit tests, builds, runs `packaging/test_update_exe.py` (the real exe
updating itself), updates every earlier release to the build (`packaging/test_published_update.py`,
a machine for each) and only then publishes. If it fails: read `gh run view <id> --log-failed`,
fix, and release a new PATCH. Don't move or reuse a published tag.

## 6. Check the release and write the notes

Download into the scratchpad and run it:

```powershell
gh release download vX.Y.Z -D <scratch>\rel
Expand-Archive <scratch>\rel\bf6-shorts-vX.Y.Z-win64.zip <scratch>\rel\x
<scratch>\rel\x\bf6-shorts\bf6-shorts.exe --version          # bf6-shorts vX.Y.Z
<scratch>\rel\x\bf6-shorts\bf6-shorts.exe update --check     # You have the latest version
```

Replace the generated commit list with notes for players (what's new, what to do, if
anything), keeping the commit list below:

```powershell
gh release edit vX.Y.Z --notes-file <scratch>\notes.md
```

Users of v0.2.0 or earlier have no updater: they update by hand once (README, *Updating*).

In a cloud session use `gh api` (`gh release` and `gh run watch` may be refused) and check that
the zip is there with its size and digest; the exe can't run on Linux, so say that wasn't done.

## 7. Report

Give the release page and the zip link:
`https://github.com/rats3g/bf6-shorts/releases/tag/vX.Y.Z` and
`https://github.com/rats3g/bf6-shorts/releases/download/vX.Y.Z/bf6-shorts-vX.Y.Z-win64.zip`.
