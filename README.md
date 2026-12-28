# Desktop Cleaner

Find duplicate files and big old files, review them in your browser, and move the ones you pick to the Trash.

It is written in Python using only the standard library, so there is nothing to install besides Python itself. It runs entirely on your own computer.

![Desktop Cleaner showing groups of duplicate files](docs/screenshot.png)

## Features

- **Duplicate finder.** Finds files with exactly the same content, even when their names differ, and suggests which copy to keep.
- **Big old files.** Lists large files that haven't changed in a while. You choose what counts as big and old.
- **Review first.** Shows image previews, sizes, dates and folders, and asks you to confirm the full list before anything moves.
- **Undo.** Files go to the Trash, where "Put Back" returns them to where they were.
- **Light and dark mode.** Follows your system setting.

## Supported systems

| System | Status |
|---|---|
| macOS | Supported |
| Windows | Planned next |

## Quick start

You need Python 3.8 or newer. Check with `python3 --version`.

1. On this page, click **Code**, then **Download ZIP**, and open the zip. Or clone the repository with git.
2. In Terminal, go to the folder and start the app:

   ```
   cd path/to/desktop-cleaner
   python3 app.py
   ```

3. Your browser opens the app. Pick your folders and click **Scan**.
4. Tick the files you don't want, click **Review**, then **Move to Trash**.
5. Press Control+C in Terminal to stop the app.

### Permissions macOS asks for

- **Command line developer tools:** `python3` may offer to install them the first time. Accept, then run the app again.
- **Access to Desktop, Downloads or Documents:** needed to scan those folders.
- **Control of Finder:** asked the first time you move a file. Finder does the move so that "Put Back" works.

## Safety rules

- Nothing is deleted permanently, and nothing is selected until you choose it.
- At least one copy of every duplicate always stays. The page and the server both check this.
- A file that changed after the scan is left alone.
- Only files found by the latest scan can be moved.
- These are skipped: hidden files, `~/Library`, apps and photo libraries, code projects, links, and files that exist only in iCloud.
- The app listens only on `127.0.0.1`, so other computers can't reach it. Each run uses a new secret token, so other websites can't send it commands.

## How it works

```
Browser page (ui/)  <-->  Local web server (app.py)  -->  scanner.py  finds files, read only
                                                     -->  trash.py    moves files to the Trash
```

Comparing every file in full would be slow, so the scanner narrows the list in three steps:

1. Group files by size. A file with a unique size can't have a duplicate.
2. Compare a SHA-256 hash of the first 64 KB.
3. Compare a SHA-256 hash of the whole file, only for those that still match.

| Path | What it holds |
|---|---|
| `app.py` | Web server, and the rules checked before a move |
| `scanner.py` | Folder walk, duplicate search, big old file search |
| `trash.py` | The move to the Trash |
| `ui/` | The page: HTML, CSS and plain JavaScript |
| `tests/` | Unit tests, including the safety rules |

## Run the tests

```
python3 -m unittest discover tests
```

GitHub Actions runs them on every pull request.

## Roadmap

- [x] Duplicates and big old files on macOS
- [ ] Windows support
- [ ] Computer details at the top of the page

## Changelog

### 1.0, December 2026

- First version: duplicate finder, big old files, review screen and move to Trash on macOS.
