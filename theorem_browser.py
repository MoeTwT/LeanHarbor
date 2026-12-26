"""Read-only search and graph queries over a single stored declaration audit."""
from collections import deque


def _walk(edges, starts):
    """Multi-source BFS. Parent links witness actual, shortest project references."""
    parents = dict.fromkeys(starts)
    todo = deque(parents)
    while todo:
        name = todo.popleft()
        for neighbour in edges[name]:
            if neighbour not in parents:
                parents[neighbour] = name
                todo.append(neighbour)
    return parents


def _path(parents, target):
    """Return only complete witnessed paths. Never splice over a long middle section."""
    if target not in parents:
        return []
    path = [target]
    while parents[path[-1]] is not None:
        if len(path) > 64:
            return []
        path.append(parents[path[-1]])
    return path[::-1]


def _components(edges, reverse, scope):
    """Iterative Kosaraju traversal, callers before dependencies, even on old cyclic data."""
    visited, order = set(), []
    for start in scope:
        if start in visited:
            continue
        stack = [(start, False)]
        while stack:
            name, done = stack.pop()
            if done:
                order.append(name)
            elif name not in visited:
                visited.add(name)
                stack.append((name, True))
                stack.extend((dep, False) for dep in edges[name] if dep in scope and dep not in visited)
    while order:
        start = order.pop()
        if start not in visited:
            continue
        visited.remove(start)
        group = [start]
        for name in group:
            for caller in reverse[name]:
                if caller in visited:
                    visited.remove(caller)
                    group.append(caller)
        yield group


def _impact(edges, reverse, roots, scope):
    """Count distinct dependents, not paths. Release each bitset after propagating it."""
    if len(roots) <= 8:
        return {root: len(_walk(reverse, [root])) - 1 for root in roots}
    # Large audits may have thousands of direct placeholders. Avoid one full graph
    # walk per placeholder. Every member of a cycle has the same reachable callers.
    pending, counts = {}, {}
    position = 0
    for group in _components(edges, reverse, scope):
        bits = ((1 << len(group)) - 1) << position
        position += len(group)
        for name in group:
            bits |= pending.pop(name, 0)
        targets = set()
        for name in group:
            if name in roots:
                counts[name] = bits.bit_count() - 1
            targets.update(dep for dep in edges[name] if dep in scope)
        targets.difference_update(group)
        for dep in targets:
            pending[dep] = pending.get(dep, 0) | bits
    return counts


def _names(values):
    if not isinstance(values, list) or not all(isinstance(s, str) and s for s in values):
        raise ValueError("Invalid audit name list")
    return values


