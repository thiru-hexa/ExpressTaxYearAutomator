"""Find the schema class a new IRS schema version must be built on.

Schema classes are named Return{FORM}TY{YYYY}V{major}_{minor}.cs. Resolved by the orchestrator from the repo
(never guessed by an agent):
- same_year  (Option 1): latest EARLIER version of the same tax year, e.g. new 2026 v1.3 -> 2026 V1_0
- prior_year (Option 2): latest version of the prior tax year, for a new tax year's first version
"""
import re
from pathlib import Path

from app.services import gitops
from app.services.placeholders import branch_version, class_version


class VersionError(ValueError):
    pass


def parse(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.split(r"[._]", v.strip().lstrip("vV")))


def _existing(repo: Path, form: str, year: int) -> dict[tuple[int, ...], Path]:
    pat = re.compile(rf"^Return{form}TY{year}V(\d+(?:_\d+)*)\.cs$")
    found: dict[tuple[int, ...], Path] = {}
    for p in repo.rglob(f"Return{form}TY{year}V*.cs"):
        m = pat.match(p.name)
        if m and ".git" not in p.parts:
            found[parse(m.group(1))] = p
    return found


def _fmt(t: tuple[int, ...]) -> str:
    return ".".join(str(x) for x in t)


def resolve(repo: Path, form: str, year: int, new_version: str, mode: str) -> dict[str, str]:
    new = parse(new_version)
    same = _existing(repo, form, year)
    if new in same:
        raise VersionError(f"TY{year} schema version {_fmt(new)} already exists in the repo ({same[new].name}); "
                           "choose a newer version or check the schema version you entered")
    if mode == "same_year":
        earlier = {v: p for v, p in same.items() if v < new}
        if not earlier:
            have = ", ".join(_fmt(v) for v in sorted(same)) or "none"
            raise VersionError(
                f"No earlier TY{year} schema version of form {form} to build version {_fmt(new)} on (versions in repo: {have}). "
                "Option 1 adds a new version to a tax year that already has one; use Option 2 for a new tax year's first version")
        prev_year = year
    elif mode == "prior_year":
        earlier = _existing(repo, form, year - 1)
        if not earlier:
            raise VersionError(f"No TY{year - 1} schema class of form {form} found in the repo to build the new tax year on")
        prev_year = year - 1
    else:
        raise VersionError(f"Unknown schema_reference: {mode}")
    pv = max(earlier)
    path = earlier[pv]
    rel = path.relative_to(repo).as_posix()
    prev = _fmt(pv)
    return {
        "PREVFILE": rel,
        "PREVTY": str(prev_year),
        "PREVSCHEMAVER": prev,
        "PREVVER": class_version(prev),
        "PREVNS": f"ExpressExcise.Efile.BO.IRS{form}Schema{prev_year}{class_version(prev)}",
    }


def introducing_commit(repo: Path, rel_path: str) -> str | None:
    """Commit that added the previous version's file: the best pattern for what a new version touches."""
    out = gitops.git(repo, "log", "--diff-filter=A", "--format=%h", "-1", "--", rel_path, check=False).strip()
    return out or None
