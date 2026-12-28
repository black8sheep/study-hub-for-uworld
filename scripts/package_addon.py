#!/usr/bin/env python3
"""Package the add-on into dist/study_hub_uworld_public.ankiaddon."""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = ROOT / "dist"
OUTPUT_FILE = DIST_DIR / "study_hub_uworld_public.ankiaddon"

INCLUDE_FILES = [
    "__init__.py",
    "manifest.json",
    "config.json",
    "config.md",
    "LICENSE",
    "README.md",
    "TERMS.md",
]
INCLUDE_DIRS = [
    "assets",
    "core",
    "ui",
]


def main() -> None:
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUTPUT_FILE, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in INCLUDE_FILES:
            path = ROOT / rel
            if path.exists():
                zf.write(path, arcname=rel)

        for folder in INCLUDE_DIRS:
            base = ROOT / folder
            if not base.exists():
                continue
            for item in sorted(base.rglob("*")):
                if item.is_dir():
                    continue
                if "__pycache__" in item.parts or item.suffix in {".pyc", ".pyo"}:
                    continue
                arcname = item.relative_to(ROOT).as_posix()
                zf.write(item, arcname=arcname)

    print(f"Created {OUTPUT_FILE} ({OUTPUT_FILE.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
