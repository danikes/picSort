# build-picsort Skill

## Purpose
Build the picSort Windows desktop executable using UV and PyInstaller.

## Prerequisites
- Windows OS
- [UV](https://github.com/astral-sh/uv) installed and on PATH
- PowerShell available

## Quick Build
Double-click `build.bat` or run from PowerShell:
```powershell
.\build.ps1
```

## What the build does
1. Kills any running `picSort.exe` process
2. Creates `.venv` via UV (skips if already present)
3. Installs PyInstaller into the venv (skips if already present)
4. Runs PyInstaller `--onefile --windowed` to produce `dist\picSort.exe`

## Output
- `dist\picSort.exe` — standalone Windows executable
- `build\` — PyInstaller work/spec files (can be deleted)

## Runtime files (beside exe)
| File | Purpose |
|---|---|
| `picSort.ini` | Persisted settings (source/dest dirs, active DB) |
| `picSort_debug.log` | Debug log |
| `jpgList.txt` | Last scan results (path + MD5) |
| `picSort_YY_MM_DD.db` | SQLite database (created via DB Mgmt tab) |

## Test Mode behaviour
- Max **3 files per directory**
- Max **100 files total** across all directories
- Per-directory cap is applied first; global cap applied after

## DB Schema
```sql
CREATE TABLE scans (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    directory TEXT,
    filename  TEXT,
    hash      TEXT,
    scanned   TEXT
);
```
Hash values: MD5 hex string, or `timeout` / `unreadable` for problem files.
