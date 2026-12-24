# Security model

Only monitor a branch whose authors and dependencies you trust. Lake configuration, build scripts, Lean elaborators and dependency tools can execute arbitrary code. The worker has outbound network access, including potential access to the local network, and persistent writable caches. A malicious build can falsify results. Do not use this deployment to evaluate unknown pull requests or adversarial submissions.

## Credentials

Public repositories require no token. For private GitHub repositories, create an expiring [fine-grained token](https://github.com/settings/personal-access-tokens/new) scoped to just the monitored repositories with **Contents: Read-only** and the default metadata access. Use the branch editor over HTTPS or a localhost SSH tunnel. The optional legacy fallback stores a shared raw token on one line in `secrets/github-token.txt`. Never put it in a URL, Compose file, environment variable or issue.

Dashboard tokens are plaintext files with mode 0600 on the credentials volume. Only web (read/write) and sync (read-only) should mount this volume. Protect the host and backups. The editor API accepts a replacement but does not return the value. Clearing a dashboard token or changing repository stops that entry from falling back to the shared token. Remove the legacy mount once migration is complete. Revoke tokens at GitHub when no longer needed. A token authorizes repositories according to GitHub permissions, even if a single branch is configured here.

For the legacy file, restrict folder access to the administrator and the container's read-only access. The default sync process runs as UID 10001. On a standard Linux Docker host without user namespace remapping, one way to grant access is to set the directory and file group to GID 10001 and modes to 0750 and 0640 respectively. Check NAS ACLs separately. For a public repository, the secrets directory can be empty.

Only the sync container mounts the designated secrets directory. It writes the Git mirror. The verifier mounts the mirror read-only and a separate work volume. It never receives the repository token. Both run without root privileges or a Docker socket. Do not share a Compose project or its volumes between different trust domains. Protect logs, backups and cached source code as carefully as your repository.

Revoke exposed tokens immediately and replace the local file. Check the next sync. Report vulnerabilities privately through GitHub private vulnerability reporting if enabled. Never attach secrets, private source or unredacted logs to a public issue.

## Dashboard

The web service is a single administrator interface for one trust domain. It
binds to loopback by default. Use a unique high-entropy WEB_PASSWORD, restrict
access to the .env file and Docker daemon, and terminate HTTPS at a trusted
proxy. HTTP alone exposes credentials and logs to network observers. Never
expose this service directly to the public Internet. Login sessions expire
after 12 hours or on web service restart. A blank or short password locks the
dashboard. Rotate the password by editing .env and recreating web.

The web service writes the registry and reads the mirror and reports. Sync and
verify mount the registry read-only. The verifier shares one writable work
volume across projects and can see the source of every monitored branch.
All monitored private repositories share the same read-only token. Use
separate deployments for projects that must be isolated from one another.
Removing monitoring retains local data. Restrict access to volumes and backups.

## API and persistent data

Use a separate random API_TOKEN for the Codex client, never the administrator
password or GitHub token. A bearer can inspect all monitored projects, source
diagnostics, logs, retained reports, and queue checks of commits reachable
from a monitored branch. It cannot change monitoring configuration. The token
is disabled by default. Rotate it by updating the web service and client.
Use HTTPS or a trusted private tunnel. Historical revisions, including merged
commits, must also be trusted. A force push does not revoke existing jobs.

The services share a writable SQLite journal. The single worker executes code
with access to that journal. These reports are for trusted development and
can be modified by build code. Keep the database on a local filesystem with
working SQLite locks. Back it up while services are stopped. Deleting a project
from the dashboard does not erase its stored diagnostics or repository copies.
