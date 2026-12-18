"""Prepare the project location: clone if empty, check out the base branch, create the work branch,
and open the project in VS Code."""
import subprocess
from pathlib import Path

from app.core.config import settings
from app.models.schemas import ChangeRecord
from app.services import gitops


DEFAULT_REPO_URL = "https://github.com/bestpass/ExpressTruckTax.git"


class WorkspaceError(ValueError):
    pass


def validate_location(location: str | None) -> Path:
    if not location or not location.strip():
        raise WorkspaceError("project_location is required")
    p = Path(location).expanduser()
    if p.exists() and not p.is_dir():
        raise WorkspaceError(f"project_location is not a folder: {p}")
    if p.exists() and any(p.iterdir()) and not (p / ".git").exists():
        raise WorkspaceError(f"project_location is not empty and not a git repository: {p}")
    return p


def is_empty(p: Path) -> bool:
    return not p.exists() or not any(p.iterdir())


def prepare(rec: ChangeRecord, setup: dict, ctx: dict, render) -> Path:
    """Returns the repo path with the work branch checked out. Raises WorkspaceError."""
    repo = validate_location(rec.project_location)
    url = settings.repo_url or setup.get("repo_url") or DEFAULT_REPO_URL
    base = setup.get("base_branch") or settings.base_branch
    try:
        if is_empty(repo):
            repo.parent.mkdir(parents=True, exist_ok=True)
            rec.notes.append(f"Project location is empty: cloning {url}")
            subprocess.run(["git", "clone", url, str(repo)], check=True, capture_output=True, text=True, encoding="utf-8")
        elif not gitops.is_clean(repo):
            raise WorkspaceError("Project location has uncommitted changes; commit or stash them first")
        has_remote = bool(gitops.git(repo, "remote").strip())
        if has_remote:
            gitops.git(repo, "fetch", "--quiet", settings.git_remote)
        gitops.git(repo, "checkout", base)
        if has_remote:
            gitops.git(repo, "pull", "--ff-only", settings.git_remote, base, check=False)
        missing = [c for c in rec.reference_commit_ids if not gitops.commit_exists(repo, c)]
        if missing:
            raise WorkspaceError(f"Reference commits not found in {repo}: {', '.join(missing)}")
        rec.base_branch = base
        rec.branch = render(setup["branch"], ctx)
        exists = subprocess.run(["git", "show-ref", "--verify", "--quiet", f"refs/heads/{rec.branch}"], cwd=repo).returncode == 0
        gitops.git(repo, "checkout", rec.branch) if exists else gitops.git(repo, "checkout", "-b", rec.branch)
        if exists:
            rec.notes.append(f"Branch {rec.branch} already existed; continuing on it")
    except subprocess.CalledProcessError as e:
        raise WorkspaceError(f"{' '.join(e.cmd[:3])} failed: {(e.stderr or '').strip()[:300]}") from None
    except gitops.GitError as e:
        raise WorkspaceError(str(e)) from None
    return repo


def project_dir(repo: Path, name: str | None) -> Path | None:
    if not name:
        return None
    direct = repo / name
    if direct.is_dir():
        return direct
    found = next((p for p in repo.rglob(name) if p.is_dir() and ".git" not in p.parts), None)
    return found


def open_in_vscode(repo: Path, project: Path | None) -> str:
    """Open the repo folder in VS Code with the project's Web.config focused. Non-fatal."""
    args = [settings.code_bin, str(repo)]
    if project and (project / "Web.config").exists():
        args.append(str(project / "Web.config"))
    try:
        subprocess.Popen(args, shell=(subprocess.os.name == "nt"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return f"Opened {project or repo} in VS Code"
    except OSError as e:
        return f"Could not open VS Code ({e}); open {project or repo} manually"
