"""No GitHub access required. Exercise Git's actual helper protocol without a network."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import credentials
import dashboard
from harbor import from_project


class CredentialTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = root / "keys"
        self.root.mkdir()
        self.projects = root / "projects.json"
        self.enterContext(patch.dict(os.environ, dict(REPO="OWNER/REPO", REPORT_ROOT=str(root),
            CREDENTIALS_ROOT=str(self.root), GIT_TERMINAL_PROMPT="0", GIT_CONFIG_GLOBAL=os.devnull)))
        self.enterContext(patch.object(dashboard, "REGISTRY", self.projects))
        self.enterContext(patch.object(credentials, "ROOT", self.root))
        self.data = {"repo": "test/project", "branch": "main"}
        self.token = "github_pat_" + secrets.token_hex(28)

    def add(self):
        self.data.update(dashboard.update("add", self.data | {"github_token": self.token}))
        return self.entry()["_credential"]

    def entry(self):
        return json.loads(self.projects.read_text())[0]

    def test_storage_and_rotation(self):
        key = self.add()
        path = self.root / key
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(self.token, self.projects.read_text())
        state = dashboard.dashboard("")
        self.assertTrue(state["projects"][0]["has_token"])
        for secret in (key, self.token, "_credential"):
            self.assertNotIn(secret, json.dumps(state))
        dashboard.update("edit", self.data | {"github_token": ""})
        self.assertEqual(key, self.entry()["_credential"])
        with self.assertRaises(ValueError):
            dashboard.update("add", self.data | {"github_token": self.token})
        with patch.object(dashboard, "save", side_effect=OSError), self.assertRaises(OSError):
            dashboard.update("edit", self.data | {"github_token": self.token})
        self.assertEqual(list(self.root.iterdir()), [path])
        dashboard.update("edit", self.data | {"github_token": "github_pat_" + secrets.token_hex(20)})
        self.assertFalse(path.exists())
        self.assertNotEqual(key, self.entry()["_credential"])
        dashboard.update("edit", self.data | {"clear_token": True})
        self.assertNotIn("_credential", self.entry())
        self.assertTrue(from_project(self.entry()).no_legacy)
        self.assertFalse(list(self.root.iterdir()))

    def test_change_repository_and_remove(self):
        self.add()
        dashboard.update("edit", self.data | {"repo": "test/other"})
        self.assertFalse(list(self.root.iterdir()))
        dashboard.update("edit", self.data | self.entry() | {"github_token": self.token})
        self.assertTrue(list(self.root.iterdir()))
        dashboard.update("remove", self.entry())
        self.assertFalse(list(self.root.iterdir()))

    def test_invalid_token(self):
        for bad in [False, "wrong", self.token + "\nmalformed", "https://github.com"]:
            with self.assertRaises(ValueError):
                dashboard.update("add", self.data | {"github_token": bad})
        self.assertFalse(list(self.root.iterdir()))

    def test_git_fill_restricted_to_exact_remote(self):
        key = self.add()
        helper = credentials.helper(self.data["repo"], key)
        self.assertNotIn(self.token, helper)
        for url, ok in [("https://github.com/test/project.git", True),
                        ("https://github.com/test/other.git", False),
                        ("https://example.com/test/project.git", False),
                        ("http://github.com/test/project.git", False)]:
            res = subprocess.run(["git", "-c", "credential.helper=", "-c", "credential.useHttpPath=true",
                                  "-c", "credential.helper=" + helper, "credential", "fill"],
                                 input=f"url={url}\n\n", capture_output=True, text=True, timeout=5)
            self.assertEqual(res.returncode == 0, ok)
            self.assertEqual(self.token in res.stdout, ok)
            self.assertNotIn(self.token, res.stderr)
