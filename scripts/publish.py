#!/usr/bin/env python3
"""Publish immutable plugin releases and reconcile the versioned gallery index."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlsplit

import repo

ENTRY_FIELDS = {"id", "name", "version", "description", "capabilities", "size", "sha256",
                "signature_key", "download_url", "icon_url"}
SHA_RE = re.compile(r"[0-9a-f]{64}\Z")


def validate_entry(entry: object, tag: str = "") -> dict:
    if not isinstance(entry, dict) or set(entry) != ENTRY_FIELDS:
        raise ValueError("Invalid index entry fields")
    info = repo.manifest_metadata(entry)
    expected_tag = f'{info["id"]}-v{info["version"]}'
    if tag and tag != expected_tag:
        raise ValueError("Release tag does not match index identity")
    size = entry["size"]
    if type(size) is not int or not 0 < size <= repo.MAX_PACKAGE:
        raise ValueError("Invalid package size")
    if not isinstance(entry["sha256"], str) or not SHA_RE.fullmatch(entry["sha256"]):
        raise ValueError("Invalid package SHA-256")
    try:
        key = base64.b64decode(entry["signature_key"], validate=True)
    except (TypeError, ValueError, binascii.Error) as error:
        raise ValueError("Invalid signature public key") from error
    if len(key) != 32:
        raise ValueError("Invalid Ed25519 public key length")
    base = f'{info["id"]}-{info["version"]}'
    if entry["download_url"] != repo.asset_url(repo.OFFICIAL_REPO, expected_tag, base + ".wsd"):
        raise ValueError("Invalid plugin download URL")
    if entry["icon_url"] not in (None, repo.asset_url(repo.OFFICIAL_REPO, expected_tag, base + ".png")):
        raise ValueError("Invalid icon URL")
    return entry


def merge_index(index: object, entry: dict) -> tuple[list | dict, bool]:
    validate_entry(entry)
    container = None
    if isinstance(index, list):
        current = index
    elif isinstance(index, dict) and index.get("schema_version") == 1 and isinstance(index.get("plugins"), list):
        current = index["plugins"]
        container = dict(index)
    else:
        raise ValueError("index.json has an unsupported schema")
    entries = []
    identities = set()
    exists = False
    for existing in current:
        validate_entry(existing)
        identity = (existing["id"], existing["version"])
        if identity in identities:
            raise ValueError("index.json contains a duplicate plugin version")
        identities.add(identity)
        if identity == (entry["id"], entry["version"]):
            if existing != entry:
                raise ValueError("A different index entry already exists for this immutable plugin version")
            exists = True
        entries.append(existing)
    if not exists:
        entries.append(entry)
        entries.sort(key=lambda item: (item["id"], item["version"]))
    if container is None:
        return entries, not exists
    container["plugins"] = entries
    return container, not exists


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"GitHub API HTTP {status}: {message}")
        self.status = status


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GitHub:
    def __init__(self, token: str):
        if not token:
            raise ValueError("GH_TOKEN is required to publish")
        self.token = token
        self.opener = urllib.request.build_opener(NoRedirect())

    def request(self, method: str, url: str, body: object = None, content_type: str = "application/json") -> object:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc not in {"api.github.com", "uploads.github.com"}:
            raise ValueError("Refusing authenticated request to an unexpected host")
        if isinstance(body, bytes):
            data = body
        elif body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        else:
            data = None
        headers = {"Accept": "application/vnd.github+json", "Authorization": f"Bearer {self.token}",
                   "Content-Type": content_type, "User-Agent": "wsd-plugins-ci",
                   "X-GitHub-Api-Version": "2022-11-28"}
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=120) as response:
                payload = response.read()
        except urllib.error.HTTPError as error:
            try:
                detail = json.loads(error.read(4096)).get("message", "request failed")
            except (ValueError, AttributeError):
                detail = "request failed"
            raise ApiError(error.code, str(detail)[:300]) from error
        return json.loads(payload) if payload else None

    def api(self, method: str, path: str, body: object = None) -> object:
        return self.request(method, "https://api.github.com" + path, body)

    def upload(self, release: dict, path: Path) -> dict:
        base_url = release.get("upload_url", "").split("{", 1)[0]
        parts = urlsplit(base_url)
        expected = f'/repos/{repo.OFFICIAL_REPO}/releases/{release["id"]}/assets'
        if parts.scheme != "https" or parts.netloc != "uploads.github.com" or parts.path != expected or parts.query or parts.fragment:
            raise ValueError("Invalid GitHub upload URL")
        content_type = "application/json" if path.name == "index.json" else "application/octet-stream"
        if path.suffix == ".png":
            content_type = "image/png"
        result = self.request("POST", f"{base_url}?name={quote(path.name, safe='')}", path.read_bytes(), content_type)
        return result


def check_assets(assets: list[dict], entry: dict) -> None:
    name = f'{entry["id"]}-{entry["version"]}.wsd'
    matches = [asset for asset in assets if asset.get("name") == name]
    if len(matches) != 1 or matches[0].get("state") != "uploaded":
        raise ValueError("Published release is missing the expected .wsd asset")
    if matches[0].get("size") != entry["size"] or matches[0].get("digest") != "sha256:" + entry["sha256"]:
        raise ValueError("Published asset size or SHA-256 does not match release metadata")
    indexes = [asset for asset in assets if asset.get("name") == "index.json" and asset.get("state") == "uploaded"]
    if len(indexes) != 1:
        raise ValueError("Published release is missing its index.json asset")
    payloads = ([entry], {"schema_version": 1, "plugins": [entry]})
    expected_indexes = set()
    for payload in payloads:
        data = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        expected_indexes.add((len(data), "sha256:" + hashlib.sha256(data).hexdigest()))
    if (indexes[0].get("size"), indexes[0].get("digest")) not in expected_indexes:
        raise ValueError("Published index.json does not match release metadata")
    if entry["icon_url"] is not None:
        icon_name = f'{entry["id"]}-{entry["version"]}.png'
        if len([asset for asset in assets if asset.get("name") == icon_name and asset.get("state") == "uploaded"]) != 1:
            raise ValueError("Published release is missing its icon asset")


def sync_index(client: GitHub, entry: dict) -> None:
    path = f"/repos/{repo.OFFICIAL_REPO}/contents/index.json"
    for attempt in range(5):
        current = client.api("GET", path + "?ref=main")
        if not isinstance(current, dict) or not current.get("sha") or current.get("encoding") != "base64":
            raise ValueError("Cannot read the main-branch index.json")
        try:
            existing = json.loads(base64.b64decode(current["content"]))
        except (KeyError, ValueError, binascii.Error) as error:
            raise ValueError("Cannot decode the main-branch index.json") from error
        merged, changed = merge_index(existing, entry)
        if not changed:
            print("The main index already contains this release.")
            return
        content = (json.dumps(merged, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        body = {"message": f'chore(index): publish {entry["id"]} {entry["version"]} (#11)',
                "content": base64.b64encode(content).decode("ascii"), "sha": current["sha"], "branch": "main"}
        try:
            client.api("PUT", path, body)
            print("Updated the main-branch index.json.")
            return
        except ApiError as error:
            if error.status != 409 or attempt == 4:
                raise
    raise ValueError("Could not update index.json after concurrent changes")


def ensure_tag_commit(client: GitHub, tag: str, expected_commit: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{40}", expected_commit):
        raise ValueError("A validated release commit is required")
    api_base = f"/repos/{repo.OFFICIAL_REPO}"
    reference = client.api("GET", f"{api_base}/git/ref/tags/{quote(tag, safe='')}")
    target = reference.get("object", {})
    seen = set()
    for _ in range(8):
        kind, sha = target.get("type"), target.get("sha")
        if kind == "commit":
            if sha != expected_commit:
                raise ValueError("Release tag no longer points to the validated commit")
            return
        if kind != "tag" or not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha) or sha in seen:
            break
        seen.add(sha)
        target = client.api("GET", f"{api_base}/git/tags/{sha}").get("object", {})
    raise ValueError("Release tag does not resolve to a commit")


def publication_files(entry: dict, package: Path, release_dir: Path) -> list[Path]:
    expected_name = f'{entry["id"]}-{entry["version"]}.wsd'
    if package.name != expected_name or package.is_symlink() or not package.is_file():
        raise ValueError("Signed package path does not match the release")
    data = package.read_bytes()
    if len(data) != entry["size"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError("Signed package does not match metadata")
    index = release_dir / "index.json"
    if index.is_symlink() or not index.is_file():
        raise ValueError("Missing release index.json")
    if json.loads(index.read_text(encoding="utf-8")) not in ([entry], {"schema_version": 1, "plugins": [entry]}):
        raise ValueError("Release index.json does not match the package metadata")
    files = [package, index]
    if entry["icon_url"] is not None:
        icon = release_dir / f'{entry["id"]}-{entry["version"]}.png'
        if icon.is_symlink() or not icon.is_file():
            raise ValueError("Missing packaged icon")
        files.append(icon)
    return files


def publish(client: GitHub, tag: str, entry: dict, package: Path, release_dir: Path) -> None:
    validate_entry(entry, tag)
    files = publication_files(entry, package, release_dir)
    api_base = f"/repos/{repo.OFFICIAL_REPO}"
    try:
        release = client.api("GET", f"{api_base}/releases/tags/{quote(tag, safe='')}")
    except ApiError as error:
        if error.status != 404:
            raise
        release = None
    if release and not release.get("draft"):
        try:
            published_entry = validate_entry(json.loads(release.get("body") or ""), tag)
        except (ValueError, TypeError) as error:
            raise ValueError("Existing published release does not have valid JSON metadata; refusing to alter it") from error
        check_assets(release.get("assets", []), published_entry)
        print("Release already exists; keeping published assets immutable and reconciling its index entry.")
        entry = published_entry
    else:
        body = json.dumps(entry, indent=2, ensure_ascii=False)
        prerelease = "-" in entry["version"].split("+", 1)[0]
        if release:
            try:
                previous = validate_entry(json.loads(release.get("body") or ""), tag)
            except (ValueError, TypeError) as error:
                raise ValueError("Existing draft is not a compatible plugin release; refusing to alter it") from error
            names = {path.name for path in files}
            if any(asset.get("name") not in names for asset in release.get("assets", [])):
                raise ValueError("Existing draft contains unexpected assets; inspect it manually")
            release = client.api("PATCH", f'{api_base}/releases/{release["id"]}',
                                 {"body": body, "prerelease": prerelease})
            for asset in release.get("assets", []):
                client.api("DELETE", f'{api_base}/releases/assets/{asset["id"]}')
        else:
            release = client.api("POST", api_base + "/releases",
                                 {"tag_name": tag, "name": f'{entry["id"]} v{entry["version"]}',
                                  "body": body, "draft": True, "prerelease": prerelease, "make_latest": "false"})
        for path in files:
            uploaded = client.upload(release, path)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if (uploaded.get("name") != path.name or uploaded.get("state") != "uploaded"
                    or uploaded.get("size") != path.stat().st_size or uploaded.get("digest") != "sha256:" + digest):
                raise ValueError(f"GitHub did not confirm the uploaded asset digest: {path.name}")
        release = client.api("GET", f'{api_base}/releases/{release["id"]}')
        check_assets(release.get("assets", []), entry)
        client.api("PATCH", f'{api_base}/releases/{release["id"]}', {"draft": False, "make_latest": "false"})
        print(f"Published {tag} with a signed package and index.json.")
    try:
        sync_index(client, entry)
    except (ApiError, ValueError, OSError) as error:
        raise ValueError(f"Release {tag} is published, but index update failed. Rerun workflow_dispatch for this tag: {error}") from error


def main() -> None:
    if os.environ.get("GITHUB_REPOSITORY") != repo.OFFICIAL_REPO:
        raise ValueError("Publishing is restricted to the official plugin repository")
    tag = os.environ.get("RELEASE_TAG", "")
    package = Path(os.environ.get("PACKAGE_PATH", ""))
    release_dir = repo.TARGET / "release"
    entry = json.loads((release_dir / "entry.json").read_text(encoding="utf-8"))
    client = GitHub(os.environ.get("GH_TOKEN", ""))
    ensure_tag_commit(client, tag, os.environ.get("RELEASE_COMMIT", ""))
    publish(client, tag, entry, package, release_dir)


if __name__ == "__main__":
    try:
        main()
    except (ApiError, ValueError, OSError, urllib.error.URLError) as error:
        print(f"::error::{str(error).replace(chr(10), ' ').replace(chr(13), ' ')}", file=sys.stderr)
        sys.exit(1)
