# Release roadmap

[简体中文](../zh-CN/product/ROADMAP.md) · [Planning index](../README.md)

LeanHarbor is self-hosted infrastructure for continuous formal verification, proof integrity and reproducible mathematical research. The near-term user is a researcher who wants to hand another person the exact claim, checked proof and limits of a result. Core checks work without a model provider.

Versions describe delivery order. Calendar dates remain open. Only [1.2.0](../releases/1.2.0/SCOPE.md) has a frozen scope. Read the [register](REQUIREMENTS.md) for prerequisites and acceptance cases. The first delivery of a constraint can precede its full interface.

| Target | Outcome a reviewer can demonstrate | Boundary |
| --- | --- | --- |
| 1.2.0 | Lock an unfinished original, detect an indirect edit, check the candidate and export the reason for each verdict. | Existing dashboard and trusted workers. Static inspection for unknown code. |
| 1.3.0 | Reduce peak use on a pinned large project. Recover interrupted batches, manage cache quotas and rehearse guided backup. | No reuse across mismatched inputs. |
| 1.4.0 | Exchange an open bundle and independently check TheoremOS Web fixtures, including a missing goal. | Separate Hub adapter follows Web. All execution requires an eligible environment. |
| 1.5.0 | Monitor GitHub and GitLab including self-managed hosts, select project roots and optionally publish commit statuses and notifications. | Polling and read-only access remain sufficient. |
| 1.6.0 | An authorized worker accepts a leased job and recovers from a lost node without admitting stale results. | Whole jobs before module or phase distribution. |
| 2.0.0 | Upgrade a personal space to a team with scoped identities, review, a new workspace and mobile controls. | Preserve single-host deployment and local recovery. |
| 2.1.0 | Find a versioned lemma or failed approach across authorized projects and trace a paper or problem update. | Every derived view inherits source permissions. |
| 2.2.0 | External agents hand off work and share a bounded budget. Embedded models remain optional. | Stop paid calls at the reserve. Model advice never certifies a result. |
| 2.3.0 | Prepare a paper and a reviewable research archive with attribution, corrections and isolated extensions. | Publication, correspondence and submissions need explicit approval. |

## Scheduling rules

1. Resolve conflicts in Q130 order. A faster run cannot drop a target or overwrite evidence. A new integration cannot bypass access control.
2. The first notification set is in-app, SMTP and outgoing webhooks. Telegram, Feishu, DingTalk and WeCom follow, then Discord, Slack and ntfy. Gitea, Forgejo and generic Git follow the two primary hosts.
3. Separate product release, API major, evidence schema and baseline version. Keep stable, beta and nightly channels distinct. Only approved stable artifacts can advance `latest`. Deployment is a separate operator action.
