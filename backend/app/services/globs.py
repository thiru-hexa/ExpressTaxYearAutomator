import re


def _to_regex(pattern: str) -> re.Pattern:
    """Glob with ** (any depth), * (within a segment), ? (one char)."""
    out, i = "", 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif c == "*":
            out += "[^/]*"
            i += 1
        elif c == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(c)
            i += 1
    return re.compile("^" + out + "$", re.IGNORECASE)


def matches_any(path: str, patterns: list[str]) -> bool:
    path = path.replace("\\", "/")
    return any(_to_regex(p).match(path) for p in patterns)


def disallowed(paths: list[str], patterns: list[str]) -> list[str]:
    return [p for p in paths if not matches_any(p, patterns)]
