import os
import sys
import hashlib
import sqlite3
import threading
import configparser
import logging
import webbrowser
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent

INI_PATH    = BASE_DIR / "picSort.ini"
LOG_PATH    = BASE_DIR / "picSort_debug.log"
LIST_PATH   = BASE_DIR / "jpgList.txt"
REPORT_PATH = BASE_DIR / "picSort_report.html"

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    filename=str(LOG_PATH),
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger(__name__)
log.info(f"BASE_DIR={BASE_DIR}  INI_PATH={INI_PATH}")

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# ---------------------------------------------------------------------------
# Config helpers
# ---------------------------------------------------------------------------
def load_config() -> configparser.ConfigParser:
    cfg = configparser.ConfigParser()
    cfg.read(str(INI_PATH), encoding="utf-8")
    log.info(f"Loaded config from {INI_PATH}: sections={cfg.sections()}")
    return cfg

def save_config(cfg: configparser.ConfigParser):
    with open(str(INI_PATH), "w", encoding="utf-8") as f:
        cfg.write(f)
    log.info(f"Saved config to {INI_PATH}")

def cfg_get(cfg, section, key, fallback=""):
    if cfg.has_option(section, key):
        return cfg.get(section, key)
    return fallback

def cfg_set(cfg, section, key, value):
    if not cfg.has_section(section):
        cfg.add_section(section)
    cfg.set(section, key, value)

# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS scans (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    directory TEXT,
    filename  TEXT,
    hash      TEXT,
    scanned   TEXT
);
"""

def open_db(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(scans)")
    cols = [row[1] for row in cur.fetchall()]
    if cols and set(cols) != {"id", "directory", "filename", "hash", "scanned"}:
        log.warning("Incompatible schema detected — dropping and recreating scans table.")
        cur.execute("DROP TABLE scans")
        conn.commit()
    cur.executescript(SCHEMA_SQL)
    conn.commit()
    return conn

def insert_scan(conn: sqlite3.Connection, directory: str, filename: str, hash_val: str):
    scanned_ts = datetime.now().isoformat(sep=" ", timespec="seconds")
    conn.execute(
        "INSERT INTO scans (directory, filename, hash, scanned) VALUES (?, ?, ?, ?)",
        (directory, filename, hash_val, scanned_ts),
    )
    conn.commit()

# ---------------------------------------------------------------------------
# MD5 hash with timeout
# ---------------------------------------------------------------------------
HASH_TIMEOUT = 10  # seconds

def md5_with_timeout(filepath: str) -> str:
    result = {"hash": None, "error": None}

    def worker():
        try:
            h = hashlib.md5()
            with open(filepath, "rb") as f:
                for chunk in iter(lambda: f.read(65536), b""):
                    h.update(chunk)
            result["hash"] = h.hexdigest()
        except Exception as exc:
            result["error"] = str(exc)

    t = threading.Thread(target=worker, daemon=True)
    t.start()
    t.join(HASH_TIMEOUT)
    if t.is_alive():
        return "timeout"
    if result["error"]:
        return "unreadable"
    return result["hash"]

# ---------------------------------------------------------------------------
# File collection
# ---------------------------------------------------------------------------
def collect_files(src: str, test_mode: bool) -> list[tuple[str, str]]:
    """
    Returns list of (directory, filename) to scan.

    Normal mode: all .jpg files recursively, no limits.

    Test mode:
      - For every top-level subdirectory under src, collect up to 3 files
        from anywhere within that subtree (recursively).
      - Apply 100-file global cap across all top-level dirs combined.
      - Files directly in src root are ignored in both modes.
    """
    src_path = Path(src).resolve()

    if not test_mode:
        # Normal mode — recurse everything, skip root-level files
        result: list[tuple[str, str]] = []
        for root, _, files in os.walk(src):
            if Path(root).resolve() == src_path:
                continue  # skip files directly in source root
            jpgs = sorted(f for f in files if f.lower().endswith(".jpg"))
            for fname in jpgs:
                result.append((root, fname))
        return result

    # Test mode:
    #   - For each top-level subdir, walk its subtree
    #   - Take up to 3 files per subdirectory encountered
    #   - Cap each top-level dir at 100 files total
    PER_SUBDIR_LIMIT = 3
    PER_ROOT_LIMIT   = 100

    # Get top-level subdirs
    try:
        top_dirs = sorted([
            d for d in os.listdir(src)
            if os.path.isdir(os.path.join(src, d))
        ])
    except OSError as exc:
        log.error(f"collect_files: cannot list {src}: {exc}")
        return []

    result = []
    for top_dir in top_dirs:
        top_path = os.path.join(src, top_dir)
        root_count = 0
        for root, _, files in os.walk(top_path):
            if root_count >= PER_ROOT_LIMIT:
                break
            jpgs = sorted(f for f in files if f.lower().endswith(".jpg"))
            subdir_count = 0
            for fname in jpgs:
                if subdir_count >= PER_SUBDIR_LIMIT:
                    break
                if root_count >= PER_ROOT_LIMIT:
                    break
                result.append((root, fname))
                subdir_count += 1
                root_count += 1

    return result


# ---------------------------------------------------------------------------
# HTML Report Generator
# ---------------------------------------------------------------------------
def generate_report(src: str, scan_results: list[tuple[str, str, str]], report_path: Path):
    """
    scan_results: list of (directory, filename, hash_val)
    Columns = top-level subdirectories of src (files in root ignored).
    Rows    = unique filenames sorted alphabetically.
    Cell    = relative path (no filename) on line 1, hash on line 2; or empty.
    """
    src_path = Path(src).resolve()

    # Identify top-level subdirs present in results
    top_level_dirs: set[str] = set()
    for directory, fname, hash_val in scan_results:
        rel = Path(directory).resolve().relative_to(src_path)
        parts = rel.parts
        if len(parts) == 0:
            continue
        top_level_dirs.add(parts[0])

    columns = sorted(top_level_dirs)

    # Build lookup: (filename, top_dir) -> (rel_path_no_filename, hash)
    cell_data: dict[tuple[str, str], tuple[str, str]] = {}
    all_filenames: set[str] = set()

    for directory, fname, hash_val in scan_results:
        rel = Path(directory).resolve().relative_to(src_path)
        parts = rel.parts
        if len(parts) == 0:
            continue
        top_dir = parts[0]
        rel_path_no_file = str(rel)
        all_filenames.add(fname)
        key = (fname, top_dir)
        if key not in cell_data:
            cell_data[key] = (rel_path_no_file, hash_val)

    rows = sorted(all_filenames)
    now  = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def esc(s: str) -> str:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    col_headers = "".join(f"<th>{esc(c)}</th>" for c in columns)

    table_rows = []
    for fname in rows:
        cells = [f"<td class='filename'>{esc(fname)}</td>"]
        for col in columns:
            key = (fname, col)
            if key in cell_data:
                rel_path, hash_val = cell_data[key]
                cells.append(
                    f"<td class='found'>"
                    f"<span class='path'>{esc(rel_path)}</span><br>"
                    f"<span class='hash'>{esc(hash_val)}</span>"
                    f"</td>"
                )
            else:
                cells.append("<td class='missing'></td>")
        table_rows.append("<tr>" + "".join(cells) + "</tr>")

    rows_html = "\n".join(table_rows)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>picSort Report</title>
<style>
  body {{ font-family: Segoe UI, Arial, sans-serif; margin: 24px; background: #f5f5f5; color: #222; }}
  h1 {{ font-size: 1.4em; margin-bottom: 4px; }}
  .meta {{ font-size: 0.85em; color: #666; margin-bottom: 16px; }}
  table {{ border-collapse: collapse; background: #fff; box-shadow: 0 1px 4px rgba(0,0,0,0.1); }}
  th {{ background: #2c5f8a; color: #fff; padding: 8px 12px; text-align: left; font-size: 0.9em; white-space: nowrap; }}
  td {{ padding: 6px 12px; border-bottom: 1px solid #e0e0e0; vertical-align: top; font-size: 0.85em; }}
  td.filename {{ font-weight: 600; white-space: nowrap; background: #f0f4f8; }}
  td.found {{ background: #f0fff4; }}
  td.missing {{ background: #fff; }}
  tr:hover td {{ background: #eef4fb; }}
  tr:hover td.found {{ background: #e0f5e9; }}
  .path {{ color: #2c5f8a; font-weight: 500; }}
  .hash {{ font-family: monospace; font-size: 0.8em; color: #888; }}
</style>
</head>
<body>
<h1>picSort Scan Report</h1>
<div class="meta">
  Source: <strong>{esc(src)}</strong> &nbsp;|&nbsp;
  Generated: <strong>{now}</strong> &nbsp;|&nbsp;
  Files: <strong>{len(rows)}</strong> &nbsp;|&nbsp;
  Directories: <strong>{len(columns)}</strong>
</div>
<table>
  <thead>
    <tr>
      <th>Filename</th>
      {col_headers}
    </tr>
  </thead>
  <tbody>
    {rows_html}
  </tbody>
</table>
</body>
</html>
"""

    with open(str(report_path), "w", encoding="utf-8") as f:
        f.write(html)
    log.info(f"Report written to {report_path}")


