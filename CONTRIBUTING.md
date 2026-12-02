# Contributing

Thanks for looking. A few things make changes easy to take.

## Where a change belongs

| The problem | Where |
|---|---|
| Something is read wrongly off the screen | `openeve/reader/`, with a test that holds the text as it was read |
| It only goes wrong on Windows, or only on macOS | `openeve/platform/` |
| A panel shows the wrong thing, or looks wrong | `server/site/` |
| The record takes or keeps something wrongly | `server/src/` and `server/test/run.mjs` |
| What is shared with the record | `openeve/share.py` (and read the rules below first) |

## Rules that do not bend

- **Outside the client only.** Log files, the clipboard, and a picture of the window. Nothing that
  reads the client's memory, injects into it, or sends it a key press or a click.
- **Only what is the same for every pilot goes to the record.** Never pilot names, chat, routes,
  or a character's name. Pilots in Local is a number.
- **No logins, and no marking of friends or enemies** on the public record.
- **Plugins are one way.** What a plugin returns is shown on that pilot's machine and goes nowhere
  else.
- **The site's panels are loaded live by installed programs.** A change to an overlay part
  (`?part=...`) reaches every pilot on the next deploy, so compare before and after.

## Before you send it

```bash
python -m pytest
```

```bash
cd server && npm test
```

A wrongly read line gets a test built from the text the reader actually returned:

```bash
python -m openeve ocr window.png
```

prints it, row by row. Leave pilot names out of anything you attach.

## Site changes

Bump the `?v=` number in `server/site/index.html` (every place it appears) with any change to the
site's files. Every script loads its siblings with that number, so a cache never mixes two versions.
