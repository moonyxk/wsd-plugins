#!/usr/bin/env python3
"""Validate, build, and describe official plugin packages."""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = ROOT / "plugins"
TARGET = ROOT / "target"
ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]*\Z", re.ASCII)
VERSION_RE = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?\Z",
    re.ASCII,
)
MAX_PACKAGE = 20 * 1024 * 1024
OFFICIAL_REPO = "moonyxk/wsd-plugins"


def validate_version(version: object) -> str:
    if not isinstance(version, str) or len(version) > 100:
        raise ValueError("Plugin version must be a SemVer string")
    match = VERSION_RE.fullmatch(version)
    if not match:
        raise ValueError(f"Invalid SemVer version: {version!r}")
    pre = match.group(4)
    if pre and any(part.isdigit() and len(part) > 1 and part[0] == "0" for part in pre.split(".")):
        raise ValueError(f"Numeric prerelease identifiers must not have leading zeros: {version!r}")
    return version


def manifest_metadata(manifest: object, directory_id: str | None = None) -> dict:
    if not isinstance(manifest, dict):
        raise ValueError("Plugin manifest must be a TOML table")
    plugin_id = manifest.get("id")
    if not isinstance(plugin_id, str) or len(plugin_id) > 100 or not ID_RE.fullmatch(plugin_id):
        raise ValueError("Plugin id must start with a lowercase ASCII letter/digit and contain only lowercase letters, digits, '-' or '_'")
    if directory_id is not None and plugin_id != directory_id:
        raise ValueError(f"Plugin id {plugin_id!r} does not match directory {directory_id!r}")
    version = validate_version(manifest.get("version"))
    name = manifest.get("name")
    description = manifest.get("description", "")
    capabilities = manifest.get("capabilities", [])
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"Plugin {plugin_id} needs a nonempty name")
    if not isinstance(description, str):
        raise ValueError(f"Plugin {plugin_id} description must be a string")
    if not isinstance(capabilities, list) or not all(isinstance(item, str) and item for item in capabilities):
        raise ValueError(f"Plugin {plugin_id} capabilities must be a list of strings")
    return {"id": plugin_id, "name": name, "version": version,
            "description": description, "capabilities": capabilities}


def discover_plugins(directory: Path = PLUGIN_ROOT) -> list[dict]:
    if not directory.is_dir() or directory.is_symlink():
        raise ValueError("plugins/ must be a real directory")
    result = []
    for child in sorted(directory.iterdir()):
        if child.name == ".gitkeep" and child.is_file() and not child.is_symlink():
            continue
        if child.is_symlink() or not child.is_dir():
            raise ValueError(f"Unexpected item in plugins/: {child.name}")
        cargo = child / "Cargo.toml"
        manifest_path = child / "plugin.toml"
        for path in (cargo, manifest_path):
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"{child.name} needs regular Cargo.toml and plugin.toml files")
        with manifest_path.open("rb") as file:
            metadata = manifest_metadata(tomllib.load(file), child.name)
        metadata["path"] = child
        result.append(metadata)
    return result


def resolve_tag(plugins: list[dict], tag: str) -> dict:
    matches = [plugin for plugin in plugins if tag == f'{plugin["id"]}-v{plugin["version"]}']
    if len(matches) != 1:
        raise ValueError(f"Tag {tag!r} must match exactly one plugins/<id>/plugin.toml id and version")
    return matches[0]


def resolve_plugin(plugins: list[dict], plugin_id: str) -> dict:
    if not ID_RE.fullmatch(plugin_id):
        raise ValueError("Plugin id must start with a lowercase ASCII letter/digit and contain only lowercase letters, digits, '-' or '_'")
    matches = [plugin for plugin in plugins if plugin_id == plugin["id"]]
    if len(matches) != 1:
        raise ValueError(f"Plugin {plugin_id!r} must match exactly one directory under plugins/")
    return matches[0]


def gha_output(**values: object) -> None:
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as file:
            for key, value in values.items():
                file.write(f"{key}={value}\n")


def asset_url(repo: str, tag: str, name: str) -> str:
    if repo != OFFICIAL_REPO:
        raise ValueError("Official release metadata may only name moonyxk/wsd-plugins")
    return f"https://github.com/{repo}/releases/download/{quote(tag, safe='')}/{quote(name, safe='')}"


def read_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    if info.file_size > limit or info.is_dir():
        raise ValueError(f"Invalid or oversized package member: {info.filename}")
    with archive.open(info) as file:
        data = file.read(limit + 1)
    if len(data) > limit or len(data) != info.file_size:
        raise ValueError(f"Invalid or oversized package member: {info.filename}")
    return data


