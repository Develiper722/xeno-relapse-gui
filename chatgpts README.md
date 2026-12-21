# Xeno GTK

This Linux desktop editor stores its workspace selection, preferences and tab restoration data locally. GTK and GIO monitor the selected folder and handle local file access.

## Run

Extract the entire ZIP, open a terminal in the extracted Xeno directory and run

```sh
./Xeno
```

If the archive tool strips executable permissions, use `sh ./Xeno`. The app needs GTK 4.10 or newer, PyGObject, pycairo and a graphical session. The test system used CachyOS with GTK 4.24 and Python 3.14.

You can also supply local files on the command line, for example `./Xeno ~/Documents/notes.txt`.

## Workspace

Press **Ctrl+P** to browse your local workspace. Choose a folder here or under **Settings → Editor → Workspace Folder**. Search by filename and press Enter to open the first result, or click any row. Selecting an open file returns to its tab. Sort by date, name or size. Use Escape to go back to the sample catalogue.

The index scans the top level of the chosen directory and reads file metadata. It excludes hidden entries, symlinks, subdirectories and files larger than 4 MiB. Supported extensions include `.lua`, `.luau`, `.txt`, `.md`, `.json`, `.css`, `.py`, `.js`, `.xml`, `.toml`, `.ini`, `.log` and `.csv`. Opening a file reads its contents. Changes on disk update the list without replacing edits in open tabs.

## Editor

Press **Ctrl+2** to open the editor on the Executor screen. It opens local UTF-8 text files up to 4 MiB. Unsaved changes appear as a dot on a tab. Closing a modified tab prompts before discarding the changes.

| Shortcut | Action |
| --- | --- |
| Ctrl+1 through Ctrl+5 | Switch screens |
| Ctrl+P | Search files in the workspace |
| Ctrl+Shift+I | Show or hide the editor status bar |
| Ctrl+B | Collapse or expand the sidebar |
| Ctrl+T, Ctrl+W | Add or close a tab |
| Ctrl+Tab, Ctrl+Shift+Tab | Move between tabs |
| Ctrl+O, Ctrl+S, Ctrl+Shift+S | Open, save or save as |
| Ctrl+F, F3, Shift+F3 | Find, next match or previous match |
| Ctrl+Z, Ctrl+Y | Undo or redo |
| Ctrl+Q | Quit |

In **Settings → Editor**, change font size, tab width and wrapping, or hide the minimap and line numbers. **Settings → General → Open Workspace** opens the workspace with your desktop file manager. If no folder is selected, this button creates and opens the default Xeno folder.

**Restore Tabs** is off by default. Enabling it remembers local file paths, cursor positions and the selected file when you quit. On the next launch, files reopen from disk. Save edits before closing. Unsaved text and untitled tabs are excluded. Turning this setting off clears the saved list.

The app uses its own `xeno-gtk` directories under the XDG configuration, data and state roots.

## Relapse API

Xeno supports the local Relapse executor socket used by the relapse-tui and RelapseGtk example clients. It discovers `/tmp/relapse.sock` and `/tmp/relapse-<profile>.sock` sockets owned by the current user, opens channel `@main`, and speaks protocol version 1 with four-byte big-endian length-prefixed JSON frames.

**Execute** in the editor toolbar sends the current tab to every selected ready client; all discovered clients are selected by default. The Client Manager lists each socket with its profile, PID, session and status. Script logs, execution results and errors appear under **Execution Output**. **Attach** refreshes discovery; the app also rescans every second and reconnects dropped clients.

Xeno does not launch, inject into, or kill a game process. Scripts run only when a separate Relapse executor owns one of these sockets. **Kill Roblox** remains a visual placeholder.

## Preview screens

The dashboard uses the v1.3.25b reference text. Website, download, community and game-related controls are visual placeholders. The four catalogue entries under **Scripthub** are samples. **Open in Tab** displays the listing as a text note. The app has no account access, injection or process control.

## Rebuild and test

The ZIP includes the source and a Makefile. Rebuilding needs a C11 compiler, make, pkg-config, Python development headers, GIO and JSON-GLib development files.

```sh
make -B
make test
```

The storage tests use temporary profiles. The API test runs a fake executor socket. To run the GUI integration test in a disposable graphical session, use `/usr/bin/python3 -B tests/check_ui.py`.

## Source and licensing

The code is licensed under the WTFPL version 2. See LICENSE. The reference layout, wordmark, icons and example images come from the supplied screenshots. Third-party artwork and marks remain the property of their respective owners.
