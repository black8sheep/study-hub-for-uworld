#!/usr/bin/env python3
"""Package the companion Chrome extension into dist/study_hub_chrome_extension.zip."""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXT_DIR = ROOT / "chrome_extension"
DIST_DIR = ROOT / "dist"
OUTPUT_FILE = DIST_DIR / "study_hub_chrome_extension.zip"


def main() -> None:
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUTPUT_FILE, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in sorted(EXT_DIR.rglob("*")):
            if item.is_dir():
                continue
            arcname = item.relative_to(EXT_DIR).as_posix()
            zf.write(item, arcname=arcname)
    print(f"Created {OUTPUT_FILE} ({OUTPUT_FILE.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
