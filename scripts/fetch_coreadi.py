#!/usr/bin/env python3
"""Download CoreADI.x86_64 from Apple iTunes 12.8.3 DMG into bin/.

Wraps vendor/os-findmy-e/tools/fetch_mac_coreadi.py and copies the x86_64 slice.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR_SCRIPT = ROOT / "vendor" / "os-findmy-e" / "tools" / "fetch_mac_coreadi.py"
DEST = ROOT / "ext" / "itunes" / "mac"
BIN = ROOT / "bin" / "CoreADI.x86_64"


def main() -> int:
    if not VENDOR_SCRIPT.is_file():
        print(f"missing {VENDOR_SCRIPT}", file=sys.stderr)
        return 1
    DEST.mkdir(parents=True, exist_ok=True)
    (ROOT / "bin").mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(VENDOR_SCRIPT), "--dest", str(DEST)]
    print("[run]", " ".join(cmd))
    subprocess.run(cmd, check=True)

    # prefer extracted slice name from fetch script
    candidates = list(DEST.rglob("CoreADI.x86_64")) + list(DEST.rglob("CoreADI.x86_64.*"))
    # fetch script writes CoreADI.x86_64 next to fat binary as CoreADI.x86_64
    slice_path = None
    for path in DEST.rglob("*"):
        if path.is_file() and path.name.endswith(".x86_64") and "CoreADI" in path.name:
            slice_path = path
            break
    if slice_path is None:
        # fallback: Versions/A/CoreADI.x86_64
        for path in DEST.rglob("CoreADI.x86_64"):
            slice_path = path
            break
    if slice_path is None:
        print("x86_64 slice not found after unpack", file=sys.stderr)
        return 1

    shutil.copy2(slice_path, BIN)
    print(f"installed {BIN} ({BIN.stat().st_size} bytes) from {slice_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
