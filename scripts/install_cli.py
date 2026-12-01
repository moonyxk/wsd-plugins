#!/usr/bin/env python3
"""Install the official released Linux wsd-plugin CLI with SHA-256 verification."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
TOOL_DIR = ROOT / "target" / "tooling"
UPSTREAM = "moonyxk/WirelessStreamDeck"
TARGET = "x86_64-unknown-linux-musl"
MAX_ARCHIVE = 200 * 1024 * 1024
DIGEST_RE = re.compile(r"[0-9a-f]{64}\Z")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_json(path: str) -> object:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "wsd-plugins-ci",
               "X-GitHub-Api-Version": "2022-11-28"}
    token = os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(f"https://api.github.com{path}", headers=headers)
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise ValueError(f"GitHub API request failed with HTTP {error.code}") from error


def select_release(releases: list[dict], requested_tag: str = "") -> tuple[dict, dict] | None:
    for release in releases:
        tag = release.get("tag_name", "")
        if not isinstance(tag, str) or not re.fullmatch(r"v[0-9A-Za-z.+-]+", tag):
            continue
        if requested_tag and tag != requested_tag:
            continue
        if release.get("draft") or release.get("prerelease"):
            continue
        expected_name = f"wsd-plugin-{tag}-{TARGET}.tar.gz"
        matches = [asset for asset in release.get("assets", []) if asset.get("name") == expected_name]
        if len(matches) > 1:
            raise ValueError(f"Release {tag} contains duplicate CLI assets")
        if matches:
            return release, matches[0]
    return None


def asset_url(release: dict, asset: dict) -> str:
    tag = release["tag_name"]
    name = asset["name"]
    url = asset.get("browser_download_url", "")
    parts = urlsplit(url)
    expected_path = f"/{UPSTREAM}/releases/download/{quote(tag, safe='')}/{quote(name, safe='')}"
    if parts.scheme != "https" or parts.netloc.lower() != "github.com" or parts.path != expected_path or parts.query or parts.fragment:
        raise ValueError("Upstream asset URL is not the expected official GitHub release URL")
    return url


def fetch_asset(release: dict, asset: dict, limit: int) -> bytes:
    url = asset_url(release, asset)
    request = urllib.request.Request(url, headers={"User-Agent": "wsd-plugins-ci"})
    with urllib.request.urlopen(request, timeout=120) as response:
        data = response.read(limit + 1)
    if not data or len(data) > limit:
        raise ValueError(f"Downloaded asset {asset['name']} is empty or too large")
    return data


def expected_digest(release: dict, asset: dict) -> str:
    digest = asset.get("digest") or ""
    if digest.startswith("sha256:") and DIGEST_RE.fullmatch(digest[7:]):
        return digest[7:]
    manifests = [item for item in release.get("assets", []) if item.get("name") == "SHA256SUMS.txt"]
    if len(manifests) != 1:
        raise ValueError("Released CLI has neither a GitHub SHA-256 digest nor one SHA256SUMS.txt asset")
    text = fetch_asset(release, manifests[0], 1024 * 1024).decode("utf-8")
    matches = []
    for line in text.splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]{64})[ \t]+\*?(.+)", line)
        if match and match.group(2) == asset["name"]:
            matches.append(match.group(1).lower())
    if len(matches) != 1:
        raise ValueError("SHA256SUMS.txt must contain exactly one entry for the CLI archive")
    return matches[0]


def extract_binary(archive_path: Path, destination: Path) -> None:
    with tarfile.open(archive_path, "r:gz") as archive:
        matches = [member for member in archive.getmembers() if PurePosixPath(member.name).name == "wsd-plugin"]
        if len(matches) != 1:
            raise ValueError("CLI archive must contain exactly one wsd-plugin binary")
        member = matches[0]
        parts = PurePosixPath(member.name)
        if parts.is_absolute() or ".." in parts.parts or not member.isfile() or not 0 < member.size <= MAX_ARCHIVE:
            raise ValueError("CLI archive contains an unsafe wsd-plugin entry")
        source = archive.extractfile(member)
        if source is None:
            raise ValueError("Cannot read the CLI binary")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with source, destination.open("wb") as output:
            shutil.copyfileobj(source, output)
    destination.chmod(0o755)


def output(**values: object) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as file:
            for key, value in values.items():
                file.write(f"{key}={value}\n")


def main() -> None:
    requested_tag = os.environ.get("WSD_PLUGIN_RELEASE_TAG", "").strip()
    pinned_digest = os.environ.get("WSD_PLUGIN_RELEASE_SHA256", "").strip().lower()
    require_pin = os.environ.get("REQUIRE_PIN") == "true"
    allow_missing = os.environ.get("ALLOW_MISSING") == "true"
    if pinned_digest and not DIGEST_RE.fullmatch(pinned_digest):
        raise ValueError("WSD_PLUGIN_RELEASE_SHA256 must be a 64-digit SHA-256")
    if require_pin and (not requested_tag or not pinned_digest):
        raise ValueError("A release requires repository variables WSD_PLUGIN_RELEASE_TAG and WSD_PLUGIN_RELEASE_SHA256")
    if bool(requested_tag) != bool(pinned_digest):
        raise ValueError("Set both WSD_PLUGIN_RELEASE_TAG and WSD_PLUGIN_RELEASE_SHA256, or neither")
    binary = TOOL_DIR / "bin" / "wsd-plugin"
    binary.unlink(missing_ok=True)
    if requested_tag:
        if not re.fullmatch(r"v[0-9A-Za-z.+-]+", requested_tag):
            raise ValueError("Invalid WSD_PLUGIN_RELEASE_TAG")
        release = request_json(f"/repos/{UPSTREAM}/releases/tags/{quote(requested_tag, safe='')}")
        releases = [release]
    else:
        releases = request_json(f"/repos/{UPSTREAM}/releases?per_page=100")
    if not isinstance(releases, list):
        raise ValueError("Unexpected GitHub release response")
    selected = select_release(releases, requested_tag)
    if selected is None:
        if allow_missing and not requested_tag:
            output(installed="false", release_tag="", sha256="")
            print("::warning::No stable released wsd-plugin Linux CLI exists yet; Rust/WASI and repository checks ran, but CLI validation is pending.")
            return
        raise ValueError("No stable official release contains the required wsd-plugin Linux archive")
    release, asset = selected
    expected = expected_digest(release, asset)
    if pinned_digest and expected != pinned_digest:
        raise ValueError("Released CLI digest does not match WSD_PLUGIN_RELEASE_SHA256")
    data = fetch_asset(release, asset, MAX_ARCHIVE)
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise ValueError("Downloaded CLI archive failed SHA-256 verification")
    TOOL_DIR.mkdir(parents=True, exist_ok=True)
    archive_path = TOOL_DIR / "wsd-plugin.tar.gz"
    try:
        archive_path.write_bytes(data)
        extract_binary(archive_path, binary)
    finally:
        archive_path.unlink(missing_ok=True)
    child_env = os.environ.copy()
    for key in ("GH_TOKEN", "GITHUB_TOKEN", "WSD_PLUGIN_SIGNING_KEY"):
        child_env.pop(key, None)
    result = subprocess.run([str(binary), "--help"], capture_output=True, text=True, timeout=30, check=True, env=child_env)
    for command in ("build", "pack", "sign", "verify"):
        if not re.search(rf"(?m)^\s*{command}(?:\s|$)", result.stdout):
            raise ValueError(f"Released CLI help does not expose the {command} command")
    gha_path = os.environ.get("GITHUB_PATH")
    if gha_path:
        with open(gha_path, "a", encoding="utf-8") as file:
            file.write(str(binary.parent) + "\n")
    output(installed="true", release_tag=release["tag_name"], sha256=actual)
    print(f"Validated released wsd-plugin {release['tag_name']} (SHA-256 {actual}).")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, tarfile.TarError, subprocess.SubprocessError, urllib.error.URLError) as error:
        print(f"::error::{str(error).replace(chr(10), ' ').replace(chr(13), ' ')}", file=sys.stderr)
        sys.exit(1)
