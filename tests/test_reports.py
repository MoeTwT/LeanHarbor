"""Generated reports are stable, explicit about their scope and safe to read offline."""
from copy import deepcopy
import hashlib
import json
import shlex
import unittest
from xml.etree import ElementTree

from reports import render


def fixture():
    manifest = json.dumps({"packages": [dict(name=f"dep{i}", rev="1"*40) for i in range(104)]}) + "\n"
    return dict(id="a"*32, sha="b"*40, repo="Account/Research", branch="private-branch", state="PASS",
                started=1739741234, finished=1739741289, duration_ms=55000, stage="done",
                log="github_pat_NotForPublication", failure=dict(summary="/tmp/private"),
                execution=dict(reused=[]),
                options=dict(mode="full", targets="", fail_fast=True, strict=True, leanchecker="yes"),
                limits=dict(lean_num_threads=2, replay_threads=1, timeout_seconds=5000, unknown="hidden"),
                evidence=dict(version="0.9.0", toolchain="leanprover/lean4:v4.37.1",
                              image_digest="sha256:"+"d"*64, manifest=manifest,
                              manifest_status="complete", checks=[["bash", "ci/test.sh"]]),
                audit=dict(theorem_count=1, unfinished_count=0, unfinished_definitions=[],
                           declared_axioms=[], axioms=["propext"], declarations_complete=True,
                           modules=["Demo", "Demo.Lib", "Extra"], leanchecker="passed", ok=True,
                           statements=[dict(kind="theorem", name="Demo.goal", type="∀ n : ℕ, n = n")],
                           theorems=[dict(name="Demo.goal", axioms=["propext"], module="Demo")],
                           policy=dict(coverage=dict(source_count=3, audited_count=3, excluded=[]),
                                       axioms=dict(policy="all", blocked=[]), violations=[])))


class Reports(unittest.TestCase):
    def test_determinism_stored_evidence_and_integrity(self):
        run = fixture()
        before = deepcopy(run)
        doc = json.loads(render(run, "json"))
        data = doc["report"]
        canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        self.assertEqual(hashlib.sha256(canonical).hexdigest(), doc["sha256"])
        self.assertEqual(data["statements"][0]["axioms"], ["propext"])
        self.assertEqual(data["environment"]["manifest"], run["evidence"]["manifest"])
        self.assertEqual(data["summary"]["label"], "replay passed")
        for fmt in ("json", "html", "md"):
            body = render(run, fmt).decode()
            self.assertEqual(body, render(run, fmt).decode())
            for text in (doc["sha256"], "dep103", "∀ n", "propext", run["sha"], "d"*64):
                self.assertIn(text, body)
            for text in ("github_pat", "/tmp/private", "hidden"):
                self.assertNotIn(text, body)
        self.assertEqual(run, before)
        run["evidence"]["manifest_sha256"] = "3"*64
        invalid = json.loads(render(run, "json"))["report"]["environment"]
        self.assertEqual(invalid["manifest_status"], "invalid")
        self.assertIsNone(invalid["manifest"])

    def test_redacted_is_a_separate_aggregate_projection(self):
        run = fixture()
        variant = deepcopy(run)
        variant.update(repo="Unknown/Data", started=999, id="c"*32, sha="d"*40, evidence=None)
        variant["audit"]["statements"] = []
        for fmt in ("html", "json", "md", "svg"):
            body = render(run, fmt, redacted=True)
            self.assertEqual(body, render(variant, fmt, redacted=True))
            for text in (run["repo"], run["branch"], run["sha"], run["id"], "Demo", "1739741234",
                         "v4.37.1", "dep103", "propext", "github_pat", "ci/test.sh"):
                self.assertNotIn(text.encode(), body)
        run["audit"]["policy"]["coverage"]["source_count"] = "privateMarker"
        run["audit"]["leanchecker"] = run["options"]["mode"] = "privateMarker"
        self.assertNotIn(b"privateMarker", render(run, "html", redacted=True))
        self.assertEqual(set(json.loads(render(run, "json", True))["report"]), {"scope", "summary", "schema"})

    def test_badge_does_not_certify_a_limited_or_failed_audit(self):
        for key, value, label in (
                ("state", "INTERRUPTED", "interrupted"), ("state", "CANCELLED", "cancelled"),
                ("state", "FAIL", "fail"), ("options.mode", "quick", "build only"),
                ("options.targets", "Demo", "targeted replay"), ("audit.unfinished_count", 2, "unfinished"),
                ("audit.leanchecker", "failed", "unconfirmed"), ("execution.reused", ["replay"], "reused"),
                ("audit.policy.coverage.excluded", ["Other.lean"], "limited coverage"),
                ("audit.policy.coverage.source_count", 5, "limited coverage")):
            with self.subTest(key=key):
                run = fixture()
                target = run
                *parents, field = key.split(".")
                for parent in parents:
                    target = target[parent]
                target[field] = value
                svg = ElementTree.fromstring(render(run, "svg"))
                self.assertIn(label, svg.attrib["aria-label"])
                if label != "reused":
                    self.assertNotIn("replay passed", svg.attrib["aria-label"])

    def test_legacy_or_incomplete_evidence_is_never_filled_in(self):
        run = dict(state="PASS", audit={"theorem_count": 0, "unfinished_count": 0})
        data = json.loads(render(run, "json"))["report"]
        self.assertIsNone(data["summary"]["unfinished_theorems"])
        self.assertEqual(data["summary"]["label"], "audit unconfirmed")
        self.assertEqual(data["environment"]["manifest_status"], "unrecorded")
        self.assertEqual(data["commands"], [])
        with self.assertRaises(ValueError):
            render(dict(state="RUNNING"), "html")
        with self.assertRaises(ValueError):
            render(run, "pdf")

    def test_reproduction_arguments_and_escaping(self):
        run = fixture()
        run["audit"]["statements"][0]["type"] = "</pre><script>alert(5)</script>\n````\n"
        run["options"]["targets"] = shlex.join(["Goal", "x;echo unsafe"])
        doc = json.loads(render(run, "json"))["report"]
        self.assertIn("lake env leanchecker --verbose Demo Extra", doc["commands"])
        self.assertIn("bash ci/test.sh", doc["commands"])
        self.assertIn("lake build Goal 'x;echo unsafe'", doc["commands"])
        html = render(run, "html")
        self.assertNotIn(b"<script>", html)
        self.assertIn(b"&lt;script&gt;", html)
        self.assertIn(b"Content-Security-Policy", html)
        self.assertIn(b"\n`````\n", render(run, "md"))
        run["evidence"]["manifest"] = '{"url":"https://name:secret@example.org"}'
        run["evidence"]["checks"] = [["bash", "ci/test.sh", "--password", "not-for-publication"]]
        self.assertNotIn(b"name:secret", render(run, "json"))
        self.assertNotIn(b"not-for-publication", render(run, "json"))
