import base64
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import install_cli
import repo


class Fixture(unittest.TestCase):
    def setUp(self):
        parent = ROOT / "target" / "tests"
        parent.mkdir(parents=True, exist_ok=True)
        self.scratch = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)

    def plugin(self, plugin_id="clock", version="1.2.3"):
        folder = self.root / "plugins" / plugin_id
        folder.mkdir(parents=True)
        (folder / "Cargo.toml").write_text('[package]\nname = "clock"\nversion = "1.2.3"\n', encoding="utf-8")
        (folder / "plugin.toml").write_text(
            f'id = "{plugin_id}"\nname = "Clock"\nversion = "{version}"\n'
            'description = "Time"\ncapabilities = ["storage"]\n', encoding="utf-8"
        )
        return folder

    def package(self, folder, signed=False, icon=False, duplicate=False):
        name = f'{folder.name}-1.2.3.wsd'
        path = self.root / name
        signature = {"key": base64.b64encode(bytes(32)).decode(), "sig": base64.b64encode(bytes(64)).decode()}
        with zipfile.ZipFile(path, "w") as archive, warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            archive.writestr("wsd-package.toml", "format = 1\n")
            archive.writestr("plugin.toml", (folder / "plugin.toml").read_bytes())
            archive.writestr("plugin.wasm", b"fixture")
            if signed:
                archive.writestr("signature.json", json.dumps(signature))
            if icon:
                archive.writestr("icon.png", b"fixture-icon")
            if duplicate:
                archive.writestr("plugin.toml", b"duplicate")
        return path



