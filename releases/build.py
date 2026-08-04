#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.deterministic import (  # noqa: E402
    SOURCE_DATE_EPOCH,
    deterministic_zip,
    sha256,
    write_manifest,
)

VERSION = (ROOT / "VERSION").read_text().strip()
PACKAGE_NAME = f"open-micro-{VERSION}"
CARGO_LICENSE_FALLBACKS = {
    ("block2", "0.5.1"): "LICENSES/cargo/objc2-0.5-family-LICENSE.txt",
    ("bluez-async", "0.8.2"): "LICENSES/cargo/bluez-async-0.8.2-LICENSE-MIT",
    ("bluez-generated", "0.4.0"): "LICENSES/cargo/bluez-async-0.8.2-LICENSE-MIT",
    ("jni-sys-macros", "0.4.1"): "LICENSES/cargo/jni-sys-macros-0.4.1-LICENSE-MIT",
    ("objc-sys", "0.3.5"): "LICENSES/cargo/objc2-0.5-family-LICENSE.txt",
    ("objc2", "0.5.2"): "LICENSES/cargo/objc2-0.5-family-LICENSE.txt",
    ("objc2-core-bluetooth", "0.2.2"): "LICENSES/cargo/objc2-0.5-family-LICENSE.txt",
    ("objc2-encode", "4.1.0"): "LICENSES/cargo/objc2-encode-4.1.0-LICENSE.md",
    ("objc2-foundation", "0.2.2"): "LICENSES/cargo/objc2-0.5-family-LICENSE.txt",
    ("r-efi", "5.3.0"): "LICENSES/cargo/r-efi-5.3.0-AUTHORS",
    ("r-efi", "6.0.0"): "LICENSES/cargo/r-efi-6.0.0-AUTHORS",
}
REQUIRED_GUIDES = (
    "README.md",
    "docs/assembly.md",
    "docs/flashing.md",
    "docs/setup.md",
    "docs/sdk.md",
    "docs/inspection.md",
    "docs/qualification.md",
)
SOURCE_PATHS = (
    "VERSION",
    ".gitignore",
    "LICENSE",
    "NOTICE",
    "LICENSES",
    "REUSE.toml",
    "rust-toolchain.toml",
    ".python-version",
    "protocol",
    "hardware/electronics.json",
    "hardware/routes.json",
    "hardware/generate.py",
    "hardware/check.py",
    "hardware/export.py",
    "hardware/generated",
    "hardware/kicad/project-template.kicad_pro",
    "hardware/kicad/open-micro-top.kicad_pcb",
    "hardware/kicad/open-micro-top.kicad_pro",
    "hardware/kicad/open-micro-top.kicad_sch",
    "hardware/kicad/open-micro-sister.kicad_pcb",
    "hardware/kicad/open-micro-sister.kicad_pro",
    "hardware/kicad/open-micro-sister.kicad_sch",
    "hardware/kicad/OpenMicro.kicad_sym",
    "hardware/kicad/fp-lib-table",
    "hardware/kicad/sym-lib-table",
    "hardware/kicad/OpenMicro.pretty",
    "mechanical/layout.json",
    "mechanical/requirements.txt",
    "mechanical/check.py",
    "mechanical/export.py",
    "mechanical/cad",
    "firmware/west.yml",
    "firmware/build.yaml",
    "firmware/versions.lock",
    "firmware/check.py",
    "firmware/boards",
    "firmware/config",
    "firmware/modules/open_micro",
    "firmware/bootloader-config",
    "firmware/tests",
    "host/Cargo.toml",
    "host/Cargo.lock",
    "host/crates",
    "integrations/omp/package.json",
    "integrations/omp/bun.lock",
    "integrations/omp/tsconfig.json",
    "integrations/omp/src",
    "integrations/omp/omp.example.json",
    "integrations/generic",
    "tools",
    "releases/build.py",
)


def run(command: list[str], *, cwd: Path = ROOT) -> None:
    environment = os.environ | {
        "SOURCE_DATE_EPOCH": str(SOURCE_DATE_EPOCH),
        "PYTHONHASHSEED": "0",
    }
    subprocess.run(command, cwd=cwd, env=environment, check=True)


