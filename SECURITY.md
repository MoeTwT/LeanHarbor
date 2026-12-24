# Security model

Only monitor a branch whose authors and dependencies you trust. Lake configuration, build scripts, Lean elaborators and dependency tools can execute arbitrary code. The worker has outbound network access, including potential access to the local network, and persistent writable caches. A malicious build can falsify results. Do not use this deployment to evaluate unknown pull requests or adversarial submissions.

## Credentials

Public repositories require no token. For private GitHub repositories, create an expiring [fine-grained token](https://github.com/settings/personal-access-tokens/new) scoped to just the target repository with **Contents: Read-only** and the default metadata access. Store the raw token on one line in `secrets/github-token.txt`. Never put it in a URL, Compose file, environment variable or issue.

Restrict folder access to the administrator and the container's read-only access. The default sync process runs as UID 10001. On a standard Linux Docker host without user namespace remapping, one way to grant access is to set the directory and file group to GID 10001 and modes to 0750 and 0640 respectively. Check NAS ACLs separately. For a public repository, the secrets directory can be empty.

The sync container mounts only the designated secrets directory and the writable mirror. The verifier mounts the mirror read-only and a separate work volume. It never receives the repository token. Both run without root privileges or a Docker socket. Do not share a Compose project or its volumes between different trust domains. Protect logs, backups and cached source code as carefully as your repository.

Revoke exposed tokens immediately and replace the local file. Check the next sync. Report vulnerabilities privately through GitHub private vulnerability reporting if enabled. Never attach secrets, private source or unredacted logs to a public issue.