# ---------------------------------------------------------------------------
# Main Application
# ---------------------------------------------------------------------------
class PicSortApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("picSort")
        self.resizable(True, True)
        self.geometry("700x520")

        self.cfg = load_config()

        self._build_menu()
        self._build_tabs()
        self.after(0, self._restore_settings)

    # ------------------------------------------------------------------
    # Menu
    # ------------------------------------------------------------------
    def _build_menu(self):
        menubar = tk.Menu(self)

        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="a", command=lambda: None)
        file_menu.add_command(label="b", command=lambda: None)
        file_menu.add_command(label="c", command=lambda: None)
        menubar.add_cascade(label="Files", menu=file_menu)

        edit_menu = tk.Menu(menubar, tearoff=0)
        edit_menu.add_command(label="d", command=lambda: None)
        edit_menu.add_command(label="e", command=lambda: None)
        edit_menu.add_command(label="f", command=lambda: None)
        menubar.add_cascade(label="Edit", menu=edit_menu)

        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(label="About", command=self._show_about)
        help_menu.add_command(label="See some more info", command=self._show_more_info)
        menubar.add_cascade(label="Help", menu=help_menu)

        self.config(menu=menubar)

    def _show_about(self):
        messagebox.showinfo("About", "picSort\nA JPG scanning and sorting utility.")

    def _show_more_info(self):
        messagebox.showinfo("More Info", "More information about picSort goes here.")

    # ------------------------------------------------------------------
    # Tabs
    # ------------------------------------------------------------------
    def _build_tabs(self):
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        self.tab1 = ttk.Frame(self.notebook)
        self.tab2 = ttk.Frame(self.notebook)
        self.tab3 = ttk.Frame(self.notebook)

        self.notebook.add(self.tab1, text="My First Tab")
        self.notebook.add(self.tab2, text="Impressive")
        self.notebook.add(self.tab3, text="DB Mgmt")

        self._build_tab1()
        self._build_tab2()
        self._build_tab3()

    # ------------------------------------------------------------------
    # Tab 1 — JPG Scanner
    # ------------------------------------------------------------------
    def _build_tab1(self):
        pad = {"padx": 8, "pady": 4}

        src_frame = ttk.LabelFrame(self.tab1, text="Source")
        src_frame.pack(fill=tk.X, **pad)
        self.src_var = tk.StringVar()
        ttk.Entry(src_frame, textvariable=self.src_var, width=60).pack(side=tk.LEFT, padx=4, pady=4, fill=tk.X, expand=True)
        ttk.Button(src_frame, text="Browse…", command=self._browse_source).pack(side=tk.LEFT, padx=4, pady=4)

        dst_frame = ttk.LabelFrame(self.tab1, text="Destination")
        dst_frame.pack(fill=tk.X, **pad)
        self.dst_var = tk.StringVar()
        ttk.Entry(dst_frame, textvariable=self.dst_var, width=60).pack(side=tk.LEFT, padx=4, pady=4, fill=tk.X, expand=True)
        ttk.Button(dst_frame, text="Browse…", command=self._browse_dest).pack(side=tk.LEFT, padx=4, pady=4)

        opt_frame = ttk.Frame(self.tab1)
        opt_frame.pack(fill=tk.X, **pad)
        self.test_mode_var = tk.BooleanVar()
        ttk.Checkbutton(opt_frame, text="Test Mode  (max 3 files/dir, 100 files total)", variable=self.test_mode_var).pack(side=tk.LEFT)
        ttk.Button(opt_frame, text="Run", command=self._start_scan).pack(side=tk.RIGHT)

        prog_frame = ttk.Frame(self.tab1)
        prog_frame.pack(fill=tk.X, **pad)
        self.progress_var = tk.DoubleVar()
        self.progress_bar = ttk.Progressbar(prog_frame, variable=self.progress_var, maximum=100)
        self.progress_bar.pack(fill=tk.X, expand=True, pady=2)
        self.progress_label = ttk.Label(prog_frame, text="")
        self.progress_label.pack(anchor=tk.W)

        self.status_label = ttk.Label(self.tab1, text="", foreground="gray")
        self.status_label.pack(anchor=tk.W, **pad)

    def _browse_source(self):
        d = filedialog.askdirectory(title="Select Source Directory")
        if d:
            self.src_var.set(d)
            self._save_dirs()

    def _browse_dest(self):
        d = filedialog.askdirectory(title="Select Destination Directory")
        if d:
            self.dst_var.set(d)
            self._save_dirs()

    def _save_dirs(self):
        cfg_set(self.cfg, "directories", "source", self.src_var.get())
        cfg_set(self.cfg, "directories", "destination", self.dst_var.get())
        save_config(self.cfg)

    def _start_scan(self):
        src = self.src_var.get().strip()
        if not src or not os.path.isdir(src):
            messagebox.showwarning("picSort", "Please select a valid Source directory.")
            return
        self.status_label.config(text="Scanning…", foreground="blue")
        self.progress_var.set(0)
        self.progress_label.config(text="")
        t = threading.Thread(target=self._scan_worker, args=(src,), daemon=True)
        t.start()

    def _scan_worker(self, src: str):
        test_mode = self.test_mode_var.get()
        filtered  = collect_files(src, test_mode)
        total     = len(filtered)
        log.info(f"Scan starting: {total} files (test_mode={test_mode})")

        db_path = cfg_get(self.cfg, "database", "active_db")
        conn = None
        if db_path and os.path.isfile(db_path):
            try:
                conn = open_db(db_path)
            except Exception as exc:
                log.error(f"Failed to open DB: {exc}")

        results_txt  = []
        scan_results: list[tuple[str, str, str]] = []

        for idx, (directory, fname) in enumerate(filtered, start=1):
            filepath = os.path.join(directory, fname)
            self.after(0, self._update_progress, idx, total, fname)

            hash_val = md5_with_timeout(filepath)
            log.debug(f"[{idx}/{total}] {filepath} => {hash_val}")
            results_txt.append(f"{filepath}\t{hash_val}")
            scan_results.append((directory, fname, hash_val))

            if conn:
                try:
                    insert_scan(conn, directory, fname, hash_val)
                except Exception as exc:
                    log.error(f"DB insert error: {exc}")

        if conn:
            conn.close()

        try:
            with open(str(LIST_PATH), "w", encoding="utf-8") as f:
                f.write("\n".join(results_txt))
        except Exception as exc:
            log.error(f"Failed to write jpgList.txt: {exc}")

        try:
            generate_report(src, scan_results, REPORT_PATH)
        except Exception as exc:
            log.error(f"Failed to generate report: {exc}")

        self.after(0, self._scan_done, total)

    def _update_progress(self, current: int, total: int, fname: str):
        pct = (current / total * 100) if total else 0
        self.progress_var.set(pct)
        self.progress_label.config(text=f"Processing file {current} of {total}: {fname}")

    def _scan_done(self, total: int):
        self.progress_var.set(100)
        self.progress_label.config(text=f"Done — {total} file(s) processed.")
        self.status_label.config(text="Scan complete. Report opening in browser…", foreground="green")
        log.info("Scan complete.")
        try:
            webbrowser.open(REPORT_PATH.as_uri())
        except Exception as exc:
            log.error(f"Failed to open browser: {exc}")

    # ------------------------------------------------------------------
    # Tab 2 — Impressive
    # ------------------------------------------------------------------
    def _build_tab2(self):
        frame = ttk.LabelFrame(self.tab2, text="Select Option")
        frame.pack(padx=16, pady=16, anchor=tk.NW)
        self.radio_var = tk.StringVar(value="A")
        ttk.Radiobutton(frame, text="Option A", variable=self.radio_var, value="A").pack(anchor=tk.W, padx=8, pady=4)
        ttk.Radiobutton(frame, text="Option B", variable=self.radio_var, value="B").pack(anchor=tk.W, padx=8, pady=4)

    # ------------------------------------------------------------------
    # Tab 3 — DB Management
    # ------------------------------------------------------------------
    def _build_tab3(self):
        pad = {"padx": 12, "pady": 6}

        info_frame = ttk.LabelFrame(self.tab3, text="Active Database")
        info_frame.pack(fill=tk.X, **pad)

        self.db_name_label = ttk.Label(info_frame, text="Name: None")
        self.db_name_label.pack(anchor=tk.W, padx=8, pady=2)
        self.db_path_label = ttk.Label(info_frame, text="Path: None", foreground="gray")
        self.db_path_label.pack(anchor=tk.W, padx=8, pady=2)

        btn_frame = ttk.Frame(self.tab3)
        btn_frame.pack(anchor=tk.W, **pad)
        ttk.Button(btn_frame, text="Create DB", command=self._create_db).pack(side=tk.LEFT, padx=4)
        ttk.Button(btn_frame, text="Select DB", command=self._select_db).pack(side=tk.LEFT, padx=4)

    def _create_db(self):
        date_str = datetime.now().strftime("%y_%m_%d")
        db_name  = f"picSort_{date_str}.db"
        db_path  = str(BASE_DIR / db_name)
        try:
            conn = open_db(db_path)
            conn.close()
            self._set_active_db(db_path)
            log.info(f"Created DB: {db_path}")
        except Exception as exc:
            log.error(f"Create DB failed: {exc}")
            messagebox.showerror("picSort", f"Failed to create database:\n{exc}")

    def _select_db(self):
        path = filedialog.askopenfilename(
            title="Select Database",
            filetypes=[("SQLite Database", "*.db"), ("All Files", "*.*")],
        )
        if path:
            try:
                conn = open_db(path)
                conn.close()
                self._set_active_db(path)
                log.info(f"Selected DB: {path}")
            except Exception as exc:
                log.error(f"Select DB failed: {exc}")
                messagebox.showerror("picSort", f"Failed to open database:\n{exc}")

    def _set_active_db(self, path: str):
        cfg_set(self.cfg, "database", "active_db", path)
        save_config(self.cfg)
        self._refresh_db_labels()

    def _refresh_db_labels(self):
        path = cfg_get(self.cfg, "database", "active_db")
        if path:
            self.db_name_label.config(text=f"Name: {os.path.basename(path)}")
            self.db_path_label.config(text=f"Path: {path}")
        else:
            self.db_name_label.config(text="Name: None")
            self.db_path_label.config(text="Path: None")

    # ------------------------------------------------------------------
    # Settings restore
    # ------------------------------------------------------------------
    def _restore_settings(self):
        src = cfg_get(self.cfg, "directories", "source")
        dst = cfg_get(self.cfg, "directories", "destination")
        log.info(f"Restoring: source={src!r}  destination={dst!r}")
        self.src_var.set(src)
        self.dst_var.set(dst)
        self._refresh_db_labels()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    app = PicSortApp()
    app.mainloop()
