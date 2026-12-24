"""Parse optional post-build checks as argv, never as shell command strings.

Scripts run with the verifier's privileges. Only monitor trusted repositories.
"""
from pathlib import Path
import re


_SCRIPT = re.compile(r"(?:[a-zA-Z0-9_][a-zA-Z0-9_.-]*/)*[a-zA-Z0-9_][a-zA-Z0-9_.-]*\.(py|sh)")
_ARGUMENT = re.compile(r"(?:--)?[a-zA-Z0-9_][a-zA-Z0-9_.-]*")


def _command(words):
    """Select the interpreter from the file extension and check any explicit prefix."""
    interpreter = ""
    if words[0] in ("python3", "bash"):
        interpreter = words.pop(0)
    if interpreter == "python3":
        for flag in ("-I", "-B"):
            if words and words[0] == flag:
                words.pop(0)
    if not words:
        raise ValueError("缺少脚本路径")
    path = words.pop(0).removeprefix("./")
    match = _SCRIPT.fullmatch(path)
    if not match or len(path) > 512:
        raise ValueError("请使用仓库内 .sh 或 .py 脚本的相对路径")
    prefix = ("python3", "-I", "-B") if match[1] == "py" else ("bash",)
    if interpreter and interpreter != prefix[0]:
        raise ValueError("解释器与脚本扩展名不匹配")
    if len(words) > 32 or any(len(arg) > 128 or not _ARGUMENT.fullmatch(arg) for arg in words):
        raise ValueError("参数仅支持简单名称、数字和 --选项，不支持 shell 表达式")
    return (*prefix, path, *words)


def parse(value):
    if not isinstance(value, str) or len(value) > 8192:
        raise ValueError("附加检查应为不超过 8192 字符的文本")
    commands = []
    for number, line in enumerate(value.replace("\r\n", "\n").split("\n"), 1):
        try:
            if any(c != "\t" and not (32 <= ord(c) <= 126) for c in line):
                raise ValueError("请使用 ASCII 字符")
            if line.strip():
                commands.append(_command(line.split()))
        except ValueError as exc:
            raise ValueError(f"附加检查第 {number} 行：{exc}") from None
    if len(commands) > 64:
        raise ValueError("附加检查最多 64 步")
    return commands


def normalize(value: str) -> str:
    canonical = "\n".join(" ".join(argv) for argv in parse(value))
    if len(canonical) > 8192:
        raise ValueError("附加检查补全解释器后超过 8192 字符")
    return canonical


def validate_script(root: Path, argv):
    """Check at execution time, after checkout and any preceding scripts."""
    name = argv[1] if argv[0] == "bash" else argv[3]
    path = root / name
    if not path.is_file() or path.resolve() != root.resolve() / name:
        raise ValueError(f"脚本不存在或路径含符号链接：{name}")
