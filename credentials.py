"""Write-only dashboard secrets and a Git helper limited to one GitHub remote."""

import os
from pathlib import Path
import re
import secrets
import shlex
import sys

ROOT = Path(os.getenv("CREDENTIALS_ROOT", "/credentials"))
LEGACY = Path("/run/leanharbor/github-token.txt")


def location(key):
    if not re.fullmatch("[0-9a-f]{32}", key):
        raise ValueError("无效的凭据引用")
    return ROOT / key


def discard(key):
    if key:
        location(key).unlink(missing_ok=True)


def create(token):
    if not re.fullmatch(r"(?:github_pat_|ghp_)[a-zA-Z0-9_]{20,250}", token):
        raise ValueError("请使用 GitHub 的只读个人访问令牌，勿填写网址、密码或 API_TOKEN")
    key = secrets.token_hex(16)
    path = location(key)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(token + "\n")
    except BaseException:
        discard(key)
        raise
    return key


def helper(repo, key):
    # Only the path, repository and opaque identifier appear in the command line.
    if key and not location(key).is_file():
        raise ValueError("找不到此项目的凭据，请检查 credentials 卷或重新设置令牌")
    return "!" + shlex.join([sys.executable, str(Path(__file__).resolve()), repo, key])


def get(repo, key, fields):
    if (fields.get("protocol") != "https" or fields.get("host") != "github.com"
            or fields.get("path") != repo + ".git"):
        return ""
    path = location(key) if key else LEGACY
    try:
        with path.open(encoding="ascii") as f:
            token = f.read(512).strip()
    except (OSError, UnicodeError):
        return ""
    if not re.fullmatch(r"[A-Za-z0-9_]{1,261}", token):
        return ""
    return "username=x-access-token\npassword=" + token + "\n"


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[3] == "get":
        fields = {}
        for line in sys.stdin:
            if not line.strip():
                break
            name, _, value = line.rstrip("\n").partition("=")
            fields[name] = value
        sys.stdout.write(get(sys.argv[1], sys.argv[2], fields))
