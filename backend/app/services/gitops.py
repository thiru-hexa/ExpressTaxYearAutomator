import subprocess
from pathlib import Path


class GitError(RuntimeError):
    pass


def git(repo: Path, *args: str, check: bool = True) -> str:
    p = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8")
    if check and p.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed: {p.stderr.strip()}")
    return p.stdout


def is_clean(repo: Path) -> bool:
    return git(repo, "status", "--porcelain").strip() == ""


def commit_exists(repo: Path, sha: str) -> bool:
    return subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=repo, capture_output=True).returncode == 0


def changed_files(repo: Path) -> list[str]:
    """Modified, added, deleted and untracked paths in the working tree."""
    out = git(repo, "status", "--porcelain", "-uall")
    files = []
    for line in out.splitlines():
        path = line[3:]
        if " -> " in path:
            path = path.split(" -> ")[1]
        files.append(path.strip().strip('"'))
    return files


def discard(repo: Path, paths: list[str]) -> None:
    for p in paths:
        tracked = subprocess.run(["git", "ls-files", "--error-unmatch", p], cwd=repo, capture_output=True).returncode == 0
        if tracked:
            git(repo, "checkout", "HEAD", "--", p)
        else:
            (repo / p).unlink(missing_ok=True)


def commit_all(repo: Path, message: str) -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "--short", "HEAD").strip()
