"""Reproducible Windows release build; first install only, no live database overwrite."""
from contextlib import closing
import argparse
import hashlib
import os
import shutil
from pathlib import Path
import sqlite3
import subprocess
import sys
from time import monotonic

DATABASES = {
    "cinema_assistant.db": "booking_tasks",
    "cinema_assistant.public-preview.db": "preview_bindings",
}

def current_sources(source_dir):
    result = {}
    for name in DATABASES:
        path = source_dir / name
        if not path.is_file() or path.is_symlink():
            raise RuntimeError("Expected database file missing or symlinked: " + name)
        for suffix in ("-wal", "-shm", "-journal"):
            if path.with_name(path.name + suffix).exists():
                raise RuntimeError("SQLite journal/sidecar is present; close the source app and investigate: " + name + suffix)
        result[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result

def integrity(db, name):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise RuntimeError("SQLite integrity check failed: " + name)

def copy_database(source, dest, table):
    if dest.exists():
        raise RuntimeError("Refusing to overwrite a destination database: " + str(dest))
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro",
                                uri=True, timeout=5)) as original:
        original.execute("PRAGMA query_only=ON")
        integrity(original, source.name)
        before = original.execute("SELECT * FROM " + table + " ORDER BY task_id").fetchall()
        version = original.execute("PRAGMA user_version").fetchone()
        deadline = monotonic() + 30
        def progress(status, remaining, total):
            if monotonic() > deadline:
                raise TimeoutError("SQLite backup timed out: " + source.name)
        with closing(sqlite3.connect(str(dest), timeout=5)) as copied:
            original.backup(copied, pages=64, progress=progress, sleep=0.1)
            integrity(copied, source.name)
            after = copied.execute("SELECT * FROM " + table + " ORDER BY task_id").fetchall()
            if before != after or version != copied.execute("PRAGMA user_version").fetchone():
                raise RuntimeError("Database records or user_version changed during backup: " + source.name)
        return len(before)

def copy_pair(source_dir, dest_dir, expected):
    if current_sources(source_dir) != expected:
        raise RuntimeError("Original databases changed during build; stop, retain outputs, and report.")
    if dest_dir.exists():
        raise RuntimeError("Refusing to overwrite existing runtime data directory.")
    dest_dir.mkdir()
    counts = {}
    for name, table in DATABASES.items():
        counts[name] = copy_database(source_dir / name, dest_dir / name, table)
        print("DATABASE COPY VERIFIED:", name, "| records:", counts[name], flush=True)
    if current_sources(source_dir) != expected:
        raise RuntimeError("Original databases changed during snapshot; do not launch this build.")
    print("TWO DATABASE SNAPSHOTS: PASS; SOURCE HASHES UNCHANGED", flush=True)
    return counts

def verify_distribution(app_dir):
    files = list(app_dir.rglob("*"))
    required = ("CinemaTicketAssistant.exe", "QtWebEngineProcess.exe",
                "Qt6WebEngineCore.dll", "Qt6WebEngineWidgets.dll", "qwindows.dll")
    for name in required:
        found = [p for p in files if p.is_file() and p.name.lower() == name.lower()]
        if not found:
            raise RuntimeError("Missing expected distribution component: " + name)
        print("PACKAGE COMPONENT:", found[0].relative_to(app_dir), flush=True)
    exe = app_dir / "CinemaTicketAssistant.exe"
    if not exe.is_file():
        raise RuntimeError("EXE missing at expected top-level location")
    resources = [p for p in files if p.is_file() and
                 p.name.lower().startswith("qtwebengine_resources") and p.suffix.lower() == ".pak"]
    locales = [p for p in files if p.is_file() and p.suffix.lower() == ".pak"
               and any(part.lower() == "qtwebengine_locales" for part in p.parts)]
    if not resources or not locales:
        raise RuntimeError("WebEngine resource packs or locale packs are missing")
    print("WEBENGINE RESOURCE PACKS:", len(resources), "| locales:", len(locales), flush=True)
    print("DISTRIBUTION INVENTORY: PASS", flush=True)


def verify_icon(app_dir, icon):
    expected = hashlib.sha256(icon.read_bytes()).digest()
    found = [p for p in app_dir.rglob("CinemaTicketAssistant.ico")
             if p.is_file() and p.parent.name == "assets"]
    if len(found) != 1 or hashlib.sha256(found[0].read_bytes()).digest() != expected:
        raise RuntimeError("Bundled Qt window icon missing or unexpected")
    print("BUNDLED WINDOW ICON: PASS", flush=True)

