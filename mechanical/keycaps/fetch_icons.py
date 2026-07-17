#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import argparse
import hashlib
import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
COMMIT = "b442632ee6fe6250bf24fef026e44244a33812c9"
ICONS = [
    "terminal", "code-xml", "git-branch", "git-commit-horizontal", "git-pull-request", "git-merge",
    "file-diff", "bug", "wrench", "flask-conical", "hammer", "rocket", "package", "database", "cloud",
    "search", "file", "folder", "link", "lock", "unlock", "play", "pause", "square", "refresh-cw",
    "undo-2", "redo-2", "circle-check", "circle-x", "mic", "message-square", "sparkles",
]
SOURCE_NAMES = {"unlock": "lock-open"}
SOURCE = f"https://raw.githubusercontent.com/lucide-icons/lucide/{COMMIT}"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalized_download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=30) as response:
        return response.read().replace(b"\r\n", b"\n")


def fetch() -> None:
    source_dir = ROOT / "icons" / "src"
    source_dir.mkdir(parents=True, exist_ok=True)
    records = []
    for icon in ICONS:
        source_name = SOURCE_NAMES.get(icon, icon)
        url = f"{SOURCE}/icons/{source_name}.svg"
        data = normalized_download(url)
        if not data.startswith(b"<svg"):
            raise RuntimeError(f"unexpected Lucide source for {icon}")
        (source_dir / f"{icon}.svg").write_bytes(data)
        records.append({"name": icon, "source_name": source_name, "source": url, "sha256": digest(data), "license": "ISC"})
    license_url = f"{SOURCE}/LICENSE"
    license_data = normalized_download(license_url)
    (ROOT / "icons" / "LICENSE-ISC.txt").write_bytes(license_data)
    lock = {
        "project": "Lucide",
        "repository": "https://github.com/lucide-icons/lucide",
        "commit": COMMIT,
        "license": "ISC",
        "license_source": license_url,
        "license_sha256": digest(license_data),
        "minimum_normalized_stroke_mm": 0.50,
        "icons": records,
    }
    (ROOT / "icons" / "icons.lock.json").write_text(json.dumps(lock, indent=2) + "\n")


def check() -> None:
    lock = json.loads((ROOT / "icons" / "icons.lock.json").read_text())
    if lock["commit"] != COMMIT or [item["name"] for item in lock["icons"]] != ICONS:
        raise RuntimeError("icon lock revision or inventory differs")
    for item in lock["icons"]:
        data = (ROOT / "icons" / "src" / f"{item['name']}.svg").read_bytes()
        if digest(data) != item["sha256"]:
            raise RuntimeError(f"icon digest differs: {item['name']}")
    license_data = (ROOT / "icons" / "LICENSE-ISC.txt").read_bytes()
    if digest(license_data) != lock["license_sha256"]:
        raise RuntimeError("Lucide license digest differs")


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch or verify pinned Lucide icon SVGs")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    check() if args.check else fetch()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
