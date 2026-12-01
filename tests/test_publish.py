import base64
import copy
import contextlib
import io
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import publish
import repo


def make_entry(data, plugin_id="clock", version="1.2.3"):
    tag = f"{plugin_id}-v{version}"
    return {"id": plugin_id, "name": "Clock", "version": version, "description": "Time", "capabilities": [],
            "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "signature_key": base64.b64encode(bytes(32)).decode(),
            "download_url": repo.asset_url(repo.OFFICIAL_REPO, tag, f"{plugin_id}-{version}.wsd"), "icon_url": None}


class FakeGitHub:
    def __init__(self):
        self.release = None
        self.index = {"schema_version": 1, "plugins": []}
        self.index_sha = "initial"
        self.conflicts = 0
        self.uploads = 0
        self.fail_upload_once = False

    def api(self, method, path, body=None):
        if method == "GET" and "/releases/tags/" in path:
            if self.release is None:
                raise publish.ApiError(404, "not found")
            return copy.deepcopy(self.release)
        if method == "POST" and path.endswith("/releases"):
            self.release = dict(body, id=1, assets=[], upload_url="unused")
            return copy.deepcopy(self.release)
        if method == "GET" and path.endswith("/releases/1"):
            return copy.deepcopy(self.release)
        if method == "PATCH" and path.endswith("/releases/1"):
            self.release.update(body)
            return copy.deepcopy(self.release)
        if method == "DELETE" and "/releases/assets/" in path:
            asset_id = int(path.rsplit("/", 1)[1])
            self.release["assets"] = [a for a in self.release["assets"] if a["id"] != asset_id]
            return None
        if method == "GET" and "/contents/index.json?" in path:
            content = base64.b64encode(json.dumps(self.index).encode()).decode()
            return {"sha": self.index_sha, "encoding": "base64", "content": content}
        if method == "PUT" and path.endswith("/contents/index.json"):
            if self.conflicts:
                self.conflicts -= 1
                raise publish.ApiError(409, "conflict")
            if body["sha"] != self.index_sha:
                raise publish.ApiError(409, "conflict")
            self.index = json.loads(base64.b64decode(body["content"]))
            self.index_sha = "updated"
            return {}
        raise AssertionError((method, path, body))

    def upload(self, release, path):
        self.uploads += 1
        if self.fail_upload_once and self.uploads == 2:
            self.fail_upload_once = False
            raise publish.ApiError(500, "simulated upload failure")
        data = path.read_bytes()
        asset = {"id": self.uploads, "name": path.name, "state": "uploaded", "size": len(data),
                 "digest": "sha256:" + hashlib.sha256(data).hexdigest()}
        self.release["assets"].append(asset)
        return asset


class PublishTest(unittest.TestCase):
    def setUp(self):
        parent = ROOT / "target" / "tests"
        parent.mkdir(parents=True, exist_ok=True)
        self.scratch = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.release_dir = self.root / "release"
        self.release_dir.mkdir()
        redirect = contextlib.redirect_stdout(io.StringIO())
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)

    def files(self, data):
        entry = make_entry(data)
        package = self.root / "clock-1.2.3.wsd"
        package.write_bytes(data)
        (self.release_dir / "index.json").write_text(json.dumps({"schema_version": 1, "plugins": [entry]}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        return entry, package

    def test_new_release_retries_index_conflict_and_rerun_is_immutable(self):
        client = FakeGitHub()
        client.conflicts = 1
        entry, package = self.files(b"signed package")
        publish.publish(client, "clock-v1.2.3", entry, package, self.release_dir)
        self.assertFalse(client.release["draft"])
        self.assertEqual(client.index["plugins"], [entry])
        self.assertEqual({a["name"] for a in client.release["assets"]}, {"clock-1.2.3.wsd", "index.json"})
        uploads = client.uploads
        rebuilt_entry, package = self.files(b"different rebuild")
        publish.publish(client, "clock-v1.2.3", rebuilt_entry, package, self.release_dir)
        self.assertEqual(client.uploads, uploads)
        self.assertEqual(client.index["plugins"], [entry])
        self.assertEqual(json.loads(client.release["body"]), entry)

    def test_partial_draft_can_be_retried_without_publishing_incomplete_assets(self):
        client = FakeGitHub()
        client.fail_upload_once = True
        entry, package = self.files(b"signed package")
        with self.assertRaises(publish.ApiError):
            publish.publish(client, "clock-v1.2.3", entry, package, self.release_dir)
        self.assertTrue(client.release["draft"])
        publish.publish(client, "clock-v1.2.3", entry, package, self.release_dir)
        self.assertFalse(client.release["draft"])
        self.assertEqual(client.index["plugins"], [entry])
        self.assertEqual(len(client.release["assets"]), 2)

    def test_mismatched_existing_release_is_not_rewritten(self):
        client = FakeGitHub()
        entry, package = self.files(b"signed package")
        publish.publish(client, "clock-v1.2.3", entry, package, self.release_dir)
        client.release["assets"][0]["digest"] = "sha256:" + "0" * 64
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            publish.publish(client, "clock-v1.2.3", entry, package, self.release_dir)

    def test_index_rejects_replaced_or_duplicate_versions(self):
        entry = make_entry(b"first")
        updated, changed = publish.merge_index({"schema_version": 1, "plugins": []}, entry)
        self.assertTrue(changed)
        self.assertFalse(publish.merge_index(updated, entry)[1])
        with self.assertRaisesRegex(ValueError, "different index entry"):
            publish.merge_index(updated, make_entry(b"other"))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            publish.merge_index({"schema_version": 1, "plugins": [entry, entry]}, entry)

    def test_release_tag_must_still_resolve_to_validated_commit(self):
        class Tags:
            def api(self, method, path, body=None):
                if "/git/ref/tags/" in path:
                    return {"object": {"type": "tag", "sha": "b" * 40}}
                return {"object": {"type": "commit", "sha": "a" * 40}}
        publish.ensure_tag_commit(Tags(), "clock-v1.2.3", "a" * 40)
        with self.assertRaisesRegex(ValueError, "no longer points"):
            publish.ensure_tag_commit(Tags(), "clock-v1.2.3", "c" * 40)

    def test_published_index_asset_must_match_metadata(self):
        client = FakeGitHub()
        entry, package = self.files(b"signed package")
        publish.publish(client, "clock-v1.2.3", entry, package, self.release_dir)
        index_asset = next(a for a in client.release["assets"] if a["name"] == "index.json")
        index_asset["digest"] = "sha256:" + "0" * 64
        with self.assertRaisesRegex(ValueError, "index.json does not match"):
            publish.publish(client, "clock-v1.2.3", entry, package, self.release_dir)

    def test_authenticated_api_refuses_unexpected_hosts(self):
        client = publish.GitHub("fake-token")
        with self.assertRaisesRegex(ValueError, "unexpected host"):
            client.request("GET", "https://evil.example/collect")


if __name__ == "__main__":
    unittest.main()
