# Review evidence and Lean Proof Bundle

[简体中文](../zh-CN/specifications/PROOF_BUNDLE.md) · [Planning index](../README.md)

**1.2.0 exports evidence. 1.4.0 adds the portable archive.** This design describes required information. Field spellings and the future archive layout are proposals. Maintain existing `leanharbor.report.v1` reads and expose richer exports through a separate capability.

## 1.2.0 private review record

| Proposed section | Required information |
| --- | --- |
| `identity` | Schema and inspector versions, run ID, exact candidate repository and revision, times and attempt lineage. |
| `original` | Original version, recorded origin and approval, expected targets and types, definition records, structural digests, review state and dependency edges. |
| `scope` | Resolved mode, required goals, modules, exclusions, actual checks, exact allowed axioms and enforcement settings. |
| `environment` | Lean, Lake, dependency identities and manifest status, inspector, host class and image identity. Distinguish measured, declared, redacted and missing values. |
| `observations` | Per-target structural comparisons, witnessed dependencies, actual axioms, holes, batch completeness, planned and checked modules, replay termination, skips, resource failures and evidence references. |
| `decision` | Outcomes, level, missing evidence, affected targets, reuse origin and independent reproduction details if present. |
| `integrity` | File identifiers, sizes, digests, digest scope and optional issuer information. |

Use deterministic ordering and an explicit encoding. Preserve the difference between `[]` (checked, none found), `null` (unavailable) and an unexecuted check. An incomplete export lists why each field is unavailable. Never fill gaps from the current server state. A digest stored beside the report checks consistency. To authenticate origin, require a trusted independent digest, a verified signature or a fresh comparison against a trusted record.

**Illustrative fragment, intentionally incomplete**

```json
{
  "scope": {"required": ["Demo.main", "Demo.other"]},
  "observations": [
    {"target": "Demo.main", "audit": "passed", "replay": "passed"},
    {"target": "Demo.other", "audit": "missing", "replay": "not_run"}
  ],
  "decision": {"outcome": "policy_violation", "reasons": ["required_target_missing"]}
}
```

## Review procedure

1. Inspect the record offline. Check schema, integrity scope, evidence origin and permission to use source. Compare expected targets with an independently obtained original.
2. Recompute coverage and [level](TRUST_LEVELS.md) from recorded observations. Separate the ability to read a decision from the availability of all rerun inputs. A private source may require separate authorized access.
3. Before executing anything enforce [isolation](../architecture/SECURITY_MODEL.md). Resolve exact inputs in a clean environment, repeat recorded checks, compare results and retain a separate new report. Report disagreements without overwriting either record.

## Proposed 1.4.0 archive

```text
proof-bundle.zip
  manifest.json
  original/
  submission/
  environment/
  policy/
  evidence/
  reports/
  checksums.json
```

The manifest identifies format version, role, media type and digest for each payload. Keep the checksum inventory outside its own digest set and define the signed envelope separately. Reject unsupported major versions for execution. A separately trusted key may authenticate the manifest, issuer and referenced payloads offline. A valid signature alone awards no mathematical level. Use the [adapter rules](INTEROPERABILITY.md) to import other formats.
