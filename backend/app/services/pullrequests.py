"""Push the work branch and open a GitHub pull request for developer review.

Uses the GitHub REST API (no gh CLI needed). The token comes from ETT_GITHUB_TOKEN and needs
only `pull_requests: write` and `contents: write` on the target repo. Agents never call this;
the orchestrator does, after all steps and checks pass. Opening a PR never merges anything.
"""
import json
import re
import urllib.error
import urllib.request
from pathlib import Path

from app.core.config import settings
from app.models.schemas import ChangeRecord
from app.services import gitops


class PullRequestError(RuntimeError):
    pass


def parse_github_remote(url: str) -> tuple[str, str]:
    m = re.match(r"^(?:https://(?:[^@/]+@)?github\.com/|git@github\.com:)([^/]+)/(.+?)(?:\.git)?/?$", url.strip())
    if not m:
        raise PullRequestError(f"Remote is not a github.com URL: {url!r}")
    return m.group(1), m.group(2)


def _api(method: str, path: str, body: dict | None = None) -> dict:
    token = settings.github_token
    if not token:
        raise PullRequestError("ETT_GITHUB_TOKEN is not set")
    req = urllib.request.Request(
        f"https://api.github.com{path}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "ett-tax-year-automator"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:500]
        raise PullRequestError(f"GitHub API {e.code}: {detail}") from None


def title_for(rec: ChangeRecord) -> str:
    return f"[ETT-{rec.id}] {rec.playbook}: Form {rec.form.value} tax year {rec.tax_year}"


def open_pull_request(rec: ChangeRecord, repo: Path) -> str:
    """Push rec.branch and open (or find) the PR. Returns its URL."""
    if not rec.branch or not rec.base_branch:
        raise PullRequestError("Run has no work branch")
    if not any(s.commit for s in rec.steps):
        raise PullRequestError("Nothing to review: no step produced a commit")
    owner, name = parse_github_remote(gitops.git(repo, "remote", "get-url", settings.git_remote).strip())

    gitops.git(repo, "push", "-u", settings.git_remote, rec.branch)  # plain push, never forced

    existing = _api("GET", f"/repos/{owner}/{name}/pulls?state=open&head={owner}:{rec.branch}")
    if existing:
        return existing[0]["html_url"]
    body = Path(rec.pr_description_file).read_text(encoding="utf-8") if rec.pr_description_file else ""
    pr = _api("POST", f"/repos/{owner}/{name}/pulls", {
        "title": title_for(rec), "head": rec.branch, "base": rec.base_branch,
        "body": body, "draft": settings.pr_draft})
    return pr["html_url"]
