# Desktop Cleaner

Find duplicate files and big old files, review them in your browser, and move the ones you pick to the Trash or Recycle Bin. It works on macOS and Windows.

It is written in Python using only the standard library, so there is nothing to install besides Python itself. It runs entirely on your own computer.

![Desktop Cleaner showing groups of duplicate files](docs/screenshot.png)

## Features

- **Duplicate finder.** Finds files with exactly the same content, even when their names differ, and suggests which copy to keep.
- **Big old files.** Lists large files that haven't changed in a while. You choose what counts as big and old.
- **Review first.** Shows image previews, sizes, dates and folders, and asks you to confirm the full list before anything moves.
- **Undo.** Files go to the Trash, where "Put Back" returns them to where they were. On Windows, that is the Recycle Bin and "Restore".
- **Your computer at a glance.** Shows its name, system version, processor, memory and free space, detected automatically.
- **Light and dark mode.** Follows your system setting.

## Supported systems

| System | Status |
|---|---|
| macOS | Supported |
| Windows 10 and 11 | Supported |

The tests run on both systems for every change.

## Quick start

You need Python 3.8 or newer. Check with `python3 --version` on a Mac, or `py --version` on Windows. Windows users can get it from [python.org](https://www.python.org/downloads/).

1. On this page, click **Code**, then **Download ZIP**, and open the zip. Or clone the repository with git.
2. Go to the folder and start the app.

   On a Mac, in Terminal:

   ```
   cd path/to/desktop-cleaner
   python3 app.py
   ```

   On Windows, in PowerShell or Command Prompt:

   ```
   cd path\to\desktop-cleaner
   py app.py
   ```

3. Your browser opens the app. Pick your folders and click **Scan**.
4. Tick the files you don't want, click **Review**, then **Move to Trash** (or **Move to Recycle Bin**).
5. Press Control+C in the same window to stop the app.

### Permissions macOS asks for

- **Command line developer tools:** `python3` may offer to install them the first time. Accept, then run the app again.
- **Access to Desktop, Downloads or Documents:** needed to scan those folders.
- **Control of Finder:** asked the first time you move a file. Finder does the move so that "Put Back" works.

### Good to know on Windows

- If a file is too big for the Recycle Bin, or the bin is turned off, Windows asks before deleting it for good. Choose **No** to keep the file. The question can open behind your browser.
- Files on network and removable drives are left alone, because those drives have no Recycle Bin.

## Safety rules

- Nothing is deleted permanently without Windows asking you first, and on a Mac nothing ever is. Also, nothing is selected until you choose it.
- At least one copy of every duplicate always stays. The page and the server both check this.
- A file that changed after the scan is left alone.
- Only files found by the latest scan can be moved.
- These are skipped: hidden files, the folder where apps keep their data (`Library` or `AppData`), apps and photo libraries, code projects, links, and files that exist only in iCloud or OneDrive.
- The app listens only on `127.0.0.1`, so other computers can't reach it. Each run uses a new secret token, so other websites can't send it commands.

## How it works

```
Browser page (ui/)  <-->  Local web server (app.py)  -->  scanner.py  finds files, read only
                                                     -->  trash.py    moves files to the Trash
                                                     -->  computer.py reads the computer's details
```

Comparing every file in full would be slow, so the scanner narrows the list in three steps:

1. Group files by size. A file with a unique size can't have a duplicate.
2. Compare a SHA-256 hash of the first 64 KB.
3. Compare a SHA-256 hash of the whole file, only for those that still match.

| Path | What it holds |
|---|---|
| `app.py` | Web server, and the rules checked before a move |
| `scanner.py` | Folder walk, duplicate search, big old file search |
| `trash.py` | The move to the Trash (through Finder) or the Recycle Bin (through Windows) |
| `computer.py` | Computer details, common folders, and wording for each system |
| `ui/` | The page: HTML, CSS and plain JavaScript |
| `tests/` | Unit tests, including the safety rules |

## Run the tests

```
python3 -m unittest discover tests
```

On Windows, use `py` in place of `python3`. GitHub Actions runs them on macOS, Windows and Linux for every pull request, and also moves a small test file to the real Trash and Recycle Bin.

## Roadmap

- [x] Duplicates and big old files on macOS
- [x] Windows support
- [x] Computer details at the top of the page

## Changelog

### 1.1, December 2026

- Windows support: Recycle Bin, File Explorer, folders moved into OneDrive, and protection for `AppData`.
- Computer details at the top of the page.
- Folders of Windows programs (those with `.dll` files) and Visual Studio projects are skipped.
- Fixed: typing `~/library` in lower case on a Mac got past the rule that protects the Library folder.

### 1.0, December 2026

- First version: duplicate finder, big old files, review screen and move to Trash on macOS.

## License

[MIT](LICENSE)
