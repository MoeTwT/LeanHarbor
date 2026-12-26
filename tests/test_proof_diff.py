"""Stored declaration comparisons are directional and report incomplete evidence."""
from copy import deepcopy
import unittest

from proof_diff import compare


def theorem(name, **fields):
    return dict(name=name, module="Demo", type="True", type_fingerprint="c"*64,
                proof_fingerprint="d"*64, unfinished=False, dependencies=[], axioms=[],
                source="src/Demo.lean", line=14) | fields


def run(char, *rows, **fields):
    audit = dict(theorems=list(rows), theorem_count=len(rows), modules=["Demo"],
                 declared_axioms=[], toolchain="v4.37.1", declarations_complete=True) | fields
    return dict(id=char*32, sha=char*40, repo="Example/Proofs", branch="main", state="PASS",
                options=dict(mode="daily", targets=""), duration_ms=100, audit=audit)


class TestProofDiff(unittest.TestCase):
    def test_direction_and_metrics(self):
        left = run("a", theorem("Old"), theorem("Goal", unfinished=True,
                   dependencies=["Missing", "Common"], axioms=["sorryAx", "propext"]),
                   declared_axioms=["Obsolete"], replay={"peak_rss_bytes": 121})
        right = run("b", theorem("New"), theorem("Goal", dependencies=["Common", "Fact"],
                    axioms=["Example.assume", "propext"], proof_fingerprint="0"*64),
                    declared_axioms=["Example.assume"], replay={"peak_rss_bytes": 192})
        old = deepcopy((left, right))
        result = compare(left, right)
        self.assertEqual(result["base"]["theorem_count"], 2)
        self.assertEqual(result["base"]["peak_rss_bytes"], 121)
        self.assertEqual(result["head"]["duration_ms"], 100)
        self.assertEqual(result["base"]["unfinished_count"], 1)
        self.assertEqual(result["head"]["unfinished_count"], 0)
        self.assertEqual(result["declared_axioms"], dict(removed=["Obsolete"], added=["Example.assume"]))
        self.assertEqual(result["warnings"], [])
        rows = {item["name"]: item for item in result["items"]}
        self.assertEqual(rows["Old"]["status"], "removed")
        self.assertIsNone(rows["Old"]["after"])
        self.assertIsNone(rows["New"]["before"])
        self.assertEqual(rows["New"]["status"], "added")
        goal = rows["Goal"]
        self.assertEqual(goal["status"], "changed")
        self.assertCountEqual(goal["changes"], ["closed", "axioms", "dependencies", "proof"])
        self.assertFalse(goal["type_changed"])
        self.assertTrue(goal["proof_changed"])
        self.assertEqual(goal["axioms"], dict(removed=["sorryAx"], added=["Example.assume"]))
        self.assertEqual(goal["dependencies"], dict(removed=["Missing"], added=["Fact"]))
        self.assertEqual(goal["before"]["source_url"],
                         "https://github.com/Example/Proofs/blob/" + "a"*40 + "/src/Demo.lean#L14")
        self.assertEqual(compare(right, left, status="reopened")["items"][0]["name"], "Goal")
        self.assertEqual((left, right), old)

    def test_old_audits_do_not_prove_equality(self):
        left = run("a", theorem("Main", type_fingerprint=None, proof_fingerprint=None),
                   theorem("Legacy", type_fingerprint="broken", proof_fingerprint=""),
                   statements=[dict(name="Main", type="∀ n, P n", kind="theorem", fingerprint="a"*64)])
        del left["audit"]["declarations_complete"]
        right = run("b", theorem("Main", type="∀ n, True"), theorem("Legacy", type="False"))
        page = compare(left, right)
        self.assertEqual(page["counts"]["type"], 1)
        self.assertEqual(page["counts"]["unknown"], 1)
        self.assertEqual(page["counts"]["unchanged"], 0)
        self.assertEqual(page["items"][0]["before"]["type"], "∀ n, P n")
        self.assertIsNone(page["items"][0]["proof_changed"])
        self.assertTrue(page["items"][0]["type_changed"])
        self.assertIn("partial", page["warnings"])
        self.assertIn("main", page["warnings"])
        self.assertEqual(page["items"][1]["changes"], [])
        self.assertIsNone(page["items"][1]["type_changed"])
        right["audit"]["theorems"][0]["type_fingerprint"] = "a"*64
        item = compare(left, right, status="main")["items"][0]
        self.assertIs(item["type_changed"], False)
        self.assertEqual(item["status"], "unknown")

    def test_old_metadata_can_still_prove_change(self):
        left = run("a", dict(name="X", unfinished=True))
        right = run("b", dict(name="X", axioms=[], dependencies=[]))
        row = compare(left, right)["items"][0]
        self.assertEqual(row["changes"], ["closed"])
        self.assertIsNone(row["dependencies"])
        self.assertIsNone(row["axioms"])
        self.assertIsNone(row["proof_changed"])
        self.assertIsNone(row["type_changed"])
        self.assertEqual(compare(left, right)["counts"]["changed"], 1)

    def test_same_content_and_unchanged_watch(self):
        statement = [dict(name="Result", kind="theorem", type="True", fingerprint="c"*64)]
        left = run("a", theorem("Result", dependencies=["one", "two"]), statements=statement)
        right = run("b", theorem("Result", type="Different notation", line=77,
                    dependencies=["two", "one", "one"]), statements=statement)
        right["sha"] = left["sha"]  # A retry of the same SHA is meaningful.
        result = compare(left, right)
        self.assertEqual(result["items"], [])
        self.assertEqual(result["counts"]["unchanged"], 1)
        self.assertEqual(result["counts"]["main"], 1)
        self.assertEqual(compare(left, right, status="main")["items"][0]["status"], "unchanged")

    def test_coverage_and_scope(self):
        left = run("a", theorem("A"))
        right = run("b", theorem("A", module="Other", source="../wrong.lean"),
                    toolchain="v4.36.0", modules=["Other"], declared_axioms=None,
                    policy=dict(coverage=dict(missing=["Demo.lean"])),
                    options=dict(mode="paper", targets="Demo.Core 'More tests'"))
        page = compare(left, right)
        self.assertCountEqual(page["warnings"], ["scope", "mode", "modules", "coverage", "toolchain"])
        self.assertEqual(page["modules"], dict(added=["Other"], removed=["Demo"]))
        self.assertIsNone(page["declared_axioms"])
        self.assertIsNone(page["head"]["declared_axiom_count"])
        self.assertIsNone(page["head"]["peak_rss_bytes"])
        self.assertEqual(page["head"]["targets"], ["Demo.Core", "More tests"])
        self.assertEqual(page["items"][0]["changes"], ["module"])
        self.assertIsNone(page["items"][0]["after"]["source_url"])

    def test_paged_query_keeps_global_counts(self):
        left = run("a", theorem("Old", type="∀ n, Foo n"))
        right = run("b", theorem("A"), theorem("Z"), theorem("B"))
        page = compare(left, right, status="added", q="demo", offset=1, limit=1)
        self.assertEqual(page["total"], 3)
        self.assertEqual(page["counts"]["all"], 4)
        self.assertEqual(page["counts"]["removed"], 1)
        self.assertEqual([r["name"] for r in page["items"]], ["B"])
        self.assertEqual(compare(left, right, q="foo")["items"][0]["name"], "Old")
        self.assertEqual(compare(left, right, offset=4)["items"], [])

    def test_invalid_or_incomplete_reports(self):
        current = run("b", theorem("Goal"))
        old = run("a")
        incomplete = dict(theorems=[], theorem_count=0, errors=["inspector failed"], ok=False)
        for override in (dict(id=current["id"]), dict(repo="Other/Repo"), dict(branch="other"),
                         dict(state="RUNNING"), dict(audit=None), dict(audit=incomplete),
                         dict(audit=dict(theorems=[theorem("X")], declarations_complete=False)),
                         dict(audit=dict(theorems=[theorem("X")], theorem_count=3)),
                         dict(audit=dict(theorems=[theorem("X"), theorem("X")])),
                         dict(options=dict(mode="quick"))):
            with self.subTest(override=override), self.assertRaises(ValueError):
                compare(old | override, current)
        # A completed empty inventory is valid, even if a later step failed.
        self.assertEqual(compare(old | dict(state="FAIL"), current)["counts"]["added"], 1)
        for query in (dict(q="a"*257), dict(status="missing"), dict(offset=True),
                      dict(offset=-1), dict(limit=0), dict(limit=101), dict(offset=2**31)):
            with self.subTest(query=query), self.assertRaises(ValueError):
                compare(old, current, **query)
