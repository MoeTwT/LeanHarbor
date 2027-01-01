# Trust boundaries and privacy

[简体中文](../zh-CN/architecture/SECURITY_MODEL.md) · [Planning index](../README.md)

Read the [deployed security assumptions](../../SECURITY.md) before enabling any check. The 1.1.4 worker has outbound network access, writable caches and journal access. Its reports assume trusted authors and dependencies. An incoming file, signature or GitHub URL does not establish this trust.

## Admission policy for 1.2.0

| Input | Allowed by default | Execution boundary |
| --- | --- | --- |
| Approved commit and dependencies in the local trust domain | Administratively configured checks. | Existing worker, least privilege, read-only mirror, no repository token or Docker socket. |
| Different team or trust domain | Authorized metadata only. | Separate workspaces, caches and credentials. Use separate deployments until isolation is available. |
| Unknown file, fork, PR, archive or downloaded code | Bounded static inspection and a draft. | Deny execution without an explicitly approved disposable VM or equivalent strong boundary. |

**Static means data only.** Check name, size, encoding, path safety, entry count and expanded-size limits before use. Reject conflicting paths, links and escape paths. Escape displayed text. Do not run Lake, Lean elaboration, imports, macros, build scripts or bundled commands for a preview. Keep stalled imports as drafts with a reason.

A future isolation provider must deny LAN and arbitrary egress, unrelated files, host credentials and shared writable caches. Set time, memory, CPU, disk and process limits. Only a trusted collector can finalize a verdict. Treat worker output as untrusted until checked outside the guest. Fail closed on missing capability or teardown failure. Delivering this provider is outside 1.2.0.

## Authority and disclosure

- Admin sessions with request forgery protection can approve or replace an original. Check expected parent and record actor, reason, time, project and old/new identifiers. Agents can draft suggestions. Deny policy edits, self-approval, baseline activation, history deletion and protected merges to machine callers.
- The legacy bearer covers the entire deployment. Do not present it as project isolation. Keep a single trust domain until individual tokens and server-side access checks exist. Separate administration, ownership, research, review, observation, external review and service roles in team mode. Host administrators have practical access to local storage.
- Default sharing to a fixed redacted snapshot. Exclude source, internal URLs, raw logs, names, personal data and secrets from public output. Full private export requires explicit selection and an authorized recipient. Downloads cannot be recalled. Share revocation and permission changes must invalidate access and derived caches.
- Model and webhook transfers default off. Apply the intersection of all source grants to prompts, snippets, search results, embeddings and exports. Review payload and destination before release. Exclude secrets from logging, prompts, reports and fixtures. Keep credential backups separate and restricted.

Release checks include denied machine writes, unchanged active revision after denial, static import with zero process launches and a revocation check after restoring disposable data. See [acceptance](../releases/1.2.0/ACCEPTANCE.md).
