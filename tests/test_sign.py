import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == "posix", "signing runs on Linux GitHub-hosted runners")
class SigningTest(unittest.TestCase):
    def setUp(self):
        parent = ROOT / "target" / "tests"
        parent.mkdir(parents=True, exist_ok=True)
        self.scratch = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        cli = self.root / "target" / "tooling" / "bin" / "wsd-plugin"
        cli.parent.mkdir(parents=True)
        cli.write_text(
            '#!/usr/bin/env bash\n'
            'if [ -n "${WSD_PLUGIN_SIGNING_KEY+x}" ]; then exit 3; fi\n'
            'if [ "$(stat -c %a "$4")" != 600 ]; then exit 4; fi\n'
            'cat "$4"\n'
            'exit "$FAKE_EXIT"\n', encoding="utf-8"
        )
        cli.chmod(0o755)

    def run_sign(self, status):
        secret = "test-only-private-key-value"
        env = os.environ.copy()
        env.update(GITHUB_WORKSPACE=str(self.root), WSD_PLUGIN_SIGNING_KEY=secret, FAKE_EXIT=str(status))
        result = subprocess.run(["bash", str(ROOT / "scripts" / "sign.sh"), "package.wsd"],
                                cwd=self.root, env=env, text=True, capture_output=True)
        self.assertNotIn(secret, result.stdout + result.stderr)
        self.assertFalse((self.root / ".wsd-signing-key").exists())
        self.assertFalse((self.root / "target" / "sign-output.log").exists())
        return result

    def test_key_is_private_and_never_logged_on_success(self):
        self.assertEqual(self.run_sign(0).returncode, 0)

    def test_key_is_removed_and_cli_output_suppressed_on_failure(self):
        result = self.run_sign(1)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("output suppressed", result.stdout)

    def test_existing_signing_file_is_never_overwritten(self):
        existing = self.root / ".wsd-signing-key"
        existing.write_text("existing file", encoding="utf-8")
        secret = "test-only-private-key-value"
        env = os.environ.copy()
        env.update(GITHUB_WORKSPACE=str(self.root), WSD_PLUGIN_SIGNING_KEY=secret)
        result = subprocess.run(["bash", str(ROOT / "scripts" / "sign.sh"), "package.wsd"],
                                cwd=self.root, env=env, text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(secret, result.stdout + result.stderr)
        self.assertEqual(existing.read_text(encoding="utf-8"), "existing file")


if __name__ == "__main__":
    unittest.main()