class Index:
    """Reusable index. Queries neither mutate stored declarations nor retain query state."""

    def __init__(self, audit):
        if not isinstance(audit, dict) or not isinstance(audit.get("theorems"), list):
            raise ValueError("No theorem audit available")
        records = {}
        for row in audit["theorems"]:
            name = row.get("name") if isinstance(row, dict) else None
            if not isinstance(name, str) or not name or name in records:
                raise ValueError("Invalid or duplicated theorem name")
            records[name] = row
        policy = audit.get("policy") or {}
        main = {c["name"] for c in (policy.get("guard") or {}).get("changes", [])
                if c.get("kind") == "theorem" and c.get("name") in records}
        ax = policy.get("axioms") or {}
        blocked = set(_names(ax.get("blocked", [])))
        self.names = sorted(records)
        self.edges = {}
        self.reverse = {n: [] for n in self.names}
        for name in self.names:
            deps = _names(records[name].get("dependencies", []))
            self.edges[name] = sorted({d for d in deps if d in records})
            for dep in self.edges[name]:
                self.reverse[dep].append(name)
        relevant = _walk(self.edges, main)
        self.rows, self.details, self.direct = {}, {}, {}
        roots = set()
        for name in self.names:
            row = records[name]
            module = row.get("module", "")
            if not isinstance(module, str) or not isinstance(row.get("type", ""), str):
                raise ValueError("Invalid theorem metadata")
            axioms = sorted(set(_names(row.get("axioms", []))))
            direct = row.get("direct_axioms")
            self.direct[name] = tuple(_names(direct)) if direct is not None else ()
            evidence = None if direct is None else "sorryAx" in self.direct[name]
            if evidence:
                roots.add(name)
            checked = ax.get("policy") == "all" or (ax.get("policy") == "main" and name in main)
            self.rows[name] = dict(
                name=name, module=module, is_main=name in main, in_main=name in relevant,
                unfinished=bool(evidence or row.get("unfinished") or "sorryAx" in axioms),
                direct_sorry=evidence, dependency_count=len(self.edges[name]),
                dependent_count=len(self.reverse[name]), axioms=axioms,
                blocked_axioms=sorted(blocked.intersection(axioms)) if checked else [])
            self.details[name] = {k: row[k] for k in ("type", "type_truncated", "source", "line")
                                  if k in row}
        self.modules = sorted({r["module"] for r in self.rows.values() if r["module"]})
        # Only explicit direct sorryAx references establish roots. A transitive
        # sorryAx may also come from imported code or a non-theorem declaration.
        scope = _walk(self.reverse, roots)
        self.unresolved = sum(r["unfinished"] and n not in scope for n, r in self.rows.items())
        self.impact = _impact(self.edges, self.reverse, roots, scope)
        self.top = sorted(self.impact, key=lambda n: (-self.impact[n], n))[:20]

    def _tree(self, root, direction, depth):
        edges = self.edges if direction == "dependencies" else self.reverse
        remaining = 200

        def expand(name, ancestors):
            nonlocal remaining
            remaining -= 1
            cycle = name in ancestors
            children = []
            if not cycle and len(ancestors) < depth:
                for neighbour in edges[name]:
                    if not remaining:
                        break
                    children.append(expand(neighbour, ancestors + (name,)))
            return dict(name=name, unfinished=self.rows[name]["unfinished"], cycle=cycle,
                        direct_sorry=self.rows[name]["direct_sorry"], is_main=self.rows[name]["is_main"],
                        truncated=not cycle and len(children) < len(edges[name]), children=children)
        return expand(root, ())

    def _blockers(self, parents):
        result = []
        for name in self.top:
            path = _path(parents, name)
            if not path:
                caller = next((n for n in self.reverse[name] if n != name), None)
                path = [caller, name] if caller else [name]
            result.append(dict(name=name, module=self.rows[name]["module"],
                               affected_count=self.impact[name], path=path))
        return result

    def _axiom_paths(self, parents, selected):
        pending = set(selected["axioms"])
        result = []
        # BFS visits the nearest direct reference first. A transitive dependency
        # through an unrecorded definition or a library has no witnessed path.
        for name in parents:
            if not pending or len(result) == 20:
                break
            for axiom in self.direct[name]:
                if axiom in pending:
                    path = _path(parents, name)
                    if not path:
                        return result
                    result.append(dict(axiom=axiom, path=path + [axiom]))
                    pending.remove(axiom)
                    if len(result) == 20:
                        break
        return result

    def browse(self, *, q="", module="", status="all", offset=0, limit=50, name="",
               direction="dependencies", depth=3):
        for value, maximum in ((q, 256), (module, 4096), (name, 4096)):
            if not isinstance(value, str) or len(value) > maximum:
                raise ValueError("Invalid or oversized theorem query")
        if (type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100
                or type(depth) is not int or not 1 <= depth <= 6):
            raise ValueError("Invalid theorem page or depth")
        if direction not in ("dependencies", "dependents"):
            raise ValueError("Invalid dependency direction")
        if status not in ("all", "finished", "unfinished", "direct", "blocked", "main"):
            raise ValueError("Invalid theorem status")
        if name and name not in self.rows:
            raise ValueError("Theorem not found")
        needle = q.strip().casefold()

        def matches(n):
            row = self.rows[n]
            if module and module != row["module"]:
                return False
            if status == "finished" and row["unfinished"]:
                return False
            if status == "unfinished" and not row["unfinished"]:
                return False
            if status == "direct" and not row["direct_sorry"]:
                return False
            if status == "blocked" and not row["blocked_axioms"]:
                return False
            if status == "main" and not row["in_main"]:
                return False
            return (not needle or needle in n.casefold() or needle in self.details[n].get("type", "").casefold()
                    or any(needle in a.casefold() for a in row["axioms"]))

        hits = [n for n in self.names if matches(n)]
        page = hits[offset:offset + limit]
        selected = name or (page[0] if page else "")
        detail = self.rows[selected] | self.details[selected] if selected else None
        parents = {}
        if detail:
            if self.top or detail["axioms"]:
                parents = _walk(self.edges, [selected])
            detail["axiom_paths"] = self._axiom_paths(parents, detail)
        return dict(total=len(hits), count=len(self.names), offset=offset, limit=limit,
                    modules=self.modules, items=[self.rows[n] for n in page],
                    selected=detail,
                    tree=self._tree(selected, direction, depth) if selected else None,
                    direction=direction, depth=depth, blockers=self._blockers(parents),
                    blocker_count=len(self.impact), unresolved_count=self.unresolved)


def browse(audit, **query):
    return Index(audit).browse(**query)