def inspect_package(package: Path, source: dict, signed: bool, repo: str = OFFICIAL_REPO) -> tuple[dict, bytes | None]:
    if package.is_symlink() or not package.is_file() or not 0 < package.stat().st_size <= MAX_PACKAGE:
        raise ValueError("Package must be a regular, nonempty .wsd file of at most 20 MiB")
    tag = f'{source["id"]}-v{source["version"]}'
    expected_filename = f'{source["id"]}-{source["version"]}.wsd'
    if package.name != expected_filename:
        raise ValueError(f"Expected asset name {expected_filename}")
    with zipfile.ZipFile(package) as archive:
        infos = archive.infolist()
        allowed = {"wsd-package.toml", "plugin.toml", "plugin.wasm", "icon.png", "signature.json"}
        names = [item.filename for item in infos]
        if len(set(names)) != len(names) or not set(names).issubset(allowed):
            raise ValueError("Package has duplicate or unexpected entries")
        if not {"wsd-package.toml", "plugin.toml", "plugin.wasm"}.issubset(names):
            raise ValueError("Package is missing required entries")
        if any(info.is_dir() for info in infos) or sum(info.file_size for info in infos) > MAX_PACKAGE:
            raise ValueError("Package has directories or exceeds the decompressed size limit")
        by_name = {info.filename: info for info in infos}
        manifest = tomllib.loads(read_member(archive, by_name["plugin.toml"], 1024 * 1024).decode("utf-8"))
        actual = manifest_metadata(manifest)
        expected = {key: source[key] for key in ("id", "name", "version", "description", "capabilities")}
        if actual != expected:
            raise ValueError("Package metadata does not match the tagged plugin manifest")
        signature_info = by_name.get("signature.json")
        if signed != (signature_info is not None):
            raise ValueError("Expected a signed package" if signed else "Expected an unsigned package")
        signature_key = None
        if signature_info:
            signature = json.loads(read_member(archive, signature_info, 64 * 1024))
            if not isinstance(signature, dict):
                raise ValueError("Invalid signature metadata")
            signature_key = signature.get("key")
            try:
                key_bytes = base64.b64decode(signature_key, validate=True)
                sig_bytes = base64.b64decode(signature.get("sig"), validate=True)
            except (TypeError, ValueError, binascii.Error) as error:
                raise ValueError("Invalid Base64 signature metadata") from error
            if len(key_bytes) != 32 or len(sig_bytes) != 64:
                raise ValueError("Invalid Ed25519 public key or signature length")
        icon = read_member(archive, by_name["icon.png"], 4 * 1024 * 1024) if "icon.png" in by_name else None
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    entry = dict(actual, size=package.stat().st_size, sha256=digest, signature_key=signature_key,
                 download_url=asset_url(repo, tag, expected_filename),
                 icon_url=asset_url(repo, tag, f'{source["id"]}-{source["version"]}.png') if icon is not None else None)
    return entry, icon


def build_plugins(plugins: list[dict], tag: str) -> None:
    selected = [resolve_tag(plugins, tag)] if tag else plugins
    if not selected:
        print("No plugins to build or pack.")
        return
    cli = TARGET / "tooling" / "bin" / "wsd-plugin"
    if not cli.is_file():
        raise ValueError("The released wsd-plugin CLI has not been installed")
    output_dir = TARGET / "packages"
    output_dir.mkdir(parents=True, exist_ok=True)
    for plugin in selected:
        project = plugin["path"].resolve()
        output = output_dir / f'{plugin["id"]}-{plugin["version"]}.wsd'
        output.unlink(missing_ok=True)
        environment = os.environ.copy()
        environment["CARGO_TARGET_DIR"] = str(project / "target")
        subprocess.run([str(cli), "build", str(project)], check=True, env=environment, cwd=ROOT)
        subprocess.run([str(cli), "pack", str(project), "--output", str(output)], check=True, cwd=ROOT)
        subprocess.run([str(cli), "verify", str(output)], check=True, cwd=ROOT)
        inspect_package(output, plugin, signed=False)
        print(f'Validated unsigned package for {plugin["id"]} {plugin["version"]}.')


def write_release_metadata(package: Path, plugin: dict) -> None:
    entry, icon = inspect_package(package, plugin, signed=True)
    output_dir = TARGET / "release"
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "entry.json").write_text(json.dumps(entry, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    (output_dir / "index.json").write_text(
        json.dumps([entry], indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    if icon is not None:
        (output_dir / f'{plugin["id"]}-{plugin["version"]}.png').write_bytes(icon)
    print(f'Prepared signed metadata for {plugin["id"]} {plugin["version"]}.')


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("discover", "build", "inspect-unsigned", "metadata"))
    parser.add_argument("--tag", default="")
    parser.add_argument("--plugin", default="")
    parser.add_argument("--package", type=Path)
    args = parser.parse_args()
    if args.plugin and args.command != "discover":
        parser.error("--plugin is only valid with discover")
    if args.tag and args.plugin:
        parser.error("--tag and --plugin are mutually exclusive")
    plugins = discover_plugins()
    if args.command == "discover":
        selected = resolve_tag(plugins, args.tag) if args.tag else None
        if args.plugin:
            selected = resolve_plugin(plugins, args.plugin)
        values = {"has_plugins": str(bool(plugins)).lower()}
        if selected:
            values.update(plugin_id=selected["id"], version=selected["version"],
                          tag=f'{selected["id"]}-v{selected["version"]}',
                          package=f'{selected["id"]}-{selected["version"]}.wsd')
        gha_output(**values)
        print(f"Validated {len(plugins)} plugin(s).")
    elif args.command == "build":
        build_plugins(plugins, args.tag)
    else:
        if not args.tag or args.package is None:
            parser.error("--tag and --package are required")
        plugin = resolve_tag(plugins, args.tag)
        if args.command == "inspect-unsigned":
            inspect_package(args.package, plugin, signed=False)
            print("Unsigned package identity matches the tag.")
        else:
            write_release_metadata(args.package, plugin)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        print(f"::error::{str(error).replace(chr(10), ' ').replace(chr(13), ' ')}", file=sys.stderr)
        sys.exit(1)