def install_new(app_dir, install_dir, source_dir, expected, icon):
    # Stage the complete application on the same volume. Never replace an
    # existing installation, and never merge/overwrite runtime data.
    if install_dir.exists():
        raise RuntimeError("Installation already exists; refuse to overwrite it")
    if (app_dir / "data").exists():
        raise RuntimeError("Release distribution must not contain personal databases")
    install_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = install_dir.with_name(install_dir.name + ".staging." + str(os.getpid()))
    if staging.exists():
        raise RuntimeError("Staging directory already exists")
    shutil.copytree(app_dir, staging)
    verify_distribution(staging)
    verify_icon(staging, icon)
    copy_pair(source_dir, staging / "data", expected)
    if install_dir.exists():
        raise RuntimeError("Installation appeared while staging; refuse overwrite")
    staging.rename(install_dir)
    print("FIRST INSTALL: PASS", flush=True)
    print("INSTALL DIRECTORY:", install_dir, flush=True)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-root", type=Path, required=True)
    parser.add_argument("--install-dir", type=Path, required=True)
    parser.add_argument("--source-data", type=Path, required=True)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[2]
    root = args.build_root.resolve()
    install_dir = args.install_dir.resolve()
    source_dir = args.source_data.resolve()
    if os.name != "nt":
        raise RuntimeError("This Windows release builder requires Windows")
    if repo == root or repo in root.parents:
        raise RuntimeError("Build directory must be outside the Git project")
    if repo == install_dir or repo in install_dir.parents:
        raise RuntimeError("Install directory must be outside the Git project")
    if install_dir == root or root in install_dir.parents or install_dir in root.parents:
        raise RuntimeError("Build and installation directories must be separate")
    if install_dir == source_dir or install_dir in source_dir.parents:
        raise RuntimeError("Source data must be independent of the new installation")
    if not root.is_dir() or any(root.iterdir()):
        raise RuntimeError("Expected an empty new build directory")
    if install_dir.exists():
        raise RuntimeError("Installation already exists; refuse overwrite")
    expected = current_sources(source_dir)
    print("SOURCE DATABASE HASHES RECORDED", flush=True)
    icon = repo / "windows" / "packaging" / "CinemaTicketAssistant.ico"
    version_file = repo / "windows" / "packaging" / "version_info.txt"
    if not icon.is_file() or not version_file.is_file():
        raise RuntimeError("Release assets missing")
    command = [
        sys.executable, "-B", "-m", "PyInstaller",
        "--name", "CinemaTicketAssistant", "--onedir", "--windowed", "--noupx",
        "--paths", str(repo),
        "--hidden-import", "windows.ui.public_preview_monitor",
        "--hidden-import", "windows.ui.presale_dialog",
        "--hidden-import", "windows.storage.presale_screening_link",
        "--hidden-import", "windows.ui.booking_handoff_controller",
        "--hidden-import", "windows.ui.preview_booking_handoff",
        "--hidden-import", "windows.ui.sale_preparation_dialog",
        "--icon", str(icon), "--version-file", str(version_file),
        "--add-data", str(icon) + ";assets",
        "--distpath", str(root / "dist"), "--workpath", str(root / "work"),
        "--specpath", str(root / "spec"),
        str(repo / "windows" / "main.py"),
    ]
    print("BUILD STARTED (windowed / onedir, icon + version resource).", flush=True)
    with (root / "pyinstaller-build.log").open("wb") as log:
        with subprocess.Popen(command, cwd=repo, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT) as process:
            for line in process.stdout:
                log.write(line)
                log.flush()
                print(line.decode("utf-8", errors="replace").rstrip(), flush=True)
            rc = process.wait()
    if rc:
        raise RuntimeError("PyInstaller failed. See pyinstaller-build.log; exit code " + str(rc))
    print("PYINSTALLER RELEASE BUILD: PASS", flush=True)
    app_dir = root / "dist" / "CinemaTicketAssistant"
    verify_distribution(app_dir)
    verify_icon(app_dir, icon)
    install_new(app_dir, install_dir, source_dir, expected, icon)
    print("RELEASE DISTRIBUTION CONTAINS NO PERSONAL DATABASES", flush=True)

if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    main()
