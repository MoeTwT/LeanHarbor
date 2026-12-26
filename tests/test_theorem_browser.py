"""Theorem search and graph traversal use stored evidence, never a live checkout."""
import json
import random
import unittest

from theorem_browser import Index, browse


def theorem(name, *deps, module="Demo", direct=False, **fields):
    return dict(name=name, module=module, dependencies=list(deps),
                direct_axioms=["sorryAx"] if direct else [], **fields)


class TheoremBrowserTests(unittest.TestCase):
    def setUp(self):
        self.audit = dict(theorems=[
            theorem("Goal", "Left", "Right", "Right", "Unknown", module="Result",
                    axioms=["sorryAx", "X.extra"], type="∀ n : Nat, 0 ≤ n",
                    type_truncated=False, source="src/Result.lean", line=27),
            theorem("Left", "Gap", axioms=["sorryAx", "X.extra"]),
            theorem("Right", "Gap", unfinished=True),
            theorem("Gap", direct=True),
            theorem("Hidden", axioms=["sorryAx"]),
            theorem("Proved"),
        ], policy=dict(guard=dict(changes=[dict(name="Goal", kind="theorem"),
                                           dict(name="Proved", kind="definition")]),
                       axioms=dict(policy="main", blocked=["X.extra"])))
        self.index = Index(self.audit)

    def names(self, **opts):
        return [r["name"] for r in self.index.browse(**opts)["items"]]

    def test_search_scope_and_pagination(self):
        self.assertEqual(self.names(q="  nAT "), ["Goal"])
        self.assertEqual(self.names(q="eXtra"), ["Goal", "Left"])
        self.assertEqual(self.names(q="GoA", module="Result"), ["Goal"])
        self.assertEqual(self.names(status="blocked"), ["Goal"])
        self.assertEqual(self.names(status="finished"), ["Proved"])
        self.assertEqual(self.names(status="main"), ["Gap", "Goal", "Left", "Right"])
        self.assertEqual(self.names(status="direct"), ["Gap"])
        page = self.index.browse(status="unfinished", offset=1, limit=1)
        self.assertEqual((page["total"], page["count"]), (5, 6))
        self.assertEqual(page["modules"], ["Demo", "Result"])
        self.assertTrue(page["selected"]["is_main"])
        self.assertEqual(page["selected"]["source"], "src/Result.lean")
        self.assertEqual(page["selected"]["line"], 27)
        self.assertNotIn("type", page["items"][0])
        self.assertEqual(page["selected"]["dependency_count"], 2)
        self.assertEqual(page["selected"]["blocked_axioms"], ["X.extra"])
        empty = self.index.browse(q="no match")
        self.assertIsNone(empty["tree"])
        self.assertIsNone(empty["selected"])
        jump = self.index.browse(q="no match", name="Left")
        self.assertEqual(jump["selected"]["name"], "Left")
        self.assertTrue(jump["selected"]["in_main"])
        self.assertFalse(jump["selected"]["is_main"])
        self.assertEqual(self.index.browse()["selected"]["name"], "Gap")

    def test_distinct_reachability_and_paths(self):
        page = self.index.browse(name="Goal")
        self.assertEqual(page["blockers"], [
            dict(name="Gap", module="Demo", affected_count=3, path=["Goal", "Left", "Gap"])])
        self.assertEqual(page["unresolved_count"], 1)
        self.assertEqual(page["blocker_count"], 1)
        self.assertEqual(self.index.browse(name="Proved")["blockers"][0]["path"], ["Left", "Gap"])
        reverse = self.index.browse(direction="dependents", name="Gap", depth=1)
        self.assertEqual(reverse["selected"]["dependent_count"], 2)
        branches = reverse["tree"]["children"]
        self.assertEqual([b["name"] for b in branches], ["Left", "Right"])
        self.assertTrue(all(b["truncated"] and not b["children"] for b in branches))
        self.assertEqual(page["tree"]["children"][1]["children"][0]["name"], "Gap")

    def test_axiom_paths_require_direct_evidence(self):
        page = self.index.browse(name="Goal", direction="dependents")
        self.assertEqual(page["selected"]["axiom_paths"], [
            dict(axiom="sorryAx", path=["Goal", "Left", "Gap", "sorryAx"])])
        self.assertEqual(self.index.browse(name="Hidden")["selected"]["axiom_paths"], [])
        ax = [f"ax{i}" for i in range(25)]
        detail = browse(dict(theorems=[dict(name="X", axioms=ax, direct_axioms=ax)]))["selected"]
        self.assertEqual(len(detail["axiom_paths"]), 20)
        self.assertEqual(detail["axiom_paths"][0]["path"], ["X", "ax0"])

    def test_old_audit_has_no_direct_evidence(self):
        page = browse(dict(theorems=[dict(name="Legacy", unfinished=True, axioms=["sorryAx"])]))
        self.assertIsNone(page["selected"]["direct_sorry"])
        self.assertNotIn("type", page["selected"])
        self.assertEqual(page["blockers"], [])
        self.assertEqual(page["unresolved_count"], 1)

    def test_cycles_and_tree_budget(self):
        loop = browse(dict(theorems=[theorem("A", "B"), theorem("B", "A", direct=True)]))
        repeat = loop["tree"]["children"][0]["children"][0]
        self.assertTrue(repeat["cycle"])
        self.assertEqual(repeat["children"], [])
        self.assertEqual(loop["blockers"][0]["affected_count"], 1)
        leaves = [theorem(f"L{i}") for i in range(300)]
        page = browse(dict(theorems=[theorem("Goal", *(r["name"] for r in leaves)), *leaves]))
        self.assertTrue(page["tree"]["truncated"])
        self.assertEqual(len(page["tree"]["children"]), 199)
        json.dumps(page)

    def test_large_chain(self):
        rows = [theorem("0", direct=True)]
        rows.extend(theorem(str(i), str(i-1), direct=i < 25, unfinished=True)
                    for i in range(1, 16000))
        page = browse(dict(theorems=rows), name="15999", limit=1)
        self.assertEqual(page["blocker_count"], 25)
        self.assertEqual(len(page["blockers"]), 20)
        self.assertEqual(page["blockers"][0]["affected_count"], 15999)
        self.assertEqual(page["blockers"][0]["path"], ["1", "0"])
        self.assertEqual(page["unresolved_count"], 0)

    def test_many_blockers_match_independent_walks(self):
        rng = random.Random(63)
        names = [str(i) for i in range(80)]
        rows = [theorem(name, *rng.sample(names, rng.randrange(4)), direct=i < 15)
                for i, name in enumerate(names)]
        index = Index(dict(theorems=rows))
        expected = dict.fromkeys(names[:15], 0)
        for start in names:
            reachable = {start}
            todo = [start]
            while todo:
                for dep in rows[int(todo.pop())]["dependencies"]:
                    if dep not in reachable:
                        reachable.add(dep)
                        todo.append(dep)
            for blocker in reachable.intersection(expected) - {start}:
                expected[blocker] += 1
        self.assertEqual(index.impact, expected)

    def test_query_validation(self):
        for query in (dict(status="bogus"), dict(name="absent"), dict(q="x"*257),
                      dict(module=4), dict(direction="reverse"), dict(depth=0),
                      dict(depth=7), dict(limit=101), dict(limit=True), dict(offset=-1)):
            with self.subTest(query=query), self.assertRaises(ValueError):
                self.index.browse(**query)
        for audit in (None, {}, dict(theorems=[theorem("A"), theorem("A")]),
                      dict(theorems=[dict(name="A", dependencies="A")])):
            with self.assertRaises(ValueError):
                Index(audit)
        self.assertEqual(browse(dict(theorems=[]))["total"], 0)