def copy_path(relative: str, destination_root: Path) -> None:
    source = ROOT / relative
    if not source.exists():
        raise SystemExit(f"release source missing: {relative}")
    destination = destination_root / relative
    if source.is_dir():
        shutil.copytree(
            source,
            destination,
            copy_function=shutil.copyfile,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.lck", "*.kicad_prl", ".DS_Store"),
        )
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)


def cargo_third_party_notices() -> str:
    """Bundle license texts for every non-workspace crate linked into host binaries."""
    metadata = json.loads(
        subprocess.check_output(
            ["cargo", "metadata", "--locked", "--format-version", "1"],
            cwd=ROOT / "host",
            text=True,
        )
    )
    sections = [
        "Open Micro host third-party notices",
        "Generated from host/Cargo.lock and the resolved Cargo package sources.",
        "",
    ]
    packages = sorted(
        (package for package in metadata["packages"] if package.get("source") is not None),
        key=lambda package: (package["name"].lower(), package["version"]),
    )
    for package in packages:
        package_root = Path(package["manifest_path"]).parent
        notice_files = sorted(
            (
                path
                for path in package_root.iterdir()
                if path.is_file()
                and path.name.lower().startswith(("license", "licence", "copying", "copyright", "notice"))
            ),
            key=lambda path: path.name.lower(),
        )
        sections += [
            "=" * 78,
            f'{package["name"]} {package["version"]}',
            f'Cargo source: {package["source"]}',
            f'License expression: {package.get("license") or "not declared"}',
        ]
        if package.get("repository"):
            sections.append(f'Repository: {package["repository"]}')
        if not notice_files:
            fallback = CARGO_LICENSE_FALLBACKS.get((package["name"], package["version"]))
            if fallback is None:
                raise SystemExit(
                    f'crate {package["name"]} {package["version"]} has no pinned license fallback'
                )
            notice_files = [ROOT / fallback]
        for notice in notice_files:
            text = notice.read_text(errors="strict").replace("\r\n", "\n").replace("\r", "\n").strip()
            sections += ["", f"--- {notice.name} ---", text]
        sections.append("")
    return "\n".join(sections).rstrip() + "\n"


def fix_mtimes(root: Path) -> None:
    for path in root.rglob("*"):
        if path.is_file():
            os.utime(path, (SOURCE_DATE_EPOCH, SOURCE_DATE_EPOCH))


