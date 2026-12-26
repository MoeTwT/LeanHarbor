"""Snapshots are taken in the worker. Never fill missing historical fields from the web host."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import evidence
from harbor import Harbor


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.work / "lake-manifest.json"
        self.worker = Harbor(dict(REPO="Example/Private", LEANHARBOR_IMAGE_DIGEST="sha256:"+"a"*64),
                             self.work, self.work)

    def test_full_input_and_digest(self):
        text = json.dumps(dict(packages=[dict(name=f"dep{n}", rev="a"*40) for n in range(155)]))+"\n"
        self.path.write_text(text)
        (self.work/"lean-toolchain").write_text("leanprover/lean4:v4.37.1\n")
        result = evidence.capture(self.worker, self.work)
        self.assertEqual(result["image_digest"], "sha256:"+"a"*64)
        self.assertEqual(result["manifest"], text)
        self.assertEqual(result["manifest_sha256"], hashlib.sha256(text.encode()).hexdigest())
        self.assertEqual(result["toolchain"], "leanprover/lean4:v4.37.1")

    def test_unavailable_and_sensitive_inputs(self):
        def expect(status):
            result = evidence.capture(self.worker, self.work)
            self.assertEqual(result["manifest_status"], status)
            self.assertIsNone(result["manifest"])
            self.assertIsNone(result["manifest_sha256"])

        expect("missing")
        self.path.symlink_to(self.work / "unrelated")
        expect("invalid")
        self.path.unlink()
        self.path.write_bytes(b"x"*(evidence.MAX_MANIFEST+1))
        expect("oversize")
        for invalid in ("[]", '{"packages":[],"packages":[]}', "not JSON"):
            self.path.write_text(invalid)
            expect("invalid")
        for item in (dict(url="https://key@host/repo"), dict(dir="/private/path"),
                     dict(url="https://host/repo?key=secret"), dict(api_token="secret")):
            self.path.write_text(json.dumps(dict(packages=[item])))
            expect("redacted")
