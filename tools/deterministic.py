#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import hashlib
import json
import os
import re
import zipfile
from pathlib import Path
from typing import Any, Iterable

SOURCE_DATE_EPOCH = 1784073600  # 2026-07-15T00:00:00Z
ZIP_TIMESTAMP = (2026, 7, 15, 0, 0, 0)
FIXED_ISO_DATE = "2026-07-15T00:00:00Z"
FIXED_PLAIN_DATE = "2026-07-15 00:00:00"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_generated_text(path: Path) -> None:
    text = path.read_text(errors="strict")
    text = re.sub(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?",
        FIXED_ISO_DATE,
        text,
    )
    text = re.sub(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", FIXED_PLAIN_DATE, text)
    path.write_text(text.replace("\r\n", "\n"), newline="\n")
    os.utime(path, (SOURCE_DATE_EPOCH, SOURCE_DATE_EPOCH))


def deterministic_zip(paths: Iterable[Path], destination: Path, *, base: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(paths, key=lambda item: item.relative_to(base).as_posix()):
            relative = path.relative_to(base).as_posix()
            info = zipfile.ZipInfo(relative, ZIP_TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            executable = path.suffix.lower() == ".exe" or bool(path.stat().st_mode & 0o111)
            mode = 0o100755 if executable else 0o100644
            info.external_attr = mode << 16
            archive.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    os.utime(destination, (SOURCE_DATE_EPOCH, SOURCE_DATE_EPOCH))


def write_manifest(root: Path, metadata: dict[str, Any], *, name: str = "manifest.json") -> Path:
    files = [path for path in root.rglob("*") if path.is_file() and path.name != name]
    payload = {
        **metadata,
        "source_date_epoch": SOURCE_DATE_EPOCH,
        "files": [
            {
                "path": path.relative_to(root).as_posix(),
                "bytes": path.stat().st_size,
                "sha256": sha256(path),
            }
            for path in sorted(files, key=lambda item: item.relative_to(root).as_posix())
        ],
    }
    manifest = root / name
    manifest.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", newline="\n")
    os.utime(manifest, (SOURCE_DATE_EPOCH, SOURCE_DATE_EPOCH))
    return manifest