def build_release(
    output: Path,
    *,
    kicad_cli: str | None,
    cad_python: str,
    app_uf2: Path,
    app_hex: Path,
    bootloader_uf2: Path,
    bootloader_hex: Path,
) -> Path:
    missing_guides = [guide for guide in REQUIRED_GUIDES if not (ROOT / guide).is_file()]
    if missing_guides:
        raise SystemExit(f"release guides missing: {missing_guides}")
    firmware_artifacts = (app_uf2, app_hex, bootloader_uf2, bootloader_hex)
    for firmware in firmware_artifacts:
        if not firmware.is_file():
            raise SystemExit(f"firmware artifact missing: {firmware}")

    if output.exists():
        shutil.rmtree(output)
    package = output / PACKAGE_NAME
    package.mkdir(parents=True)

    verification_commands = (
        ([sys.executable, "protocol/generate.py", "--check"], ROOT),
        ([sys.executable, "firmware/check.py"], ROOT),
        (["cargo", "test", "--locked", "--workspace"], ROOT / "host"),
        (["bun", "run", "check"], ROOT / "integrations/omp"),
        (["bun", "test"], ROOT / "integrations/omp"),
    )
    for command, cwd in verification_commands:
        run(command, cwd=cwd)

    electronics_command = [
        sys.executable,
        "hardware/export.py",
        "--output",
        str(package / "fabrication/electronics"),
    ]
    if kicad_cli:
        electronics_command.extend(("--kicad-cli", kicad_cli))
    run(electronics_command)
    run([cad_python, "mechanical/export.py", "--output", str(package / "fabrication/mechanical")])

    run(["cargo", "build", "--locked", "--release", "--workspace"], cwd=ROOT / "host")
    binaries = package / "host" / f"{platform.system().lower()}-{platform.machine().lower()}"
    binaries.mkdir(parents=True)
    executable_suffix = ".exe" if os.name == "nt" else ""
    for name in ("open-microd", "open-microctl", "open-micro-sim"):
        executable_name = f"{name}{executable_suffix}"
        source = ROOT / "host/target/release" / executable_name
        if not source.is_file():
            raise SystemExit(f"host release binary missing: {source}")
        destination = binaries / executable_name
        shutil.copyfile(source, destination)
        if os.name != "nt":
            destination.chmod(0o755)
    (binaries / "THIRD_PARTY-NOTICES.txt").write_text(
        cargo_third_party_notices(),
        newline="\n",
    )

    firmware_directory = package / "firmware"
    firmware_directory.mkdir()
    shutil.copyfile(app_uf2, firmware_directory / "open-micro-zmk.uf2")
    shutil.copyfile(app_hex, firmware_directory / "open-micro-zmk.hex")
    shutil.copyfile(bootloader_uf2, firmware_directory / "open-micro-bootloader-0.11.0.uf2")
    shutil.copyfile(bootloader_hex, firmware_directory / "open-micro-bootloader-0.11.0.hex")
    shutil.copyfile(ROOT / "firmware/versions.lock", firmware_directory / "versions.lock")

    documentation = package / "documentation"
    for guide in REQUIRED_GUIDES:
        source = ROOT / guide
        destination = documentation / guide
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)

    source_root = package / "source"
    for relative in SOURCE_PATHS:
        copy_path(relative, source_root)

    (package / "release.json").write_text(
        json.dumps(
            {
                "product": "Open Micro",
                "version": VERSION,
                "release_class": "first-article",
                "hardware_revision": "0.1",
                "protocol_major": 1,
                "qualification": "design verification complete; physical first-article qualification unperformed",
                "host_binary_platform": f"{platform.system().lower()}-{platform.machine().lower()}",
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        newline="\n",
    )
    (package / "verification.json").write_text(
        json.dumps(
            {
                "format": "open-micro-release-verification-v1",
                "source_checks": [
                    {
                        "command": ["python3" if part == sys.executable else part for part in command],
                        "cwd": str(cwd.relative_to(ROOT)) or ".",
                        "status": "passed",
                    }
                    for command, cwd in verification_commands
                ],
                "export_checks": {
                    "electronics": "passed",
                    "mechanical": "passed",
                },
                "firmware_artifacts": {
                    path.name: sha256(path) for path in firmware_artifacts
                },
                "physical_first_article": "unperformed",
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        newline="\n",
    )

    fix_mtimes(package)
    internal_manifest = write_manifest(
        package,
        {
            "format": "open-micro-first-article-release-v1",
            "version": VERSION,
        },
    )

    archive = output / f"{PACKAGE_NAME}.zip"
    deterministic_zip((path for path in package.rglob("*") if path.is_file()), archive, base=output)
    write_manifest(
        output,
        {
            "format": "open-micro-release-envelope-v1",
            "version": VERSION,
            "archive": archive.name,
            "archive_sha256": sha256(archive),
            "internal_manifest_sha256": sha256(internal_manifest),
        },
        name="release-manifest.json",
    )
    return archive


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the versioned Open Micro first-article release package")
    parser.add_argument("--output", type=Path, default=ROOT / "releases/out")
    parser.add_argument("--kicad-cli")
    parser.add_argument("--cad-python", default=os.environ.get("OPEN_MICRO_CAD_PYTHON", sys.executable))
    parser.add_argument("--app-uf2", type=Path, default=ROOT / "build/firmware/zephyr/zmk.uf2")
    parser.add_argument("--app-hex", type=Path, default=ROOT / "build/firmware/zephyr/zmk.hex")
    parser.add_argument(
        "--bootloader-uf2",
        type=Path,
        default=ROOT / "build/bootloader-open-micro/bootloader_mbr.uf2",
    )
    parser.add_argument(
        "--bootloader-hex",
        type=Path,
        default=ROOT / "build/bootloader-open-micro/bootloader_mbr.hex",
    )
    args = parser.parse_args()
    archive = build_release(
        args.output.resolve(),
        kicad_cli=args.kicad_cli,
        cad_python=args.cad_python,
        app_uf2=args.app_uf2.resolve(),
        app_hex=args.app_hex.resolve(),
        bootloader_uf2=args.bootloader_uf2.resolve(),
        bootloader_hex=args.bootloader_hex.resolve(),
    )
    print(f"first-article release: {archive}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
