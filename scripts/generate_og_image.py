"""Draws docs/assets/og-preview.png from dashboard/card.html with an installed Chromium browser."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BROWSERS = ["chromium", "google-chrome", "chrome", "msedge", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]


def main() -> None:
    browser = next((found for name in BROWSERS if (found := shutil.which(name))), None)
    if browser is None:
        sys.exit("no Chromium browser found")
    target = ROOT / "docs" / "assets" / "og-preview.png"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        subprocess.run([browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--window-size=1200,630",
                        "--virtual-time-budget=4000", f"--user-data-dir={profile}", f"--screenshot={target}",
                        (ROOT / "dashboard" / "card.html").as_uri()], check=True, capture_output=True)
    print(target)


if __name__ == "__main__":
    main()
