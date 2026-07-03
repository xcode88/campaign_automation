"""
Deploy from the latest campaign_automation*.zip in Downloads.

Why: shipping new code from a chat gives you a zip in Downloads. This script
unpacks it on top of your existing project, replacing only the code that
changed while preserving your local files (config.py with your token, your
customized default_styles.css, and everything in output/ and pdfs/).

What it does:
  1. Finds the MOST RECENTLY MODIFIED campaign_automation*.zip in Downloads
     (handles "campaign_automation.zip", "campaign_automation (1).zip", etc.)
  2. Extracts to a temp folder
  3. Overlays each file from the zip onto the project tree
  4. Backs up the previous version of each replaced file to:
        .deploy_backups/<timestamp>/<original_path>
  5. Wipes __pycache__/ dirs (stale Python bytecode)
  6. Prints a summary: added / replaced / unchanged / skipped

What it does NOT do (protected — never overwritten or deleted):
  - config.py            (your Bearer token / live settings)
  - default_styles.css   (your customized default CSS)
  - output/              (your extractions + filled dropdown files)
  - pdfs/                (your input PDFs)
  - .env, .idea, .venv, .git, .deploy_backups, .deploy_tmp
  - It never deletes a local file that isn't in the zip (overlay, not mirror)

Usage:
    python deploy_from_downloads.py
    deploy.bat                              # convenience wrapper

If something goes wrong, restore from the latest .deploy_backups/<timestamp>/
folder. Old backup directories can be pruned manually — they accumulate.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path


# ============================================================================
# CONFIG
# ============================================================================

# This script lives at the project root.
PROJECT_ROOT = Path(__file__).resolve().parent

# Where to look for the zip. We try a few common Downloads paths.
DOWNLOADS_CANDIDATES = [
    Path.home() / "Downloads",
    Path("D:/Downloads") if os.name == "nt" else None,
    Path("C:/Users") / os.environ.get("USERNAME", "") / "Downloads" if os.name == "nt" else None,
]
DOWNLOADS_CANDIDATES = [p for p in DOWNLOADS_CANDIDATES if p is not None]

# Zip name pattern
ZIP_GLOB = "campaign_automation*.zip"

# Where backups go (gitignored)
BACKUP_ROOT = PROJECT_ROOT / ".deploy_backups"

# Project caches to wipe after deploy (none beyond __pycache__ for this project)
CACHE_PATHS_TO_WIPE = []

# Never touch these on the project side, even if the zip contains them.
PROTECTED_PATHS = {
    "config.py",
    "config.local.py",
    ".env",
    ".env.local",
    "default_styles.css",
    "countries.json",
    "output",
    "pdfs",
    ".deploy_backups",
    ".deploy_tmp",
    ".idea",
    ".git",
    ".venv",
    "venv",
    "deploy_from_downloads.py",   # don't let a deploy replace the running script
    "deploy.bat",
}


# ============================================================================
# Main
# ============================================================================

def section(title):
    print(f"\n{'=' * 60}\n{title}\n{'=' * 60}")


def main():
    section("[1] Locate latest zip")

    zip_path = find_latest_zip()
    if zip_path is None:
        print(f"  [X] No {ZIP_GLOB!r} found in any of:")
        for d in DOWNLOADS_CANDIDATES:
            print(f"        {d}")
        return 1

    age_seconds = datetime.now().timestamp() - zip_path.stat().st_mtime
    print(f"  Selected: {zip_path}")
    print(f"  Modified: {datetime.fromtimestamp(zip_path.stat().st_mtime)}")
    print(f"  Age: {format_duration(age_seconds)}")
    print(f"  Size: {zip_path.stat().st_size / 1024:.1f} KB")

    if age_seconds > 86400:
        print("\n  [!] This zip is more than 1 day old.")
        if not confirm("  Continue anyway? [y/N]: "):
            print("  Aborted.")
            return 1

    # ------------------------------------------------------------------------
    section("[2] Extract zip to temp folder")
    # ------------------------------------------------------------------------
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    temp_root = PROJECT_ROOT / ".deploy_tmp" / timestamp
    temp_root.mkdir(parents=True, exist_ok=True)

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(temp_root)
    except Exception as e:
        print(f"  [X] Extract failed: {e}")
        return 1

    # The zip may contain a single top-level folder, or files at the root.
    contents = list(temp_root.iterdir())
    if len(contents) == 1 and contents[0].is_dir():
        src_root = contents[0]
    else:
        src_root = temp_root
    print(f"  Extracted to: {temp_root}")
    print(f"  Source root:  {src_root}")

    # ------------------------------------------------------------------------
    section("[3] Plan and execute deploy")
    # ------------------------------------------------------------------------
    backup_dir = BACKUP_ROOT / timestamp
    stats = {"added": [], "replaced": [], "unchanged": [], "skipped": []}

    for src_file in walk_files(src_root):
        rel_path = src_file.relative_to(src_root)
        rel_str = str(rel_path).replace("\\", "/")

        if is_protected(rel_str):
            stats["skipped"].append(rel_str)
            continue

        dest_file = PROJECT_ROOT / rel_path

        if not dest_file.exists():
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dest_file)
            stats["added"].append(rel_str)
            continue

        if file_hash(src_file) == file_hash(dest_file):
            stats["unchanged"].append(rel_str)
            continue

        backup_file = backup_dir / rel_path
        backup_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(dest_file, backup_file)
        shutil.copy2(src_file, dest_file)
        stats["replaced"].append(rel_str)

    print(f"  Added (new files):    {len(stats['added'])}")
    print(f"  Replaced:             {len(stats['replaced'])}")
    print(f"  Unchanged:            {len(stats['unchanged'])}")
    print(f"  Skipped (protected):  {len(stats['skipped'])}")

    if stats["added"]:
        print("\n  Added files:")
        for f in sorted(stats["added"]):
            print(f"    + {f}")
    if stats["replaced"]:
        print("\n  Replaced files:")
        for f in sorted(stats["replaced"]):
            print(f"    ~ {f}")
    if stats["skipped"]:
        print("\n  Skipped (protected):")
        for f in sorted(stats["skipped"]):
            print(f"    ! {f}")
    if stats["replaced"]:
        print(f"\n  Backups: {backup_dir}")

    # ------------------------------------------------------------------------
    section("[4] Wipe caches")
    # ------------------------------------------------------------------------
    for cache_path in CACHE_PATHS_TO_WIPE:
        if cache_path.exists():
            try:
                shutil.rmtree(cache_path)
                print(f"  [OK] Wiped: {cache_path}")
            except Exception as e:
                print(f"  [X] Could not wipe {cache_path}: {e}")

    pycache_count = 0
    for pycache_dir in PROJECT_ROOT.rglob("__pycache__"):
        rel_str = str(pycache_dir.relative_to(PROJECT_ROOT)).replace("\\", "/")
        if any(rel_str.startswith(p) for p in (".deploy_", ".venv", "venv", ".idea")):
            continue
        try:
            shutil.rmtree(pycache_dir)
            pycache_count += 1
        except Exception:
            pass
    print(f"  [OK] Wiped {pycache_count} __pycache__ dirs")

    # ------------------------------------------------------------------------
    section("[5] Cleanup temp")
    # ------------------------------------------------------------------------
    try:
        shutil.rmtree(temp_root.parent)
        print(f"  [OK] Removed temp: {temp_root.parent}")
    except Exception as e:
        print(f"  [!] Could not clean temp: {e}")

    # ------------------------------------------------------------------------
    section("DONE")
    # ------------------------------------------------------------------------
    changed = len(stats["added"]) + len(stats["replaced"])
    if changed:
        print(f"  {changed} file(s) updated.")
    else:
        print("  No changes — your project is already up to date with this zip.")
    return 0


# ============================================================================
# Helpers
# ============================================================================

def is_protected(rel_str: str) -> bool:
    return any(rel_str == p or rel_str.startswith(p + "/") for p in PROTECTED_PATHS)


def find_latest_zip() -> "Path | None":
    candidates = []
    for downloads in DOWNLOADS_CANDIDATES:
        if not downloads.exists():
            continue
        candidates.extend(downloads.glob(ZIP_GLOB))
    if not candidates:
        return None
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0]


def walk_files(root: Path):
    for path in root.rglob("*"):
        if path.is_file():
            yield path


def file_hash(path: Path, chunk_size: int = 65536) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while chunk := f.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()


def format_duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.0f}s ago"
    if seconds < 3600:
        return f"{seconds / 60:.0f}m ago"
    if seconds < 86400:
        return f"{seconds / 3600:.1f}h ago"
    return f"{seconds / 86400:.1f}d ago"


def confirm(prompt: str) -> bool:
    try:
        return input(prompt).strip().lower() in ("y", "yes")
    except EOFError:
        return False


if __name__ == "__main__":
    sys.exit(main())