class RepositoryTest(Fixture):
    def test_empty_directory_and_exact_tag_selection(self):
        plugins = self.root / "plugins"
        plugins.mkdir()
        (plugins / ".gitkeep").write_text("no plugins yet", encoding="utf-8")
        self.assertEqual(repo.discover_plugins(plugins), [])
        self.plugin()
        found = repo.discover_plugins(plugins)
        self.assertEqual(repo.resolve_tag(found, "clock-v1.2.3")["id"], "clock")
        with self.assertRaises(ValueError):
            repo.resolve_tag(found, "clock-v1.2.4")
        (plugins / "clock" / "plugin.toml").write_text('id = "wrong"\nname = "X"\nversion = "1.0.0"\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "does not match directory"):
            repo.discover_plugins(plugins)

    def test_semver_validation(self):
        self.assertEqual(repo.validate_version("1.2.3-beta.1+build.8"), "1.2.3-beta.1+build.8")
        for bad in ("1.2", "01.2.3", "1.2.3-beta.01", "1.2.3/evil", "1.2.3\n"):
            with self.subTest(version=bad), self.assertRaises(ValueError):
                repo.validate_version(bad)

    def test_package_identity_signature_and_icon_metadata(self):
        folder = self.plugin()
        source = repo.discover_plugins(folder.parent)[0]
        unsigned = self.package(folder)
        repo.inspect_package(unsigned, source, signed=False)
        with self.assertRaisesRegex(ValueError, "signed package"):
            repo.inspect_package(unsigned, source, signed=True)
        signed = self.package(folder, signed=True, icon=True)
        entry, icon = repo.inspect_package(signed, source, signed=True)
        self.assertEqual(entry["sha256"], hashlib.sha256(signed.read_bytes()).hexdigest())
        self.assertEqual(entry["size"], signed.stat().st_size)
        self.assertEqual(entry["capabilities"], ["storage"])
        self.assertTrue(entry["download_url"].endswith("clock-v1.2.3/clock-1.2.3.wsd"))
        self.assertTrue(entry["icon_url"].endswith("clock-v1.2.3/clock-1.2.3.png"))
        self.assertEqual(icon, b"fixture-icon")
        with self.assertRaisesRegex(ValueError, "unsigned package"):
            repo.inspect_package(signed, source, signed=False)
        broken = self.package(folder, signed=True, duplicate=True)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            repo.inspect_package(broken, source, signed=True)

    def test_build_uses_released_tool_and_checks_produced_identity(self):
        folder = self.plugin()
        source = repo.discover_plugins(folder.parent)[0]
        fake_target = self.root / "build-target"
        cli = fake_target / "tooling" / "bin" / "wsd-plugin"
        cli.parent.mkdir(parents=True)
        cli.write_text("fixture", encoding="utf-8")
        calls = []

        def run(args, **kwargs):
            calls.append(args[1])
            if args[1] == "build":
                self.assertEqual(kwargs["env"]["CARGO_TARGET_DIR"], str(folder / "target"))
            if args[1] == "pack":
                generated = self.package(folder)
                Path(args[args.index("--output") + 1]).write_bytes(generated.read_bytes())
            return subprocess.CompletedProcess(args, 0)

        with mock.patch.object(repo, "TARGET", fake_target), mock.patch.object(repo.subprocess, "run", side_effect=run), \
             contextlib.redirect_stdout(io.StringIO()):
            repo.build_plugins([source], "clock-v1.2.3")
        self.assertEqual(calls, ["build", "pack", "verify"])


class InstallerTest(Fixture):
    def archive(self, name="wsd-plugin", mode=tarfile.REGTYPE):
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode="w:gz") as archive:
            data = b"binary fixture"
            info = tarfile.TarInfo(name)
            info.type = mode
            info.size = len(data) if mode == tarfile.REGTYPE else 0
            if mode != tarfile.REGTYPE:
                info.linkname = "elsewhere"
            archive.addfile(info, io.BytesIO(data) if mode == tarfile.REGTYPE else None)
        return output.getvalue()

    def release(self, data, draft=False, prerelease=False):
        tag = "v1.2.3"
        name = f"wsd-plugin-{tag}-{install_cli.TARGET}.tar.gz"
        return {"tag_name": tag, "draft": draft, "prerelease": prerelease, "assets": [{
            "name": name, "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
            "browser_download_url": f"https://github.com/{install_cli.UPSTREAM}/releases/download/{tag}/{name}"
        }]}

    def test_selects_stable_official_release_only(self):
        data = self.archive()
        stable = self.release(data)
        self.assertIsNone(install_cli.select_release([self.release(data, prerelease=True)]))
        self.assertEqual(install_cli.select_release([self.release(data, draft=True), stable])[0], stable)
        malicious = dict(stable["assets"][0], browser_download_url="https://evil.example/asset")
        with self.assertRaisesRegex(ValueError, "official GitHub"):
            install_cli.asset_url(stable, malicious)
        tag = "v1.2.3+build.4"
        name = f"wsd-plugin-{tag}-{install_cli.TARGET}.tar.gz"
        plus_release = {"tag_name": tag}
        plus_asset = {"name": name, "browser_download_url": f"https://github.com/{install_cli.UPSTREAM}/releases/download/{tag}/{name}"}
        self.assertEqual(install_cli.asset_url(plus_release, plus_asset), plus_asset["browser_download_url"])

    def test_archive_rejects_traversal_and_symlinks(self):
        for name, mode in (("../wsd-plugin", tarfile.REGTYPE), ("wsd-plugin", tarfile.SYMTYPE)):
            archive = self.root / "cli.tar.gz"
            archive.write_bytes(self.archive(name, mode))
            with self.subTest(name=name, mode=mode), self.assertRaises(ValueError):
                install_cli.extract_binary(archive, self.root / "cli")

    def test_empty_repository_warns_when_no_cli_release_exists(self):
        output = self.root / "output"
        with mock.patch.dict(os.environ, {"ALLOW_MISSING": "true", "GITHUB_OUTPUT": str(output)}, clear=True), \
             mock.patch.object(install_cli, "TOOL_DIR", self.root / "tool"), \
             mock.patch.object(install_cli, "request_json", return_value=[]), contextlib.redirect_stdout(io.StringIO()):
            install_cli.main()
        self.assertIn("installed=false", output.read_text(encoding="utf-8"))

    def test_verified_cli_is_installed_without_forwarding_tokens(self):
        data = self.archive()
        release = self.release(data)
        output = self.root / "output"
        env = {"GITHUB_OUTPUT": str(output), "GH_TOKEN": "fake-token", "WSD_PLUGIN_SIGNING_KEY": "fake-key"}
        result = subprocess.CompletedProcess([], 0, stdout="  build  build\n  pack  pack\n  sign  sign\n  verify  verify\n")
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(install_cli, "TOOL_DIR", self.root / "tool"), \
             mock.patch.object(install_cli, "request_json", return_value=[release]), \
             mock.patch.object(install_cli, "fetch_asset", return_value=data), \
             mock.patch.object(install_cli.subprocess, "run", return_value=result) as run, \
             contextlib.redirect_stdout(io.StringIO()):
            install_cli.main()
        self.assertTrue((self.root / "tool" / "bin" / "wsd-plugin").is_file())
        self.assertNotIn("GH_TOKEN", run.call_args.kwargs["env"])
        self.assertNotIn("WSD_PLUGIN_SIGNING_KEY", run.call_args.kwargs["env"])
        self.assertIn("release_tag=v1.2.3", output.read_text(encoding="utf-8"))

    def test_release_pin_mismatch_fails_before_download(self):
        data = self.archive()
        release = self.release(data)
        env = {"REQUIRE_PIN": "true", "WSD_PLUGIN_RELEASE_TAG": "v1.2.3", "WSD_PLUGIN_RELEASE_SHA256": "0" * 64}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(install_cli, "TOOL_DIR", self.root / "tool"), \
             mock.patch.object(install_cli, "request_json", return_value=release), \
             mock.patch.object(install_cli, "fetch_asset") as download:
            with self.assertRaisesRegex(ValueError, "digest does not match"):
                install_cli.main()
            download.assert_not_called()


if __name__ == "__main__":
    unittest.main()
