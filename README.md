# picSort

A Windows desktop utility for scanning directories of JPG images, detecting duplicates via MD5 hashing, and generating HTML reports.

## Features

- Recursively scans a source directory for `.jpg` files
- Computes MD5 hashes for each image (with 10-second timeout for unreadable files)
- Tracks scan history in a SQLite database
- Generates a sortable HTML report showing files across directories (useful for finding duplicates)
- Test mode: limits scan to 3 files/directory and 100 files total for quick validation
- Persistent settings (last-used source/destination directories and active database)

## Requirements

- Python 3.x
- [uv](https://github.com/astral-sh/uv) (for building)
- PyInstaller (installed automatically by the build script)

## Running from Source

```bash
python picSort.py
```

## Building the Executable

```powershell
.\build.ps1
```

This creates a standalone `picSort.exe` using PyInstaller.

## Configuration

On first run, `picSort.ini` is created in the project directory to store source/destination paths and the active database path. This file is not tracked in git.

## Database

Scan results are stored in a SQLite database (`.db` file). The database can be created or swapped via the **DB Mgmt** tab in the UI.
