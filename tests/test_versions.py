"""Release lookup, offline behavior and checkout safeguards."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import versions

URL = "https://github.com/leanprover-community/mathlib4"
OLD = "v4.36.0"
NEW = "v4.37.1"
TOOL = "leanprover/lean4:"
TOML = f'''name = "Demo"
[[require]]
name = "other"
rev = "{OLD}"
[[require]]
name = "mathlib"
git = "{URL}.git"
rev = '{OLD}' # release
'''
LEAN = f'''import Lake
open Lake DSL
package Demo
require mathlib from git
  "{URL}" @ "{OLD}" -- pin
'''


def fake_get(url):
    if url.startswith("https://api.github.com/repos/"):
        tags = ["nightly", NEW, "v4.38.0-rc2", "v4.38.0-rc10", "v4.9.0", "v4.37.2"]
        if "/lean4/" in url:
            tags.append("v4.37.3")
        return json.dumps([{"tag_name": tag, "prerelease": "-rc" in tag} for tag in tags]
                          + [{"tag_name": "v4.39.0", "draft": True}])
    prefix = "https://raw.githubusercontent.com/leanprover-community/mathlib4/"
    if not url.startswith(prefix):
        raise AssertionError(url)
    tag = url.split("/")[-2]
    return TOOL + (OLD if tag == "v4.37.2" else tag) + "\n"


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.clock = self.enterContext(patch("versions.time.time", return_value=100000))
        self.get = self.enterContext(patch("versions._get", side_effect=fake_get))
        self.info = {"lean": OLD, "mathlib": OLD, "supported": True, "sha": "a" * 40}

    def test_matched_pair_and_status(self):
        versions.refresh(self.root)
        pinned = versions.describe(self.root, self.info, "pinned")
        self.assertEqual(pinned["latest_lean"], "v4.37.3")
        self.assertEqual(pinned["latest_mathlib"], "v4.37.2")
        self.assertEqual(pinned["target"], NEW)
        self.assertTrue(pinned["warning"])
        self.assertEqual(versions.describe(self.root, self.info, "preview")["target"], "v4.38.0-rc10")
        for tag, status in [(OLD, "available"), (NEW, "current"), ("v4.38.0-rc1", "ahead"),
                            (None, "unknown"), ("nightly", "unknown")]:
            info = dict(self.info, lean=tag, mathlib=tag)
            self.assertEqual(versions.describe(self.root, info, "stable")["status"], status)
        self.assertEqual(versions.describe(self.root, dict(self.info, supported=False),
                                           "stable")["status"], "unsupported")

    def test_cache_and_backoff(self):
        versions.refresh(self.root)
        self.get.reset_mock()
        self.clock.return_value += 86399
        versions.refresh(self.root)
        self.get.assert_not_called()
        self.get.side_effect = TimeoutError
        self.clock.return_value += 1
        versions.refresh(self.root)
        versions.refresh(self.root)
        self.get.assert_called_once()
        stale = versions.describe(self.root, self.info, "stable")
        self.assertTrue(stale["stale"])
        self.assertEqual(stale["target"], NEW)
        self.assertEqual(stale["status"], "unavailable")
        self.clock.return_value += 3600
        self.get.side_effect = fake_get
        versions.refresh(self.root)
        self.assertFalse(versions.describe(self.root, self.info, "stable")["stale"])

    def test_independent_app_cache_and_manual_refresh(self):
        self.assertIsNone(versions.about(self.root)["latest"])
        versions.refresh(self.root)
        self.get.reset_mock()
        self.get.side_effect = None
        self.get.return_value = '{"tag_name":"v0.5.3"}'
        versions.refresh_app(self.root)
        self.get.assert_called_once_with("https://api.github.com/repos/MoeTwT/LeanHarbor/releases/latest")
        self.assertEqual(versions.about(self.root), {
            "version": versions.VERSION, "latest": "0.5.3", "update_available": False,
            "checked_at": 100000, "stale": False})
        self.clock.return_value += 59
        versions.refresh_app(self.root, force=True)
        versions.refresh(self.root, force=True)
        self.get.assert_called_once()
        major, minor, _ = map(int, versions.VERSION.split("."))
        future = f"{major}.{minor + 1}.0"
        self.get.return_value = json.dumps({"tag_name": "v" + future})
        self.clock.return_value += 1
        versions.refresh_app(self.root, force=True)
        self.assertTrue(versions.about(self.root)["update_available"])
        self.get.return_value = json.dumps({"tag_name": f"v{major}.{minor + 2}.0", "prerelease": True})
        self.clock.return_value += 60
        versions.refresh_app(self.root, force=True)
        self.assertTrue(versions.about(self.root)["stale"])
        self.assertEqual(versions.about(self.root)["latest"], future)
        self.assertEqual(versions.describe(self.root, self.info, "stable")["target"], NEW)
        self.get.side_effect = fake_get
        versions.refresh(self.root, force=True)
        self.assertEqual(versions.describe(self.root, self.info, "stable")["checked_at"], 100120)


class CheckoutTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.toolchain = self.work / "lean-toolchain"
        self.toml = self.work / "lakefile.toml"
        self.lockfile = self.work / "lake-manifest.json"
        self.toolchain.write_text(TOOL + OLD + "\n")
        self.toml.write_text(TOML)
        self.lock(OLD)

    def lock(self, tag, url=URL):
        package = {"name": "mathlib", "url": url, "inputRev": tag, "rev": "b" * 40, "type": "git"}
        other = {"name": "batteries", "url": "secret", "rev": "secret", "inputRev": "secret"}
        self.lockfile.write_text(json.dumps({"packages": [package, other, {"name": "<secret>"}]}))

    def test_git_snapshot_and_dependencies(self):
        def git(*args):
            return subprocess.check_output(["git", *args], cwd=self.work).decode().strip()

        git("init", "-q")
        git("add", ".")
        git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "test")
        sha = git("rev-parse", "HEAD")
        git("clone", "--quiet", "--bare", ".", "mirror")
        expected = versions.inspect_work(self.work)
        self.toolchain.write_text(TOOL + NEW)
        info = versions.inspect_project(self.work / "mirror", sha)
        self.assertEqual(info, dict(expected, sha=sha))
        self.assertTrue(info["supported"])
        self.assertEqual(info["dependencies"], [
            {"name": "mathlib", "version": OLD, "rev": "b" * 40},
            {"name": "batteries", "version": None, "rev": None}])
        self.assertNotIn("secret", json.dumps(versions.describe(self.work, info, "stable")))
        self.assertFalse(versions.inspect_project(self.work, "HEAD")["supported"])

    def test_edit_and_check_post_update(self):
        versions.prepare(self.work, NEW)
        self.assertEqual(self.toml.read_text(), TOML.replace(f"'{OLD}'", f"'{NEW}'"))
        self.assertEqual(self.toolchain.read_text(), TOOL + NEW + "\n")
        with self.assertRaises(ValueError):
            versions.check_prepared(self.work, NEW)
        self.lock(NEW)
        versions.check_prepared(self.work, NEW)
        self.toolchain.write_text(TOOL + OLD)
        with self.assertRaises(ValueError):
            versions.check_prepared(self.work, NEW)

    def test_lean_and_scoped_pins(self):
        self.toml.unlink()
        leanfile = self.work / "lakefile.lean"
        for source in (LEAN, f'require "leanprover-community" / "mathlib" @ git "{OLD}"'):
            leanfile.write_text(source)
            versions.prepare(self.work, NEW)
            self.assertEqual(leanfile.read_text(), source.replace(OLD, NEW))
        for source in ("/-\n" + LEAN + "-/", LEAN + 'require mathlib from "./vendor"'):
            leanfile.write_text(source)
            self.assertFalse(versions.inspect_work(self.work)["supported"])
        leanfile.unlink()
        self.toml.write_text(TOML.replace(f'git = "{URL}.git"', 'scope = "leanprover-community"'))
        versions.prepare(self.work, NEW)

    def test_refuse_unsafe_edits(self):
        for tag in ("v4.36.0-rc1", "v4.35.0", "nightly", "v4.37.1\ninject"):
            with self.assertRaises(ValueError):
                versions.prepare(self.work, tag)
        for text in (TOML.replace(URL, "https://example.org/fork"), TOML.replace(OLD, "main"),
                     TOML + TOML, "invalid"):
            self.toml.write_text(text)
            self.assertFalse(versions.inspect_work(self.work)["supported"])
            with self.assertRaises(ValueError):
                versions.prepare(self.work, NEW)
        self.toml.write_text(TOML)
        self.lock(OLD, "https://example.org/fork")
        with self.assertRaises(ValueError):
            versions.prepare(self.work, NEW)
        self.lock(OLD)
        self.toolchain.write_text("other/lean4:" + OLD)
        with self.assertRaises(ValueError):
            versions.prepare(self.work, NEW)
        self.assertEqual(self.toml.read_text(), TOML)

    def test_reject_links_and_oversize_files(self):
        original = self.work / "original"
        self.toml.rename(original)
        self.toml.symlink_to(original)
        self.assertFalse(versions.inspect_work(self.work)["supported"])
        with self.assertRaises(ValueError):
            versions.prepare(self.work, NEW)
        self.assertEqual(original.read_text(), TOML)
        self.toml.unlink()
        self.toml.write_text(TOML + "#" * (1024 * 1024))
        self.assertFalse(versions.inspect_work(self.work)["supported"])

    def test_dependency_limit(self):
        packages = [{"name": "lib"}] * 120 + json.loads(self.lockfile.read_text())["packages"]
        self.lockfile.write_text(json.dumps({"packages": packages}))
        deps = versions.inspect_work(self.work)["dependencies"]
        self.assertEqual(len(deps), 100)
        self.assertEqual(deps[0]["name"], "mathlib")
